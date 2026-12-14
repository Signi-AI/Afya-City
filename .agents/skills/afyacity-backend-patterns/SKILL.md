---
name: afyacity-backend-patterns
description: >-
  Defines AfyaCity's FastAPI, Pydantic v2, and SQLAlchemy 2.0 backend
  architecture, modular monolith layering, standardized server-side pagination,
  error handling, RBAC dependency style, and naming/comment rules distilled from
  SigniAI's production repositories (AMAS-FARM, signia_backend, MIGRANT4MIGRANT).
  Activate when creating or refactoring any backend endpoint, schema, service,
  repository, or database model.
---

# AfyaCity Backend Architecture & Code Patterns

## Overview

Establishes one consistent, low-overhead backend style across `backend/app/` by combining the strongest production patterns from SigniAI's previous FastAPI systems (`AMAS-FARM-Management-System`, `signia_backend`, `MIGRANT4MIGRANT`) adapted to AfyaCity's sync SQLAlchemy 2.0 + `psycopg` v3 + Pydantic v2 + Celery stack.

## Dependencies

- **`AGENTS.md`**: Always enforce the 4 code quality rules (clean formatting, no unnecessary/multi-line/nonsense comments, clear naming, no over-engineering) and the 6 AfyaCity privacy/architecture rules.
- **`afyacity-stack-dev`**: Required when adding or altering SQLAlchemy models and running PostGIS Alembic migrations.
- **`afyacity-openapi-sync`**: Required after adding or changing any FastAPI route or Pydantic response schema.

## Quick Start

### Canonical Request Flow

```text
HTTP Request -> app/api/v1/<domain>.py (thin router, DI, RBAC)
             -> app/schemas/<domain>.py (Pydantic v2 validation & contracts)
             -> app/services/<domain>.py (business rules & transaction boundary)
             -> app/repositories/<domain>.py (optional: only for non-trivial queries/pagination)
             -> app/models/<domain>.py (SQLAlchemy 2.0 DeclarativeBase models)
```

Keep routers thin and services cohesive. Do not create empty pass-through repository classes when a service only executes a simple 1–2 line query.

### Sync SQLAlchemy 2.0 Session Standard

AfyaCity uses sync SQLAlchemy 2.0 (`backend/app/core/db.py`, `postgresql+psycopg://`) so FastAPI routes and Celery workers share one session pattern without event-loop conflicts.

```python
from collections.abc import Generator

from sqlalchemy.orm import Session

from app.core.db import SessionLocal


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
```

## Workflow

### 1. Naming, Formatting & Comment Discipline
- **File & symbol naming**:
  - Modules, functions, variables: `snake_case` (`upload_batches.py`, `approve_upload_batch`, `hashed_lab_number`).
  - Classes, Pydantic schemas, SQLAlchemy models, Enums: `PascalCase` (`UploadBatch`, `UploadBatchResponse`, `BatchStatus`).
  - Constants: `UPPER_SNAKE_CASE` (`MAX_UPLOAD_CHUNK_BYTES`).
- **Formatting**: Run `ruff check .` (line length `100`, rules `E, F, I` in `backend/pyproject.toml`).
- **Comments**: Never add multi-line comment blocks, numbered narration (`# 1. Validate...`), section banners (`# ---`), or docstrings that merely repeat the function signature. Let explicit names and type hints explain the code.

### 2. Versioned Routers & Thin Endpoints
- Mount every business endpoint under `/api/v1/` via `app/api/v1/` (aggregate in `app/api/v1/router.py` as domains grow, then mount once in `app/main.py`).
- Declare explicit `response_model`, `status_code` (`201 Created` for POST creates, `204 No Content` for DELETE), `tags`, and `Query(...)` bounds (`ge=1`, `le=100`).
- Never put SQL queries or multi-step business logic inside route handlers.

### 3. Pydantic v2 Schemas & Partial Updates
- Separate request/response contracts cleanly (`<Entity>Create`, `<Entity>Update`, `<Entity>Response`) with `model_config = ConfigDict(from_attributes=True)`.
- Apply partial updates via `payload.model_dump(exclude_unset=True)` so omitted fields are never overwritten with `None`.
- Never put database queries inside schema files.

### 4. Standardized Server-Side Pagination & Filter Counts
Use one shared envelope in `app/schemas/pagination.py` so every list endpoint behaves identically:

```python
import math
from typing import Annotated, Generic, Literal, TypeVar

from fastapi import Query
from pydantic import BaseModel, ConfigDict

T = TypeVar("T")
MAX_PAGE_LIMIT = 100


class PaginationParams:
    def __init__(
        self,
        page: Annotated[int, Query(ge=1)] = 1,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = 20,
        search: Annotated[str | None, Query()] = None,
        sort_by: Annotated[str, Query()] = "created_at",
        order: Annotated[Literal["asc", "desc"], Query()] = "desc",
    ) -> None:
        if page < 1:
            raise ValueError("page must be >= 1")
        if limit < 1 or limit > MAX_PAGE_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
        normalized_order = order.lower()
        if normalized_order not in {"asc", "desc"}:
            raise ValueError("order must be 'asc' or 'desc'")
        self.page = page
        self.limit = limit
        self.search = search.strip() if search and search.strip() else None
        self.sort_by = sort_by
        self.order = normalized_order
        self.offset = (page - 1) * limit


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    total_pages: int
    page: int
    limit: int
    counts: dict[str, int] | None = None

    model_config = ConfigDict(from_attributes=True)


def compute_total_pages(total: int, limit: int) -> int:
    if limit <= 0 or total <= 0:
        return 1
    return math.ceil(total / limit)
```

Mandatory list-query rules:
1. **Always return HTTP `200 OK` on empty results** (`items: []`, `total: 0`, `total_pages: 1`). Never raise `404` for an empty collection.
2. **Count the filtered query before sorting/eager-loading**, never the raw table: build `filtered_stmt` with only `where(...)` / `.any(...)` filters, compute `total = db.scalar(select(func.count()).select_from(filtered_stmt.subquery())) or 0`, and only then chain `.options(...)`, `.order_by(...)`, `.offset(...)`, and `.limit(...)`.
3. **Avoid 1-to-many `.join()` row duplication**: Filter across 1-to-many relationships using `.any(...)` / `.has(...)` so `.count()` and `.offset().limit()` remain exact.
4. **Prevent N+1 queries**: Eager-load required relationships via `selectinload(...)` or `joinedload(...)`.
5. **Use deterministic tie-breaker ordering** and an explicit allowlist of sortable columns (never unvalidated `getattr` on arbitrary user input):
   `filtered_stmt.order_by(sort_column.desc(), Model.id.desc())`.
6. **Return global `counts` when UI shows status/filter badges** (for example `{"all": 24, "needs_review": 5, "approved": 19}`) so the frontend never counts only the current page.

### 5. Service Layer, Transactions & Error Handling
- The **service layer** owns business validation, cross-domain coordination, and transaction commits (`db.commit()` / `db.rollback()`). Use `db.flush()` inside multi-step writes so related rows commit atomically or roll back together.
- Catch `sqlalchemy.exc.IntegrityError`, roll back, and raise a clean `HTTPException(status_code=status.HTTP_409_CONFLICT, detail=...)`. Never leak raw SQL or driver exceptions to API clients.
- Use consistent HTTP errors: `400` invalid business state, `401` unauthenticated, `403` forbidden, `404` missing single resource, `409` uniqueness/constraint conflict, `422` schema validation.

### 6. SQLAlchemy 2.0 Models & Configuration
- Inherit from `Base` in `app/core/db.py` using SQLAlchemy 2.0 typed `Mapped[...]` / `mapped_column(...)`.
- Use timezone-aware timestamps (`DateTime(timezone=True)`, `server_default=func.now()`, `onupdate=func.now()`).
- Specify explicit foreign-key `ondelete` rules (`"RESTRICT"`, `"SET NULL"`, or `"CASCADE"`).
- Export every model class in `app/models/__init__.py` (`__all__`) so Alembic autogenerate always discovers it.
- Read all environment configuration exclusively through `get_settings()` in `app/core/config.py` (never scatter `load_dotenv()` or `os.getenv()` across modules).

### 7. Reusable Auth, RBAC & Celery Task Discipline
- Hash passwords with `pwdlib[argon2]` (`PasswordHash.recommended()`) and verify tokens with `PyJWT` (added to `backend/requirements.txt` in Week 2 along with `pyotp`, `cryptography`, `pydantic[email]`, and `python-multipart`).
- Normalize login identifiers (`identifier = username.strip().lower()`) and match case-insensitively against `func.lower(User.email)` or `func.lower(User.username)` using `or_`.
- Enforce authorization via a reusable FastAPI `RoleChecker(allowed_roles)` dependency in `app/core/rbac.py`, paired with facility-scope checks where required. Never add an implicit `if role == "admin": return user` bypass inside `RoleChecker` (unlike legacy `MIGRANT4MIGRANT`), because `admin` must not silently bypass clinical `lab_supervisor` batch approval or `cmoh` alert review.
- **Celery tasks (`app/worker/`)**: Pass only primitive IDs (`batch_id`), never ORM objects, raw file bytes, OCR text, or PII in task arguments or return values (Redis stores payloads unencrypted). Open and close a fresh `SessionLocal()` inside each task (`try/except/finally` with `rollback` on failure) and keep state transitions idempotent on retry.

## Common Mistakes

Avoid these anti-patterns observed in older SigniAI codebases:
1. **Calling `Base.metadata.create_all(engine)` in `app/main.py`**: Always manage schema exclusively via Alembic migrations.
2. **Raising `404 Not Found` on empty list endpoints**: Breaks frontend tables and causes error toasts instead of empty states; always return `200 OK` with `items: []`.
3. **Counting an unfiltered table or counting after `order_by`/`joinedload`**: Always count `filtered_stmt.subquery()` right after applying search and filter clauses.
4. **Inconsistent file casing and typos** (e.g., `RouterUsers.py`, `ModoleUsers.py`, `emegencySchema.py`): Strictly use clean `snake_case` filenames everywhere.
5. **Hardcoding CORS origins, secrets, or `LLM_MODEL`**: Always pull from `Settings` in `app/core/config.py`.
6. **Adding hidden `admin` bypasses in `RoleChecker`**: Explicitly list every permitted role per endpoint.
7. **Writing redundant narration comments or multi-line comment blocks**: Remove them and rename variables/functions clearly instead.

## Verification

```powershell
docker compose exec backend ruff check .
docker compose exec -e LLM_PROVIDER=mock backend pytest -q
```
