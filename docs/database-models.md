# AfyaCity AI — Database Models Reference

> **Status:** Active (`BE-2`, Week 1 Day 2)  
> **Sources of Truth:** [decisions.md](./decisions.md), [plan.md](./plan.md), [week1.md](./milstone/first_week/week1.md)  
> **Scope:** 18 PostgreSQL + PostGIS tables across 6 domains (17 active pilot tables + 1 schema-only placeholder `resident_messages`)

---

## 1. Overview & Schema Conventions

All ORM models inherit from `Base` in [`backend/app/core/db.py`](../backend/app/core/db.py) using SQLAlchemy 2.0 typed `Mapped[...]` / `mapped_column(...)` definitions.

| Convention | Standard |
|---|---|
| **Primary Keys** | `UUID` (`Uuid(as_uuid=True)`, Python `uuid.uuid4` default) via `UUIDPrimaryKeyMixin` |
| **Timestamps** | Timezone-aware `TIMESTAMPTZ` (`DateTime(timezone=True)`) with `server_default=func.now()` |
| **Spatial Data** | PostGIS `Geography(POINT, 4326)` with spatial indexing on `facilities.location` |
| **Structured Metadata** | PostgreSQL `JSONB` for aliases, scrub counts, field confidences, before/after edit diffs, and eval/audit payloads |
| **Constraint Naming** | Deterministic `NAMING_CONVENTION` prefixes (`pk_`, `uq_`, `ix_`, `ck_`, `fk_`) so Alembic migrations stay reproducible |
| **Referential Integrity** | Explicit `ondelete` policies (`RESTRICT`, `SET NULL`, or `CASCADE`) on every foreign key |

---

## 2. High-Level Entity Relationships

```mermaid
erDiagram
    roles ||--o{ users : assigns
    facilities ||--o{ users : scopes
    facilities ||--o{ facility_backup_approvers : delegates
    users ||--o{ facility_backup_approvers : backs_up

    facilities ||--o{ upload_batches : submits
    users ||--o{ upload_batches : uploads_or_approves
    upload_batches ||--o{ upload_chunks : splits
    upload_batches ||--o{ lab_records : extracts
    upload_batches ||--o{ validation_issues : flags
    upload_batches ||--o{ ai_call_logs : logs

    specimens ||--o{ lab_records : classifies
    organisms ||--o{ lab_records : classifies
    antibiotics ||--o{ lab_records : classifies

    lab_records ||--o{ lab_record_edit_logs : tracks_edits
    users ||--o{ lab_record_edit_logs : edits
    lab_records ||--o{ validation_issues : flags

    facilities ||--o{ alerts : scopes
    users ||--o{ alerts : reviews
    alerts ||--o{ ai_call_logs : summarizes
    alerts ||--o{ resident_messages : placeholder_for

    users ||--o{ audit_logs : acts
    facilities ||--o{ audit_logs : scopes
    users ||--o{ dhis2_sync_logs : triggers
    users ||--o{ eval_runs : triggers
```

---

## 3. Domain-by-Domain Table Reference

### Domain 1: Auth & Access (`backend/app/models/auth.py`)

#### `roles` (`Role`)
Defines the canonical 8 pilot RBAC roles (`lab_tech`, `lab_supervisor`, `facility_manager`, `cmoh`, `city_health_staff`, `clinician`, `admin`, `evaluator`) and their MFA/scoping rules.
- **Key Columns:** `id`, `key` (unique, indexed), `name`, `description`, `requires_totp` (`True` for `admin` and `cmoh`), `is_facility_scoped`, `created_at`, `updated_at`.
- **Relationships:** One-to-many with `users`.

#### `users` (`User`)
Stores admin-provisioned user accounts. Public self-registration does not exist; login accepts email or username + password.
- **Key Columns:** `id`, `username` (unique, indexed), `email` (unique, indexed), `full_name`, `password_hash`, `role_id` (FK `roles.id`, `RESTRICT`), `facility_id` (FK `facilities.id`, `SET NULL`, nullable for city-wide/admin roles), `totp_secret_encrypted`, `totp_enabled`, `is_active`, `last_login_at`, `created_at`, `updated_at`.
- **Relationships:** `role`, `facility`, `backup_approver_assignments`.

#### `facility_backup_approvers` (`FacilityBackupApprover`)
Authorizes designated backup supervisors to review and approve batches for another facility when the primary `lab_supervisor` is unavailable.
- **Key Columns:** `id`, `facility_id` (FK `facilities.id`, `CASCADE`), `user_id` (FK `users.id`, `CASCADE`), `assigned_by_user_id` (FK `users.id`, `SET NULL`), `is_active`, `starts_at`, `ends_at`, `created_at`, `updated_at`.
- **Constraints:** `UniqueConstraint("facility_id", "user_id")`.
- **Relationships:** `facility`, `user`, `assigned_by`.

---

### Domain 2: Facilities & DHIS2 (`backend/app/models/facility.py`)

#### `facilities` (`Facility`)
Master registry of Mbeya City's 19 public health facilities, flagging the 6 pilot facilities and storing PostGIS coordinates for map visualizations and spatial reporting analytics.
- **Key Columns:** `id`, `code` (unique, indexed), `name` (indexed), `facility_type` (`hospital` | `health_centre` | `dispensary`), `ward`, `dhis2_org_unit_id` (unique, nullable, indexed), `location` (`Geography(POINT, 4326)`, spatial-indexed), `is_pilot` (indexed), `is_active`, `created_at`, `updated_at`.
- **Constraints:** `CheckConstraint("facility_type IN ('hospital', 'health_centre', 'dispensary')")`.
- **Relationships:** `users`, `backup_approvers`, `upload_batches`, `lab_records`, `alerts`.

#### `dhis2_sync_logs` (`DHIS2SyncLog`)
Audits every facility-list pull and weekly AMR indicator export executed through the `DHIS2Adapter` interface (`MockDHIS2Adapter` during the pilot).
- **Key Columns:** `id`, `adapter_name` (default `"mock"`), `operation`, `status` (`success` | `failed` | `skipped`), `period_key`, `records_processed`, `payload_summary_json` (`JSONB`), `error_message`, `triggered_by_user_id` (FK `users.id`, `SET NULL`), `created_at`.
- **Constraints:** `CheckConstraint("status IN ('success', 'failed', 'skipped')")`.

---

### Domain 3: WHONET Vocabularies (`backend/app/models/vocabulary.py`)

#### `organisms` (`Organism`)
Controlled WHONET organism dictionary seeded from `fixtures/whonet/`, including lab abbreviations and Swahili aliases for validation and mapping.
- **Key Columns:** `id`, `whonet_code` (unique, indexed), `display_name`, `genus`, `species`, `aliases_json` (`JSONB` list), `is_active`, `created_at`, `updated_at`.

#### `antibiotics` (`Antibiotic`)
Controlled WHONET antimicrobial agent dictionary with drug class metadata and common alias strings.
- **Key Columns:** `id`, `whonet_code` (unique, indexed), `display_name`, `drug_class`, `aliases_json` (`JSONB` list), `is_active`, `created_at`, `updated_at`.

#### `specimens` (`Specimen`)
Controlled specimen-type dictionary (`blood`, `urine`, `sputum`, `stool`, `wound_swab`, etc.) with English/Swahili aliases.
- **Key Columns:** `id`, `whonet_code` (unique, indexed), `display_name`, `aliases_json` (`JSONB` list), `is_active`, `created_at`, `updated_at`.

---

### Domain 4: Ingestion, Extraction & HITL Review (`backend/app/models/ingestion.py`)

#### `upload_batches` (`UploadBatch`)
Tracks each submitted report file through the full lifecycle: chunked upload, encrypted storage at rest, local parsing/OCR, PII scrubbing summary, LLM extraction, supervisor review/approval, and 30-day raw-file deletion.
- **Key Columns:** `id`, `facility_id` (FK `facilities.id`, `RESTRICT`), `uploaded_by_user_id` (FK `users.id`, `RESTRICT`), `report_type` (default `"amr_culture"`, indexed), `original_filename`, `content_type`, `file_size_bytes` (`BigInteger`), `file_sha256` (indexed), `encrypted_storage_path`, `total_chunks`, `upload_state` (`uploading` | `completed` | `failed` | `aborted`), `status` (`uploaded` | `parsing` | `scrubbed` | `extracting` | `needs_review` | `approved` | `rejected`, indexed), `reporting_week_start`, `scrub_report_json` (`JSONB` entity counts only, never raw PII), `scrubbed_text`, `approved_by_user_id` (FK `users.id`, `SET NULL`), `approved_at`, `rejection_reason`, `raw_delete_after` (indexed), `raw_deleted_at`, `created_at`, `updated_at`.
- **Relationships:** `facility`, `uploaded_by`, `approved_by`, `chunks`, `lab_records`, `validation_issues`, `ai_call_logs`.

#### `upload_chunks` (`UploadChunk`)
Tracks individual resumable upload chunks over unstable mobile connections, enabling idempotent retries and SHA-256 integrity checks before assembly.
- **Key Columns:** `id`, `batch_id` (FK `upload_batches.id`, `CASCADE`), `chunk_index`, `chunk_size_bytes`, `chunk_sha256`, `temp_storage_path`, `received_at`.
- **Constraints:** `UniqueConstraint("batch_id", "chunk_index")`, `chunk_index >= 0`, `chunk_size_bytes > 0`.

#### `lab_records` (`LabRecord`)
Stores de-identified structured antimicrobial susceptibility rows extracted from `upload_batches`, plus provenance (`source_snippet`, `field_confidences_json`) and the strict HITL gate (`is_approved_for_dashboard`). **Contains zero raw patient PII.**
- **Key Columns:** `id`, `batch_id` (FK `upload_batches.id`, `CASCADE`), `facility_id` (FK `facilities.id`, `RESTRICT`), `row_index`, `lab_number_hash` (salted SHA-256 computed before redaction), `duplicate_fingerprint` (`facility_id + lab_number_hash + organism_code + antibiotic_code + specimen_date`, indexed), `specimen_id` / `specimen_code` / `specimen_raw`, `organism_id` / `organism_code` / `organism_raw`, `antibiotic_id` / `antibiotic_code` / `antibiotic_raw`, `result` (`S` | `I` | `R`), `specimen_date` (indexed), `age_group`, `sex`, `patient_setting` (`inpatient` | `outpatient`), `field_confidences_json` (`JSONB`), `source_snippet`, `is_duplicate`, `is_approved_for_dashboard` (default `False`, indexed), `created_at`, `updated_at`.
- **Indexes:** Composite `ix_lab_records_dashboard_query` on `(is_approved_for_dashboard, facility_id, organism_code, antibiotic_code, specimen_date)`.
- **Constraints:** `result IS NULL OR result IN ('S', 'I', 'R')`, `patient_setting IS NULL OR patient_setting IN ('inpatient', 'outpatient')`.

#### `lab_record_edit_logs` (`LabRecordEditLog`)
Immutable edit history for every inline change made by a `lab_tech`, `lab_supervisor`, or backup approver during review.
- **Key Columns:** `id`, `lab_record_id` (FK `lab_records.id`, `CASCADE`), `editor_user_id` (FK `users.id`, `RESTRICT`), `before_json` (`JSONB`), `after_json` (`JSONB`), `edit_reason`, `edited_at` (indexed).

#### `validation_issues` (`ValidationIssue`)
Persists deterministic rule-based flags (unknown facility, unmapped organism/antibiotic/specimen, invalid S/I/R result, out-of-range date, missing/low-confidence fields, duplicates) for supervisor attention without auto-fixing values.
- **Key Columns:** `id`, `batch_id` (FK `upload_batches.id`, `CASCADE`), `lab_record_id` (FK `lab_records.id`, `CASCADE`, nullable for batch-level issues), `field_name`, `issue_code` (indexed), `severity` (`error` | `warning`), `message`, `is_resolved` (indexed), `resolved_by_user_id` (FK `users.id`, `SET NULL`), `resolved_at`, `created_at`.

---

### Domain 5: Surveillance & Post-Pilot Placeholder (`backend/app/models/surveillance.py`)

#### `alerts` (`Alert`)
Stores deterministic rising-resistance alerts (rolling 4-week rate vs. non-overlapping 12-week baseline with Wilson confidence intervals, facility-level `n >= 10` floor, or city-level `>= 2` facilities), plus LLM-drafted summaries and CMOH review decisions.
- **Key Columns:** `id`, `report_type` (default `"amr_culture"`), `scope` (`facility` | `city`), `facility_id` (FK `facilities.id`, `SET NULL`, nullable for city-wide alerts), `organism_code`, `antibiotic_code`, `detector_name` (default `"wilson_4w_vs_12w"`), `window_start`, `window_end`, `baseline_start`, `baseline_end`, `current_isolates_n`, `current_resistant_n`, `current_resistance_rate`, `current_ci_lower`, `current_ci_upper`, `baseline_isolates_n`, `baseline_resistant_n`, `baseline_resistance_rate`, `baseline_ci_lower`, `baseline_ci_upper`, `affected_facility_ids_json` (`JSONB`), `draft_summary`, `status` (`open` | `reviewed` | `dispatched` | `dismissed`), `classification` (`useful` | `false_alarm`), `action_taken` (`prescribing_review` | `infection_control` | `none` | `other`), `review_note`, `reviewed_by_user_id` (FK `users.id`, `SET NULL`), `reviewed_at`, `dispatched_at`, `created_at`, `updated_at`.
- **Constraints:** Enum checks for `scope`, `status`, `classification`, `action_taken`, and non-negative isolate/resistant counts.

#### `resident_messages` (`ResidentMessage`)
**Schema-only placeholder for post-pilot localized public health messaging** (per `docs/decisions.md` #9). No UI, API endpoints, or background jobs are implemented for this table during the 2-month pilot.
- **Key Columns:** `id`, `alert_id` (FK `alerts.id`, `SET NULL`), `language_code`, `channel`, `message_body`, `status`, `created_at`, `updated_at`.

---

### Domain 6: Governance, AI Provenance & Evaluation (`backend/app/models/governance.py`)

#### `ai_call_logs` (`AICallLog`)
Logs provenance for every external or mock LLM call (extraction or alert summary drafting) without storing raw PII.
- **Key Columns:** `id`, `batch_id` (FK `upload_batches.id`, `SET NULL`), `alert_id` (FK `alerts.id`, `SET NULL`), `operation` (`extract_lab_records` | `draft_alert_summary`), `provider`, `model`, `prompt_version`, `input_sha256` (indexed), `input_tokens`, `output_tokens`, `latency_ms`, `status`, `error_code`, `created_at` (indexed).

#### `audit_logs` (`AuditLog`)
Append-only security and compliance audit trail covering authentication, TOTP events, uploads, raw-file accesses, 30-day deletions, inline edits, batch approvals/rejections, CMOH alert reviews, and exports.
- **Key Columns:** `id`, `actor_user_id` (FK `users.id`, `SET NULL`), `action` (indexed), `resource_type` (indexed), `resource_id` (indexed), `facility_id` (FK `facilities.id`, `SET NULL`), `ip_address`, `metadata_json` (`JSONB`, never stores PII/secrets), `created_at` (indexed).

#### `eval_runs` (`EvalRun`)
Records automated extraction accuracy, duplicate detection rate, and zero-PII-leak evaluation runs against `fixtures/synthetic/ground_truth.json` (and future benchmark datasets).
- **Key Columns:** `id`, `run_name`, `dataset_version`, `llm_provider`, `llm_model`, `prompt_version`, `total_records`, `field_accuracy_json` (`JSONB`), `duplicate_detection_rate`, `pii_leak_count`, `notes`, `triggered_by_user_id` (FK `users.id`, `SET NULL`), `created_at` (indexed).

---

## 4. Non-Negotiable Privacy, HITL & Retention Mapping

| Rule (`docs/decisions.md` / `AGENTS.md`) | Enforced In Schema |
|---|---|
| **No raw patient PII in DB** | `lab_records` excludes name/phone/raw-ID columns; stores only salted SHA-256 `lab_number_hash` (`PII_HASH_SALT` stays env-only) |
| **Deduplication without PII** | `lab_records.duplicate_fingerprint` (indexed) hashes `facility_id + lab_number_hash + organism_code + antibiotic_code + specimen_date` |
| **HITL dashboard gate** | `lab_records.is_approved_for_dashboard` defaults to `False`; dashboard and alert queries filter on approved records + `upload_batches.status == 'approved'` |
| **Full edit provenance** | `lab_record_edit_logs` stores `before_json`, `after_json`, `editor_user_id`, and `edited_at` |
| **30-day raw file retention** | `upload_batches.raw_delete_after` is stamped at `approved_at + RAW_FILE_RETENTION_DAYS`; `raw_deleted_at` and `audit_logs` confirm deletion |
| **Mandatory MFA for privileged roles** | `roles.requires_totp` + `users.totp_secret_encrypted` + `users.totp_enabled` |
| **Pilot scope boundaries** | `resident_messages` exists as schema-only placeholder; `upload_batches.report_type` & `alerts.report_type` default to `"amr_culture"` |
