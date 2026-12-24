# Week 2 Completion & Handover Summary: Auth, Facilities, Audit & Upload

> **Dates:** Monday 21 December 2026 – Sunday 27 December 2026 *(Christmas Week — Lower Capacity)*  
> **Status:** Completed & Verified on `dev` (merged through PR `#35` `5da407f`; sign-off in `chore/w2-signoff` / `#33`)  
> **Sources of Truth:** [../../decisions.md](../../decisions.md) · [../../plan.md](../../plan.md) · [./week2.md](./week2.md) · [./week2_contracts.md](./week2_contracts.md)

---

## 1. Executive Summary

Week 2 delivered AfyaCity AI's complete authentication, 8-role RBAC, mandatory TOTP MFA, immutable audit trail, PostGIS Mbeya facility registry, backup approver delegation, Fernet-encrypted chunked resumable upload pipeline, mobile-first `/upload` UI with direct Android camera capture, and `/admin` console. End-to-end verification on the live 5-container Docker Compose stack proved the full journey at both `360x640` mobile and `1280x800` desktop viewports with zero horizontal overflow, zero console/5xx errors, verified Fernet encryption at rest, deleted temporary chunks, `batch_id`-only Celery dispatch, and zero secret or PII leakage in `audit_logs`.

---

## 2. Completed Deliverables & Git / PR Provenance

| Task | Scope | Merged Commit / PR | Key Files Delivered |
|---|---|---|---|
| Workflow & CI | Enable CI on `dev` and enforce `dev` as default workflow branch (`main` untouched) | PR #19 (`e3776a0`) | `.github/workflows/ci.yml`, `AGENTS.md`, `docs/plan.md`, `.agents/skills/*` |
| Contracts & CSV | Lock Week 2 API contracts (`#16`) and synthetic 19-facility Mbeya CSV fixture + pytest checks | PR #20 (`bf5e25b`) | `docs/milstone/second_week/week2_contracts.md`, `fixtures/facilities/{mbeya_facilities_synthetic.csv,README.md}`, `backend/tests/test_facility_csv_fixture.py` |
| `BE-W2-1` | Argon2 auth, HS256 JWTs (`access` vs `mfa_challenge`), mandatory/optional Fernet-encrypted TOTP MFA, Redis rate limiting, `seed_roles.py`, `create_admin.py` (`#17`) | PR #21 (`4a8a940`) | `backend/app/core/{security,rate_limit}.py`, `backend/app/api/v1/auth.py`, `backend/app/services/auth.py`, `backend/app/schemas/auth.py`, `backend/scripts/{seed_roles,create_admin}.py`, `backend/tests/test_auth.py` |
| `FE-W2-1` | Race-free `AuthContext`, `/login`, scannable QR TOTP setup & verify, role-gated `ProtectedRoute` (`#18`) | PR #22 (`7ff91cf`) | `frontend/src/context/{AuthContext.tsx,authState.ts}`, `frontend/src/pages/LoginPage.tsx`, `frontend/src/components/ProtectedRoute.tsx`, `frontend/src/api/client.ts`, `frontend/src/Auth.test.tsx` |
| `BE-W2-2` | Explicit-allowlist `RoleChecker` (zero implicit `admin` bypass), `ensure_facility_access()`, shared `limit` pagination envelope, `/api/v1/users` (`#23`) | PR #25 (`037da9e`) | `backend/app/core/rbac.py`, `backend/app/schemas/{pagination,users}.py`, `backend/app/api/v1/users.py`, `backend/app/services/users.py`, `backend/tests/{test_rbac,test_users}.py` |
| `BE-W2-3` | Immutable append-only `audit_logs` service with recursive PII/secret sanitizer, auth/user audit hooks, read-only `GET /api/v1/audit-logs` (`#24`) | PR #26 (`7dcefa3`) | `backend/app/services/audit.py`, `backend/app/schemas/audit.py`, `backend/app/api/v1/audit.py`, `backend/tests/test_audit.py` |
| `BE-W2-4` | Idempotent PostGIS `seed_facilities.py`, `/api/v1/facilities` CRUD + backup approvers API & audit hooks | PR #30 (`d1eba30`) | `backend/scripts/seed_facilities.py`, `backend/app/api/v1/facilities.py`, `backend/app/services/facilities.py`, `backend/app/schemas/facilities.py`, `backend/tests/test_facilities.py` |
| `BE-W2-5` & `BE-W2-6` | Fernet encrypted storage (`storage.py`), chunked resumable upload API (`init`/`chunk`/`complete`/`abort`/`batches`), `uploads.process_batch` Celery stub (`batch_id` only), edge-case tests & OpenAPI sync | PR #31 (`f8f6b96`) | `backend/app/core/storage.py`, `backend/app/api/v1/uploads.py`, `backend/app/services/uploads.py`, `backend/app/schemas/uploads.py`, `backend/app/worker/tasks.py`, `backend/tests/test_uploads.py` |
| `FE-W2-2` | Mobile-first `/upload` UI with file picker, Android camera capture (`capture="environment"`), Web Crypto SHA-256 chunked uploader with retry/abort, clinical shell & shared UI primitives (`#29`) | PR #34 (`5458179`) | `frontend/src/pages/UploadPage.tsx`, `frontend/src/api/uploads.ts`, `frontend/src/components/{Sidebar,Topbar,Footer}.tsx`, `frontend/src/components/ui/{DataTable,FileUploadDropzone,PageHeader,StatusBadge,Toast}.tsx`, `frontend/src/Upload.test.tsx` |
| `FE-W2-3` & `FE-W2-4` | Tabbed `/admin` console (Users, Facilities, Backup Approvers, read-only Audit Logs), reusable `Modal`, sidebar SVG icons, Vitest suite (`#32`) | PR #35 (`5da407f`) | `frontend/src/pages/AdminPage.tsx`, `frontend/src/api/admin.ts`, `frontend/src/components/ui/Modal.tsx`, `frontend/src/components/admin/{UsersTab,FacilitiesTab,BackupApproversTab,AuditLogsTab}.tsx`, `frontend/src/Admin.test.tsx` |
| `FE-W2-5` & Sign-Off | Full-stack `360x640` mobile, `640x800` tablet & `1280x800` desktop E2E walkthrough, `test_auth.py` seeded-DB isolation fix, `AuthContext` TanStack Query cache clearing across sessions + regression test, admin layout polish (`index.css`, `BackupApproversTab.tsx`), roadmap & milestone sign-off (`#33`) | `chore/w2-signoff` (`#33`) | `backend/tests/test_auth.py`, `frontend/src/context/AuthContext.tsx`, `frontend/src/Auth.test.tsx`, `frontend/src/components/admin/BackupApproversTab.tsx`, `frontend/src/index.css`, `docs/milstone/second_week/{week2,week2_summary}.md`, `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md` |

---

## 3. End-to-End Verification & Sign-Off Results

| Check | Result |
|---|---|
| Live 5-container stack (`postgres`, `redis`, `backend`, `worker`, `frontend`) | Healthy; `GET /api/v1/health` returns `200` (`database: ok`, `redis: ok`, `llm_provider: mock`, `active_report_types: ["amr_culture"]`) |
| Idempotent seeding (`seed_roles.py`, `seed_facilities.py`) | `8` canonical roles (`admin` & `cmoh` require TOTP) and `19` synthetic Mbeya facilities (`6` pilot) seeded idempotently with PostGIS WGS-84 points |
| Headless Chrome E2E (`360x640`, `640x800`, `1280x800`) | Admin & `cmoh` TOTP QR setup/verify -> `/admin` & `/alerts` (and re-login skips QR setup); created `lab_tech` for pilot facility (`SYN-MBY-005`) -> `lab_tech` logged in at `360x640`, landed cleanly on `/upload` without bouncing to `/login`, verified `capture="environment"` camera input, uploaded `en_weekly_table.csv` and `en_scanned_slip.png` -> both rendered as `Uploaded` (`1/1`); verified real `2.66 MB` (`3`-chunk) browser upload with injected `503` chunk retry + mid-flight `Cancel upload` -> `/abort` + shared-device logout/re-login cross-facility cache isolation -> `0` horizontal overflow, `0` console errors, `0` unexpected 5xx responses |
| Encrypted storage & Celery boundary | Both `.enc` files persisted as Fernet ciphertext (`gAAAAA...`, zero plaintext CSV/PNG bytes), decrypt cleanly to exact original bytes, `storage/tmp/<batch_id>` deleted, and Celery worker executed `uploads.process_batch` with only `batch_id` |
| Live API edge cases & RBAC | Verified multi-chunk upload (`3` chunks) + idempotent chunk retry + path-traversal filename sanitization + bad chunk/file SHA-256 (`400`) + `/abort` cleanup + cross-facility block (`403`) + disabled `cholera_outbreak` (`400`) + zero implicit `admin` bypass on `/uploads/init` (`403`) + `evaluator` read-only `/admin` (Audit Logs tab only, zero calls to `/api/v1/users`) + backup approver CRUD (`201`/`409`/`200`/`204`) |
| Immutable `audit_logs` privacy scan | All expected auth, user, backup-approver, and upload actions logged; `POST`/`DELETE` return `405`; zero passwords, JWTs, TOTP secrets, provisioning URIs, or `planted_pii` strings present across all `audit_logs.metadata_json` rows |
| PostGIS Alembic round-trip (`upgrade head -> downgrade base -> upgrade head`) | Exit `0` against live PostGIS 16-3.4 |
| Backend lint & tests (Docker Python 3.12, `LLM_PROVIDER=mock`) | `ruff check .` passed; `147 passed` (`pytest -q`) against seeded local PostgreSQL |
| Frontend lint, types, tests, build (Docker Node 22) | `oxlint` `0 warnings, 0 errors`; `tsc --noEmit` & `tsc -b --noEmit` exit `0`; `35 passed` across 4 Vitest files; `vite build` clean |
| OpenAPI-to-TS sync (`export_openapi.py` + `npm run gen:api`) | Exit `0` (zero drift on `backend/openapi.json` and `frontend/src/api/schema.d.ts`) |

---

## 4. Handover to Week 3 (Parsing & PII Scrubbing)

- **Scope:** Local CSV/XLSX, digital PDF, and DOCX parsers; CPU-friendly local OCR for scanned PDFs and phone images within the `4 vCPU / 8 GB RAM` VPS envelope; salted SHA-256 `lab_number_hash` (`PII_HASH_SALT` from env) computed *before* redaction; local EN/SW PII scrubber + persisted `scrub_report_json`; Celery pipeline transition (`uploaded` -> `parsing` -> `scrubbed`); and automated zero-PII-leakage pytest verification across all 7 synthetic reports.
- **External Inputs to Follow Up with Alfred:**
  1. Official Mbeya 19-facility CSV (to replace `fixtures/facilities/mbeya_facilities_synthetic.csv` via idempotent `seed_facilities.py`).
  2. 3–5 anonymized real EN/SW sample lab reports (recommended for Week 3 real-world OCR and PII regex tuning).
