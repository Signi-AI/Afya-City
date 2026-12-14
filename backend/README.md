# AfyaCity AI — Backend

Python 3.12+ backend service built with open-source, widely adopted tooling:

- **API Framework:** FastAPI + Pydantic v2 (`BACKEND_PORT=8000`)
- **Database & Spatial:** SQLAlchemy 2.0 ORM, Alembic migrations, `psycopg[binary]` (v3), PostgreSQL + PostGIS
- **Background Jobs:** Celery + Redis (`app.worker.celery_app`)
- **Tooling:** `ruff` for linting/formatting, `pytest` for unit & integration tests

## Directory Map

```text
backend/
├── app/
│   ├── api/v1/          # Versioned REST routes (/api/v1/health, ...)
│   ├── core/            # config.py, db.py, security.py
│   ├── models/          # SQLAlchemy 2.0 ORM models
│   ├── schemas/         # Pydantic v2 request/response schemas
│   ├── services/        # report_types.py, llm/ (base, openai, mock), ...
│   ├── worker/          # celery_app.py & background tasks
│   └── main.py
├── alembic/             # PostGIS-aware database migrations
├── scripts/             # export_openapi.py (OpenAPI contract export)
├── tests/               # pytest suite
├── Dockerfile
└── pyproject.toml
```

> Scaffolded in Week 1 Day 1 alignment; application code is implemented in `BE-1` through `BE-6`.
