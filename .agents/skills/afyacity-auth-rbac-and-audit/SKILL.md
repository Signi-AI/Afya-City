---
name: afyacity-auth-rbac-and-audit
description: >-
  Guides AfyaCity AI's authentication, 8-role RBAC matrix, mandatory TOTP MFA
  for admin and cmoh roles, facility-scoped access with backup approvers,
  immutable audit logging, encrypted raw-file storage, and chunked resumable
  uploads. Activate when working on Week 2 auth/uploads, Week 5 approvals, or
  any protected endpoint and audit trail.
---

# AfyaCity Auth, 8-Role RBAC, Audit & Encrypted Uploads

## Overview

Covers AfyaCity's security and governance layer required under Tanzania's Personal Data Protection Act (2022) and Mbeya City Council data-sharing rules: admin-provisioned accounts, 8-role authorization, TOTP MFA, facility-level scoping with backup approvers, immutable audit logs, and encrypted chunked uploads.

## Dependencies

- **`AGENTS.md`**: Security rules, `.env` protection, and code quality standards.
- **`afyacity-backend-patterns`**: FastAPI dependency injection, `RoleChecker`, and transaction discipline.

## Quick Start

### Canonical 8-Role Matrix (`docs/agent.md` & `docs/decisions.md`)

| Role Key | TOTP Required | Facility Scoped | Core Permissions |
|---|---|---|---|
| `lab_tech` | Optional | Yes (own facility) | Upload weekly reports, view/fix own facility's flagged rows |
| `lab_supervisor` | Optional | Yes (own + backup facilities) | Edit flagged rows (logged), approve/reject batches |
| `facility_manager` | Optional | Yes (own facility) | View own facility dashboard and weekly reporting status |
| `cmoh` | **Required** | City-wide | View city dashboard, review alerts, classify & record actions, dispatch notifications |
| `city_health_staff` | Optional | City-wide | View city dashboard and monthly review reports |
| `clinician` | Optional | City-wide | Receive and view approved alerts and prescribing guidance |
| `admin` | **Required** | System-wide | Create/manage accounts, facilities, backup approvers, settings |
| `evaluator` | Optional | City-wide (read-only) | Read-only access to pilot KPI metrics, accuracy evals, and audit/AI logs |

## Workflow

### 1. Authentication & TOTP MFA
- **Admin-only account creation**: There is no public self-registration endpoint. Only `admin` creates accounts and assigns roles/facilities.
- **Identifier login**: Accept email or username + password, matched case-insensitively (`func.lower(User.email)` or `func.lower(User.username)`).
- **Password hashing**: Use `pwdlib[argon2]` (`PasswordHash.recommended()`), plus `PyJWT`, `pyotp`, `cryptography`, `pydantic[email]`, and `python-multipart` (added to `backend/requirements.txt` in Week 2). Never store plaintext passwords or log password/token values.
- **TOTP MFA**:
  - `roles.requires_totp` is `True` for `admin` and `cmoh`, `False` (optional enrollment) for other roles.
  - Encrypt `users.totp_secret_encrypted` at rest using `FILE_ENCRYPTION_KEY` / symmetric encryption.
  - Never issue a full session token to an `admin` or `cmoh` user until TOTP verification succeeds.
- **Inactive accounts**: Reject disabled users (`is_active == False`) during both login and JWT verification with `403 Forbidden`.

### 2. RBAC, Facility Scope & Backup Approvers
- Enforce role permissions in FastAPI using a reusable `RoleChecker(allowed_roles)` dependency in `app/core/rbac.py`.
- For facility-scoped endpoints (`upload`, `review`, `approve`, `facility dashboard`), explicitly verify `user.facility_id == target_facility_id` unless the role is city-wide/admin.
- For batch approval (`POST /api/v1/batches/{batch_id}/approve` and `/reject`), authorize either:
  1. A `lab_supervisor` assigned to `batch.facility_id`, OR
  2. An active backup approver listed in `facility_backup_approvers` for `batch.facility_id`.
- Seed the 8 default roles idempotently (CLI script or guarded seed routine — never leave an unauthenticated public seed endpoint open once roles exist).

### 3. Immutable Audit Logging & Edit Diffs
- Record every security-relevant event in `audit_logs` (`actor_user_id`, `action`, `resource_type`, `resource_id`, `facility_id`, `ip_address`, `metadata_json`, `created_at`):
  - Auth events (login success/failure, TOTP enrollment/verify, account creation, role change)
  - Batch uploads, raw-file access/downloads, and 30-day scheduled deletions
  - Row edits, batch approvals/rejections, CMOH alert decisions, and exports.
- Treat `audit_logs` as append-only — never expose update or delete endpoints for audit entries.
- Never store raw PII, passwords, JWTs, or TOTP secrets inside `audit_logs.metadata_json`.
- For **every** inline edit on a `lab_record` (whether by `lab_tech`, `lab_supervisor`, or backup approver), insert an immutable row in `lab_record_edit_logs` capturing `editor_user_id`, `before_json`, `after_json`, and `edited_at`, then re-run rule-based validation.

### 4. Chunked Resumable Uploads & Encrypted Storage at Rest
Keep chunked upload lightweight (custom endpoints, no heavy `tus` server) while enforcing strict storage safety (lesson from `signia_backend`):
1. `POST /api/v1/uploads/init`: Validates `report_type` against `ReportTypeRegistry` (`amr_culture` only), validates allowed file extensions/MIME types (`.csv`, `.xlsx`, `.xls`, `.docx`, `.pdf`, `.png`, `.jpg`, `.jpeg`), enforces max total file size and `chunk_size` caps to protect the 8 GB RAM / 80 GB SSD VPS, creates `upload_batches` (`upload_state="uploading"`), and returns `batch_id` + `chunk_size`.
2. `PUT /api/v1/uploads/{batch_id}/chunks/{chunk_index}`: Persists chunk bytes under a server-generated temporary path (`storage/tmp/<batch_id>/<chunk_index>`), verifies per-chunk SHA-256 checksum, and records a row in `upload_chunks` (idempotent on retries over flaky mobile networks). Never trust user-supplied filenames when constructing disk paths (prevents path traversal).
3. `POST /api/v1/uploads/{batch_id}/complete`: Reassembles chunks in order, verifies full `file_sha256`, encrypts raw bytes at rest using `FILE_ENCRYPTION_KEY` (Fernet) to a server-generated UUID path (`storage/<facility_id>/<batch_id>.enc`), deletes plaintext temporary chunks, transitions batch status to `uploaded`, writes an `audit_logs` entry, and enqueues the Celery parse/scrub task passing only `batch_id`.

## Common Mistakes

1. **Allowing `evaluator` or `clinician` write access**: `evaluator` is strictly read-only across the entire API.
2. **Checking role without checking `facility_id`**: A `lab_tech` or `lab_supervisor` from Facility A must never read or approve Facility B's batches unless explicitly assigned as Facility B's backup approver.
3. **Leaving plaintext temporary upload chunks on disk**: Always delete unencrypted chunk buffers after encrypted assembly (and on upload abort/failure).
4. **Exposing public self-signup or unguarded `/seed` endpoints**: Accounts are admin-created only; seeding must be idempotent and protected.

## Verification

```powershell
docker compose exec -e LLM_PROVIDER=mock backend pytest -q tests/test_auth* tests/test_rbac* tests/test_upload* tests/test_audit*
```

On a Windows host `.venv`, run `$env:LLM_PROVIDER="mock"; pytest -q tests/test_auth* tests/test_rbac* tests/test_upload* tests/test_audit*` from `backend/`.
