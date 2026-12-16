.PHONY: up up-ai down logs prod-up prod-down test-airgap backend-lint backend-test frontend-lint frontend-test openapi seed-demo e2e check

up:
	docker compose up -d --build

up-ai:
	docker compose --profile ai up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

prod-up:
	docker compose -f docker-compose.prod.yml --profile ai up -d --build

prod-down:
	docker compose -f docker-compose.prod.yml down

test-airgap:
	docker compose -f docker-compose.prod.yml exec -T backend python /app/scripts/verify_airgap.py
	docker compose -f docker-compose.prod.yml exec -T worker python /app/scripts/verify_airgap.py

e2e:
	cd frontend && npm run test:e2e

backend-lint:
	cd backend && .venv/bin/ruff check app tests alembic scripts && .venv/bin/ruff format --check app tests alembic scripts && .venv/bin/mypy app

backend-test:
	cd backend && .venv/bin/pytest

frontend-lint:
	cd frontend && npm run lint && npm run typecheck

frontend-test:
	cd frontend && npm run test

openapi:
	cd backend && .venv/bin/python -m scripts.export_openapi openapi.json
	cd frontend && npm run gen:api
	rm -f backend/openapi.json

seed-demo:
	cd backend && .venv/bin/python -m app.scripts.seed_demo

check: backend-lint backend-test frontend-lint frontend-test
