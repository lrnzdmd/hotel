# Project Guidelines (`hotel`)

This repository builds a **100% local, air-gapped document & operations copilot for hotels** (multi-property, Front Desk + Back Office + Management).
Full specification and phased roadmap: `docs/plan.md`.

## Tech Stack
- **Backend**: Python 3.13+, FastAPI, SQLAlchemy 2 (async), Alembic, PostgreSQL (`pgvector` + FTS `tsvector`), Redis/ARQ worker, `llama.cpp` (`llama-server` for embeddings & chat/tool calling).
- **Frontend**: React, TypeScript (`strict`), Vite, Tailwind CSS, shadcn/ui, TanStack Query, TanStack Router, `openapi-typescript`, `pdfjs-dist`.
- **Quality**: `ruff`, `mypy` (strict), `pytest` (async); `oxlint`, `tsc --noEmit`, Vitest, Testing Library, Playwright, `gitleaks`.

## Core Engineering Conventions
- **OpenAPI-first**: FastAPI generates OpenAPI; frontend types are generated via `openapi-typescript` (never hand-duplicate API DTOs).
- **PMS abstraction**: All room/reservation/ticket operations go through `PMSAdapter` (backed by the built-in Mini-PMS in demo/MVP) so real PMS integrations (Mews/Cloudbeds/Slope) drop in cleanly.
- **Front Desk UX**: Keep the Desk Copilot UI dead simple for non-technical/seasonal staff — plain language, large readable actions, one-click confirmation cards, zero developer jargon.
- **No cloud AI adapters**: Inference and embeddings run exclusively via local `llama.cpp` (`llama-server`). Never add OpenAI/Anthropic/cloud LLM fallbacks.
- **Never commit secrets or model weights**: `.env` and `*.gguf` files are strictly git-ignored.

## Workspace Rules
Always follow the detailed rules in:
- `.agents/rules/model-selection.md` (model / Orchestrator / effort check before substantial work)
- `.agents/rules/security-compliance.md` (air-gapped isolation, SQL-first ACL, Human-in-the-Loop PMS tools, Art. 4 / GDPR analytics rules)
