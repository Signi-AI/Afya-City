---
name: afyacity-project-roadmap-and-progress
description: >-
  Maintains AfyaCity AI's project overview, 8-week delivery timeline, live
  completed-vs-remaining progress checklist, verified codebase map, external
  input blockers, and scope guardrails. Activate at the start of a session,
  before beginning a new week or feature, when checking project status or
  roadmap priorities, or when updating milestone progress after completing a
  task or PR.
---

# AfyaCity Project Overview, Timeline & Progress Tracker

## Overview

AfyaCity AI is an open-source (Apache 2.0) early-warning antimicrobial resistance (AMR) surveillance platform built from scratch for **Mbeya City Council, Department of Health** (Mbeya, Tanzania), led by **MUST CITT / `signiAI` Hub** (Project Lead: Alfred) with **NIMR-Mbeya** as evaluation partner.

- **Pilot Scope:** 6 of Mbeya City's 19 public health facilities (2 hospitals, 4 health centres).
- **Primary Goal:** Production-ready, UAT-verified system on a single CPU-only VPS (`4 vCPU, 8 GB RAM, 80 GB SSD`) by **~19 February 2027** *(extended 1 week from 12 Feb 2027 due to 4–10 Jan exam break)*, cutting upload-to-dashboard turnaround from up to 90 days to `<= 48 hours` and supporting `>= 80%` weekly facility reporting.
- **Weekly Pipeline:** Upload (phone photo, scanned/digital PDF, XLSX/CSV, DOCX in EN/SW) -> Local Parse/OCR + Salted Hash + PII Scrub -> Swappable LLM Structured Extraction (WHONET codes + confidence + source snippets) -> Rule-Based Validation -> Lab Supervisor HITL Approval -> City Dashboard & Deterministic Wilson CI Alerts -> CMOH Review & Clinician Email.

## Dependencies

Consult authoritative sources in strict precedence order before changing scope, architecture, or milestones:

1. **`docs/decisions.md`**: Active source of truth; supersedes `docs/agent.md` wherever they differ.
2. **`docs/plan.md`**: Full 8-week delivery plan, external dependency schedule, data model summary, and risk register.
3. **`docs/milstone/first_week/{week1,week1_summary}.md`, `docs/milstone/second_week/{week2,week2_summary}.md`, `docs/milstone/third_week/{week3,week3_contracts,week3_summary}.md` & `docs/milstone/fourth_week/{week4,week4_contracts}.md`** *(note directory spelling: `milstone`)*: Detailed weekly engineering tasks, contracts, completion summaries, and sign-off criteria (`<ordinal>_week/week<N>.md` as new weekly plans are added).
4. **`docs/database-models.md`**: Active 18-table ER diagram and column/constraint reference (`BE-2`).
5. **`AGENTS.md`**: Code quality, privacy/PII boundaries, git hygiene, and the workspace skills index.
6. **`afyacity-git-workflow`**: Branching, atomic commits, and mandatory pre-PR verification checks.

## Quick Start

### Current Status Snapshot
- **Timeline:** 11 Dec 2026 (scaffold) / 14 Dec 2026 (Week 1) -> **~19 Feb 2027** *(8 build weeks + 1-week exam break 4–10 Jan 2027 + 5-day UAT buffer)*.
- **Branching Policy:** **`dev` is the official default branch** (protected; PRs required). **Never touch `main`** — leave `main` untouched for explicit releases only. All Week 2+ feature/chore branches start from `dev` and merge into `dev` via PRs with green CI.
- **Active Phase:** **Week 3 signed off & merged on `dev` (`67175e1`, PR `#50`)**; **Exam Break scheduled Mon 4 Jan – Sun 10 Jan 2027** (no build work). **Week 4 (Extraction & Validation)** starts **Monday 11 Jan 2027**; Week 4 milestone & contracts (`W4-1`) are in flight on `chore/w4-milestone-contracts`.
- **Merged Baseline (`dev` / Week 1 history on `main`):**
  - Initial scaffold (`e724ede`, `42af93e`): Repo hygiene (`.gitignore`, `.env.example`), 5-service strict-`.env` `docker-compose.yml`, FastAPI + Celery + `GET /api/v1/health` + `ReportTypeRegistry` (`BE-1`), and Vite/React/TS base with `frontend/Dockerfile` + `/api` proxy (`FE-2`)
  - Initial skills (`3691a82`) & PR #3 (`c507d4e`): `AGENTS.md`, initial 10 workspace skills, and Day 1 `afyacity-stack-dev` strict-`.env` Compose alignment
  - PR #5 (`f26fe6f`): 18-table SQLAlchemy 2.0 schema, PostGIS Alembic `0001_initial_schema.py`, metadata tests, and `docs/database-models.md` (`BE-2`)
  - PR #6 (`db71551`): React Router, TanStack Query, Recharts/Leaflet deps, `AppShell`, mobile-first `360px` shell & placeholder routes (`FE-1`)
  - PR #9 (`0c1b8f6`): Offline OpenAPI exporter (`backend/scripts/export_openapi.py`) + `openapi-typescript`/`openapi-fetch` client + live health view (`BE-4`, `FE-3`)
  - PR #11 (`594ecd5`): Swappable LLM provider (`OpenAIProvider`, `MockProvider`) + hard text-only guard `assert_text_only_payload()` (`BE-3`)
  - PR #12 (`7c7bfa4`): Reproducible synthetic fixture generator + 7 EN/SW report files across all 6 formats + `ground_truth.json` (`planted_pii`) + pytest checks (`BE-5`)
  - PR #13 (`d19a0a5`): Frontend `oxlint`, strict `tsc`, and Vitest + React Testing Library smoke tests (`FE-4`)
  - PR #14 (`12d5f7d`): GitHub Actions CI (`.github/workflows/ci.yml` — `BE-6` & `FE-5`, `backend`, `frontend`, `openapi-sync`) + `afyacity-project-roadmap-and-progress` skill
  - PR #15 (`9c5162e`): Week 1 summary (`docs/milstone/first_week/week1_summary.md`) and Week 2 milestone (`docs/milstone/second_week/week2.md`)
  - PR #19 (`e3776a0`): CI enabled on `dev` + `dev` enforced as default workflow branch (`main` untouched)
  - PR #20 (`bf5e25b`): Issue `#16` — locked Week 2 API contracts (`docs/milstone/second_week/week2_contracts.md`) and added synthetic 19-facility CSV template + format guide (`fixtures/facilities/mbeya_facilities_synthetic.csv`, `fixtures/facilities/README.md`) with pytest validation
  - PR #21 (`4a8a940`): Issue `#17` (`BE-W2-1`) — Argon2 password hashing, HS256 JWTs (`access` vs `mfa_challenge`), Fernet-encrypted mandatory/optional TOTP MFA, pooled Redis login/TOTP rate limiting, idempotent `seed_roles.py`, guarded `create_admin.py`, `/api/v1/auth/*`, OpenAPI sync, and 23 auth tests
  - PR #22 (`7ff91cf`): Issue `#18` (`FE-W2-1`) — refined `authMiddleware`, race-free `AuthContext`, mobile-first `/login` & TOTP MFA setup (with scannable `QRCodeSVG` + manual fallback), role-based `ProtectedRoute` + `AppShell` nav gating, and Vitest tests
  - PR #25 (`037da9e`): Issue `#23` (`BE-W2-2`) — explicit-allowlist `RoleChecker` (zero implicit `admin` bypass), `ensure_facility_access()` with backup-approver window checks, shared `limit` pagination envelope, admin `/api/v1/users` (`POST`, `GET`, `PATCH` + `reset_totp`), OpenAPI sync, and RBAC/users pytest suites
  - PR #26 (`7dcefa3`): Issue `#24` (`BE-W2-3`) — append-only `audit_logs` service with recursive PII/secret sanitizer, auth & user audit hooks, read-only `GET /api/v1/audit-logs` (`admin` & `evaluator` only), OpenAPI sync, and `test_audit.py`
  - PR #30 (`d1eba30`): `BE-W2-4` — idempotent PostGIS `seed_facilities.py` (19 synthetic Mbeya facilities), `/api/v1/facilities` CRUD + backup approvers API with audit hooks, OpenAPI sync, and `test_facilities.py`
  - PR #31 (`f8f6b96`): `BE-W2-5` & `BE-W2-6` — Fernet encrypted storage at rest (`storage.py`), chunked resumable upload endpoints (`init` / `chunk` / `complete` / `abort` / `batches`), Celery stub `uploads.process_batch` receiving only `batch_id`, audit hooks, OpenAPI sync, and `test_uploads.py`
  - PR #34 (`5458179`): Issue `#29` (`FE-W2-2`) — mobile-first `/upload` page with file picker, Android rear-camera capture (`capture="environment"`), Web Crypto SHA-256 sequential chunked uploader with retry/abort, clinical shell (`Sidebar`, `Topbar`, `Footer`), shared UI primitives (`DataTable`, `FileUploadDropzone`, `StatusBadge`, `PageHeader`, `Toast`), and `Upload.test.tsx`
  - PR #35 (`5da407f`): Issue `#32` (`FE-W2-3` & `FE-W2-4`) — tabbed `/admin` console (Users, Facilities, Backup Approvers, read-only Audit Logs for `admin` & `evaluator`), reusable `Modal`, sidebar SVG navigation icons, and `Admin.test.tsx`
  - PR #36 (`02d8679`): Issue `#33` (`FE-W2-5` & Week 2 Sign-Off) — full-stack `360x640` mobile, `640x800` tablet & `1280x800` desktop E2E verification, `test_auth.py` seeded-DB isolation fix, `AuthContext` TanStack Query cache clearing across sessions, admin layout fixes, and `docs/milstone/second_week/week2_summary.md`
  - PR #39 (`5fe3580`): Issue `#37` (`W3-1` / `BE-W3-0`) — locked Week 3 milestone plan (`docs/milstone/third_week/week3.md`) and technical/API contracts (`docs/milstone/third_week/week3_contracts.md`)
  - PR #40 (`5401e91`): Issue `#38` (`W3-2` / `BE-W3-1`) — runtime parsing/OCR dependencies, Tesseract (`eng+swa`) in `backend/Dockerfile` & CI, `ParsedDocument`, and structured format parsers (`.csv`, `.xlsx`, `.xls`, `.docx`, digital `.pdf`) with `test_parsers.py`
  - PR #44 (`d99ad82`): Issue `#41` (`W3-3` / `BE-W3-2`) — local CPU OCR (`OCREngine`, `TesseractOCREngine` with OpenMP thread cap), Pillow EXIF/grayscale/autocontrast preprocessing, `pypdfium2` scanned-PDF fallback, page/pixel safety caps, and `test_ocr.py`
  - PR #45 (`5f0bb1a`): Issue `#42` (`W3-4` / `BE-W3-3`) — salted SHA-256 lab-ID hashing (`PII_HASH_SALT` -> `[LAB_HASH:<sha256>]`), 3-layer local EN/SW PII scrubber with clinical/facility allowlist, count-only `scrub_report_json`, `assert_text_only_payload()` guard, and `test_pii_scrubber.py`
  - PR #46 (`ca3ed78`): Issue `#43` (`W3-5` / `BE-W3-4`) — Celery `uploads.process_batch` ingestion pipeline (`uploaded -> parsing -> scrubbed` / `failed`, in-memory decryption, sanitized audit hooks), `GET /api/v1/uploads/batches/{batch_id}`, `POST /api/v1/uploads/batches/{batch_id}/reprocess`, `scrub_summary`, OpenAPI/TS sync, and `test_ingestion_pipeline.py`
  - PR #49 (`aee2ea5`): Issue `#47` (`W3-6` / `BE-W3-5`) — automated zero-PII-leakage proof suite (`test_pii_zero_leakage.py` proving `0` of 42 `planted_pii` values leak across all 7 synthetic reports) and isolated VPS RAM benchmark script (`benchmark_parsing_ram.py`, peak `245.30 MB`–`246.18 MB` / ~`3%` of `8192 MB` RAM in Docker)
  - PR #50 (`67175e1`): Issue `#48` (`W3-7` / `FE-W3-1` & Week 3 Sign-Off) — conditional `5s` batch status polling (auto-stop when settled), count-only **Processing & Privacy Summary** modal (`BatchPrivacySummaryModal`), **Retry Processing** action, Vitest coverage (`42` tests passing), full-stack Docker Compose + headless Chrome E2E across all 6 formats (`360x640` & `1280x800`), `docs/milstone/third_week/week3_summary.md`, and Week 3 roadmap sign-off
- **In Flight (Open Branch targeting `dev`):**
  - `chore/w4-milestone-contracts` (Issue `W4-1` / `BE-W4-0`): Week 4 milestone plan (`docs/milstone/fourth_week/week4.md`) and technical/API contracts (`docs/milstone/fourth_week/week4_contracts.md`) incorporating the **Mon 4 Jan – Sun 10 Jan 2027 Exam Break** and scheduling Week 4 for **Mon 11 Jan – Sun 17 Jan 2027**.
- **Immediate Next Step:** Merge `chore/w4-milestone-contracts` into `dev` -> **Exam Break (Mon 4 Jan – Sun 10 Jan 2027, no build work)** -> resume **Mon 11 Jan 2027** with **Week 4 Issue 2 (`W4-2` / `BE-W4-1`)**: seed WHONET `organisms`/`antibiotics`/`specimens` vocabularies (`fixtures/whonet/` + `seed_whonet.py`) and read-only lookup APIs (confirm OpenAI API key + live `LLM_MODEL` with Alfred before Mon 11 Jan).

### Session Start Check
Run before starting work so you confirm branch, history, and dirty state:

```powershell
git branch --show-current
git log -n 10 --oneline
git status -sb
```

## Workflow

### 1. Master 8-Week Timeline & Progress Checklist

> **Rule:** Check off `[x]` only when code exists in the repository (or in the explicitly tagged open PR merging it) and passes automated checks. Keep every `Done when` gate honest.

#### Week 1 (14–20 Dec 2026): Foundation
- [x] `BE-1`: Repo hygiene (`.gitignore`, `.env.example`), 5-service `docker-compose.yml`, FastAPI + Celery skeleton, `GET /api/v1/health`, `ReportTypeRegistry` (`amr_culture` active) *(merged — initial scaffold `e724ede`/`42af93e`)*
- [x] `BE-2`: 18-table SQLAlchemy 2.0 schema + PostGIS-aware Alembic setup (`0001_initial_schema.py`) + `docs/database-models.md` *(merged — PR #5)*
- [x] `BE-3`: Swappable LLM provider interface (`OpenAIProvider`, `MockProvider`), `assert_text_only_payload()` guard, unit tests *(merged — PR #11)*
- [x] `BE-4`: Offline OpenAPI exporter (`backend/scripts/export_openapi.py` -> `backend/openapi.json`) *(merged — PR #9)*
- [x] `BE-5`: Synthetic EN/SW test reports across all 6 formats (7 report files) + `ground_truth.json` (`planted_pii`) + pytest validation *(merged — PR #12)*
- [x] `FE-1`: React + TypeScript + Vite mobile-first shell (`360px`), Router/Query/Recharts/Leaflet setup, `AppShell`, placeholder routes *(merged — initial scaffold & PR #6)*
- [x] `FE-2`: `frontend/Dockerfile`, Vite `/api` proxy (`frontend/vite.config.ts`), `frontend` service in `docker-compose.yml` *(merged — initial scaffold `e724ede`/`42af93e`)*
- [x] `FE-3`: `openapi-typescript` + `openapi-fetch` typed client (`src/api/schema.d.ts`) + TanStack Query live health page *(merged — PR #9)*
- [x] `FE-4`: Frontend `oxlint`, strict `tsc`, Vitest + React Testing Library smoke tests (`src/App.test.tsx`) *(merged — PR #13)*
- [x] `BE-6` & `FE-5`: GitHub Actions CI (`.github/workflows/ci.yml`) running `backend`, `frontend`, and `openapi-sync` drift checks *(merged — PR #14, `12d5f7d`)*
- [x] **Week 1 Sign-Off on `main`:** PR #14 merged (`12d5f7d`); CI (`backend`, `frontend`, `openapi-sync`) green, `docker compose up -d --build --wait` boots all 5 services healthy, `alembic upgrade head` -> `downgrade base` -> `upgrade head` succeeds, `GET /api/v1/health` returns `200`, and `http://localhost:5173` serves HTTP `200` via `/api` proxy. *(Summary: `docs/milstone/first_week/week1_summary.md`)*

#### Week 2 (21–27 Dec 2026 — Christmas Week, Lower Capacity): Auth, Facilities, Audit & Upload
- [x] Auth & RBAC for all 8 roles (`lab_tech`, `lab_supervisor`, `facility_manager`, `cmoh`, `city_health_staff`, `clinician`, `admin`, `evaluator`); admin account provisioning; email/username + password login *(merged across PR #21, PR #22, and PR #25)*
- [x] TOTP MFA (mandatory for `admin` and `cmoh`, optional for others) *(merged backend in PR #21; scannable QR setup & verify UI in PR #22)*
- [x] Immutable `audit_logs` service recording auth, user, facility, backup-approver, and upload events with recursive secret/PII sanitizer and read-only `GET /api/v1/audit-logs` (`admin` & `evaluator`) *(merged across PR #26, PR #30, PR #31, and Admin UI in PR #35)*
- [x] Seed Mbeya 19-facility registry from CSV into `facilities` (PostGIS coordinates, `is_pilot` flag) + `facility_backup_approvers` endpoints & Admin Console tabs *(merged across PR #20, PR #30, and PR #35)*
- [x] Lightweight chunked resumable upload API (`init` / `chunk` / `complete` / `abort` with SHA-256 check), Fernet encrypted storage at rest, batch status machine (`uploaded` -> `parsing` -> `scrubbed` -> `extracting` -> `needs_review` -> `approved` / `rejected`), Celery stub (`batch_id` only) *(merged in PR #31)*
- [x] Mobile-first `/upload` UI with file picker and direct Android phone camera capture (`capture="environment"`) over slow connections *(merged in PR #34)*
- [x] **Done when:** A lab technician logs in on a `360x640` mobile viewport, uploads synthetic CSV and PNG reports, and both batches appear as `uploaded` with encrypted `.enc` files, deleted temp chunks, Celery task execution (`batch_id` only), and secret-free `audit_logs` entries. *(Verified E2E in `chore/w2-signoff` / `#33`; Summary: `docs/milstone/second_week/week2_summary.md`)*

#### Week 3 (28 Dec 2026 – 3 Jan 2027 — New Year Week, Lower Capacity): Parsing & PII Scrubbing
- [x] Format parsers: CSV/XLSX/XLS (flexible column mapping), digital PDF text, Word (`.docx`) tables/paragraphs *(merged — PR #40)*
- [x] CPU-friendly local OCR for scanned PDFs and phone photos/images within `4 vCPU / 8 GB RAM` budget *(merged — PR #44)*
- [x] Salted one-way SHA-256 hashing of lab/patient numbers (`PII_HASH_SALT` from env) *before* redaction *(merged — PR #45)*
- [x] Local EN/SW PII scrubber (3-layer structured, label-anchored EN/SW & pattern rules with clinical/facility allowlist for names, `+255`/`06x`/`07x` phones, Swahili labels like `Jina la Mgonjwa`, `Namba ya Maabara`) *(merged — PR #45)*
- [x] Persist `scrub_report_json` per batch + wire Celery pipeline (`uploaded` -> `parsing` -> `scrubbed`) + detail/reprocess APIs + mobile `/upload` live status polling, Privacy Summary modal & retry action *(merged — PR #46 & PR #50)*
- [x] Automated PII leakage test suite proving zero `planted_pii` strings survive across all 6 synthetic formats (7 report files) + peak RAM benchmark (`245.30 MB`–`246.18 MB` / ~`3%` of `8192 MB` RAM in Linux Docker) *(merged — PR #49)*
- [x] **Done when:** Every synthetic format converts to de-identified text, scrub reports persist, and automated tests prove zero PII leaks out of the server. *(Verified E2E across all 7 synthetic reports — merged in PR #50; Summary: `docs/milstone/third_week/week3_summary.md`)*

#### Exam Break (4–10 Jan 2027 — No Build Work Scheduled)
- [x] **Schedule Extension Recorded:** Paused build work for 1 week due to exams; Weeks 4–8 and Buffer Week shifted forward by 1 week (target delivery: **~19 February 2027**).

#### Week 4 (11–17 Jan 2027): Extraction & Validation
- [ ] Seed WHONET `organisms`, `antibiotics` (with aliases/Swahili synonyms), and `specimens` vocabularies (using `fixtures/whonet/`)
- [ ] Structured LLM extraction (`amr_culture`) returning core fields (`facility`, `specimen`, `organism`, `antibiotic`, `result` [S/I/R], `date`) + optional `age_group`, `sex`, `patient_setting`, per-field confidence, and exact `source_snippet`
- [ ] Rule-based validator flagging (never auto-fixing): unknown facility/organism/antibiotic, invalid result, out-of-range dates, missing/low-confidence fields, and duplicate fingerprint (`facility_id + lab_number_hash + organism + antibiotic + specimen_date`)
- [ ] Provenance logging in `ai_call_logs` (provider, model, prompt version, `input_sha256`, tokens, latency, status)
- [ ] Automated field-level accuracy & duplicate-detection eval script against `fixtures/synthetic/ground_truth.json` (saving to `eval_runs`)
- [ ] **Done when:** Synthetic batches produce validated `lab_records` with flags, AI calls are logged, and accuracy metrics report cleanly.

#### Week 5 (18–24 Jan 2027): Review & Approval
- [ ] Mobile-friendly `/review` UI showing extracted rows beside exact `source_snippet` with flags and low-confidence fields highlighted
- [ ] Supervisor & assigned backup-approver inline row editing logging before/after JSON to `lab_record_edit_logs` and re-running validation
- [ ] Batch approve / reject transitions (`needs_review` -> `approved` / `rejected`) stamping `approved_by_user_id`, `approved_at`, and `raw_delete_after`
- [ ] Strict query guard ensuring **only approved records** (`is_approved_for_dashboard = True`) appear on the dashboard or feed alerts
- [ ] **Done when:** End-to-end cycle works (`upload -> parse/scrub -> extract/validate -> review/edit -> approve`) and unapproved/rejected records never leak into analytics.

#### Week 6 (25–31 Jan 2027): Dashboard, Alerts & Early VPS Prep
- [ ] City `/dashboard` UI (Recharts resistance trends by organism/antibiotic/facility, Leaflet PostGIS facility map, weekly reporting compliance)
- [ ] Pluggable deterministic statistical alert engine: rolling 4-week vs 12-week baseline, Wilson CI, `n >= 10` isolates per facility/organism/antibiotic pair, city-level alert when `>= 2` facilities rise together, baseline-collection mode for sparse history
- [ ] Seed 20+ weeks of synthetic multi-facility history with planted resistance spikes and realistic low-volume health-centre noise
- [ ] Early ops prep: provision VPS, DNS/subdomain, off-VPS backup target, and schedule Week 8 UAT participants
- [ ] **Done when:** Planted spikes fire alerts, low-volume noise does not, and all 6 pilot facilities render accurately on the dashboard.

#### Week 7 (1–7 Feb 2027): Alert Review, Metrics & DHIS2 Mock
- [ ] Plain-language LLM alert summary drafts triggered on new statistical alerts (logged in `ai_call_logs`)
- [ ] CMOH `/alerts` review UI & API: classify (`useful` / `false_alarm`), record `action_taken` (`prescribing_review`, `infection_control`, `none`, `other`), `review_note`, and dispatch alerts
- [ ] In-app notifications + SMTP email delivery to clinicians (no SMS/WhatsApp)
- [ ] `/metrics` KPI page aligned with pilot targets (`<= 48h` turnaround, `>= 80%` weekly reporting rate, extraction accuracy, alert outcomes)
- [ ] DHIS2 adapter interface + mock implementation (`pull_mfl`, weekly `push_indicators`, `dhis2_sync_logs`)
- [ ] **Done when:** CMOH reviews an alert with its draft summary, clinicians receive email notifications, and `/metrics` reflects all KPIs.

#### Week 8 (8–14 Feb 2027): Deploy, Harden & UAT
- [ ] Production Docker Compose + reverse proxy with automatic TLS (HTTPS), UFW firewall, and API rate limiting
- [ ] Daily encrypted off-VPS backup script + **tested restore drill** verifying DB and storage recovery
- [ ] Scheduled Celery Beat job deleting raw files 30 days after `approved_at` (with `audit_logs` entries) + uptime monitoring
- [ ] Security & privacy pass against Tanzania PDPA 2022 and `AGENTS.md` boundaries
- [ ] Admin & user guides + sanitized demo dataset
- [ ] User Acceptance Testing (UAT) with at least one real lab technician and one lab supervisor
- [ ] **Done when:** Full stack runs on VPS over HTTPS, backup restore passes, and a real user completes a full weekly cycle unassisted.

#### Buffer Week (15–19 Feb 2027): UAT Fixes & Handover
- [ ] **Feature freeze:** UAT bug fixes, UX clarifications, and parser/threshold tuning only — no new features
- [ ] Final handover and delivery sign-off by **19 February 2027**

### 2. External Inputs & Dependency Schedule

Check upcoming external blockers at least one week ahead so work never stalls:

| Needed By | External Input | Owner | Blocks | Status |
|---|---|---|---|---|
| **Week 2 (21 Dec)** | Mbeya 19-facility CSV (type, ward, lat/lng, `is_pilot`, DHIS2 ID if known) | Alfred | Facility seeding (`fixtures/facilities/`) & PostGIS map | `[ ]` Pending *(unblocked via synthetic template `fixtures/facilities/mbeya_facilities_synthetic.csv` — PR #20)* |
| **Week 3 (28 Dec)** *(rec.)* | 3–5 anonymized real sample reports (EN/SW layouts) | Alfred | Real-world OCR & PII regex tuning | `[ ]` Pending |
| **Week 4 (11 Jan)** | OpenAI API key + exact live `LLM_MODEL` string | Alfred | Live GPT-6 extraction & eval | `[ ]` Pending |
| **Week 6 (25 Jan)** | VPS SSH access (`4 vCPU / 8 GB / 80 GB`), DNS, backup target, UAT booking | Alfred | On-time Week 8 deploy & UAT | `[ ]` Pending |
| **Week 7 (1 Feb)** | SMTP credentials + initial pilot user roster | Alfred | Clinician alert emails & UAT accounts | `[ ]` Pending |

### 3. Verified Codebase Map (What Already Exists)

Consult this map before creating new files so you extend existing modules instead of duplicating them:

| Area | Key Verified Paths |
|---|---|
| **Stack, Hygiene & CI** | `docker-compose.yml` (`postgres`, `redis`, `backend`, `worker`, `frontend`), `.env.example`, `.gitattributes`, `.github/workflows/ci.yml`, `storage/.gitkeep`, `website/README.md` |
| **Backend Core** | `backend/pyproject.toml`, `backend/requirements.txt`, `backend/requirements-dev.txt`, `backend/app/main.py`, `backend/app/core/{config,db,security,rate_limit,rbac,storage}.py`, `backend/app/worker/{celery_app,tasks}.py`, `backend/app/api/v1/{router,health,auth,users,audit,facilities,uploads}.py`, `backend/app/schemas/{health,auth,pagination,users,audit,facilities,uploads}.py`, `backend/app/services/{auth,users,audit,facilities,uploads,ingestion_pipeline}.py`, `backend/app/services/parsing/{__init__,base,csv_parser,excel_parser,docx_parser,pdf_parser,ocr}.py`, `backend/app/services/pii/{__init__,hashing,patterns,scrubber}.py`, `backend/scripts/{export_openapi,seed_roles,create_admin,seed_facilities,benchmark_parsing_ram}.py` |
| **Database (18 Tables)** | `backend/app/models/{__init__,auth,facility,vocabulary,ingestion,surveillance,governance,mixins}.py`, `backend/alembic/env.py`, `backend/alembic/versions/0001_initial_schema.py`, `docs/database-models.md` |
| **AI & Report Types** | `backend/app/services/report_types.py`, `backend/app/services/llm/{__init__,base,guard,mock_provider,openai_provider,factory}.py`, `backend/app/schemas/llm.py` |
| **OpenAPI, Docs & Fixtures** | `backend/scripts/export_openapi.py`, `backend/openapi.json`, `docs/milstone/first_week/{week1,week1_summary}.md`, `docs/milstone/second_week/{week2,week2_contracts,week2_summary}.md`, `docs/milstone/third_week/{week3,week3_contracts,week3_summary}.md`, `docs/milstone/fourth_week/{week4,week4_contracts}.md`, `fixtures/synthetic/generate_fixtures.py`, `fixtures/synthetic/reports/` (7 EN/SW files across 6 formats), `fixtures/synthetic/ground_truth.json`, `fixtures/facilities/{README.md,mbeya_facilities_synthetic.csv}`, `fixtures/whonet/` |
| **Backend Tests** | `backend/tests/{test_health,test_models_metadata,test_llm_provider,test_export_openapi,test_synthetic_fixtures,test_facility_csv_fixture,test_auth,test_rbac,test_users,test_audit,test_facilities,test_uploads,test_parsers,test_ocr,test_pii_scrubber,test_ingestion_pipeline,test_pii_zero_leakage}.py` |
| **Frontend** | `frontend/{Dockerfile,vite.config.ts,vitest.config.ts,.oxlintrc.json}`, `frontend/src/{App.tsx,routes.ts,index.css}`, `frontend/src/context/{AuthContext.tsx,authState.ts}`, `frontend/src/hooks/useDebouncedValue.ts`, `frontend/src/components/{AppShell,Sidebar,Topbar,Footer,ProtectedRoute}.tsx`, `frontend/src/components/ui/{DataTable,FileUploadDropzone,Modal,PageHeader,StatusBadge,Toast}.tsx`, `frontend/src/components/uploads/BatchPrivacySummaryModal.tsx`, `frontend/src/components/admin/{UsersTab,FacilitiesTab,BackupApproversTab,AuditLogsTab}.tsx`, `frontend/src/pages/{HealthPage,LoginPage,UploadPage,AdminPage,DashboardPlaceholderPage,ModulePlaceholderPage}.tsx`, `frontend/src/api/{client.ts,schema.d.ts,uploads.ts,admin.ts}`, `frontend/src/{App,Auth,Upload,Admin}.test.tsx` |

### 4. Guardrails, Out-of-Scope Boundaries & Skill Handoff

Never compromise these invariants as the codebase grows:

1. **Zero PII / Images to External LLMs:** OCR and PII scrubbing stay strictly on our server; keep `assert_text_only_payload()` enforced on all LLM calls.
2. **Salted Hash Before Scrubbing:** Compute `lab_number_hash` (`PII_HASH_SALT` from env, never DB) before redacting raw identifiers.
3. **Strict HITL Gate:** Flag uncertainties; never auto-fix. Only `approved` batches (`is_approved_for_dashboard = True`) appear on dashboards or feed alerts.
4. **LLM Narrow Scope & Config:** `LLM_PROVIDER` (`mock` | `openai`) and `LLM_MODEL` live in config; use `MockProvider` in offline dev/CI. LLM only extracts records and drafts alert summaries — never diagnoses or triggers alerts.
5. **Explicitly Out of Scope (2-Month Pilot):** Resident health messaging UI/API (`resident_messages` stays schema-only), local languages (Kinyakyusa/Bena/Safwa), live DHIS2 sync (mock adapter only), SMS/WhatsApp, full offline PWA, cholera pipeline (`cholera_outbreak` stays disabled), formal accuracy gates on real clinical data, scaling beyond 6 pilot facilities.

**Skill Handoff by Milestone:**
- **Week 2:** `afyacity-auth-rbac-and-audit`, `afyacity-backend-patterns`, `afyacity-frontend-patterns`, `afyacity-frontend-mobile`, `afyacity-openapi-sync`
- **Week 3:** `afyacity-pii-and-llm-safety`, `afyacity-stack-dev`, `afyacity-testing-and-qa`
- **Weeks 4–7:** `afyacity-amr-surveillance-and-alerts`, `afyacity-pii-and-llm-safety`, `afyacity-frontend-patterns`, `afyacity-frontend-mobile`, `afyacity-openapi-sync`
- **Week 8:** `afyacity-vps-deploy-and-ops`, `afyacity-testing-and-qa`
- **Every PR:** `afyacity-git-workflow`

### 5. Updating This Tracker

1. **At session or task start:** Read `Current Status Snapshot`, the active week checklist, and `External Inputs` to verify prerequisites and avoid duplicating merged work.
2. **Before checking off `[x]`:** Confirm files exist, automated tests/CI pass, and acceptance criteria are genuinely met — never check off partial or unverified items.
3. **Before opening or merging a milestone PR:**
   - Flip completed items from `[ ]` to `[x]` and note the PR number.
   - Update `Current Status Snapshot` (`Merged Baseline`, `In Flight`, `Immediate Next Step`) reflecting PRs merged into `dev`.
   - Update `External Inputs` when Alfred supplies a dependency and add new top-level modules to `Verified Codebase Map`.

## Common Mistakes

1. **Treating `docs/agent.md` or stale `README.md` status lines as authoritative**: Always verify decisions against `docs/decisions.md` and actual repo status against `git log` and existing files.
2. **Checking off tasks before CI and tests pass**: Mark items `[x]` only after verification, and distinguish open-PR work from merged `dev` work.
3. **Starting a week without checking prerequisites or external blockers**: Verify whether prior-week dependencies or external inputs (e.g., 19-facility CSV, OpenAI key, VPS access) are ready or need synthetic/mock unblocking first.
4. **Building out-of-scope features or duplicating existing directories**: Keep `resident_messages` schema-only, `cholera_outbreak` disabled, DHIS2 mocked, and use existing directories (`docs/milstone/`, `fixtures/facilities/`, `fixtures/whonet/`).
5. **Forgetting to update this skill when a milestone PR merges**: Stale checklists mislead future sessions into redoing work or skipping unfinished exit criteria.

## Verification

Confirm this tracker matches live repository state and skill conventions:

```powershell
git branch --show-current
git log -n 10 --oneline
git status -sb
Invoke-RestMethod http://localhost:8000/api/v1/health
```
