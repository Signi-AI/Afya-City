---
name: afyacity-amr-surveillance-and-alerts
description: >-
  Guides AfyaCity AI's clinical AMR surveillance domain: report_type registry,
  WHONET vocabularies, rule-based validation flags, strict HITL supervisor
  approval gating, deterministic Wilson CI rising-resistance alert engine, CMOH
  review and clinician email notifications, evaluation KPI metrics, and DHIS2
  mock adapter. Activate when working on Weeks 4-7 surveillance features.
---

# AfyaCity AMR Surveillance, HITL Approval & Statistical Alerts

## Overview

Encodes the clinical and epidemiological rules from `docs/decisions.md` and `docs/plan.md` so data integrity, human oversight, and statistical rigor remain intact across ingestion, validation, supervisor review, dashboard analytics, alerting, and reporting.

## Dependencies

- **`AGENTS.md`**: Non-negotiable HITL, WHONET, `report_type`, and AI scope boundaries.
- **`afyacity-pii-and-llm-safety`**: Produces de-identified structured `ExtractionResult` rows and drafts alert summaries.
- **`afyacity-auth-rbac-and-audit`**: Enforces supervisor/backup-approver and CMOH permissions and edit/audit logging.

## Quick Start

### Batch Status Machine

```text
uploaded -> parsing -> scrubbed -> extracting -> needs_review -> approved
                                                              -> rejected
```

Only `approved` batches ever enter dashboard metrics or statistical alert calculations.

## Workflow

### 1. `report_type` Registry & WHONET Vocabularies
- Route every upload, extractor, validator, and alert pipeline step through `ReportTypeRegistry` (`backend/app/services/report_types.py`). Only `amr_culture` is enabled in the pilot (`cholera_outbreak` remains disabled).
- Seed controlled dictionaries from `fixtures/whonet/` (Week 4 seed data) into `organisms`, `antibiotics`, and `specimens` tables (including common lab abbreviations and Swahili aliases in alias JSON).
- Restrict extracted `lab_records` strictly to:
  - **Core fields**: `facility_id`, `specimen_code`, `organism_code`, `antibiotic_code`, `result` (`"S"` | `"I"` | `"R"`), `specimen_date`
  - **Optional fields**: `age_group`, `sex`, `patient_setting` (`"inpatient"` | `"outpatient"`).

### 2. Rule-Based Validation (Flag Never Auto-Fix)
Run deterministic validators after extraction and after every inline edit (`lab_tech`, `lab_supervisor`, or backup approver), persisting issues to `validation_issues`:
- Unknown or inactive `facility_id`
- Unmapped `organism`, `antibiotic`, or `specimen` code
- Invalid susceptibility result (not in `{"S", "I", "R"}`)
- Out-of-range or future `specimen_date`
- Missing required core field or low per-field confidence below configured threshold
- Duplicate record matching existing `duplicate_fingerprint` (`facility_id + lab_number_hash + organism_code + antibiotic_code + specimen_date`).

Never silently overwrite, guess, or drop flagged rows.

### 3. Strict Human-in-the-Loop (HITL) Dashboard Gate
- Batch approval sets `status = "approved"`, `approved_by`, `approved_at`, `raw_delete_after = approved_at + timedelta(days=settings.raw_file_retention_days)`, and marks batch records `is_approved_for_dashboard = True`.
- Every dashboard query, map aggregation, reporting-rate calculation, and alert detector **must** share a single reusable approved-record filter (`LabRecord.is_approved_for_dashboard.is_(True)` joined with `UploadBatch.status == "approved"`).
- Rejected or `needs_review` batches must return zero rows in dashboard and alert queries.

### 4. Deterministic Statistical Alert Engine
- Implement behind a pluggable `AlertDetector` interface so methods can evolve without rewriting callers.
- Default detector rules (`docs/decisions.md`):
  1. Compare rolling **4-week** resistance rate (`R / (S + I + R)`) against the **preceding non-overlapping 12-week baseline** per `(facility_id, organism_code, antibiotic_code)` so a spike never dilutes its own baseline.
  2. Enforce minimum sample floor **`n = S + I + R >= 10` isolates** in the evaluation window (and check non-zero/sufficient baseline denominators) to prevent division-by-zero errors and low-volume health-centre noise from firing false alerts.
  3. Compute **Wilson confidence intervals** to flag statistically meaningful rises rather than raw percentage jumps.
  4. Raise a **city-level alert** when **2 or more facilities** show rising resistance for the same `(organism_code, antibiotic_code)` pair.
  5. Operate cleanly in **baseline-collection mode** without crashing or firing noisy alerts when fewer than 12 historical weeks exist.
- Never allow the LLM to trigger alerts. Once a statistical alert is created, invoke `LLMProvider.draft_alert_summary(...)` to generate a plain-language draft for CMOH review.

### 5. CMOH Alert Review, Clinician Email & Pilot Metrics
- CMOH review form records:
  - `classification`: `"useful"` | `"false_alarm"`
  - `action_taken`: `"prescribing_review"` | `"infection_control"` | `"none"` | `"other"`
  - `review_note`: free text.
- On dispatch, create in-app notifications and send SMTP emails to clinicians (no SMS or WhatsApp in this phase). Escape all dynamic fields with `html.escape(...)` before interpolating into HTML email templates (pattern from `signia_backend`).
- Expose evaluation metrics aligned with `docs/agent.md` thresholds:
  - Report-to-dashboard turnaround time (`approved_at - created_at`, target `<= 48 hours`)
  - Weekly pilot facility reporting rate (target `>= 80%` across the 6 pilot facilities)
  - Field-level extraction accuracy and duplicate detection rate from `eval_runs`
  - Alert counts and `useful` vs `false_alarm` ratio.

### 6. DHIS2 Adapter Boundary (Mock Only in Pilot)
- Define a narrow `DHIS2Adapter` interface (`pull_master_facility_list`, `push_weekly_indicators`) with a `MockDHIS2Adapter` reading the static 19-facility CSV and logging exports to `dhis2_sync_logs`.
- Do not build live DHIS2 network calls until credentials and permissions are granted.

## Common Mistakes

1. **Querying `lab_records` directly on the dashboard without filtering `approved` status**: Leaks unreviewed AI extractions into clinical charts.
2. **Firing alerts when `n < 10`**: Low-volume health centres with 2/3 resistant isolates would flood the CMOH with false alarms.
3. **Auto-correcting uncertain organism/antibiotic strings**: Always flag for lab supervisor review beside the exact `source_snippet`.
4. **Interpolating unescaped strings into clinician HTML emails**: Always apply `html.escape(...)` to alert notes, facility names, and summary text.
5. **Building `resident_messages` UI or cholera ingestion logic**: Explicitly out of scope for the 2-month build.

## Verification

```powershell
docker compose exec -e LLM_PROVIDER=mock backend pytest -q tests/test_validation* tests/test_review* tests/test_alerts* tests/test_dashboard*
```

On a Windows host `.venv`, run `$env:LLM_PROVIDER="mock"; pytest -q tests/test_validation* tests/test_review* tests/test_alerts* tests/test_dashboard*` from `backend/`.
