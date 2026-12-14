---
name: afyacity-stack-dev
description: >-
  Runbook for AfyaCity AI's local Docker Compose stack (PostgreSQL/PostGIS,
  Redis, FastAPI backend, Celery worker, React/Vite frontend), safe .env
  handling, /api/v1/health verification, and PostGIS-aware Alembic migrations.
  Activate when starting services, editing Docker/env config, troubleshooting
  containers, or creating/running database migrations.
---

# AfyaCity Stack & PostGIS Migration Runbook

## Overview

Covers local development and database migration safety for AfyaCity's 5-container Docker Compose stack (`postgres`, `redis`, `backend`, `worker`, `frontend`) designed to mirror the single-VPS CPU-only target (`4 vCPU, 8 GB RAM, 80 GB SSD`).

## Dependencies

- **`AGENTS.md`**: Enforces `.env` protection, VPS memory ceiling, and canonical service ports.
- **`afyacity-backend-patterns`**: Model conventions (`Base`, `app/models/__init__.py` exports, `get_settings()`).

## Quick Start

### 1. Environment Setup (Safe `.env` Rule)
- **Never read, print, overwrite, or commit `.env`.**
- Use `.env.example` as the canonical variable contract.
- When adding a new environment variable:
  1. Add it with a safe placeholder to `.env.example`.
  2. Add the typed field to `Settings` in `backend/app/core/config.py`.
  3. If the variable is a host port or Compose interpolation variable, reference it via `${VAR:?...}` in `docker-compose.yml` (services inherit all other values automatically via `env_file: [.env]` with zero fallback secrets/URLs).
  4. Instruct the user to populate the real value in their local `.env`.

### 2. Boot & Verify the Stack

Copy `.env.example` to `.env` first (required by `docker-compose.yml`), and never run `docker compose config` without `--quiet` once real secrets are in `.env`.

```powershell
docker compose up -d --build
docker compose ps
```

Verify all core endpoints and workers:

```powershell
Invoke-RestMethod http://localhost:8000/api/v1/health
docker compose logs --tail=30 worker
```

Expected healthy response from `GET /api/v1/health`:
- HTTP `200`
- `status: "ok"`, `database: "ok"`, `redis: "ok"`
- `llm_provider: "mock"`, `llm_model: "gpt-6"`
- `active_report_types: ["amr_culture"]`

Frontend runs on `http://localhost:5173` and proxies `/api` to `http://backend:8000` inside Docker (or `http://localhost:8000` when running Vite directly on the host).

## Workflow

### 1. Host vs. Container Connection Strings
- Inside Docker Compose (`backend`, `worker`): `DATABASE_URL` uses host `postgres:5432` and `REDIS_URL` uses `redis:6379`.
- Running `pytest` or `uvicorn` on the host machine: point `DATABASE_URL` to `127.0.0.1:5432` and `REDIS_URL` to `127.0.0.1:6379`, and `VITE_API_PROXY_TARGET=http://localhost:8000`.
- `postgres` and `redis` ports in `docker-compose.yml` bind strictly to `127.0.0.1` so database and broker ports are never exposed on LAN/WAN.

### 2. PostGIS-Aware Alembic Setup & Migrations
Configure `backend/alembic/env.py` with four mandatory safeguards:

1. **Load URL from `get_settings().database_url`** and escape `%` to `%%` before calling `config.set_main_option("sqlalchemy.url", db_url)` so passwords containing `%` do not break `ConfigParser`.
2. **Ensure `backend/` is on `sys.path` and import all models via `app.models`** (`sys.path.insert(0, str(Path(__file__).resolve().parents[1]))` and `import app.models` with every model exported in `app/models/__init__.py`) so `Base.metadata` contains all 17+ tables.
3. **Exclude PostGIS system tables via `include_object`**:
   ```python
   POSTGIS_SYSTEM_TABLES = {
       "spatial_ref_sys",
       "geometry_columns",
       "geography_columns",
       "raster_columns",
       "raster_overviews",
   }


   def include_object(
       schema_object: object,
       name: str | None,
       type_: str,
       reflected: bool,
       compare_to: object,
   ) -> bool:
       if type_ == "table" and name in POSTGIS_SYSTEM_TABLES:
           return False
       return True
   ```
   Pass `include_object=include_object` to `context.configure(...)` in both offline and online migration runners.
4. **Enable PostGIS in migration `0001`**: Run `op.execute("CREATE EXTENSION IF NOT EXISTS postgis")` before creating `facilities` with `Geography(geometry_type="POINT", srid=4326)`.

### 3. Safe Migration Lifecycle
- Never edit an already-merged migration file; create a new revision instead.
- Never run migrations against a remote/production database without explicit user confirmation.
- Verify every new local migration with a full round-trip:

```powershell
docker compose exec backend alembic upgrade head
docker compose exec backend alembic downgrade -1
docker compose exec backend alembic upgrade head
```

For initial schema (`0001`), also verify `alembic downgrade base` followed by `alembic upgrade head`.

### 4. Resource Discipline (4 vCPU / 8 GB RAM VPS)
- Keep Docker images lean (`python:3.12-slim`, `node:22-alpine`, `redis:7-alpine`, `postgis/postgis:16-3.4`).
- Keep `.dockerignore` updated so `.venv/`, `node_modules/`, `storage/`, and `.git/` are never copied into build contexts.
- Monitor memory when adding OCR/NER packages in Week 3 (`docker stats --no-stream`).

## Common Mistakes

1. **Forgetting `include_object` for PostGIS tables**: `alembic revision --autogenerate` will generate `op.drop_table("spatial_ref_sys")`, breaking PostGIS.
2. **Adding a model file without exporting it in `backend/app/models/__init__.py`**: Alembic autogenerate silently omits the table.
3. **Unescaped `%` in `DATABASE_URL`**: Causes `ValueError: invalid interpolation syntax` inside Alembic's `ConfigParser`.
4. **Running `Base.metadata.create_all()` at app startup**: Conflicts with Alembic migration history; always rely on `alembic upgrade head`.
5. **Passing container hostnames (`postgres`, `redis`, `backend`) when running commands directly on Windows host**: Use `127.0.0.1` / `localhost` on host and service names inside Docker.

## Verification

```powershell
docker compose config --quiet
docker compose ps
Invoke-RestMethod http://localhost:8000/api/v1/health
```
