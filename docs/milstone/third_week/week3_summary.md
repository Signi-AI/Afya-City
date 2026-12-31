# Week 3 Completion & Handover Summary: Parsing, Local OCR & PII Scrubbing

> **Dates:** Tuesday 29 December 2026 – Thursday 31 December 2026 *(Compressed 3-day sprint ahead of Friday 1 January 2027 New Year's Day Holiday)*  
> **Status:** Completed & Verified on `dev` (merged through PR `#49` `aee2ea5`; frontend status polling, Privacy Summary modal, retry action & sign-off in `feat/w3-fe-batch-status-signoff` / `#48`)  
> **Sources of Truth:** [../../decisions.md](../../decisions.md) · [../../plan.md](../../plan.md) · [./week3.md](./week3.md) · [./week3_contracts.md](./week3_contracts.md)

---

## 1. Executive Summary

Week 3 brought AfyaCity AI's **privacy-first server-side ingestion pipeline** to life end to end. Every supported lab report format — CSV, Excel (`.xlsx`/`.xls`), Word (`.docx`), digital PDF, scanned image-only PDF, PNG scan, and tilted/noisy phone-camera JPEG — is decrypted strictly in memory from its Fernet `.enc` file, parsed or run through local CPU-only Tesseract OCR (`eng+swa`), hashed with `PII_HASH_SALT` from environment config (`[LAB_HASH:<sha256>]`) *before* redaction, scrubbed across 3 EN/SW PII layers with a clinical/Mbeya allowlist, verified by `assert_text_only_payload()`, and persisted with a count-only `scrub_report_json`.

Automated tests prove **0 of 42 `planted_pii` values** survive across all 7 synthetic reports in `scrubbed_text`, `scrub_report_json`, `audit_logs`, or `MockProvider` input. The Linux Docker isolated peak RSS benchmark measured **`245.30 MB`** (`2.99%` of our `8192 MB` VPS RAM; PR `#49` baseline `246.18 MB` / `3.01%`), leaving nearly `7.95 GB` of headroom on the `4 vCPU / 8 GB RAM` CPU-only VPS. On the frontend, `/upload` now conditionally polls active batches every `5s` (auto-stopping once settled), displays a mobile-friendly count-only **Processing & Privacy Summary** modal, and supports one-tap **Retry Processing** for failed batches across both `360x640` mobile and `1280x800` desktop viewports with zero horizontal overflow.

---

## 2. Completed Deliverables & Git / PR Provenance

| Issue / Task | Scope | Merged Commit / PR | Key Files Delivered |
|---|---|---|---|
| `#37` (`W3-1` / `BE-W3-0`) | Lock Week 3 milestone plan, technical contracts (`OCREngine`, `[LAB_HASH:<sha256>]`, `scrub_report_json`, zero-migration state machine, detail/reprocess APIs) & roadmap sync | PR #39 (`5fe3580`) | `docs/milstone/third_week/{week3,week3_contracts}.md`, `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md` |
| `#38` (`W3-2` / `BE-W3-1`) | Runtime parsing/OCR deps, Tesseract `eng+swa` in Docker & CI, `ParsedDocument` & structured parsers (`.csv`, `.xlsx`, `.xls`, `.docx`, digital `.pdf`) + unit tests | PR #40 (`5401e91`) | `backend/requirements.txt`, `backend/Dockerfile`, `.github/workflows/ci.yml`, `.env.example`, `backend/app/core/config.py`, `backend/app/services/parsing/{base,csv_parser,excel_parser,docx_parser,pdf_parser,__init__}.py`, `backend/tests/test_parsers.py` |
| `#41` (`W3-3` / `BE-W3-2`) | Local CPU OCR (`OCREngine` protocol, `TesseractOCREngine` with OpenMP thread cap, Pillow EXIF/grayscale/autocontrast preprocessing, `pypdfium2` scanned-PDF fallback, page/pixel safety caps) | PR #44 (`d99ad82`) | `backend/app/services/parsing/{ocr,pdf_parser,__init__}.py`, `backend/tests/test_ocr.py` |
| `#42` (`W3-4` / `BE-W3-3`) | Salted SHA-256 lab-ID hashing (`PII_HASH_SALT`), 3-layer EN/SW PII scrubber with clinical/facility allowlist, count-only `scrub_report_json`, and `assert_text_only_payload()` guard | PR #45 (`5f0bb1a`) | `backend/app/services/pii/{hashing,patterns,scrubber,__init__}.py`, `backend/tests/test_pii_scrubber.py` |
| `#43` (`W3-5` / `BE-W3-4`) | Celery `uploads.process_batch` ingestion pipeline (`uploaded -> parsing -> scrubbed` / `failed`, in-memory decryption, sanitized audit hooks), `GET /api/v1/uploads/batches/{batch_id}`, `POST /api/v1/uploads/batches/{batch_id}/reprocess`, `scrub_summary`, OpenAPI & TS sync | PR #46 (`ca3ed78`) | `backend/app/services/{ingestion_pipeline,uploads,audit}.py`, `backend/app/worker/tasks.py`, `backend/app/api/v1/uploads.py`, `backend/app/schemas/uploads.py`, `backend/openapi.json`, `frontend/src/api/schema.d.ts`, `backend/tests/test_ingestion_pipeline.py` |
| `#47` (`W3-6` / `BE-W3-5`) | Automated zero-PII-leakage proof suite across all 7 synthetic reports (`42` `planted_pii` values, duplicate hash linkage, clinical preservation, `MockProvider` input check) + repeatable VPS RAM benchmark script | PR #49 (`aee2ea5`) | `backend/tests/test_pii_zero_leakage.py`, `backend/scripts/benchmark_parsing_ram.py` |
| `#48` (`W3-7` / `FE-W3-1`) | Conditional `5s` status polling (auto-stop when settled), count-only **Processing & Privacy Summary** modal (`BatchPrivacySummaryModal`), **Retry Processing** action (`202 Accepted`), Vitest coverage, live Docker E2E across all 6 formats (`360x640` & `1280x800`), Week 3 summary & roadmap sign-off | `feat/w3-fe-batch-status-signoff` (`#48`) | `frontend/src/api/uploads.ts`, `frontend/src/pages/UploadPage.tsx`, `frontend/src/components/ui/Modal.tsx`, `frontend/src/components/uploads/BatchPrivacySummaryModal.tsx`, `frontend/src/index.css`, `frontend/src/Upload.test.tsx`, `docs/milstone/third_week/{week3,week3_summary}.md`, `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md` |

---

## 3. End-to-End Verification & Benchmark Results

| Check | Result |
|---|---|
| Backend lint & automated test suite (Docker Python 3.12, `LLM_PROVIDER=mock`) | `ruff check .` passed (`All checks passed!`); `203 passed` (`pytest -q`), including `test_parsers.py`, `test_ocr.py`, `test_pii_scrubber.py`, `test_ingestion_pipeline.py`, and `test_pii_zero_leakage.py` |
| Zero-PII-leakage proof (all 7 synthetic reports, 6 formats) | **0 of 42 `planted_pii` values** survive in `upload_batches.scrubbed_text`, `upload_batches.scrub_report_json`, `audit_logs.metadata_json`, or `MockProvider.extract_lab_records()` input; duplicate lab ID `SYN-RUA-2026-201` produces identical `[LAB_HASH:<sha256>]` tokens twice; all outputs pass `assert_text_only_payload()` |
| Linux Docker isolated VPS RAM benchmark (`benchmark_parsing_ram.py --mode isolated`) | Overall peak RSS (Python worker + Tesseract OCR child): **`245.30 MB`** (`2.99%` of `8192 MB` VPS RAM; `7946.70 MB` headroom; PR `#49` baseline `246.18 MB` / `3.01%`); `PASS` against `--max-peak-mb=1024.0 MB`; summed parse+scrub time `3492.4 ms` across all 7 files |
| Frontend lint, types, unit tests & production build (Docker Node 22) | `oxlint` `0 warnings, 0 errors`; `tsc --noEmit` & `tsc -b --noEmit` exit `0`; `42 passed` across 4 Vitest files (`21` in `Upload.test.tsx`); `vite build` clean |
| OpenAPI-to-TS sync (`export_openapi.py` + `npm run gen:api`) | Exit `0` — zero drift on `backend/openapi.json` and `frontend/src/api/schema.d.ts` |
| Live Docker Compose + Headless Chrome E2E (`360x640` mobile & `1280x800` desktop) | Logged in as facility-scoped `lab_tech`, uploaded all 7 synthetic reports across all 6 formats (`en_weekly_table.csv`, `sw_weekly_table.xlsx`, `en_culture_slips.docx`, `en_digital_report.pdf`, `sw_scanned_report.pdf`, `en_scanned_slip.png`, `sw_phone_photo_slip.jpg`) -> live `5s` polling transitioned all 7 automatically to `Scrubbed` and stopped cleanly once settled (`0` extra requests over `7.5s` idle); Privacy Summary modals rendered accurate parser/OCR engines (`CSV Parser`, `Excel (.xlsx)`, `Word (.docx)`, `Digital PDF`, `Scanned PDF (OCR)`, `Image OCR` + `Tesseract (EN + SW)`) and count-only redactions (`336px` modal width at `360x640`); uploaded corrupt `.pdf` -> reached `Failed`, displayed sanitized error, and re-queued cleanly via **Retry Processing** (`HTTP 202` + toast); `0` console errors, `0` 5xx responses, `0` horizontal overflow, and `0` of 42 `planted_pii` values in DOM, PostgreSQL, or `audit_logs` |

### Per-Format Linux Docker Benchmark Snapshot (`mode=isolated`)

| Report | Size (KB) | Parser / OCR | Parse+Scrub (ms) | Peak RSS (MB) | Redactions |
|---|---:|---|---:|---:|---|
| `en_weekly_table.csv` | 0.71 | `csv` / none | 17.6 | 69.7 | 12 (`P:4 Ph:4 L:4`) |
| `sw_weekly_table.xlsx` | 5.19 | `xlsx` / none | 21.9 | 70.8 | 9 (`P:3 Ph:3 L:3`) |
| `en_culture_slips.docx` | 36.34 | `docx` / none | 42.6 | 75.5 | 9 (`P:3 Ph:3 L:3`) |
| `en_digital_report.pdf` | 2.19 | `pdf_text` / none | 15.3 | 70.3 | 6 (`P:2 Ph:2 L:2`) |
| `sw_scanned_report.pdf` | 451.95 | `pdf_ocr` / `tesseract_eng_swa` | 1433.4 | 245.3 | 3 (`P:1 Ph:1 L:1`) |
| `en_scanned_slip.png` | 242.85 | `image_ocr` / `tesseract_eng_swa` | 836.4 | 154.0 | 3 (`P:1 Ph:1 L:1`) |
| `sw_phone_photo_slip.jpg` | 107.36 | `image_ocr` / `tesseract_eng_swa` | 1125.3 | 157.1 | 3 (`P:1 Ph:1 L:1`) |

---

## 4. Handover to Week 4 (Extraction & Validation — Starting Monday 4 Jan 2027)

- **Pipeline Handoff Point:** Celery currently stops cleanly at `upload_batches.status = "scrubbed"` with de-identified `scrubbed_text` containing deterministic `[LAB_HASH:<64-char-sha256>]` tokens and protected clinical/facility terminology.
- **Week 4 Scope:**
  1. Seed WHONET vocabularies (`organisms`, `antibiotics` with aliases/Swahili synonyms, and `specimens` under `fixtures/whonet/`).
  2. Extend `uploads.process_batch` (`scrubbed -> extracting -> needs_review`) to invoke the swappable LLM provider (`MockProvider` in offline dev/CI, `OpenAIProvider` in live eval) strictly through `assert_text_only_payload()`, extracting core fields (`facility`, `specimen`, `organism`, `antibiotic`, `result` [S/I/R], `date`) + optional `age_group`, `sex`, `patient_setting`, per-field confidence, and exact `source_snippet`.
  3. Implement rule-based validation flags (never auto-fixing) and deterministic duplicate fingerprinting (`facility_id + lab_number_hash + organism + antibiotic + specimen_date`).
  4. Record every LLM call in `ai_call_logs` and build the field-level accuracy & duplicate-detection evaluation script against `fixtures/synthetic/ground_truth.json` (persisting `eval_runs`).
- **External Inputs to Follow Up with Alfred Before Monday 4 Jan 2027:**
  1. **OpenAI API key + exact live `LLM_MODEL` string** *(Needed Mon 4 Jan — Week 4 Day 1 for live extraction & accuracy eval; offline dev/CI continues on `LLM_PROVIDER=mock`)*.
  2. **Official Mbeya 19-facility CSV** *(carried from Week 2; unblocked via `fixtures/facilities/mbeya_facilities_synthetic.csv`)*.
  3. **3–5 anonymized real EN/SW sample lab reports** *(recommended for tuning OCR, PII patterns, and Week 4 extraction prompts on real Mbeya layouts)*.
