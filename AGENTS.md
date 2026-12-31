# AfyaCity AI — Project Agent Rules

Always read [docs/decisions.md](docs/decisions.md) before architectural or scope changes. It is the active source of truth and supersedes [docs/agent.md](docs/agent.md) wherever they differ. Execution milestones live in [docs/plan.md](docs/plan.md), [docs/milstone/first_week/week1.md](docs/milstone/first_week/week1.md), [docs/milstone/second_week/week2.md](docs/milstone/second_week/week2.md), [docs/milstone/third_week/week3.md](docs/milstone/third_week/week3.md), and [docs/milstone/fourth_week/week4.md](docs/milstone/fourth_week/week4.md).

## Code Quality Rules

1. **Use clean, consistent formatting.**
   - Backend Python: follow `ruff` (`line-length = 100`, `target-version = "py312"`, rules `E, F, I` in `backend/pyproject.toml`). Use `snake_case` for modules, functions, and variables; `PascalCase` for classes; `UPPER_SNAKE_CASE` for constants.
   - Frontend TypeScript/React: strict TypeScript (`tsc -b`), `oxlint`, `PascalCase` for components/types, `camelCase` for functions/variables.
2. **Never write unnecessary, multi-line, or nonsense comments.**
   - Do not add comments that restate the code, numbered narration blocks, section banners, filler docstrings, or multi-line comment blocks (`/* ... */`, stacked `#` walls, or multi-line docstrings that echo parameter names).
   - Only write a single concise line comment when explaining a non-obvious constraint, regulatory/privacy boundary, or deliberate workaround.
3. **Use clear, descriptive function and variable names.**
   - Names must explain intent without comments (e.g., `fetch_approved_lab_records`, `hashed_lab_number`, `supervisor_user`).
   - Avoid vague abbreviations (`tmp`, `res`, `d`, `obj`, `fn`) and inconsistent casing or typos.
4. **Never over-engineer.**
   - Build a clean modular monolith — no microservices, no Kubernetes, no Redux, no speculative generic abstractions, and no empty pass-through classes.
   - Do not build out-of-scope features (`resident_messages` UI/API, live DHIS2 sync, SMS/WhatsApp, full offline PWA, cholera pipeline). Keep `resident_messages` schema-only and `cholera_outbreak` disabled in `ReportTypeRegistry`.
   - Before adding any layer or dependency, confirm it solves an active 2-month pilot requirement.

## Non-Negotiable Architecture & Privacy Rules

1. **Strict Server-Side PII & Text-Only LLM Boundary:** Local OCR and local PII scrubbing run strictly on our server. **No images, PDFs, or raw patient identifiers may ever be sent to any external LLM API.** Enforced from day one even on synthetic fixtures.
2. **Salted One-Way Deduplication Hash:** Before PII redaction, compute a salted SHA-256 hash of lab/patient numbers using `PII_HASH_SALT` from environment config (never stored in the database). Duplicate fingerprint = `facility_id + hashed_lab_number + organism + antibiotic + specimen_date`.
3. **Swappable LLM Config & Narrow AI Scope:** `LLM_PROVIDER` (`mock` | `openai`) and `LLM_MODEL` live in config (`backend/app/core/config.py`), never hardcoded. Use `MockProvider` in offline dev and CI. The LLM only extracts structured lab records and drafts alert summaries — it never diagnoses, recommends treatment, or triggers alerts. Log every call to `ai_call_logs`.
4. **Human-in-the-Loop (HITL) Approval Gate:** Missing, low-confidence, or out-of-dictionary values are flagged, never silently guessed or auto-fixed. Every inline edit (lab technician, supervisor, or backup approver) logs before/after JSON values. **Only `approved` batches appear on the dashboard or feed statistical alerts.**
5. **Controlled Vocabularies & Field Scope:** Map organisms and antibiotics to WHONET codes. Extract only core fields (`facility`, `specimen`, `organism`, `antibiotic`, `result` [S/I/R], `date`) plus optional `age_group`, `sex`, and `patient_setting` (`inpatient` | `outpatient`).
6. **`report_type` Registry:** Route ingestion, extraction, validation, and alerting through `app/services/report_types.py` with only `amr_culture` active during the pilot.

## Canonical Layout, Runtime & Budget

- **Repo layout:** `backend/` (FastAPI, Pydantic v2, sync SQLAlchemy 2.0 + `psycopg` v3, Alembic, Celery + Redis), `frontend/` (React, TypeScript, Vite, mobile-first), `fixtures/` (synthetic EN/SW data only), `website/`, `storage/` (encrypted raw uploads, git-ignored), `docs/`.
- **Service ports:** Backend `8000` (`/api/v1/health`), Frontend `5173` (Vite `/api` proxy), PostgreSQL/PostGIS `5432`, Redis `6379`.
- **Single-VPS budget:** `4 vCPU, 8 GB RAM, 80 GB SSD`, CPU-only. Keep OCR, NER, and Docker services within this memory envelope.
- **Retention:** Delete raw uploaded files automatically 30 days after batch approval (`RAW_FILE_RETENTION_DAYS`), logging every deletion to `audit_logs`.

## Security & Git Hygiene

- Never read, print, edit, or commit `.env`, API keys, cryptographic salts, real patient records, or internal files under `docs/other/`. Document new variables in `.env.example` only.
- **`dev` is the default branch; never touch `main`.** Leave `main` completely untouched (reserved strictly for explicit releases). Never commit or push directly to `dev` or `main` — always branch from `dev` using short-lived feature branches (`feat/w<N>-<area>`, `fix/<area>`, `chore/<area>`) and merge into `dev` via PRs with green CI checks.
- Do not modify existing code without reading it first, understanding its relationships, and running relevant tests after the smallest safe change.

## Workspace Skills Index

Activate the matching skill under `.agents/skills/` before working in its area:

| Skill | Activate When |
|---|---|
| `afyacity-project-roadmap-and-progress` | Starting a session/week, checking project overview/timeline/completed work, spotting blockers, or updating milestone checkmarks after a PR |
| `afyacity-backend-patterns` | Writing FastAPI routers, schemas, services, repositories, pagination, or SQLAlchemy models |
| `afyacity-git-workflow` | Creating branches, commits, PRs, pre-PR verification checks, or end-of-day sync summaries |
| `afyacity-stack-dev` | Running Docker Compose, `.env` setup, `/api/v1/health`, Celery worker, or PostGIS Alembic migrations |
| `afyacity-openapi-sync` | Changing backend API schemas/routes or regenerating frontend TypeScript types |
| `afyacity-pii-and-llm-safety` | Working on parsers, local OCR, EN/SW PII scrubbing, salted hashing, LLM providers, or synthetic fixtures |
| `afyacity-frontend-patterns` | Designing or refactoring frontend folder layout, clinical shell (sidebar/topbar/footer), shared UI primitives (`DataTable`, `Modal`, `Toast`, `StatCard`, `FileUploadDropzone`, `StatusBadge`), or medical color/theme tokens |
| `afyacity-frontend-mobile` | Building React/TS pages, mobile `360px` layouts, uploads, TanStack Query, Recharts, or Leaflet |
| `afyacity-auth-rbac-and-audit` | Implementing auth, 8-role RBAC, TOTP MFA, backup approvers, audit logs, or encrypted chunked uploads |
| `afyacity-amr-surveillance-and-alerts` | Implementing WHONET dictionaries, validation flags, HITL approval, Wilson CI alerts, CMOH review, or DHIS2 mock |
| `afyacity-testing-and-qa` | Writing pytest/Vitest suites, edge-case tests, debugging API/DB issues, or checking Definition of Done |
| `afyacity-vps-deploy-and-ops` | Configuring production VPS Compose, TLS, firewall, rate limiting, off-VPS backups/restore drills, or retention jobs |
