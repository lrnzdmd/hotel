"""Deterministic local mock llama-chat server for Playwright E2E tests (CI/dev without GGUF).

Implements the exact local `llama-server` `/v1/chat/completions` contract and drives the real
FastAPI tool-calling loop end-to-end (get_room_and_reservation -> find_available_rooms ->
propose_room_move) without external network access.
"""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _extract_tool_payload(messages: list[dict[str, Any]], tool_name: str) -> dict[str, Any] | None:
    for msg in reversed(messages):
        if msg.get("role") == "tool" and msg.get("name") == tool_name:
            raw = msg.get("content", "")
            try:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    return loaded
            except json.JSONDecodeError:
                return None
    return None


def _has_tool_result(messages: list[dict[str, Any]], tool_name: str) -> bool:
    return any(msg.get("role") == "tool" and msg.get("name") == tool_name for msg in messages)


def _build_reply(body: dict[str, Any]) -> dict[str, Any]:
    messages: list[dict[str, Any]] = body.get("messages") or []
    tools = body.get("tools") or []
    user_texts = [str(m.get("content", "")) for m in messages if m.get("role") == "user"]
    latest_user = user_texts[-1] if user_texts else ""
    lower_user = latest_user.lower()

    # Tool-calling mode (Desk Copilot assistant)
    if tools and ("203" in lower_user or "sposta" in lower_user or "cambio camera" in lower_user):
        if not _has_tool_result(messages, "get_room_and_reservation"):
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_room_203",
                                    "type": "function",
                                    "function": {
                                        "name": "get_room_and_reservation",
                                        "arguments": json.dumps({"room_number": "203"}),
                                    },
                                },
                                {
                                    "id": "call_sop_move",
                                    "type": "function",
                                    "function": {
                                        "name": "search_hotel_docs",
                                        "arguments": json.dumps(
                                            {"query": "procedura cambio camera stessa categoria"}
                                        ),
                                    },
                                },
                            ],
                        }
                    }
                ]
            }

        room_info = _extract_tool_payload(messages, "get_room_and_reservation") or {}
        # Current tool format nests the in-house guest under "guest" (legacy: "reservation").
        res_info = (
            (room_info.get("guest") or room_info.get("reservation"))
            if isinstance(room_info, dict)
            else None
        )

        if isinstance(res_info, dict) and not _has_tool_result(messages, "find_available_rooms"):
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_avail",
                                    "type": "function",
                                    "function": {
                                        "name": "find_available_rooms",
                                        "arguments": json.dumps(
                                            {
                                                "check_in": res_info["check_in"],
                                                "check_out": res_info["check_out"],
                                                "category": room_info.get("category", "standard"),
                                                "only_clean": True,
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        if isinstance(res_info, dict) and not _has_tool_result(messages, "propose_room_move"):
            avail_info = _extract_tool_payload(messages, "find_available_rooms") or {}
            avail_rooms = avail_info.get("rooms") or avail_info.get("available_rooms") or []
            target = "305"
            for r in avail_rooms:
                if (r.get("room") or r.get("room_number")) == "305":
                    target = "305"
                    break
            else:
                if avail_rooms:
                    target = str(avail_rooms[0].get("room") or avail_rooms[0].get("room_number"))

            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_propose",
                                    "type": "function",
                                    "function": {
                                        "name": "propose_room_move",
                                        "arguments": json.dumps(
                                            {
                                                "from_room": "203",
                                                "guest_name": res_info["guest_name"],
                                                "target_room": target,
                                                "reason": "Condizionatore rumoroso in camera 203",
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": (
                            "Secondo [SOP_FrontDesk_Aurora.pdf · p. 2], lo spostamento in stessa "
                            "categoria pulita (305 Standard) può essere confermato dal Front Desk "
                            "con apertura automatica del ticket Housekeeping sulla 203. "
                            "Clicca Conferma sulla scheda qui sotto per eseguire il cambio camera."
                        ),
                    }
                }
            ]
        }

    # Contracts / SOP grounded generation
    if "alpitour" in lower_user:
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": (
                            "Dal contratto attivo [Contratto_Alpitour_2026.pdf · p. 2]: "
                            "nessuna penale fino a 14 giorni prima dell'arrivo (release 14 gg), "
                            "50% tra 13 e 7 giorni e 100% sotto i 7 giorni o No-Show. "
                            "Gratuità gruppi: 1 ogni 25 paganti."
                        ),
                    }
                }
            ]
        }

    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": (
                        "Ho verificato i documenti attivi della struttura. "
                        "Consulta gli estratti citati nel viewer PDF qui a destra."
                    ),
                }
            }
        ]
    }


class MockLlamaHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send_json(200, {"status": "ok"})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        body = json.loads(raw.decode("utf-8"))
        if self.path == "/v1/chat/completions":
            self._send_json(200, _build_reply(body))
        else:
            self._send_json(404, {"error": "not found"})

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def main() -> None:
    host = os.environ.get("MOCK_LLAMA_HOST", "127.0.0.1")
    port = int(os.environ.get("MOCK_LLAMA_PORT", "8082"))
    server = ThreadingHTTPServer((host, port), MockLlamaHandler)
    print(f"Mock llama-chat listening on http://{host}:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
