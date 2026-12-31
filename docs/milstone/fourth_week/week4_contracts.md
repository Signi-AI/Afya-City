# Week 4 Technical & API Contracts: Extraction & Validation

> **Scope:** Issue 1 (`W4-1` / `BE-W4-0`) — Locks Week 4 WHONET vocabulary schemas, structured LLM extraction & `lab_number_hash` grounding, `ai_call_logs` provenance, deterministic validation rules & `duplicate_fingerprint`, Celery pipeline transitions, `eval_runs` benchmarking, and read-only API contracts before implementation.
> **Schedule:** Active Week 4 runs **Mon 11 Jan – Sun 17 Jan 2027** following the **Mon 4 Jan – Sun 10 Jan 2027 Exam Break**.
> **Base Branch:** `dev` (all Week 4 branches start from `dev` and open PRs targeting `dev`; `main` stays untouched)
> **Sources of Truth:** [../../decisions.md](../../decisions.md), [../../plan.md](../../plan.md), [./week4.md](./week4.md), [../../../.agents/skills/afyacity-amr-surveillance-and-alerts/SKILL.md](../../../.agents/skills/afyacity-amr-surveillance-and-alerts/SKILL.md), [../../../.agents/skills/afyacity-pii-and-llm-safety/SKILL.md](../../../.agents/skills/afyacity-pii-and-llm-safety/SKILL.md)

---

## 1. WHONET Controlled Vocabularies Contract (`fixtures/whonet/`)

Zero DB migrations required — `organisms`, `antibiotics`, and `specimens` tables already exist in `backend/app/models/vocabulary.py`.

### Seed Files & Idempotent Seeder
- **Files:**
  - `fixtures/whonet/organisms.json`: `{ "whonet_code": "eco", "display_name": "Escherichia coli", "genus": "Escherichia", "species": "coli", "aliases": ["E. coli", "E coli", "ECOLI"] }`
  - `fixtures/whonet/antibiotics.json`: `{ "whonet_code": "CIP", "display_name": "Ciprofloxacin", "drug_class": "Fluoroquinolone", "aliases": ["Cipro", "CIP_ND5"] }`
  - `fixtures/whonet/specimens.json`: `{ "whonet_code": "ur", "display_name": "Urine", "aliases": ["Mkojo", "MSU", "Urine sample"] }`
- **Script:** `backend/scripts/seed_whonet.py` upserts by `whonet_code` (strictly idempotent; never deletes existing rows).
- **Resolution Rules (`backend/app/services/vocabularies.py`):**
  - Normalize candidate text via `strip()`, collapse internal whitespace, and lowercase.
  - Match strictly against active rows by exact `whonet_code`, `display_name`, or an entry in `aliases_json`.
  - **No speculative fuzzy matching:** Unmatched values leave `*_id = None` and `*_code = None`, preserve `*_raw`, and emit an `unmapped_*` validation issue.

---

## 2. Structured LLM Extraction & Provenance Contract

### `ExtractedLabRecord` Extension (`backend/app/schemas/llm.py`)
- Add optional `lab_number_hash: str | None = None` to `ExtractedLabRecord` (keeping `ConfigDict(extra="forbid")`).
- Validator accepts either a bare 64-char lowercase hex digest or `[LAB_HASH:<64-char-lowercase-hex>]` (normalizing to the 64-char lowercase hex digest).
- **Core + Optional Field Scope (Locked):**
  - Core: `facility`, `specimen`, `organism`, `antibiotic`, `result`, `specimen_date`
  - Optional: `age_group`, `sex`, `patient_setting` (`"inpatient"` | `"outpatient"`)
  - Provenance: `lab_number_hash`, `field_confidences` (`0.0`–`1.0` per extracted field), `source_snippet` (exact de-identified excerpt)
- **Hash Grounding Guard (`backend/app/services/extraction.py`):**
  - Extract the set of valid hashes present in `scrubbed_text` via `LAB_HASH_TOKEN_RE`.
  - If `record.lab_number_hash` is set, verify it belongs to that set; if missing, check if `record.source_snippet` contains exactly one `[LAB_HASH:<hex>]` token present in `scrubbed_text`. Any ungrounded hash is discarded (`None`) and flagged rather than trusted.

### Provider Behavior & Safety
- **`assert_text_only_payload(scrubbed_text)`** runs before every `extract_lab_records()` call and again before outbound HTTP dispatch in `OpenAIProvider`.
- **`OpenAIProvider`:** Uses config `LLM_PROVIDER=openai`, `LLM_MODEL`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `LLM_TIMEOUT_SECONDS`; bumps `EXTRACTION_PROMPT_VERSION = "amr_extract_v2"`.
- **`MockProvider`:** Deterministically parses de-identified `scrubbed_text` produced by Week 3's parsers/OCR (table lines and key-value slips) into `ExtractedLabRecord` rows so offline CI and local dev exercise realistic multi-record extraction, duplicates, and invalid results without network calls.
- **`ai_call_logs` Provenance:** Every extraction invocation writes one row to `ai_call_logs` (`batch_id`, `operation="extract_lab_records"`, `provider`, `model`, `prompt_version`, `input_sha256`, `input_tokens`, `output_tokens`, `latency_ms`, `status="success"|"error"`, `error_code`) — **never storing raw prompts, responses, or PII**.

---

## 3. Deterministic Rule-Based Validation & Duplicate Fingerprint Contract

Implemented in `backend/app/services/validation.py` (reusable both during Week 4 extraction and Week 5 inline edits). **Strict rule: flag uncertainties in `validation_issues`; never silently auto-fix or drop rows.**

### Locked `validation_issues` Catalog

| `issue_code` | `severity` | Trigger Condition |
|---|---|---|
| `missing_required_field` | `error` | Any core field (`specimen`, `organism`, `antibiotic`, `result`, `specimen_date`) is missing/blank |
| `unknown_facility` | `warning` | Extracted facility text does not match the batch's active facility or any active facility in `facilities` |
| `unmapped_specimen` | `error` | `specimen_raw` is present but does not match an active `specimens` code/name/alias |
| `unmapped_organism` | `error` | `organism_raw` is present but does not match an active `organisms` code/name/alias |
| `unmapped_antibiotic` | `error` | `antibiotic_raw` is present but does not match an active `antibiotics` code/name/alias |
| `invalid_result` | `error` | Raw susceptibility result is present and not in `{"S", "I", "R"}` (stores `LabRecord.result = None` to satisfy DB check constraint and flags the raw non-PII token in message) |
| `invalid_date` | `error` | `specimen_date` string cannot be parsed into a valid calendar date |
| `date_out_of_range` | `warning` | Parsed `specimen_date` is in the future (`> today`) or older than `730` days (`2` years) |
| `low_confidence` | `warning` | Any core or optional field has `field_confidences[field] < settings.extraction_confidence_threshold` (default `0.75`) |
| `invalid_optional_field` | `warning` | Extracted `patient_setting` (outside `inpatient`/`outpatient`) or `sex` (outside `M`/`F`/`U`) is invalid |
| `duplicate_record` | `warning` | `duplicate_fingerprint` matches an earlier row in the same batch or an existing `LabRecord` in any non-rejected batch; sets `LabRecord.is_duplicate = True` |
| `empty_extraction` | `error` | Batch-level issue (`lab_record_id = None`) when extraction succeeds with `0` records |

### Deterministic Duplicate Fingerprint
Computed whenever all 5 fields are resolved (`facility_id`, `lab_number_hash`, `organism_code`, `antibiotic_code`, `specimen_date`):

```text
duplicate_fingerprint = SHA-256(
    f"{facility_id}:{lab_number_hash}:{organism_code}:{antibiotic_code}:{specimen_date.isoformat()}"
).hexdigest()
```

If any of the 5 fields is `None`, `duplicate_fingerprint` remains `None` (no false duplicate collisions on incomplete rows).

---

## 4. Pipeline Extension & Batch State Machine (Zero DB Migration)

`uploads.process_batch(batch_id)` extends Week 3 seamlessly:

| Starting State | Action | Resulting State |
|---|---|---|
| `upload_state="completed"`, `status="uploaded"` | Parse + OCR + Scrub (Week 3) -> immediately continue to Extraction + Validation | `status="needs_review"` (`is_approved_for_dashboard=False`) |
| `upload_state="completed"`, `status="scrubbed"` | Resume directly at Extraction (`status="extracting"`) -> Validate -> persist `lab_records` & `validation_issues` | `status="needs_review"` (`is_approved_for_dashboard=False`) |
| Extraction or validation fails unrecoverably | Record sanitized `error_code` / `error_message` in `scrub_report_json`, log `ai_call_logs` (`status="error"`) and `batch.extraction_failed` | `upload_state="failed"` *(supports existing Retry Processing flow)* |
| `status IN ('needs_review', 'approved', 'rejected')` | Idempotency guard | No-op (returns current status) |

**HITL Invariant:** Week 4 code must **never** set `UploadBatch.status = "approved"` or `LabRecord.is_approved_for_dashboard = True`.

---

## 5. Week 4 API Additions, RBAC & Audit Actions

All routes follow Week 2/3 explicit-allowlist `RoleChecker` rules (zero implicit `admin` bypass) and standard `PaginatedResponse` envelopes.

| Method & Path | Allowed Roles | Facility Scoping | Response / Behavior |
|---|---|---|---|
| `GET /api/v1/vocabularies/organisms` *(new)* | All authenticated roles (`lab_tech`, `lab_supervisor`, `facility_manager`, `cmoh`, `city_health_staff`, `clinician`, `admin`, `evaluator`) | Global read-only | Paginated active WHONET organisms (`search` on code, display name, aliases) |
| `GET /api/v1/vocabularies/antibiotics` *(new)* | Same as above | Global read-only | Paginated active WHONET antibiotics (`search` on code, display name, aliases) |
| `GET /api/v1/vocabularies/specimens` *(new)* | Same as above | Global read-only | Paginated active WHONET specimens (`search` on code, display name, aliases) |
| `GET /api/v1/uploads/batches` & `/{batch_id}` *(extended)* | `UPLOAD_BATCH_READER_ROLES` | Existing facility scoping | Adds optional `extraction_summary` (`record_count`, `open_issue_count`, `error_issue_count`, `warning_issue_count`, `duplicate_count`) |
| `GET /api/v1/uploads/batches/{batch_id}/records` *(new)* | `UPLOAD_BATCH_READER_ROLES` | Existing facility scoping (`403` cross-facility, `404` missing) | Paginated `LabRecordResponse` items (`row_index`, resolved WHONET codes, raw strings, `result`, `specimen_date`, optional demographics, `field_confidences_json`, `source_snippet`, `is_duplicate`, `is_approved_for_dashboard`, nested `validation_issues`) — zero raw PII |
| `GET /api/v1/eval-runs` *(new)* | `admin`, `evaluator`, `cmoh` | Global read-only | Paginated `EvalRunResponse` list ordered by `created_at DESC` |

### New Audit Log Actions (`backend/app/services/audit.py`)
- `batch.extracted` — metadata: `provider`, `model`, `prompt_version`, `record_count`, `issue_count`, `duplicate_count`, `duration_ms`
- `batch.extraction_failed` — metadata: `error_code`, `provider`, `model` (sanitized; zero raw text)
- `eval.run_recorded` — metadata: `run_name`, `llm_provider`, `llm_model`, `total_records`, `pii_leak_count`

---

## 6. Automated Evaluation Script (`backend/scripts/run_extraction_eval.py`) & Config

- Evaluates all **7 synthetic reports** against `fixtures/synthetic/ground_truth.json`, computing:
  - Per-field accuracy (`0.0`–`1.0`) for `facility`, `specimen`, `organism`, `antibiotic`, `result`, `specimen_date`, `age_group`, `sex`, `patient_setting`
  - `duplicate_detection_rate` (recall/precision on planted duplicates such as `SYN-RUA-2026-201`)
  - `pii_leak_count` (must be `0` across all 42 `planted_pii` values in extracted fields, snippets, and validation messages)
- Supports `--save-to-db`, `--run-name`, `--json`, and `--fail-on-pii-leak`.
- **New Optional Setting (`backend/app/core/config.py` & `.env.example`):**
  - `EXTRACTION_CONFIDENCE_THRESHOLD=0.75`
