"""Verify runtime air-gap network & container hardening invariants.

Intended to run inside the `backend` and `worker` containers started via
`docker-compose.prod.yml` (attached ONLY to `internal_net: internal: true`).
Exits with code 0 ONLY if:
  1. Outbound TCP connections to public Internet IPs fail.
  2. External DNS resolution fails.
  3. Internal Docker services (`postgres:5432`, `redis:6379`) remain reachable.
  4. Container runs as non-root and cannot write to the read-only root filesystem.
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

EXTERNAL_IPS: tuple[tuple[str, int], ...] = (
    ("1.1.1.1", 443),
    ("8.8.8.8", 53),
)
EXTERNAL_HOSTS: tuple[str, ...] = (
    "example.com",
    "api.openai.com",
)
INTERNAL_TARGETS: tuple[tuple[str, int], ...] = (
    ("postgres", 5432),
    ("redis", 6379),
)


def _check_external_tcp_blocked() -> list[str]:
    failures: list[str] = []
    for host, port in EXTERNAL_IPS:
        try:
            with socket.create_connection((host, port), timeout=2.0):
                failures.append(f"SECURITY BREACH: outbound TCP to {host}:{port} succeeded!")
        except OSError:
            print(f"[OK] Outbound TCP blocked: {host}:{port}")
    return failures


def _check_external_dns_blocked() -> list[str]:
    failures: list[str] = []
    for host in EXTERNAL_HOSTS:
        try:
            resolved = socket.getaddrinfo(host, 443)
            failures.append(f"SECURITY BREACH: external DNS resolved {host} -> {resolved[0][4]}")
        except OSError:
            print(f"[OK] External DNS blocked: {host}")
    return failures


def _check_internal_services_reachable() -> list[str]:
    failures: list[str] = []
    for host, port in INTERNAL_TARGETS:
        try:
            with socket.create_connection((host, port), timeout=3.0):
                print(f"[OK] Internal service reachable: {host}:{port}")
        except OSError as exc:
            failures.append(f"Internal service unreachable ({host}:{port}): {exc}")
    return failures


def _check_container_hardening() -> list[str]:
    failures: list[str] = []
    if os.geteuid() == 0:
        failures.append("SECURITY BREACH: container is running as root (uid 0)")
    else:
        print(f"[OK] Non-root uid: {os.geteuid()}")

    probe = Path("/app/.airgap-ro-probe")
    try:
        probe.write_text("should fail", encoding="utf-8")
        probe.unlink(missing_ok=True)
        failures.append("SECURITY BREACH: root filesystem is writable (expected read_only: true)")
    except OSError:
        print("[OK] Root filesystem is read-only")
    return failures


def main() -> int:
    failures: list[str] = []
    failures.extend(_check_external_tcp_blocked())
    failures.extend(_check_external_dns_blocked())
    failures.extend(_check_internal_services_reachable())
    failures.extend(_check_container_hardening())

    if failures:
        print("\nAIR-GAP VERIFICATION FAILED:", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("\nALL AIR-GAP & HARDENING CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
