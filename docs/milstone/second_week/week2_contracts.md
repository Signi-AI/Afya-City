# Week 2 API Contracts & External Input Status

> **Issue:** #16 (`[W2][Day-1] Lock Week 2 API contracts (auth, pagination, chunked upload) & confirm Mbeya 19-facility CSV`)
> **Base Branch:** `dev` (all Week 2 feature branches start from `dev` and open PRs targeting `dev`; `main` remains untouched)
> **Sources of Truth:** [../../decisions.md](../../decisions.md), [./week2.md](./week2.md), [../../../.agents/skills/afyacity-auth-rbac-and-audit/SKILL.md](../../../.agents/skills/afyacity-auth-rbac-and-audit/SKILL.md), [../../../.agents/skills/afyacity-backend-patterns/SKILL.md](../../../.agents/skills/afyacity-backend-patterns/SKILL.md), [../../../.agents/skills/afyacity-frontend-mobile/SKILL.md](../../../.agents/skills/afyacity-frontend-mobile/SKILL.md)

---

## 1. Auth & Mandatory TOTP Contract (`/api/v1/auth/*`)

All auth endpoints are aggregated via `backend/app/api/v1/router.py` under `/api/v1`. Login identifiers match email or username case-insensitively (`func.lower`). No public self-registration endpoint exists; accounts are provisioned by `admin` (with initial `admin` created via guarded CLI script `backend/scripts/create_admin.py`).

| Method & Path | Auth Header | Request Body | Success Response | Key Errors |
|---|---|---|---|---|
| `POST /api/v1/auth/login` | None | `{ identifier: string, password: string }` | If `role.requires_totp` (`admin`, `cmoh`) or `user.totp_enabled`: `200` `{ mfa_required: true, totp_enrolled: bool, mfa_token: string, token_type: "mfa_challenge", expires_in: int }`. Otherwise: `200` `{ mfa_required: false, access_token: string, token_type: "bearer", expires_in: int }` and updates `last_login_at`. | `401` invalid credentials; `403` inactive user (`is_active == False`). |
| `POST /api/v1/auth/totp/setup` | `Authorization: Bearer <mfa_token \| access_token>` | Empty | `200` `{ secret: string, provisioning_uri: string }` (stores Fernet-encrypted secret in `users.totp_secret_encrypted`). | `401` invalid/expired token; `403` inactive user. |
| `POST /api/v1/auth/totp/verify` | `Authorization: Bearer <mfa_token \| access_token>` | `{ code: string }` (6 digits) | `200` `{ access_token: string, token_type: "bearer", expires_in: int }` (sets `totp_enabled = true`, updates `last_login_at`). | `401` invalid/expired token or invalid OTP code; `403` inactive user. |
| `GET /api/v1/auth/me` | `Authorization: Bearer <access_token>` | None | `200` `{ id, username, email, full_name, role_key, role_name, facility_id, is_active, requires_totp, totp_enabled, last_login_at }`. | `401` missing/invalid/expired token or `mfa_challenge` token; `403` inactive user. |
| `POST /api/v1/auth/logout` | `Authorization: Bearer <access_token>` | Empty | `200` `{ status: "logged_out" }` (hooked to `audit_logs` in `BE-W2-3`). | `401` missing/invalid/expired token or `mfa_challenge` token; `403` inactive user. |

### Token Boundary Rules
- Access JWTs carry explicit `token_type: "access"`; MFA challenge JWTs carry `token_type: "mfa_challenge"`.
- Protected session endpoints (`GET /api/v1/auth/me`, `POST /api/v1/auth/logout`, and all domain endpoints) MUST reject `mfa_challenge` tokens with `401 Unauthorized`.
- `admin` and `cmoh` users can never receive a full `access` token before completing TOTP verification.
- Expected `401` credential/OTP failures on `/api/v1/auth/login` and `/api/v1/auth/totp/verify` must NOT trigger global frontend logout redirects.

---

## 2. Canonical 8-Role RBAC Matrix

Enforced via explicit allowlists in `RoleChecker(allowed_roles)` (`backend/app/core/rbac.py`) with **zero implicit `admin` bypass**.

| Role Key | `requires_totp` | `is_facility_scoped` | Core Permissions |
|---|---|---|---|
| `lab_tech` | `false` | `true` | Upload weekly reports, view/fix own facility's flagged rows |
| `lab_supervisor` | `false` | `true` | Edit flagged rows (logged), approve/reject batches for own + backup facilities |
| `facility_manager` | `false` | `true` | View own facility dashboard and weekly reporting status |
| `cmoh` | `true` | `false` | View city dashboard, review alerts, classify & record actions, dispatch notifications |
| `city_health_staff` | `false` | `false` | View city dashboard and monthly review reports |
| `clinician` | `false` | `false` | Receive and view approved alerts and prescribing guidance |
| `admin` | `true` | `false` | Create/manage accounts, facilities, backup approvers, settings |
| `evaluator` | `false` | `false` | Strictly read-only access to pilot KPI metrics, accuracy evals, and audit/AI logs |

---

## 3. Shared Server-Side Pagination Envelope

Locked to **`limit`** (not `page_size`) to match both `afyacity-backend-patterns` and `afyacity-frontend-mobile`.

- **Query parameters:**
  - `page` (`int`, `>= 1`, default `1`)
  - `limit` (`int`, `1..100`, default `20`)
  - `search` (`str | null`, trimmed; empty treated as `null`)
  - `sort_by` (`str`, default `"created_at"`, validated against an explicit per-resource column allowlist with deterministic `id` tie-breaker)
  - `order` (`"asc" | "desc"`, default `"desc"`)
- **Response envelope (`PaginatedResponse[T]`):**
  ```json
  {
    "items": [],
    "total": 0,
    "total_pages": 1,
    "page": 1,
    "limit": 20,
    "counts": null
  }
  ```
- **Behavioral rules:**
  - Empty collections always return `200 OK` (`items: []`, `total: 0`, `total_pages: 1`), never `404`.
  - Count `filtered_stmt.subquery()` before sorting, eager-loading, or offset/limit.
  - Return global `counts` (e.g., `{"all": 24, "uploaded": 19}`) when the UI displays filter badge totals.

---

## 4. Lightweight Chunked Resumable Upload Protocol

Custom sequential endpoints (no `tus` server, no external object storage). Week 2 stops at `status = "uploaded"` and enqueues a stub Celery task passing **only `batch_id`**.

| Method & Path | Purpose | Key Rules |
|---|---|---|
| `POST /api/v1/uploads/init` | Create `upload_batches` row (`upload_state="uploading"`) | Authorized for `lab_tech` and `lab_supervisor` scoped to own `facility_id`. Validates `report_type` via `ReportTypeRegistry` (`amr_culture` only), allowed extensions (`.csv`, `.xlsx`, `.xls`, `.docx`, `.pdf`, `.png`, `.jpg`, `.jpeg`), `MAX_UPLOAD_BYTES`, and `UPLOAD_CHUNK_SIZE_BYTES`. Returns `batch_id`, `chunk_size_bytes`, `total_chunks`. |
| `PUT /api/v1/uploads/{batch_id}/chunks/{chunk_index}` | Upload one chunk idempotently | Verifies per-chunk SHA-256 checksum, writes to server-generated temp path (`storage/tmp/<batch_id>/<chunk_index>`), records `upload_chunks`. Never uses user-supplied filenames on disk. |
| `POST /api/v1/uploads/{batch_id}/complete` | Assemble, verify, encrypt, enqueue | Verifies all chunks exist, reassembles in order, checks full `file_sha256`, encrypts bytes with Fernet (`FILE_ENCRYPTION_KEY`) to `storage/<facility_id>/<batch_id>.enc`, deletes plaintext temp chunks, sets `upload_state="completed"` and `status="uploaded"`, writes `audit_logs` entry, enqueues `uploads.process_batch(batch_id)`. |
| `POST /api/v1/uploads/{batch_id}/abort` | Cancel upload & clean up | Deletes temp chunks, sets `upload_state="aborted"`, writes `audit_logs` entry. |
| `GET /api/v1/uploads/batches` | List batches | Uses shared pagination envelope (`page`, `limit`, `search`, `counts`), scoped by role/facility. |

---

## 5. Mbeya 19-Facility CSV Status

- **Official CSV from Alfred:** Pending (not yet delivered as of 22 Dec 2026).
- **Unblocking Decision for `BE-W2-4`:** Use the clearly labeled synthetic template at [../../../fixtures/facilities/mbeya_facilities_synthetic.csv](../../../fixtures/facilities/mbeya_facilities_synthetic.csv) (19 facilities total; 6 pilot facilities matching `fixtures/synthetic/ground_truth.json`).
- **Data-Collection Schema Guide:** [../../../fixtures/facilities/README.md](../../../fixtures/facilities/README.md) documents the exact 8-column CSV contract (`code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id`) so real facility collection follows the exact format ready for idempotent re-seeding.
