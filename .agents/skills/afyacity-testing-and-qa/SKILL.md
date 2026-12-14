---
name: afyacity-testing-and-qa
description: >-
  Establishes AfyaCity AI's automated testing matrix (pytest, Vitest, synthetic
  fixtures, PII leakage, RBAC, HITL gating, alert spike vs noise), structured
  root-cause debugging workflow, and Definition of Done checklist adapted from
  SigniAI engineering standards. Activate when writing tests, debugging API or
  database failures, or verifying a feature before opening a PR.
---

# AfyaCity Testing, Debugging & Definition of Done

## Overview

Code is not done merely because an endpoint runs once. Every feature in AfyaCity AI must be verified against realistic edge cases, privacy invariants, RBAC boundaries, and frontend-backend contract integrity before merging.

## Dependencies

- **`AGENTS.md`**: Code quality rules and offline CI policy (`LLM_PROVIDER=mock`).
- **`afyacity-pii-and-llm-safety`**: Defines synthetic fixtures (`ground_truth.json` + `planted_pii`) and `assert_text_only_payload`.
- **`afyacity-openapi-sync`**: Ensures frontend tests match the current backend OpenAPI contract.

## Quick Start

```powershell
docker compose exec backend ruff check .
docker compose exec -e LLM_PROVIDER=mock backend pytest -q
cd frontend
npm run lint
npx tsc -b --noEmit
npm run build
```

## Workflow

### 1. Required Edge-Case Test Matrix (Backend `pytest`)
Never test only the happy path. For every domain feature, cover the applicable cases below:

| Domain | Mandatory Test Cases |
|---|---|
| **CRUD & Pagination** | Valid create (`201`), duplicate conflict (`409`), missing ID (`404`), invalid payload (`422`), partial update preserving unset fields, empty list returns `200` with `items: []` and `total: 0`, search/filter updates `total` accurately, deterministic sort order |
| **Auth & RBAC** | Unauthenticated (`401`), wrong role (`403`), cross-facility access blocked (`403`), inactive user (`403`), `admin`/`cmoh` blocked without TOTP, backup approver authorized for assigned facility only, `evaluator` write attempts rejected (`403`) |
| **Parsing, PII & LLM** | All 7 synthetic EN/SW formats parse offline, zero `planted_pii` strings survive scrubbing, binary/image/data-URI payloads rejected by `assert_text_only_payload`, `LLM_PROVIDER=mock` deterministic, `LLM_MODEL` propagated from config, `ai_call_logs` row created |
| **HITL & Alerts** | Flagged rows never auto-fixed, inline edit writes before/after JSON to `lab_record_edit_logs`, unapproved/rejected batches excluded from dashboard and alerts, planted resistance spikes trigger alerts, low-volume noise (`n < 10`) does not fire alerts, baseline-collection mode handles sparse history cleanly |

### 2. Frontend Test Matrix (`Vitest` + React Testing Library)
- Mock the typed `openapi-fetch` client cleanly without calling live backends.
- Verify loading, empty (`items: []`), error (`503` / network failure), and populated states.
- Verify mobile usability (`360px` layout has no horizontal overflow or clipped primary actions) and accessible labels/roles (`getByLabelText`, `getByRole`).
- Verify search/filter changes reset pagination to `page = 1`.

### 3. Structured Root-Cause Debugging
When a failure occurs, do not rewrite the feature or patch symptoms blindly:

1. **Trace API 404/422/500 routes in order**:
   `app/main.py -> app/api/v1/router.py -> domain router -> dependencies (auth/RBAC) -> Pydantic schema -> service -> repository/query -> SQLAlchemy model -> Alembic schema`.
2. **Trace database failures in order**:
   `Alembic head revision -> PostGIS extension & tables -> FK/unique constraints -> session transaction commit/rollback -> eager loading`.
3. **Apply the smallest correct fix** and re-run both the targeted test and the full test suite to catch regressions.

### 4. Feature Definition of Done
A feature is complete only when all applicable gates pass:
- Code follows `AGENTS.md` formatting, naming, no-bloat, and no-unnecessary-comment rules
- SQLAlchemy models registered in `app/models/__init__.py` and Alembic `upgrade`/`downgrade`/`upgrade` passes
- Auth, RBAC, facility scoping, and audit logging verified
- Edge-case backend tests and frontend typecheck/lint/tests pass offline with `LLM_PROVIDER=mock`
- OpenAPI types regenerated and drift-free (`frontend/src/api/schema.d.ts`)
- Zero secrets, `.env` edits, or real patient data introduced.

## Common Mistakes

1. **Weakening or skipping failing tests to make CI green**: Fix the root cause in application code instead.
2. **Testing only against live OpenAI API or live PostgreSQL without cleanup**: Keep unit tests deterministic and offline (`LLM_PROVIDER=mock`), and isolate DB tests in rolled-back transactions or dedicated test schemas.
3. **Using real patient examples in unit tests**: Always use explicitly synthetic names, fake `+255` numbers, and synthetic lab IDs.

## Verification

```powershell
docker compose exec backend ruff check .
docker compose exec -e LLM_PROVIDER=mock backend pytest -v
```

On a Windows host `.venv`, run `$env:LLM_PROVIDER="mock"; pytest -v` from `backend/` (in Linux/CI shells, use `LLM_PROVIDER=mock pytest -v`).
