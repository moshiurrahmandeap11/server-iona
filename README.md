# server-iona

Backend API for **Iona** — borka, bangles & crafts e-commerce (Netrokona, Bangladesh).

## Tech Stack

- **Runtime:** Python 3.12+, FastAPI, Uvicorn/Gunicorn
- **Database:** PostgreSQL 13+ (`pgvector`, `pg_trgm`, `unaccent`), SQLModel (SQLAlchemy 2.0 async), `asyncpg`, Alembic
- **Cache & Queue:** Redis 7+, ARQ
- **Validation & Logging:** Pydantic v2, `pydantic-settings`, `structlog`
- **Auth & Security:** Argon2id (`pwdlib`), JWT (`pyjwt`), httpOnly cookies, CSRF double-submit + Origin validation
- **Integrations:** Cloudinary, Resend, Google Gemini (`google-genai`), Google OAuth
- **Tooling:** `uv`, `ruff`, `pyright`, `pytest`

## Project Layout

```
app/
├── main.py            # FastAPI app factory, lifespan, middleware, /health, /ready
├── core/              # config, database, redis, security, middleware, logging, rate_limit, exceptions, permissions
├── shared/            # base_model, pagination, schemas, enums, money, phone, slug, ids
├── modules/           # domain feature modules (users, auth, rbac, catalog, ...)
├── db/                # Alembic SQLModel metadata registry
├── api/               # v1 router aggregator
└── workers/           # ARQ worker settings & cron jobs
alembic/               # Async Alembic migrations
scripts/               # Utility scripts (e.g. export_openapi.py)
tests/                 # Pytest suite
```

## Local Setup

1. Install dependencies (uses `.python-version` pinned to `3.12`):
   ```powershell
   uv sync
   ```
2. Copy `.env.example` to `.env` and fill in local/service credentials (never commit `.env`).
3. Run the API server:
   ```powershell
   uv run uvicorn app.main:app --reload --port 8000
   ```
4. Run the background worker (requires Redis):
   ```powershell
   uv run arq app.workers.main.WorkerSettings
   ```

## Common Commands

```powershell
# Lint & format
uv run ruff check .
uv run ruff format .

# Type check
uv run pyright

# Tests
uv run pytest

# Export OpenAPI schema
uv run python scripts/export_openapi.py

# Alembic migrations (verify target DB before running!)
uv run alembic current
uv run alembic revision --autogenerate -m "describe change"
uv run alembic upgrade head
```

## Conventions

- Layering: `router → service → repository → DB`
- API errors follow `{"error": {"code", "message", "details", "request_id"}}` with **English** `code` and **Bengali** `message`.
- Money is always stored and computed as integer **poisha** (৳1 = 100 poisha).
- Timestamps are stored as timezone-aware UTC and formatted in `Asia/Dhaka` when displayed.
- Bangladesh mobile numbers are normalized to 11 digits (`01XXXXXXXXX`).
