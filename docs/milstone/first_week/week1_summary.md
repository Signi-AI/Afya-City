# Week 1 Completion & Handover Summary: Foundation

> **Dates:** Monday 14 December 2026 – Sunday 20 December 2026  
> **Status:** Completed & Signed Off on `main` (through merge commit `12d5f7d`, PR #14)  
> **Sources of Truth:** [../../decisions.md](../../decisions.md) · [../../plan.md](../../plan.md) · [./week1.md](./week1.md)

---

## 1. Executive Summary

Week 1 established AfyaCity AI's complete technical foundation from scratch on a modular monolith architecture sized for the single CPU-only VPS target (`4 vCPU, 8 GB RAM, 80 GB SSD`). Every planned Week 1 deliverable (`BE-1`–`BE-6`, `FE-1`–`FE-5`, plus 11 workspace agent skills) is merged on `main`, verified locally on the live 5-container Docker Compose stack, and protected by green GitHub Actions CI (`backend`, `frontend`, `openapi-sync`).

---

## 2. Completed Deliverables & Git / PR Provenance

| Task | Scope | Merged Commit / PR | Key Files Delivered |
|---|---|---|---|
| `BE-1` | Repo hygiene, 5-service Docker Compose core, FastAPI + Celery skeleton, `/api/v1/health`, `ReportTypeRegistry` | Initial scaffold (`e724ede`, `42af93e`) | `.gitignore`, `.env.example`, `docker-compose.yml`, `backend/Dockerfile`, `backend/pyproject.toml`, `backend/app/main.py`, `backend/app/core/{config,db}.py`, `backend/app/worker/celery_app.py`, `backend/app/api/v1/health.py`, `backend/app/schemas/health.py`, `backend/app/services/report_types.py` |
| `FE-2` | Frontend Dockerfile, Vite `/api` proxy, `frontend` service in Docker Compose | Initial scaffold (`e724ede`, `42af93e`) | `frontend/Dockerfile`, `frontend/vite.config.ts`, `docker-compose.yml` |
| Skills | `AGENTS.md` + initial 10 workspace skills + Day 1 `afyacity-stack-dev` strict-`.env` Compose alignment | `3691a82`, PR #3 (`c507d4e`) | `AGENTS.md`, `.agents/skills/*/SKILL.md` |
| `BE-2` | Full 18-table SQLAlchemy 2.0 schema, PostGIS-aware Alembic migration `0001`, metadata tests, ER reference | PR #5 (`f26fe6f`) | `backend/app/models/{__init__,auth,facility,vocabulary,ingestion,surveillance,governance,mixins}.py`, `backend/alembic/env.py`, `backend/alembic/versions/0001_initial_schema.py`, `backend/tests/test_models_metadata.py`, `docs/database-models.md` |
| `FE-1` | React 19 + TypeScript + Vite mobile-first `360px` shell, Router, TanStack Query, Recharts/Leaflet deps, placeholder routes | PR #6 (`db71551`) | `frontend/package*.json`, `frontend/tsconfig.app.json`, `frontend/src/App.tsx`, `frontend/src/components/AppShell.tsx`, `frontend/src/pages/{DashboardPlaceholderPage,ModulePlaceholderPage}.tsx`, `frontend/src/index.css` |
| `BE-4` & `FE-3` | Offline deterministic OpenAPI export, `openapi-typescript` + `openapi-fetch` typed client, live health view | PR #9 (`0c1b8f6`) | `backend/scripts/export_openapi.py`, `backend/openapi.json`, `backend/tests/test_export_openapi.py`, `frontend/src/api/{client.ts,schema.d.ts}`, `frontend/src/pages/HealthPage.tsx` |
| `BE-3` | Swappable LLM provider (`OpenAIProvider`, `MockProvider`), factory, Pydantic schemas, hardened text-only guard | PR #11 (`594ecd5`) | `backend/app/schemas/llm.py`, `backend/app/services/llm/{__init__,base,guard,mock_provider,openai_provider,factory}.py`, `backend/tests/test_llm_provider.py`, `backend/app/core/config.py`, `.env.example` |
| `BE-5` | Reproducible synthetic EN/SW fixture generator + 7 report files across all 6 formats + `ground_truth.json` (`planted_pii`) + `.gitattributes` | PR #12 (`7c7bfa4`) | `fixtures/synthetic/generate_fixtures.py`, `fixtures/synthetic/reports/*`, `fixtures/synthetic/ground_truth.json`, `backend/tests/test_synthetic_fixtures.py`, `backend/requirements-dev.txt`, `docker-compose.yml`, `.gitattributes` |
| `FE-4` | Frontend `oxlint`, strict `tsc`, Vitest + React Testing Library smoke tests | PR #13 (`d19a0a5`) | `frontend/package*.json`, `frontend/vitest.config.ts`, `frontend/tsconfig.node.json`, `frontend/src/test/setup.ts`, `frontend/src/App.test.tsx` |
| `BE-6`, `FE-5` & Tracker Skill | GitHub Actions CI (`backend`, `frontend`, `openapi-sync`) + `afyacity-project-roadmap-and-progress` skill | PR #14 (`12d5f7d`) | `.github/workflows/ci.yml`, `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md`, `AGENTS.md` |

---

## 3. Detailed Summary of What Was Built

### Architecture & Local Runtime (`BE-1`, `FE-2`)
- Strict `.env` contract documented in `.env.example` (never committing real secrets, API keys, salts, or `.env`).
- 5-container `docker-compose.yml`:
  - `postgres` (`postgis/postgis:16-3.4`, bound to `127.0.0.1:5432`)
  - `redis` (`redis:7-alpine`, bound to `127.0.0.1:6379`)
  - `backend` (FastAPI + uvicorn on `:8000`, mounting `./backend`, `./storage`, and `./fixtures:ro`)
  - `worker` (Celery connected to Redis with `health.ping` registered)
  - `frontend` (React + Vite on `:5173` proxying `/api` to `http://backend:8000`)
- `ReportTypeRegistry` (`backend/app/services/report_types.py`) keeps only `amr_culture` active (`cholera_outbreak` disabled placeholder).
- `GET /api/v1/health` reports `status`, `version`, `database`, `redis`, `llm_provider`, `llm_model`, and `active_report_types` (returning `503` when degraded).

### Database Schema & PostGIS Migration (`BE-2`)
- Modeled all **18 tables** in sync SQLAlchemy 2.0 (`psycopg` v3) covering Auth/RBAC (`roles`, `users`, `facility_backup_approvers`), Facilities/DHIS2 (`facilities` with PostGIS `Geography(POINT, 4326)`, `dhis2_sync_logs`), WHONET vocabularies (`organisms`, `antibiotics`, `specimens`), Ingestion/Review (`upload_batches`, `upload_chunks`, `lab_records` with `lab_number_hash` + indexed `duplicate_fingerprint` + `is_approved_for_dashboard=False` default, `lab_record_edit_logs`, `validation_issues`), Surveillance (`alerts`, schema-only `resident_messages`), and Governance/Eval (`ai_call_logs`, `audit_logs`, `eval_runs`).
- PostGIS-aware Alembic setup (`include_object` ignores `spatial_ref_sys` and PostGIS system tables; `search_path` pinned to `public`; `CREATE EXTENSION IF NOT EXISTS postgis` in `0001_initial_schema.py`).
- Documented in [../../database-models.md](../../database-models.md).

### Swappable LLM Interface & Hard Text-Only Privacy Boundary (`BE-3`)
- Config-driven `LLM_PROVIDER` (`mock` | `openai`), `LLM_MODEL` (`gpt-6`), `OPENAI_BASE_URL`, and `LLM_TIMEOUT_SECONDS` (never hardcoded).
- `assert_text_only_payload()` blocks non-strings (`bytes`, `bytearray`, `memoryview`, `dict`, lists), empty strings, null bytes, binary file headers (`%PDF-`, PNG, JPEG, GIF, ZIP, WebP), RFC 2397 media/PDF/octet-stream data URIs (including whitespace and percent-encoded variants), raw/line-wrapped base64 media signatures, and multimodal JSON/dict keys (`image_url`, `input_image`, `input_file`, `input_audio`, `file_data`).
- `MockProvider` provides deterministic offline structured responses for dev/CI; `OpenAIProvider` uses `httpx` with strict 2xx checks, structured-output refusal handling (`model_refusal`), and managed client lifecycle.
- Pydantic v2 schemas enforce allowlisted `field_confidences` keys, reject boolean coercion, require non-blank metadata/identifiers, and validate 64-char lowercase hex `input_sha256`.

### Synthetic Multi-Format EN/SW Fixtures (`BE-5`)
- Reproducible generator (`fixtures/synthetic/generate_fixtures.py`, fixed seed `20261214`, zero real patient data) generating **7 report files across all 6 supported formats**:
  1. `en_weekly_table.csv` (English weekly table, 4 valid records)
  2. `sw_weekly_table.xlsx` (Swahili weekly table, `Ripoti_Wiki`, 3 valid records)
  3. `en_culture_slips.docx` (multi-slip Word doc with 1 planted `duplicate` lab number and 1 planted `invalid_result` `X`)
  4. `en_digital_report.pdf` (selectable-text PDF, 2 valid records)
  5. `sw_scanned_report.pdf` (image-only scanned PDF with tilt/noise and zero PDF text objects to exercise Week 3 OCR)
  6. `en_scanned_slip.png` (scanned single-slip PNG with tilt/paper grain)
  7. `sw_phone_photo_slip.jpg` (phone-camera-style JPEG with rotation, lighting gradient, and desk border)
- `fixtures/synthetic/ground_truth.json` records expected structured rows, planted edge cases, and the deduplicated `planted_pii` list (fake names, fake `+255`/`06x`/`07x` numbers, synthetic lab IDs) ready for Week 3 PII-leakage tests.

### Frontend Shell, OpenAPI Sync & Tests (`FE-1`, `BE-4`, `FE-3`, `FE-4`)
- Mobile-first (`360px` low-end Android friendly) React 19 + TypeScript 5.9 + Vite 8 shell with routes `/`, `/upload`, `/review`, `/dashboard`, `/alerts`, `/metrics`, and `/admin` (`DashboardPlaceholderPage` lazy-loaded).
- Offline `backend/scripts/export_openapi.py` generates deterministic LF `backend/openapi.json` without a live DB/Redis or secret leakage; `openapi-typescript` generates `frontend/src/api/schema.d.ts` consumed via `openapi-fetch` + TanStack Query.
- `oxlint`, strict `tsc -b --noEmit`, and Vitest + React Testing Library (`frontend/src/App.test.tsx`: 5 smoke tests covering `200`, `503`, network error, refresh refetch, and navigation).

### CI Pipeline & Engineering Skills (`BE-6`, `FE-5`)
- `.github/workflows/ci.yml` runs 3 parallel jobs on `push` and `pull_request` to `main`:
  - `backend`: PostGIS + Redis service containers, `ruff check`, Alembic `upgrade head && downgrade base && upgrade head`, `pytest -q` (`LLM_PROVIDER=mock`).
  - `frontend`: `npm ci`, `npm run lint`, `npx tsc --noEmit && npx tsc -b --noEmit`, `npm test`, `npm run build`.
  - `openapi-sync`: offline OpenAPI export, `npm run gen:api`, `git diff --exit-code backend/openapi.json frontend/src/api/schema.d.ts`.
- 11 workspace skills under `.agents/skills/` indexed in `AGENTS.md`, including the new `afyacity-project-roadmap-and-progress` skill tracking overview, 8-week timeline, live checkmarks, verified codebase map, external blockers, and scope guardrails.

---

## 4. Verification & Sign-Off Results

| Check | Result |
|---|---|
| `docker compose config --quiet` | Exit `0` |
| `docker compose up -d --build --wait` | All 5 services (`postgres`, `redis`, `backend`, `worker`, `frontend`) healthy; Celery worker connected with `health.ping` |
| Alembic round-trip (`upgrade head` -> `downgrade base` -> `upgrade head`) | Exit `0` against live PostGIS |
| `GET http://localhost:8000/api/v1/health` & `http://localhost:5173/api/v1/health` | HTTP `200` (`status: "ok"`, `database: "ok"`, `redis: "ok"`, `llm_provider: "mock"`, `llm_model: "gpt-6"`, `active_report_types: ["amr_culture"]`) |
| `GET http://localhost:5173` | HTTP `200` |
| Backend lint & tests (Docker Python 3.12) | `ruff check` passed; `93 passed, 1 warning` (`pytest -q`, `LLM_PROVIDER=mock`) |
| Frontend lint, types, tests, build (Docker Node 22) | `oxlint` `0 warnings, 0 errors`; `tsc --noEmit` & `tsc -b --noEmit` exit `0`; `5 passed` Vitest; `vite build` clean |
| OpenAPI-to-TS drift check (Linux containers) | Exit `0` (zero drift) |
| GitHub Actions CI on PR #14 (Run `50629585574`) | `backend` pass (`55s`), `frontend` pass (`19s`), `openapi-sync` pass (`21s`) |

---

## 5. Key Technical Lessons & Safeguards Locked In

1. **Cross-platform line endings & binary PDFs:** Added `*.pdf binary` and `text eol=lf` for `backend/openapi.json`, `frontend/src/api/schema.d.ts`, `fixtures/synthetic/ground_truth.json`, and `fixtures/synthetic/reports/*.csv` in `.gitattributes` so Windows checkouts never corrupt PDF byte offsets or reproducibility tests.
2. **Host vs. container parity:** Local `.venv` and Windows `frontend/node_modules/@rolldown/binding-win32-x64-msvc` differed from Linux containers; canonical verification runs inside Docker Compose and GitHub Actions (`python:3.12-slim` / `node:22-alpine`).
3. **Hardened privacy boundary from day one:** Enforced `assert_text_only_payload()` and synthetic-only `planted_pii` fixtures even before OCR/extraction code exists.
4. **Live progress tracking:** `afyacity-project-roadmap-and-progress` keeps completed vs. remaining tasks honest across sessions and prevents duplicate work or scope creep.

---

## 6. Handover to Week 2

- **Week 2 Plan:** [../second_week/week2.md](../second_week/week2.md) (21–27 December 2026 — Auth, 8-Role RBAC, TOTP MFA, Immutable Audit Logs, Facility Registry, Encrypted Chunked Uploads & Mobile Camera UI).
- **External Dependency to Follow Up:** **Mbeya 19-facility CSV from Alfred** (name, `facility_type`, ward, lat/lng, DHIS2 `organisationUnit` ID if known, `is_pilot` flag for the 6 pilot facilities). Use a clearly synthetic CSV fallback in tests/dev if delayed so Week 2 engineering stays unblocked.
