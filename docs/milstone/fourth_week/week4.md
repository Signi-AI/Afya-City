# Week 4 Milestone: Extraction & Validation

> **Schedule Update (1-Week Exam Extension):**
> - **Friday 1 January 2027:** New Year's Day Holiday (Off)
> - **Monday 4 January – Sunday 10 January 2027:** **Exam Break — No build work scheduled** (timeline extended by 1 week; target pilot delivery shifts from ~12 Feb to **~19 February 2027**)
> - **Active Week 4 Dates:** **Monday 11 January 2027 – Sunday 17 January 2027** *(Full 5-day sprint Mon 11 – Fri 15 Jan + optional weekend buffer)*
>
> **Sources of Truth:** [../../decisions.md](../../decisions.md) · [../../plan.md](../../plan.md) · [./week4_contracts.md](./week4_contracts.md)  
> **Previous Milestone:** [../third_week/week3_summary.md](../third_week/week3_summary.md) *(Completed & merged to `dev` through PR `#50` / `67175e1`)*  
> **Done When:** Every scrubbed synthetic batch flows automatically through `scrubbed -> extracting -> needs_review` (strictly keeping `is_approved_for_dashboard = False`), produces WHONET-mapped `lab_records` with per-field confidence and exact `source_snippet`, records deterministic rule-based `validation_issues` (including planted duplicates and invalid results without auto-fixing), logs every LLM call to `ai_call_logs`, and an automated evaluation script reports field-level accuracy and duplicate-detection metrics into `eval_runs`.

---

## 1. Plain-English Overview (What We Are Building This Week)

In Week 3, every uploaded lab report (CSV, Excel, Word, digital/scanned PDF, PNG, and phone-camera JPEG) was decrypted in memory on our server, parsed or OCR'd locally, hashed with `PII_HASH_SALT` (`[LAB_HASH:<sha256>]`), and scrubbed of English/Swahili PII, stopping cleanly at `status = "scrubbed"`.

In Week 4, we bring the **AI extraction, WHONET standardization, and deterministic rule-based validation** layer to life — strictly behind our text-only privacy boundary and human-in-the-loop (HITL) gate:

```text
De-Identified Text (upload_batches.scrubbed_text, status = "scrubbed")
  -> Verify text-only safety guard (assert_text_only_payload)
  -> Transition batch status -> "extracting"
  -> Swappable LLMProvider.extract_lab_records() (MockProvider in CI/offline; OpenAIProvider / GPT-6 live)
       • Returns core fields (facility, specimen, organism, antibiotic, result, specimen_date)
       • Optional fields (age_group, sex, patient_setting)
       • Salted lab_number_hash (validated against [LAB_HASH:...] in scrubbed_text)
       • Per-field confidence scores (0.0–1.0) + exact de-identified source_snippet
  -> Log provenance to ai_call_logs (provider, model, prompt_version, input_sha256, tokens, latency, status)
  -> Map organisms, antibiotics, and specimens against seeded WHONET vocabularies (EN/SW aliases)
  -> Run Deterministic Rule-Based Validator (flag uncertainties in validation_issues — NEVER auto-fix)
       • Unknown/inactive facility, unmapped WHONET codes, invalid S/I/R result, out-of-range dates,
         missing core fields, low confidence, and duplicate_fingerprint matches
  -> Persist lab_records (is_approved_for_dashboard = False) & validation_issues
  -> Transition batch status -> "needs_review" (ready for Week 5 supervisor HITL approval)
```

### Why This Matters
- **Zero Database Migration Needed:** All Week 4 tables (`organisms`, `antibiotics`, `specimens`, `lab_records`, `validation_issues`, `ai_call_logs`, `eval_runs`) are already migrated in PostgreSQL (`0001_initial_schema.py`).
- **Flag, Never Guess (Clinical Safety):** Unmapped organisms, invalid results (like `result = "X"` in `en_culture_slips.docx`), future dates, or low-confidence OCR values are surfaced explicitly in `validation_issues` beside their `source_snippet` — never silently corrected.
- **Strict HITL Boundary Preserved:** Extracted records stay `is_approved_for_dashboard = False` until a lab supervisor or assigned backup approver approves the batch in Week 5.
- **Offline CI + Live GPT-6 Readiness:** `MockProvider` handles deterministic offline extraction for CI and local dev, while `OpenAIProvider` switches on cleanly via `LLM_PROVIDER=openai` and `LLM_MODEL` once Alfred supplies the live key.

---

## 2. Sprint Plan & Schedule (7 Issues, Mon 11 Jan – Fri 15 Jan 2027)

| Dates | Issues Scheduled | Focus | End-of-Day Goal |
|---|---|---|---|
| **Mon 4 Jan – Sun 10 Jan *(Exam Break)*** | — | **Exam Break — Off (No build work)** | Focus on exams; confirm OpenAI API key + exact live `LLM_MODEL` string with Alfred ahead of Mon 11 Jan |
| **Day 1 — Mon 11 Jan** | **Issue 1** (`W4-1`) & **Issue 2** (`W4-2`) | Merge Week 4 milestone & contracts; seed WHONET vocabularies (`organisms`, `antibiotics`, `specimens`) + read-only lookup APIs | Controlled WHONET vocabularies (with EN/SW aliases) seeded & queryable |
| **Day 2 — Tue 12 Jan** | **Issue 3** (`W4-3`) | Structured `amr_culture` extraction (`lab_number_hash` + `OpenAIProvider` + deterministic `MockProvider`) & `ai_call_logs` provenance service | Both `MockProvider` and `OpenAIProvider` return validated structured rows with provenance logging |
| **Day 3 — Wed 13 Jan** | **Issue 4** (`W4-4`) | Deterministic rule-based validator (`validation_issues`) & SHA-256 `duplicate_fingerprint` engine | Every clinical, vocabulary, date, confidence, and duplicate rule flags cleanly without auto-fixing |
| **Day 4 — Thu 14 Jan** | **Issue 5** (`W4-5`) | Extend Celery `uploads.process_batch` (`scrubbed -> extracting -> needs_review`), batch records/issues read APIs, audit hooks & OpenAPI/TS sync | End-to-end backend pipeline runs `uploaded -> parsing -> scrubbed -> extracting -> needs_review` |
| **Day 5 — Fri 15 Jan** | **Issue 6** (`W4-6`) & **Issue 7** (`W4-7`) | Field-level accuracy & duplicate eval script (`eval_runs`), frontend `/upload` extraction status & validation count summary, full-stack E2E sign-off & `week4_summary.md` | All 7 issues merged to `dev`, CI green, Week 4 signed off ready for Week 5 Review UI |
| **Sat 16 – Sun 17 Jan *(Optional Buffer)*** | — | Optional light verification / live `OpenAIProvider` eval run if key arrives mid-week | Ready to start Week 5 (Review & Approval) on Mon 18 Jan 2027 |

---

## 3. The 7 Week 4 Issues (Day by Day)

### Pre-Sprint / Day 1 — Monday 11 January 2027

#### Issue 1 (`W4-1` / `BE-W4-0`): Lock Week 4 Milestone Plan & Technical Contracts
- **Owner:** Backend & Frontend Lead
- **Branch:** `chore/w4-milestone-contracts` (targeting `dev`)
- **Goal:** Give the team a clear Week 4 blueprint (incorporating the 1-week exam extension) and lock WHONET seed schemas, extraction/provenance contracts, validation `issue_code` catalog, duplicate fingerprint formula, and read APIs before implementation.
- **Deliverables:**
  - Create this milestone plan (`docs/milstone/fourth_week/week4.md`) and technical contracts (`docs/milstone/fourth_week/week4_contracts.md`).
  - Update `AGENTS.md` and `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md` to reflect Week 3 PR `#50` merged on `dev` and the 1-week exam schedule extension.
- **Done When:** Contracts are merged to `dev` and CI stays green.

#### Issue 2 (`W4-2` / `BE-W4-1`): Seed WHONET Controlled Vocabularies & Read-Only Lookup APIs
- **Owner:** Backend Engineer
- **Dependencies:** Issue 1
- **Branch:** `feat/w4-be-whonet-vocabularies`
- **Goal:** Populate `organisms`, `antibiotics`, and `specimens` with clean WHONET codes, standard microbiology abbreviations, and Swahili synonyms, and expose read-only vocabulary endpoints for validation and Week 5 review dropdowns.
- **Deliverables:**
  - Add curated seed files under `fixtures/whonet/`: `organisms.json`, `antibiotics.json`, and `specimens.json` (covering all pilot & synthetic pathogens/antibiotics/specimens including Swahili terms `Mkojo`, `Damu`, `Kidonda`, `Makohozi`, plus common clinical abbreviations like `E. coli`, `K. pneumoniae`, `S. aureus`, `CIP`, `CRO`, `AMX`, `MEM`, `GEN`, `VAN`, `FOX`, `NIT`, `CLI`, `AMK`, `ERY`).
  - Add idempotent seed script `backend/scripts/seed_whonet.py` (upsert by `whonet_code`, safe to re-run, never drops existing rows).
  - Add vocabulary resolution helper `backend/app/services/vocabularies.py` (exact `whonet_code`, `display_name`, and normalized `aliases_json` matching — never fuzzy-guessing) and read-only endpoints `GET /api/v1/vocabularies/{organisms,antibiotics,specimens}` (with `search` and pagination).
  - Regenerate `backend/openapi.json` and `frontend/src/api/schema.d.ts`; add unit & API tests (`backend/tests/test_vocabularies.py`).
- **Done When:** Running `seed_whonet.py` twice is idempotent, all synthetic & common clinical EN/SW terms resolve to canonical WHONET codes, and lookup APIs pass RBAC & OpenAPI drift checks.

---

### Day 2 — Tuesday 12 January 2027

#### Issue 3 (`W4-3` / `BE-W4-2`): Structured AMR Extraction (`lab_number_hash`, `OpenAIProvider`, `MockProvider`) & `ai_call_logs` Provenance
- **Owner:** Backend Engineer
- **Dependencies:** Issue 1, Issue 2
- **Branch:** `feat/w4-be-llm-extraction`
- **Goal:** Make structured AMR extraction accurate, deterministic in offline CI, safe against hash hallucination, and 100% logged in `ai_call_logs`.
- **Deliverables:**
  - Extend `ExtractedLabRecord` in `backend/app/schemas/llm.py` with optional `lab_number_hash: str | None = None` (validated 64-char lowercase hex; normalized if `[LAB_HASH:<64-hex>]` is returned).
  - Update `OpenAIProvider` prompt (`EXTRACTION_PROMPT_VERSION = "amr_extract_v2"`) to extract `[LAB_HASH:...]` into `lab_number_hash`, preserve raw values when unmapped/invalid (e.g., `result="X"`), and output strict `field_confidences` + exact `source_snippet`.
  - Upgrade `MockProvider.extract_lab_records()` to deterministically parse structured scrubbed text (rows/key-value blocks from CSV/XLSX/DOCX/PDF/OCR outputs) into realistic `ExtractedLabRecord` lists with `lab_number_hash` and `source_snippet`, strictly behind `assert_text_only_payload()` and zero network calls.
  - Create `backend/app/services/extraction.py` with:
    - Hash grounding check: only accept `lab_number_hash` values present as `[LAB_HASH:<hash>]` in `scrubbed_text` (or recover from `source_snippet`); discard any ungrounded/hallucinated hash.
    - `record_ai_call_log()` persisting every LLM invocation (both `success` and `error` / `timeout` / `schema_validation_error`) into `ai_call_logs` without storing raw prompts or PII.
  - Unit tests (`backend/tests/test_extraction.py`) covering `MockProvider` on all 7 scrubbed synthetic reports, mocked `OpenAIProvider` HTTP responses, error logging to `ai_call_logs`, and hash grounding.
- **Done When:** Both `MockProvider` and `OpenAIProvider` pass schema/text-only/grounding tests and log every call cleanly to `ai_call_logs`.

---

### Day 3 — Wednesday 13 January 2027

#### Issue 4 (`W4-4` / `BE-W4-3`): Deterministic Rule-Based Validator & Duplicate Fingerprinting
- **Owner:** Backend Engineer
- **Dependencies:** Issue 2, Issue 3
- **Branch:** `feat/w4-be-validation-rules`
- **Goal:** Deterministically map extracted records to WHONET vocabularies and flag every clinical, vocabulary, date, confidence, or duplicate issue into `validation_issues` without ever silently auto-fixing.
- **Deliverables:**
  - Create `backend/app/services/validation.py` implementing:
    - Facility resolution (batch facility fallback + flag if extracted facility string conflicts or is unknown/inactive).
    - WHONET resolution for `specimen`, `organism`, and `antibiotic` (populating `*_id`, `*_code`, and preserving `*_raw`; flagging `unmapped_organism`, `unmapped_antibiotic`, `unmapped_specimen` if unresolved).
    - Core-field & format checks: `missing_required_field`, `invalid_result` (anything outside `S`/`I`/`R` — preserves `result=None` and logs raw value in sanitized message), `invalid_date`, `date_out_of_range` (future date or > 2 years old), `low_confidence` (below `settings.extraction_confidence_threshold`, default `0.75`), and `invalid_patient_setting` / `invalid_sex` (warning).
    - Deterministic duplicate detection: compute `duplicate_fingerprint = SHA-256(f"{facility_id}:{lab_number_hash}:{organism_code}:{antibiotic_code}:{specimen_date.isoformat()}")` when all 5 components exist; flag both in-batch duplicates (e.g., `SYN-RUA-2026-201` in `en_culture_slips.docx`) and cross-batch duplicates (against existing non-rejected batches) with `issue_code = "duplicate_record"` and `LabRecord.is_duplicate = True`.
    - Reusable `revalidate_batch_records(db, batch)` helper designed for reuse by Week 5 inline row edits.
  - Add configurable `EXTRACTION_CONFIDENCE_THRESHOLD=0.75` to `backend/app/core/config.py` and `.env.example`.
  - Unit & DB tests (`backend/tests/test_validation.py`) covering every `issue_code`, non-auto-fix preservation, in-batch and cross-batch duplicates, and `is_approved_for_dashboard == False`.
- **Done When:** Every validation rule and duplicate edge case is proven with automated tests and zero flagged values are silently modified.

---

### Day 4 — Thursday 14 January 2027

#### Issue 5 (`W4-5` / `BE-W4-4`): Wire Celery Extraction Pipeline, Batch Records/Issues Read APIs & OpenAPI Sync
- **Owner:** Backend Engineer
- **Dependencies:** Issue 2, Issue 3, Issue 4
- **Branch:** `feat/w4-be-extraction-pipeline`
- **Goal:** Connect Week 3's `scrubbed` stage directly into extraction & validation inside `uploads.process_batch(batch_id)` and expose safe, role-scoped read APIs for extracted records and validation counts.
- **Deliverables:**
  - Extend `backend/app/services/ingestion_pipeline.py` so `process_upload_batch(db, batch_id)`:
    - Runs `uploaded -> parsing -> scrubbed` (Week 3) and immediately continues `scrubbed -> extracting -> needs_review` (also resuming cleanly if a batch is already `scrubbed`).
    - Calls `ReportTypeRegistry` (`amr_culture`), runs `LLMProvider.extract_lab_records()` via `assert_text_only_payload()`, logs to `ai_call_logs`, persists `lab_records` (`is_approved_for_dashboard = False`), runs `validate_and_persist_batch_records()`, logs sanitized `batch.extracted` (or `batch.extraction_failed` on failure), and commits `status = "needs_review"`.
    - Keeps reprocessing idempotent: reprocessing a failed extraction batch clears any partial unapproved `lab_records`/`validation_issues` before re-running (never touches `approved` or `rejected` batches).
  - Add read-only APIs under `/api/v1/uploads/batches/{batch_id}`:
    - Extend `UploadBatchResponse` / `UploadBatchDetailResponse` with lightweight `extraction_summary` (`record_count`, `open_issue_count`, `error_issue_count`, `warning_issue_count`, `duplicate_count`).
    - Add `GET /api/v1/uploads/batches/{batch_id}/records` (paginated, role/facility-scoped, returning `LabRecord` + nested `validation_issues` + `source_snippet`, zero raw PII).
  - Regenerate `backend/openapi.json` and `frontend/src/api/schema.d.ts`.
  - Integration tests (`backend/tests/test_extraction_pipeline.py`) covering full `uploaded -> needs_review` transitions, idempotency, failure & reprocess recovery, RBAC scoping, `ai_call_logs`, `audit_logs`, and strict `is_approved_for_dashboard == False`.
- **Done When:** Completing an upload automatically reaches `needs_review` with populated `lab_records`, `validation_issues`, and `ai_call_logs`, and OpenAPI exports with zero drift.

---

### Day 5 — Friday 15 January 2027

#### Issue 6 (`W4-6` / `BE-W4-5`): Automated Field-Level Accuracy & Duplicate Evaluation Script (`eval_runs`)
- **Owner:** Backend Engineer
- **Dependencies:** Issue 5
- **Branch:** `feat/w4-be-extraction-eval`
- **Goal:** Provide a repeatable quantitative benchmark measuring per-field extraction accuracy, flag/duplicate detection, and zero PII leakage against `fixtures/synthetic/ground_truth.json`, persisted into `eval_runs`.
- **Deliverables:**
  - Create `backend/scripts/run_extraction_eval.py`:
    - Runs all **7 synthetic reports** end-to-end (`parse_document -> scrub_document -> assert_text_only_payload -> extract_lab_records -> validate`) using configured `LLM_PROVIDER` (`mock` in CI/default; `openai` when enabled).
    - Computes per-field exact accuracy (`facility`, `specimen`, `organism`, `antibiotic`, `result`, `specimen_date`, `age_group`, `sex`, `patient_setting`), `duplicate_detection_rate`, `invalid_result` flag recall, and `pii_leak_count` (must be `0` against all 42 `planted_pii` values).
    - Optionally persists results to `eval_runs` (`--save-to-db`) and supports `--json` and `--fail-on-pii-leak`.
  - Add read-only `GET /api/v1/eval-runs` (`admin`, `evaluator`, `cmoh` — paginated list for Week 7 `/metrics` readiness) and sync OpenAPI/TS types.
  - Add tests (`backend/tests/test_extraction_eval.py`) verifying offline `MockProvider` eval execution, `pii_leak_count == 0`, duplicate detection accuracy, `eval_runs` persistence, and RBAC on `GET /api/v1/eval-runs`.
- **Done When:** `run_extraction_eval.py` runs cleanly in Docker (`LLM_PROVIDER=mock`), reports field-level accuracy + `duplicate_detection_rate` + `pii_leak_count = 0`, and persists to `eval_runs`.

#### Issue 7 (`W4-7` / `FE-W4-1` & Week 4 Sign-Off): Frontend `/upload` Extraction Status & Validation Summary + Week 4 E2E Sign-Off
- **Owner:** Frontend Engineer (with Backend Engineer for final E2E sign-off)
- **Dependencies:** Issue 5, Issue 6
- **Branch:** `feat/w4-fe-extraction-status-signoff`
- **Goal:** Keep `/upload` polling smoothly through `Extracting -> Needs Review`, show extracted record and validation flag counts in the table & Privacy/Processing Summary modal, and complete Week 4 E2E sign-off.
- **Deliverables:**
  - Update `frontend/src/api/uploads.ts`, `frontend/src/pages/UploadPage.tsx`, and `frontend/src/components/uploads/BatchPrivacySummaryModal.tsx`:
    - Extend `isBatchActivelyProcessing()` so conditional `5s` polling continues through `scrubbed` and `extracting` and stops automatically once batches settle at `needs_review`, `approved`, `rejected`, or `failed`.
    - Display safe `extraction_summary` counts (`N records • M flags`) in `/upload` and inside `BatchPrivacySummaryModal` with zero raw PII and zero horizontal overflow on `360x640` mobile.
    - Keep `Extracting` and `Needs Review` filter chips clean and responsive.
  - Update `frontend/src/Upload.test.tsx` covering polling through `scrubbed -> extracting -> needs_review` (stopping at `needs_review`) and rendering extraction/flag counts.
  - Run full-stack Docker Compose E2E verification across all 6 formats (`360x640` mobile & `1280x800` desktop) confirming automatic progression to `Needs Review`, write `docs/milstone/fourth_week/week4_summary.md`, and update Week 4 checkmarks in `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md`.
- **Done When:** All backend/frontend/OpenAPI checks pass, live E2E reaches `Needs Review` cleanly across all 6 formats with zero PII leaks, and CI is green on `dev`.

---

## 4. Scope Guardrails (What Stays Out of Week 4)

To keep Week 4 focused and clean:
- **Do not build Week 5 Review & Approval UI/mutations yet:** Inline row editing (`lab_record_edit_logs`), batch approve/reject transitions, and backup-approver actions belong to **Week 5 (18–24 Jan 2027)**.
- **Keep `is_approved_for_dashboard = False` strictly enforced:** No Week 4 endpoint or worker task may ever mark a batch `approved` or flip `is_approved_for_dashboard = True`.
- **Never auto-fix clinical values:** Always preserve raw strings (`organism_raw`, `antibiotic_raw`, `specimen_raw`) and emit `validation_issues`.
- **Never send images, PDFs, or raw PII to OpenAI:** Keep `assert_text_only_payload()` enforced immediately before every outbound LLM call.
- **Never touch `main`:** Branch every issue from `dev` and merge into `dev` via PR with green CI.

---

## 5. External Inputs & Risks to Watch

| Item | Needed By | Owner | Impact & Fallback |
|---|---|---|---|
| **OpenAI API key + exact live `LLM_MODEL` string** | **Mon 11 Jan 2027 (Week 4 Day 1)** *(shifted from 4 Jan due to exam break)* | Alfred | Required to run live GPT-6 extraction & accuracy evaluation; **offline dev & CI remain unblocked** via `LLM_PROVIDER=mock`. |
| **Official Mbeya 19-facility CSV** *(carried from Week 2)* | ASAP | Alfred | **Unblocked** via `fixtures/facilities/mbeya_facilities_synthetic.csv` until official CSV arrives. |
| **3–5 anonymized real EN/SW sample lab reports** *(carried from Week 3)* | Recommended | Alfred | Helps tune extraction prompts and WHONET aliases on real Mbeya layouts; **unblocked** via the 7 synthetic reports. |
| **VPS SSH access, DNS, backup target, UAT booking** | **Mon 25 Jan 2027 (Week 6 Day 1)** *(shifted 1 week)* | Alfred | Flag early so Week 8 deployment & UAT stay on schedule. |

### Top Technical Risks & Mitigations
1. **LLM hallucinating a `lab_number_hash` or fabricating missing fields:** Mitigate by strictly grounding `lab_number_hash` against `[LAB_HASH:<64-hex>]` tokens present in `scrubbed_text` and flagging low-confidence or missing values instead of guessing.
2. **OCR typos on raster fixtures (`sw_phone_photo_slip.jpg`) causing unmapped WHONET codes:** Mitigate by seeding common EN/SW aliases and ensuring unmapped strings preserve `*_raw` and raise clean `unmapped_*` warnings for Week 5 supervisor review rather than crashing extraction.
3. **Duplicate extraction rows on Celery retry:** Mitigate with row-level lock (`with_for_update()`) on `upload_batches` and clearing unapproved partial records atomically before re-running extraction on a failed/reprocessed batch.

---

## 6. Week 4 Sign-Off Checklist (Target: Friday 15 Jan 2027)

All items must pass on `dev` before Week 4 sign-off:

- [ ] `docs/milstone/fourth_week/week4.md` and `week4_contracts.md` merged to `dev` *(Issue 1)*.
- [ ] WHONET `organisms`, `antibiotics`, and `specimens` (with EN/SW aliases) seed idempotently from `fixtures/whonet/` and read-only lookup APIs pass tests *(Issue 2)*.
- [ ] `OpenAIProvider` and deterministic `MockProvider` extract core + optional fields, grounded `lab_number_hash`, per-field confidence, and exact `source_snippet`, logging every call to `ai_call_logs` *(Issue 3)*.
- [ ] Deterministic rule-based validator flags unknown facilities, unmapped WHONET codes, invalid `S`/`I`/`R` results, out-of-range dates, missing/low-confidence fields, and SHA-256 `duplicate_fingerprint` matches without auto-fixing *(Issue 4)*.
- [ ] Celery `uploads.process_batch` runs `uploaded -> parsing -> scrubbed -> extracting -> needs_review` with `is_approved_for_dashboard = False`, and `/api/v1/uploads/batches/{batch_id}/records` + `extraction_summary` pass RBAC and OpenAPI sync checks *(Issue 5)*.
- [ ] Automated eval script (`backend/scripts/run_extraction_eval.py`) runs across all 7 synthetic reports, proves `pii_leak_count == 0`, reports per-field accuracy and `duplicate_detection_rate`, and persists to `eval_runs` *(Issue 6)*.
- [ ] Mobile-first `/upload` UI (`360x640`) polls through `Extracting -> Needs Review`, surfaces extraction & validation flag counts with zero raw PII and zero horizontal overflow, passes `oxlint`/`tsc`/Vitest/`vite build`, and live Docker E2E sign-off + `week4_summary.md` + `SKILL.md` updates are merged with green CI on `dev` *(Issue 7)*.
