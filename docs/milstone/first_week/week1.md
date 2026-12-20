# Week 1 Milestone: Foundation

> **Dates:** Monday 14 December 2026 – Sunday 20 December 2026  
> **Source of Truth:** [../../decisions.md](../../decisions.md) & [../../plan.md](../../plan.md)  
> **Exit Criteria ("Done When"):** `docker compose up` runs the full stack (PostgreSQL + PostGIS, Redis, FastAPI backend, Celery worker, React frontend), GitHub Actions CI passes, and the initial database schema migrates cleanly.

---

## 1. Engineers Working This Week

Week 1 runs with **2 core engineering tracks** working in parallel and syncing at shared integration points:

| Engineer | Primary Focus in Week 1 |
|---|---|
| **Backend Engineer** | FastAPI scaffold, PostgreSQL + PostGIS + Redis + Celery Docker Compose core, full SQLAlchemy + Alembic initial schema migration, swappable LLM provider interface (`OpenAIProvider` + `MockProvider`), `report_type` registry, OpenAPI schema export, synthetic multi-format test fixtures, and Backend CI |
| **Frontend Engineer** | React + TypeScript + Vite scaffold, mobile-first layout/routing shell (low-end Android friendly), TanStack Query / Recharts / Leaflet setup, Frontend Dockerfile & `/api` proxy, OpenAPI-to-TypeScript client generation (`openapi-typescript` + `openapi-fetch`), live health-check view, and Frontend + OpenAPI-sync CI |

### Shared Sync Points
1. **Day 1 (Mon 14 Dec):** Align on repo layout (`backend/`, `frontend/`, `fixtures/`), `.env.example` variable names, service ports (`8000` API, `5173` Vite), and `docker-compose.yml` structure.
2. **Day 3–4 (Wed–Thu 16–17 Dec):** Backend exports `openapi.json`; Frontend runs `openapi-typescript` to generate typed API client and wires `/api/v1/health`.
3. **Day 6–7 (Sat–Sun 19–20 Dec):** Full-stack `docker compose up --build` integration test, CI verification on PRs, and Week 1 sign-off.

---

## 2. Backend Engineer Tasks

### `BE-1`: Repo Hygiene, Docker Compose Core & FastAPI Skeleton
- **Owner:** Backend Engineer
- **Deliverables:**
  - Update `.gitignore` (`.env`, `.venv/`, `__pycache__/`, `node_modules/`, `frontend/dist/`, `storage/`, etc.) and add `.env.example` (`DATABASE_URL`, `REDIS_URL`, `LLM_PROVIDER=mock`, `LLM_MODEL=gpt-6`, `OPENAI_API_KEY`, `PII_HASH_SALT`, `FILE_ENCRYPTION_KEY`, `RAW_FILE_RETENTION_DAYS=30`, `SECRET_KEY`, `CORS_ORIGINS`).
  - `docker-compose.yml` defining `postgres` (`postgis/postgis:16-3.4` with healthcheck), `redis` (`redis:7-alpine` with healthcheck), `backend` (FastAPI + uvicorn), and `worker` (Celery).
  - `backend/` package (`pyproject.toml` pinned to Python 3.12, `Dockerfile`, `app/core/config.py`, `app/core/db.py`, `app/worker/celery_app.py`, `app/main.py`).
  - `ReportTypeRegistry` (`app/services/report_types.py`) with only `amr_culture` active (and `cholera_outbreak` disabled placeholder).
  - `GET /api/v1/health` returning typed status (`status`, `version`, `database`, `redis`, `llm_provider`, `llm_model`, `active_report_types`).
- **Acceptance Criteria:** `docker compose up` starts `postgres`, `redis`, `backend`, and `worker`; `GET /api/v1/health` returns `200 OK` with database and Redis `"ok"`; Celery worker registers cleanly.

### `BE-2`: Full Database Schema & Initial Alembic Migration (`0001`)
- **Owner:** Backend Engineer
- **Dependencies:** `BE-1`
- **Deliverables:**
  - SQLAlchemy 2.0 models covering all core tables for the 2-month build:
    - Auth & Access: `roles` (with `requires_totp`), `users` (`username`, `email`, `totp_secret_encrypted`, `role_id`, `facility_id`), `facility_backup_approvers`
    - Facilities & DHIS2: `facilities` (PostGIS `Geography(POINT, 4326)`, `dhis2_org_unit_id`, `facility_type`, `is_pilot`), `dhis2_sync_logs`
    - WHONET Vocabularies: `organisms`, `antibiotics`, `specimens` (codes + alias JSON)
    - Ingestion & Review: `upload_batches` (`report_type`, `file_sha256`, `upload_state`, `status`, `scrub_report_json`, `raw_delete_after`, `raw_deleted_at`), `upload_chunks`, `lab_records` (`lab_number_hash`, `duplicate_fingerprint` indexed, `field_confidences_json`, `source_snippet`, `is_approved_for_dashboard`), `lab_record_edit_logs` (before/after JSON), `validation_issues`
    - Surveillance: `alerts` (4-week vs 12-week Wilson CI stats + CMOH review fields), `resident_messages` *(schema-ready placeholder only—no UI/API built)*
    - Governance & Eval: `ai_call_logs`, `audit_logs`, `eval_runs`
  - Alembic setup (`alembic.ini`, `alembic/env.py` with `include_object` filter ignoring PostGIS system tables like `spatial_ref_sys`) and initial migration `0001_initial_schema.py` enabling `postgis` extension.
  - Metadata unit test verifying all expected tables exist in `Base.metadata.tables`.
- **Acceptance Criteria:** `alembic upgrade head`, `alembic downgrade base`, and `alembic upgrade head` all succeed cleanly against PostGIS with zero errors.

### `BE-3`: Swappable LLM Provider Interface (`OpenAI` + `Mock`)
- **Owner:** Backend Engineer
- **Dependencies:** `BE-1`
- **Deliverables:**
  - Pydantic extraction & alert summary schemas (`ExtractedLabRecord` with `field_confidences` and `source_snippet`, `ExtractionResult`, `AlertSummaryInput`, `AlertSummaryResult`).
  - Abstract `LLMProvider` interface (`extract_lab_records`, `draft_alert_summary`).
  - **Hard PII/Image Guard:** `assert_text_only_payload()` rejecting binary/image/data-URI inputs so no image can ever be sent to an external LLM API.
  - `OpenAIProvider` reading `LLM_MODEL` from config (never hardcoded) and `MockProvider` returning deterministic structured outputs for CI/tests.
  - Factory `get_llm_provider(settings)` switching via `LLM_PROVIDER` (`mock` | `openai`).
  - Unit tests covering config switching, model-ID propagation, mock responses, and image-payload rejection.
- **Acceptance Criteria:** `pytest` passes all LLM provider tests offline using `MockProvider`; attempting to pass an image payload raises a validation error.

### `BE-4`: OpenAPI Export Script (Frontend Contract Handoff)
- **Owner:** Backend Engineer
- **Dependencies:** `BE-1`
- **Deliverables:**
  - `backend/scripts/export_openapi.py` generating `openapi.json` directly from `app.openapi()` without starting a live server.
- **Acceptance Criteria:** Running the script produces valid OpenAPI 3.x JSON containing `/api/v1/health` and typed response schemas.

### `BE-5`: Synthetic Test Reports in Every Format (English & Swahili)
- **Owner:** Backend Engineer
- **Dependencies:** `BE-1`
- **Deliverables:**
  - Reproducible generator script (`fixtures/synthetic/generate_fixtures.py`) + generated synthetic report files in `fixtures/synthetic/reports/` (**zero real patient data**):
    1. `en_weekly_table.csv` (CSV weekly table, English headers)
    2. `sw_weekly_table.xlsx` (Excel weekly table, Swahili headers: `Kituo`, `Jina la Mgonjwa`, `Namba ya Maabara`, `Sampuli`, `Bakteria`, `Dawa`, `Matokeo`, `Tarehe`, etc.)
    3. `en_culture_slips.docx` (Word multi-slip document including 1 duplicate lab number and 1 invalid result)
    4. `en_digital_report.pdf` (Digital text PDF)
    5. `sw_scanned_report.pdf` (Image-only scanned PDF with slight tilt/noise, Swahili labels)
    6. `en_scanned_slip.png` (Scanned single-slip image)
    7. `sw_phone_photo_slip.jpg` (Phone-camera-style JPEG with mild rotation/lighting variation, Swahili labels)
  - `fixtures/synthetic/ground_truth.json` containing expected records **and** an explicit `planted_pii` list (fake names, fake `+255` phone numbers, raw lab IDs) for Week 3 scrubbing verification.
  - Pytest verification confirming all 7 files exist, are non-empty, and match `ground_truth.json`.
- **Acceptance Criteria:** `pytest` validates every synthetic fixture file and ground-truth schema cleanly.

### `BE-6`: Backend CI Job
- **Owner:** Backend Engineer
- **Dependencies:** `BE-2`, `BE-3`, `BE-5`
- **Deliverables:**
  - `.github/workflows/ci.yml` (`backend` job): Python 3.12, Postgres + PostGIS and Redis service containers, `ruff check .`, `alembic upgrade head`, and `pytest`.
- **Acceptance Criteria:** CI passes on PRs to `main` with zero lint or test failures.

---

## 3. Frontend Engineer Tasks

### `FE-1`: React + TypeScript + Vite Scaffold & Mobile-First Shell
- **Owner:** Frontend Engineer
- **Dependencies:** Day 1 sync (`BE-1` repo structure)
- **Deliverables:**
  - Initialize `frontend/` with React 18, TypeScript (`strict: true`), Vite, React Router, TanStack Query, Recharts, and Leaflet (`react-leaflet` + `leaflet`).
  - Mobile-first base CSS and responsive app shell (`src/App.tsx`, `src/index.css`) usable at `360px` width (low-end Android viewport) with minimal bundle weight.
  - Placeholder route structure matching upcoming weeks (`/upload`, `/review`, `/dashboard`, `/alerts`, `/metrics`, `/admin`).
- **Acceptance Criteria:** `npm run build` compiles with zero TypeScript errors and renders cleanly on mobile (`360x640`) and desktop viewports.

### `FE-2`: Frontend Docker Service & API Proxy
- **Owner:** Frontend Engineer
- **Dependencies:** `FE-1`, `BE-1`
- **Deliverables:**
  - `frontend/Dockerfile` (`node:22-alpine`, `npm ci`, Vite dev server).
  - Vite `/api` proxy (`frontend/vite.config.ts`) forwarding `/api` to `http://backend:8000` inside Docker (or `localhost:8000` locally).
  - Add `frontend` service to root `docker-compose.yml` depending on `backend`.
- **Acceptance Criteria:** `docker compose up` serves the UI on `http://localhost:5173` and proxies `/api/v1/health` to `backend:8000` without CORS errors.

### `FE-3`: OpenAPI -> TypeScript Type Generation & Live Health View
- **Owner:** Frontend Engineer
- **Dependencies:** `BE-4`, `FE-1`
- **Deliverables:**
  - Configure `openapi-typescript` (`npm run gen:api`) and `openapi-fetch` typed client (`src/api/client.ts` + generated `src/api/schema.d.ts`).
  - Wire TanStack Query to `GET /api/v1/health` and render live system status cards (API, Database, Redis, active `LLM_PROVIDER` / `LLM_MODEL`, active `report_types`) in the app shell.
- **Acceptance Criteria:** Changing a field in backend `HealthResponse` and regenerating `schema.d.ts` causes `tsc` to catch any mismatch in frontend components.

### `FE-4`: Frontend Linting, Typecheck & Unit Test Setup
- **Owner:** Frontend Engineer
- **Dependencies:** `FE-3`
- **Deliverables:**
  - ESLint config (ignoring generated `src/api/schema.d.ts`), strict `tsconfig` checks (`tsc -b` / `tsc --noEmit`).
  - Vitest + React Testing Library + `jsdom` smoke test (`src/App.test.tsx`) mocking the typed API client and asserting the health status UI renders properly.
- **Acceptance Criteria:** `npm run lint`, `npx tsc --noEmit`, `npm test`, and `npm run build` all exit `0`.

### `FE-5`: Frontend CI & OpenAPI Sync Drift Check
- **Owner:** Frontend Engineer
- **Dependencies:** `BE-4`, `FE-4`
- **Deliverables:**
  - Add `frontend` job (lint, typecheck, Vitest, build) and `openapi-sync` job (export backend OpenAPI JSON, regenerate `schema.d.ts`, fail on `git diff --exit-code`) to `.github/workflows/ci.yml`.
- **Acceptance Criteria:** CI catches any backend OpenAPI change where the frontend forgot to regenerate `schema.d.ts`.

---

## 4. Day-by-Day Schedule (14–20 Dec 2026)

| Day | Backend Engineer | Frontend Engineer | End-of-Day Sync |
|---|---|---|---|
| **Mon 14 Dec** | `BE-1`: `.gitignore`, `.env.example`, `docker-compose.yml` core, FastAPI + `/health`, Celery worker, `ReportTypeRegistry` | `FE-1`: Vite + React + TS scaffold, install Router/Query/Recharts/Leaflet, mobile-first layout | Agree on repo paths, env vars, and ports (`8000` / `5173`) |
| **Tue 15 Dec** | `BE-2`: Write SQLAlchemy models for all 17 tables & relationships | `FE-2`: Add `frontend/Dockerfile`, Vite `/api` proxy, wire `frontend` into `docker-compose.yml` | Verify `docker compose up` boots all 5 containers |
| **Wed 16 Dec** | `BE-2` + `BE-4`: Alembic setup + `0001` migration (`up`/`down` tested); add `export_openapi.py` | `FE-3`: Add `openapi-typescript` + `openapi-fetch` client and wire `/api/v1/health` with TanStack Query | Backend shares `openapi.json`; Frontend generates `schema.d.ts` |
| **Thu 17 Dec** | `BE-3`: LLM provider interface (`OpenAIProvider`, `MockProvider`, text-only guard) + unit tests | `FE-4`: ESLint, strict `tsc`, Vitest + Testing Library smoke tests, responsive check at 360px | Demo live health dashboard reading from FastAPI via typed client |
| **Fri 18 Dec** | `BE-5`: Build synthetic fixture generator + 7 EN/SW reports + `ground_truth.json` + tests | `FE-5`: Add `frontend` & `openapi-sync` jobs to `.github/workflows/ci.yml` | Merge PRs incrementally; fix any CI warnings |
| **Sat 19 Dec** | `BE-6`: Finalize backend CI job; fix any edge cases in migrations/fixtures | Polish mobile shell, error states when API is unreachable, verify `npm run build` | Run full end-to-end verification checklist together |
| **Sun 20 Dec** | Buffer / PR review / Week 2 prep (confirm 19-facility CSV arrival from Alfred) | Buffer / PR review / Week 2 prep (mobile upload & camera UI design) | **Week 1 Sign-off & summary to Alfred** |

---

## 5. Git & Hygiene Rules for Week 1

1. **Feature branches + PRs:** Never push directly to `main`. Use focused branches (`feat/w1-be-scaffold`, `feat/w1-be-schema`, `feat/w1-fe-scaffold`, etc.) and small commits.
2. **Keep internal docs separate:** Do not commit real facility data, `.env`, API keys, or `docs/other/Summary (2).pdf` to public history.
3. **CI must be green** before merging any PR to `main`.

---

## 6. Week 1 Sign-Off Checklist

All of the following must pass on `main` by **Sunday 20 Dec 2026**:

- [ ] `docker compose up -d --build` starts `postgres`, `redis`, `backend`, `worker`, and `frontend` with all services healthy.
- [ ] `docker compose exec backend alembic upgrade head` and `downgrade base` -> `upgrade head` succeed cleanly.
- [ ] `GET http://localhost:8000/api/v1/health` returns `200` with `database: "ok"`, `redis: "ok"`, `llm_provider: "mock"`, `llm_model: "gpt-6"`, `active_report_types: ["amr_culture"]`.
- [ ] `http://localhost:5173` loads on mobile (`360px`) and desktop, displaying live health status via generated TypeScript types.
- [ ] `ruff check .` and `pytest` pass (including schema metadata, LLM provider / no-image guard, and all 7 synthetic fixtures).
- [ ] `npm run lint`, `npx tsc --noEmit`, `npm test`, and `npm run build` pass.
- [ ] GitHub Actions CI (`backend`, `frontend`, `openapi-sync`) is green on `main`.
