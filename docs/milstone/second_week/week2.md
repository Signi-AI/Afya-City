# Week 2 Milestone: Auth, Facilities, Audit & Upload

> **Dates:** Monday 21 December 2026 – Sunday 27 December 2026 *(Christmas Week — Lower Capacity)*  
> **Sources of Truth:** [../../decisions.md](../../decisions.md) & [../../plan.md](../../plan.md)  
> **Previous Milestone:** [../first_week/week1_summary.md](../first_week/week1_summary.md) *(Completed on `main` at `12d5f7d`)*  
> **Exit Criteria ("Done When"):** A lab technician can log in on a phone (`360px` viewport), upload a weekly report (file picker or Android camera capture) through chunked resumable endpoints, and the batch appears with status `uploaded` (encrypted at rest) with a matching entry in `audit_logs`.

---

## 1. Engineers Working This Week & Holiday Capacity Guardrails

Week 2 runs with **2 core engineering tracks** in parallel over **Christmas week** (lower capacity on Thu 24 – Fri 25 Dec):

| Engineer | Primary Focus in Week 2 |
|---|---|
| **Backend Engineer** | Auth (`pwdlib[argon2]`, `PyJWT`, `pyotp`, `cryptography`), 8-role RBAC (`RoleChecker` with no hidden `admin` bypass), immutable `audit_logs`, Mbeya 19-facility CSV seeder + `facility_backup_approvers` API, lightweight chunked resumable upload API with Fernet encryption at rest, edge-case pytest suite, and OpenAPI export |
| **Frontend Engineer** | OpenAPI client regeneration, race-free `AuthContext` + mobile-first `/login` & TOTP MFA screens, mobile-first `/upload` page (file picker + Android camera capture + chunked upload with retry & progress), `/admin` UI (users, facilities, backup approvers), Vitest tests, and `360px` mobile E2E verification |

### Holiday Capacity & Scope Guardrails
- **Keep resumable upload minimal:** Implement custom sequential endpoints (`init` / `chunk` / `complete` / `abort`) — **do not** introduce a `tus` server or external object storage.
- **Defer parsing/OCR/LLM:** Week 2 stops at `status = "uploaded"` (encrypted file persisted + stub Celery task enqueue receiving only `batch_id`). Format parsing, OCR, and PII scrubbing belong to **Week 3**.
- **Unblock on missing CSV:** If Alfred's Mbeya 19-facility CSV has not arrived by Mon 21 Dec, develop and test `seed_facilities.py` using a clearly labeled synthetic CSV fixture, then swap in the real CSV once delivered.

### Shared Sync Points
1. **Mon 21 Dec:** Lock auth/token contract (`/api/v1/auth/*`), 8-role keys, pagination envelope, and upload chunk protocol (`init` / `chunk` / `complete`); confirm status of the Mbeya 19-facility CSV.
2. **Wed 23 Dec:** Backend merges auth, RBAC, audit, facilities, and upload APIs with updated `backend/openapi.json`; Frontend regenerates `src/api/schema.d.ts` and wires login + upload.
3. **Sat–Sun 26–27 Dec:** Full-stack phone/mobile (`360x640`) upload walkthrough, green CI check, and Week 2 sign-off.

---

## 2. Backend Engineer Tasks

### `BE-W2-1`: Auth Core, Password Hashing, JWT & Mandatory TOTP MFA
- **Owner:** Backend Engineer
- **Deliverables:**
  - Add dependencies to `backend/requirements.txt`: `pwdlib[argon2]`, `PyJWT`, `pyotp`, `cryptography`, `pydantic[email]`, `python-multipart`.
  - Password hashing helper (`PasswordHash.recommended()`) and JWT encode/verify helpers in `backend/app/core/security.py` using `SECRET_KEY` from `get_settings()` (never hardcoded, never logged).
  - Idempotent seed script (`backend/scripts/seed_roles.py`) seeding all 8 canonical roles into `roles` (`requires_totp=True` for `admin` and `cmoh`; `is_facility_scoped` matching the matrix in `.agents/skills/afyacity-auth-rbac-and-audit/SKILL.md`):
    - `lab_tech`, `lab_supervisor`, `facility_manager`, `cmoh`, `city_health_staff`, `clinician`, `admin`, `evaluator`.
  - Guarded CLI bootstrap script (`backend/scripts/create_admin.py`) to create the initial `admin` account safely (no public self-signup or unauthenticated seed endpoint).
  - Auth endpoints (`backend/app/api/v1/auth.py` aggregated via `app/api/v1/router.py`):
    - `POST /api/v1/auth/login` (case-insensitive email or username + password; rejects `is_active == False` with `403`; returns short-lived MFA challenge token when TOTP is required or enabled rather than a full session token)
    - `POST /api/v1/auth/totp/setup` (generates secret, encrypts into `users.totp_secret_encrypted` using `FILE_ENCRYPTION_KEY`, returns provisioning URI)
    - `POST /api/v1/auth/totp/verify` (verifies TOTP code, enables `totp_enabled=True`, issues full access JWT, updates `last_login_at`)
    - `GET /api/v1/auth/me` (current user profile, role key, facility ID, `requires_totp`, `totp_enabled`)
    - `POST /api/v1/auth/logout` (records logout audit event).
- **Acceptance Criteria:** `admin` and `cmoh` cannot obtain a full session JWT or hit protected endpoints before completing TOTP verification; inactive users receive `403` on login and existing JWTs.

### `BE-W2-2`: 8-Role RBAC, Pagination Envelope & Admin User Provisioning
- **Owner:** Backend Engineer
- **Dependencies:** `BE-W2-1`
- **Deliverables:**
  - Reusable FastAPI dependencies in `backend/app/core/rbac.py`: `get_current_user`, `RoleChecker(allowed_roles)` (explicit allowlist only — **zero implicit `admin` bypass**), and `ensure_facility_access(user, facility_id)`.
  - Shared pagination contract in `backend/app/schemas/pagination.py` (`PaginationParams`, `PaginatedResponse[T]`, `compute_total_pages`) following `afyacity-backend-patterns`: empty lists return `200 OK`, count filtered subquery before sort/offset, explicit sort allowlist with deterministic `id` tie-breaker.
  - Admin-only user management endpoints (`backend/app/api/v1/users.py`):
    - `POST /api/v1/users` (`201 Created`, duplicate username/email -> `409 Conflict`)
    - `GET /api/v1/users` (paginated, filter by `role`, `facility_id`, `is_active`, `search`, returning global `counts`)
    - `PATCH /api/v1/users/{user_id}` (`exclude_unset=True` partial update: role, facility, active status, name).
- **Acceptance Criteria:** Non-admin write attempts return `403`; `evaluator` is strictly read-only; cross-facility access is blocked for facility-scoped roles.

### `BE-W2-3`: Immutable Audit Logging Middleware & Query Endpoint
- **Owner:** Backend Engineer
- **Dependencies:** `BE-W2-1`, `BE-W2-2`
- **Deliverables:**
  - Append-only audit service (`backend/app/services/audit.py`) writing to `audit_logs` (`actor_user_id`, `action`, `resource_type`, `resource_id`, `facility_id`, `ip_address`, `metadata_json`, `created_at`).
  - Record auth events (login success/failure, TOTP setup/verify, logout), account creation/updates, facility/backup-approver changes, and upload init/complete/abort events.
  - Strict privacy rule: never store raw PII, plaintext passwords, JWTs, or TOTP secrets in `audit_logs.metadata_json`.
  - Read-only `GET /api/v1/audit-logs` (paginated, filterable by `action`, `resource_type`, `facility_id`, `actor_user_id`, date range) restricted to `admin` and `evaluator`. No update/delete endpoints.
- **Acceptance Criteria:** Every auth, user, backup-approver, and upload action creates an immutable `audit_logs` row; update/delete routes do not exist.

### `BE-W2-4`: Mbeya Facility Registry CSV Seeder & Backup Approver API
- **Owner:** Backend Engineer
- **Dependencies:** `BE-W2-2`, `BE-W2-3`
- **Deliverables:**
  - Idempotent CSV seeder (`backend/scripts/seed_facilities.py`) loading facilities (`code`, `name`, `facility_type`, `ward`, `lat`, `lng`, `dhis2_org_unit_id`, `is_pilot`) into `facilities` with PostGIS `Geography(POINT, 4326)`.
  - Place synthetic fallback CSV (`fixtures/facilities/mbeya_facilities_synthetic.csv` — clearly synthetic) only if Alfred's official 19-facility CSV has not arrived; never commit real unapproved data.
  - Endpoints (`backend/app/api/v1/facilities.py`):
    - `GET /api/v1/facilities` (paginated list with coordinates, `facility_type`, `is_pilot`, `search` filter)
    - `GET /api/v1/facilities/{facility_id}` (includes active backup approvers for authorized roles)
    - `POST /api/v1/facilities/{facility_id}/backup-approvers` (`admin` only; stamps `assigned_by_user_id`, `is_active`, `starts_at`, `ends_at`; duplicate -> `409`)
    - `PATCH /api/v1/facilities/{facility_id}/backup-approvers/{assignment_id}` (`admin` only)
    - `DELETE /api/v1/facilities/{facility_id}/backup-approvers/{assignment_id}` (`admin` only, `204 No Content`).
- **Acceptance Criteria:** Re-running `seed_facilities.py` is idempotent (no duplicates); PostGIS `location` stores valid WGS-84 points; backup approver assignment is logged in `audit_logs`.

### `BE-W2-5`: Lightweight Chunked Resumable Upload API & Encrypted Storage
- **Owner:** Backend Engineer
- **Dependencies:** `BE-W2-2`, `BE-W2-3`, `BE-W2-4`
- **Deliverables:**
  - Storage encryption helper (`backend/app/core/storage.py`) using Fernet (`FILE_ENCRYPTION_KEY` from `get_settings()`) and safe server-generated UUID paths (`storage/tmp/<batch_id>/<chunk_index>` for temp chunks, `storage/<facility_id>/<batch_id>.enc` for assembled encrypted files). Never trust user-supplied filenames on disk (prevents path traversal).
  - Add configurable size limits to `backend/app/core/config.py` and document in `.env.example` (e.g., `MAX_UPLOAD_BYTES`, `UPLOAD_CHUNK_SIZE_BYTES`) to stay within the `8 GB RAM / 80 GB SSD` VPS budget.
  - Endpoints (`backend/app/api/v1/uploads.py`, authorized for `lab_tech` and `lab_supervisor` scoped to own `facility_id`):
    - `POST /api/v1/uploads/init`: validates `report_type` via `ReportTypeRegistry` (`amr_culture` only), allowed extensions/MIME types (`.csv`, `.xlsx`, `.xls`, `.docx`, `.pdf`, `.png`, `.jpg`, `.jpeg`), total size & chunk caps; creates `upload_batches` (`upload_state="uploading"`); returns `batch_id`, `chunk_size_bytes`, `total_chunks`.
    - `PUT /api/v1/uploads/{batch_id}/chunks/{chunk_index}`: verifies per-chunk SHA-256, persists temp chunk idempotently (safe on flaky mobile retry), records `upload_chunks`.
    - `POST /api/v1/uploads/{batch_id}/complete`: verifies all chunks exist, reassembles in order, verifies full `file_sha256`, encrypts bytes at rest to `encrypted_storage_path`, deletes plaintext temporary chunks, sets `upload_state="completed"` and `status="uploaded"`, records `audit_logs` entry, and enqueues a stub Celery task (`uploads.process_batch`) passing **only `batch_id`** (never file bytes or PII).
    - `POST /api/v1/uploads/{batch_id}/abort`: cleans up temp chunks, sets `upload_state="aborted"`, logs audit event.
    - `GET /api/v1/uploads/batches`: paginated batch list scoped by role/facility with global status `counts`.
- **Acceptance Criteria:** Re-uploading a chunk succeeds idempotently; SHA-256 mismatch rejects with `400`; temp chunks are removed after completion/abort; stored `.enc` file cannot be read as plaintext; Celery task receives only `batch_id`.

### `BE-W2-6`: Edge-Case Backend Test Suite & OpenAPI Export
- **Owner:** Backend Engineer
- **Dependencies:** `BE-W2-1`–`BE-W2-5`
- **Deliverables:**
  - Pytest suites (`test_auth.py`, `test_rbac.py`, `test_audit.py`, `test_facilities.py`, `test_uploads.py`) covering:
    - Login (email & username case-insensitivity), wrong password (`401`), inactive user (`403`), mandatory TOTP gate for `admin`/`cmoh`, optional TOTP for `lab_tech`.
    - Wrong role (`403`), cross-facility access blocked (`403`), `evaluator` write rejected (`403`), backup approver scoped strictly to assigned facility.
    - Audit log immutability and absence of passwords/tokens/secrets in `metadata_json`.
    - Empty pagination list (`200`, `items: []`, `total: 0`), search/filter updates `total`, duplicate `409`.
    - Chunked upload happy path, chunk retry idempotency, bad chunk SHA-256, bad full-file SHA-256, disallowed file extension/MIME, disabled `report_type` (`cholera_outbreak`), path-traversal filename sanitization, encrypted-at-rest check, and plaintext temp-chunk deletion.
  - Regenerate `backend/openapi.json` via `backend/scripts/export_openapi.py`.
- **Acceptance Criteria:** `ruff check` and `pytest -q` (`LLM_PROVIDER=mock`) pass cleanly inside Docker and CI.

---

## 3. Frontend Engineer Tasks

### `FE-W2-1`: OpenAPI Sync, Race-Free `AuthContext` & Login / TOTP Flow
- **Owner:** Frontend Engineer
- **Dependencies:** `BE-W2-1` (OpenAPI export)
- **Deliverables:**
  - Regenerate `frontend/src/api/schema.d.ts` (`npm run gen:api`) and remove any hand-written API interfaces.
  - Create `frontend/src/context/AuthContext.tsx`: inside `login()` / `verifyTotp()`, persist the token and **`await fetchCurrentUser()` before resolving and navigating** (prevents redirect races); handle global `auth:unauthorized` (`401`) events cleanly by clearing state and redirecting to `/login`.
  - Mobile-first (`360px`, `>= 44px` touch targets, accessible `<label htmlFor>`) `/login` page supporting email or username (`type="text"`, `autoComplete="username"`), password, and conditional TOTP setup/verify step (displaying secret/URI cleanly for authenticator apps).
  - Route guards showing protected screens only to authorized roles.
- **Acceptance Criteria:** Logging in as `lab_tech` routes cleanly to `/upload` without bouncing back to `/login`; `admin`/`cmoh` must complete TOTP before accessing protected routes.

### `FE-W2-2`: Mobile-First Report Upload & Camera Capture Page (`/upload`)
- **Owner:** Frontend Engineer
- **Dependencies:** `BE-W2-5`, `FE-W2-1`
- **Deliverables:**
  - Replace the `/upload` placeholder with a real mobile-first uploader:
    - File picker accepting `.csv,.xlsx,.xls,.docx,.pdf,.png,.jpg,.jpeg`.
    - Direct Android phone camera capture control (`<input type="file" accept="image/*" capture="environment" />`) for lab slips.
    - Client-side SHA-256 hashing (`crypto.subtle.digest` with clean fallback warning if unavailable) and sequential chunked upload (`init` -> `chunk` -> `complete`) with per-chunk retry (up to 3 attempts on flaky networks) and live progress percentage.
    - Abort/cancel button calling `/abort` and clear error states.
  - Server-side paginated "Recent Uploads" list for the user's facility showing filename, status badge (`uploaded`, etc.), timestamp, and global status `counts`.
- **Acceptance Criteria:** Works smoothly at `360x640` with zero horizontal overflow; shows real upload progress and surfaces errors clearly when a chunk fails or completes.

### `FE-W2-3`: Admin Console (`/admin`) — Users, Facilities & Backup Approvers
- **Owner:** Frontend Engineer
- **Dependencies:** `BE-W2-2`, `BE-W2-4`, `FE-W2-1`
- **Deliverables:**
  - Replace `/admin` placeholder with tabbed mobile-responsive views (restricted to `admin`):
    - **Users:** server-side paginated table (debounced search resets `page = 1`), create user form (username, email, full name, temp password, role, facility), activate/deactivate toggle.
    - **Facilities:** paginated facility table showing type, ward, pilot badge, and coordinates.
    - **Backup Approvers:** assign/toggle/remove backup approver per facility.
  - Read-only **Audit Log** tab (or link) displaying paginated audit events for `admin` and `evaluator`.
- **Acceptance Criteria:** Search/filter changes reset pagination to `page = 1`; filter badge counts come from backend `counts`; empty collections render proper empty states (no error toast).

### `FE-W2-4`: Frontend Unit Tests (`Vitest` + React Testing Library)
- **Owner:** Frontend Engineer
- **Dependencies:** `FE-W2-1`–`FE-W2-3`
- **Deliverables:**
  - Mock typed `apiClient` and test:
    - Login (username/email), TOTP challenge redirect for `admin`/`cmoh`, `401` logout/redirect, and race-free post-login user load.
    - `/upload` file selection, camera input attribute (`capture="environment"`), chunked upload sequence + progress + retry/error handling, empty recent-batches state.
    - `/admin` pagination (`page` resets on search), user create form validation, and backup approver assignment.
- **Acceptance Criteria:** `npm run lint`, `npx tsc --noEmit`, `npx tsc -b --noEmit`, `npm test`, and `npm run build` all exit `0`.

### `FE-W2-5`: Full-Stack Mobile Verification & CI Sync
- **Owner:** Frontend Engineer + Backend Engineer
- **Dependencies:** `BE-W2-6`, `FE-W2-4`
- **Deliverables:**
  - End-to-end check at `360x640` and `1280x800`: admin creates `lab_tech` -> `lab_tech` logs in -> uploads a synthetic CSV and PNG from `fixtures/synthetic/reports/` -> batch appears as `uploaded` -> `audit_logs` records login & upload.
  - Verify OpenAPI drift check and all 3 GitHub Actions CI jobs pass.

---

## 4. Day-by-Day Schedule (21–27 Dec 2026)

> **Holiday Note:** Thu 24 Dec (Christmas Eve) and Fri 25 Dec (Christmas Day) are planned as light/no-meeting capacity days.

| Day | Backend Engineer | Frontend Engineer | Sync / Notes |
|---|---|---|---|
| **Mon 21 Dec** | `BE-W2-1`: Deps, `security.py`, `seed_roles.py`, `create_admin.py`, auth + TOTP routes | Align on auth/upload contracts; start `AuthContext` & `/login` UI shell | Check Mbeya 19-facility CSV arrival from Alfred |
| **Tue 22 Dec** | `BE-W2-2` + `BE-W2-3`: `RoleChecker`, pagination envelope, `/users`, immutable `audit_logs` service & read API | Wire `/login` + TOTP MFA + route guards after first OpenAPI sync | Verify `admin` TOTP gate & `403` scoping |
| **Wed 23 Dec** | `BE-W2-4` + `BE-W2-5`: `seed_facilities.py`, `/facilities` + backup approvers, chunked upload + Fernet storage | `FE-W2-2`: Build `/upload` page (file picker, camera capture, chunked upload w/ retry) | Regenerate `schema.d.ts` once upload/facility PR merges |
| **Thu 24 Dec** *(light)* | Buffer / PR reviews for `BE-W2-1`–`BE-W2-5` | `FE-W2-3`: Finish `/admin` tabs (users, facilities, backup approvers) | Async update only |
| **Fri 25 Dec** *(Christmas)* | Off / optional rest | Off / optional rest | No meetings |
| **Sat 26 Dec** | `BE-W2-6`: Edge-case pytest suite (`auth`, `rbac`, `audit`, `facilities`, `uploads`) & OpenAPI export | `FE-W2-4`: Vitest suites for auth, upload, and admin pages | Run full-stack checks in Docker Compose |
| **Sun 27 Dec** | `FE-W2-5` support + fix any CI/review items + update roadmap skill | `360x640` mobile upload walkthrough + polish error/empty states | **Week 2 Sign-off & summary to Alfred** |

---

## 5. External Dependencies, Risks & Git Hygiene

- **External Input:** Mbeya 19-facility CSV (`name`, `facility_type`, `ward`, `lat`, `lng`, `is_pilot`, optional `dhis2_org_unit_id`) from Alfred. If pending, test with a clearly synthetic CSV under `fixtures/facilities/` and re-seed once the real CSV arrives.
- **Key Risks & Mitigations:**
  - *Christmas week reduced capacity* -> keep chunked upload minimal; no `tus` server; no Week 3 parsing/OCR pull-in.
  - *Plaintext file leakage on disk* -> write temp chunks only during active upload, encrypt on `/complete` with `FILE_ENCRYPTION_KEY`, and delete temp chunks on both `/complete` and `/abort`.
  - *Hidden `admin` bypass in RBAC* -> enforce explicit role lists per route in `RoleChecker`; add negative RBAC tests.
  - *`docs/milstone/` spelling & hygiene* -> keep existing directory spelling; never commit `.env`, real secrets, or real patient files; use feature branches (`feat/w2-be-auth`, `feat/w2-be-uploads`, `feat/w2-fe-upload`, etc.) branched from `dev` with green CI before merging to `dev` (never touch `main`).

---

## 6. Week 2 Sign-Off Checklist

All items must pass on `dev` by **Sunday 27 Dec 2026**:

- [x] All 8 roles seeded idempotently with `requires_totp=True` for `admin` and `cmoh`. *(PR #21)*
- [x] `admin` and `cmoh` are blocked from session endpoints until TOTP verification succeeds; inactive users receive `403`. *(PR #21 & PR #22)*
- [x] `RoleChecker` has zero implicit `admin` bypasses; `evaluator` is read-only; facility-scoped roles cannot cross facilities. *(PR #25)*
- [x] Facilities seeded into PostgreSQL/PostGIS (`Geography(POINT, 4326)`) and backup approver assignments work via `/api/v1/facilities/{id}/backup-approvers`. *(PR #30 & PR #35)*
- [x] Chunked upload (`init` / `chunk` / `complete` / `abort`) verifies SHA-256, encrypts raw files at rest (`.enc`), removes temp chunks, sets `status = "uploaded"`, and enqueues Celery with only `batch_id`. *(PR #31 & PR #34)*
- [x] Every auth, user, backup-approver, and upload action creates an immutable `audit_logs` entry containing zero raw PII or secrets. *(PR #26, PR #30, PR #31 & verified E2E in `#33`)*
- [x] A `lab_tech` can log in on a `360px` mobile viewport, upload a weekly report (file or camera capture), and see it listed as `uploaded`. *(PR #34 & verified E2E in `#33`)*
- [x] `ruff check`, `pytest -q`, `npm run lint`, `npx tsc -b --noEmit`, `npm test`, `npm run build`, OpenAPI sync, and GitHub Actions CI (`backend`, `frontend`, `openapi-sync`) are all green on `dev`. *(verified in `#33`)*
- [x] Update `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md` checkmarks upon Week 2 sign-off. *(updated in `#33`; summary in [./week2_summary.md](./week2_summary.md))*
