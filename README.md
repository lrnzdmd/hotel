# Hotel Copilot — Air-Gapped Document & Operations Copilot

A **100% local, air-gapped AI assistant** built for independent hotels (4–5 star), seasonal resorts, and small multi-property hospitality groups (2–10 properties).

Combines **Front Desk SOP lookup**, **Back Office B2B contract search** (Tour Operator, Corporate, MICE), **side-by-side PDF verification**, and **safe 1-click PMS actions** (room moves, availability checks, housekeeping/maintenance tickets) — with **zero cloud API calls**.

> **Status: `v1.0` Feature-Complete.** Full architecture, threat model, user guide, and hardware sizing live in [`SECURITY.md`](SECURITY.md), [`docs/user-guide.md`](docs/user-guide.md), and [`docs/hardware-sizing.md`](docs/hardware-sizing.md).

---

## Architecture (Air-Gapped by Design)

```mermaid
flowchart LR
    Staff["Hotel Staff Browser (Front Desk / Back Office / Manager)"] -->|"HTTP :8080 (edge_net)"| Nginx["Nginx Unprivileged (CSP + Security Headers + SSE)"]
    Nginx -->|"/api/* (internal_net: internal=true)"| API["FastAPI Async Backend"]
    API -->|"SQL-First ACL + HNSW + FTS (RRF)"| PG["PostgreSQL 17 + pgvector"]
    API -->|"Enqueue indexing & rate limit"| Redis["Redis 7 + ARQ Worker"]
    Redis --> Worker["ARQ Async Worker"]
    Worker -->|"Extract + Chunk + Embed"| PG
    Worker -->|"/v1/embeddings"| Embed["llama-embed (GGUF :ro)"]
    API -->|"/v1/embeddings"| Embed
    API -->|"/v1/chat/completions (--jinja tools)"| Chat["llama-chat (GGUF :ro)"]
    API -->|"ID document photo (in memory only)"| Vision["llama-vision (GGUF + mmproj :ro)"]
    API -->|"PMSAdapter (transactional lock)"| PG
```

---

## Key Capabilities & Engineering Decisions

- **100% Local & Air-Gapped (`docker-compose.prod.yml`)**:
  - `postgres`, `redis`, `llama-embed`, `llama-chat`, `llama-vision`, `backend`, and `worker` run on a Docker `internal: true` network with no outbound Internet or external DNS access.
  - `.gguf` weights are mounted read-only (`:ro`), containers run non-root with `read_only: true` and `cap_drop: [ALL]`, and `pdfjs-dist` bundles its worker locally with strict `Content-Security-Policy` headers.
  - Verified automatically in CI via [`backend/scripts/verify_airgap.py`](backend/scripts/verify_airgap.py).
- **Check-in document scan (privacy by design)**:
  - A local multimodal model (Qwen3-VL via `llama-server --mmproj`) reads the ID photo; the passport/ID-card MRZ is then re-parsed deterministically and validated with ICAO 9303 check digits, so misread numbers or dates are flagged (or repaired only when the printed side agrees).
  - The photo travels as in-memory JSON, is never written to disk, DB or logs (SQL parameters are hidden from logs); the operator confirms every field before saving.
  - Guest cards keep only the fields needed for the police registration and are purged by a nightly worker job `GUEST_REGISTRATION_RETENTION_DAYS` after check-out (immediately for cancelled / no-show bookings).
- **SQL-First ACLs + Hybrid Retrieval (RRF)**:
  - Single-query PostgreSQL CTE (`acl_chunks`) enforces `property_id`, `min_role`, `status='ready'`, `archived_at IS NULL`, and contract expiry (`valid_to >= CURRENT_DATE`) **before** `pgvector` HNSW cosine ranking and `tsvector` (`italian || simple`) FTS fused via Reciprocal Rank Fusion.
  - Cross-property access always returns **`404 Not Found`** (never `403`) to prevent ID enumeration.
  - Instant Search mode (`< 50 ms`, zero LLM) + Copilot anti-hallucination threshold (`unanswered = true` when no active document meets confidence).
- **Human-in-the-Loop Tool Calling + Decoupled `PMSAdapter`**:
  - The LLM can never mutate PMS state directly: `propose_room_move` and `propose_service_ticket` create an `ActionProposal` card.
  - Execution happens only on explicit human click (`POST .../actions/{id}/confirm`) with server-side RBAC re-validation, `SELECT ... FOR UPDATE` row locks, `idempotency_key` deduplication, automatic dirty-room marking + Housekeeping ticket creation, and mandatory `manager` approval for category upgrades.
- **Art. 4 Statuto dei Lavoratori & GDPR Compliance**:
  - **Management Insights** exposes strictly aggregated operational & training analytics (shift volumes, department breakdown, anonymized `unanswered` SOP gaps, expiring contracts) — never individual employee rankings.
  - Nominative `AuditEvent` logging is strictly scoped to security & asset protection events (confirmed/rejected PMS actions and restricted document downloads).

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Backend** | Python 3.13+, FastAPI, SQLAlchemy 2 (async), Alembic, PostgreSQL 17 (`pgvector` + `pg_trgm`), Redis + ARQ |
| **Local AI** | `llama.cpp` (`llama-server` for GGUF embeddings & `--jinja` tool calling) |
| **Frontend** | React 19, TypeScript (`strict`), Vite, Tailwind CSS v4, shadcn/ui, TanStack Query, `openapi-typescript`, `pdfjs-dist` |
| **Quality & CI** | `ruff`, `mypy --strict`, `pytest`, `oxlint`, `tsc --noEmit`, Vitest, Testing Library, Playwright, `gitleaks`, Air-Gap CI verification |

---

## Quickstart (Local Development + Demo Data)

```bash
cp .env.example .env

# 1. Start PostgreSQL (pgvector), Redis, Backend, Worker, and Frontend
make up
# Optional: also start local llama-embed & llama-chat (place .gguf weights in ./models/)
# make up-ai

# 2. Apply migrations and seed realistic demo data (2 properties, 20 rooms, 7 multi-page PDFs)
cd backend && .venv/bin/alembic upgrade head && cd ..
make seed-demo

# 3. Open http://localhost:5173 (Vite dev) or http://localhost:8080 (Docker nginx)
```

### Demo Accounts (password: `HotelDemo2026!`)

| Email | Role | Properties |
|---|---|---|
| `desk@aurora.it` | Front Desk | Grand Hotel Aurora |
| `backoffice@aurora.it` | Back Office | Grand Hotel Aurora + Boutique Villa Sole |
| `manager@aurora.it` | Manager | Grand Hotel Aurora |
| `director@sole.it` | Manager | Boutique Villa Sole |

---

## Useful Commands

```bash
make check         # Run ruff, mypy --strict, pytest, oxlint, tsc --noEmit, vitest
make openapi       # Export FastAPI OpenAPI schema and regenerate frontend TypeScript types
make e2e           # Run Playwright E2E suite (Front Desk -> Room Move -> Back Office PDF -> Manager Audit)
make prod-up       # Start air-gapped production stack (docker-compose.prod.yml)
make test-airgap   # Verify outbound TCP/DNS is blocked inside backend & worker containers
```

---

## Documentation

- [`docs/user-guide.md`](docs/user-guide.md) — Step-by-step guide in Italian for Front Desk, Back Office, and Hotel Managers.
- [`SECURITY.md`](SECURITY.md) — Air-gapped architecture, RAG/Agentic threat model, and Art. 4 / GDPR compliance.
- [`docs/hardware-sizing.md`](docs/hardware-sizing.md) — CPU-only (16 GB RAM) vs Consumer GPU (12–16 GB VRAM) sizing & GGUF setup.
