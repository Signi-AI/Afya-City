# Week 3 Milestone: Parsing, Local OCR & PII Scrubbing

> **Dates:** Tuesday 29 December 2026 – Thursday 31 December 2026 *(Compressed 3-day sprint — Friday 1 January 2027 is New Year's Day Holiday)*
> **Sources of Truth:** [../../decisions.md](../../decisions.md) · [../../plan.md](../../plan.md) · [./week3_contracts.md](./week3_contracts.md)
> **Previous Milestone:** [../second_week/week2_summary.md](../second_week/week2_summary.md) *(Completed & merged to `dev` in PR `#36` / `02d8679`)*
> **Done When:** Every supported lab report format (CSV, Excel `.xlsx`/`.xls`, Word `.docx`, digital PDF, scanned PDF, PNG scan, and phone-camera JPEG) is converted on our own server into clean, de-identified text; a non-identifying scrub report is saved for every batch; automated tests prove **zero** patient names, phone numbers, or raw lab numbers survive; and peak worker memory stays comfortably inside our `4 vCPU / 8 GB RAM` VPS budget.

---

## 1. Plain-English Overview (What We Are Building This Week)

In Week 2, a lab technician could log in on a phone and upload a weekly culture report, which was saved as an encrypted `.enc` file with status `uploaded`. Right now, the background Celery worker stops right there.

In Week 3, we bring the **privacy-first ingestion pipeline** to life on our own server:

```text
Encrypted File (.enc on disk)
  -> Decrypt in memory only (never write plaintext to disk)
  -> Detect format & extract text:
       • CSV / Excel (.xlsx, .xls) / Word (.docx) / Digital PDF  --> Direct text & table parsers
       • Phone photos (.jpg/.png) & Image-only Scanned PDFs      --> Local CPU OCR (Tesseract EN + SW)
  -> Hash Lab / Patient Numbers with secret server salt (PII_HASH_SALT) -> [LAB_HASH:<sha256>]
  -> Scrub Patient PII (English & Swahili names, +255/06x/07x phones, emails, IDs)
  -> Verify text-only safety guard (assert_text_only_payload)
  -> Save de-identified text + non-identifying Scrub Report -> Batch status becomes "scrubbed"
```

### Why This Matters
- **Tanzania PDPA 2022 Compliance from Day One:** No photo, PDF, patient name, phone number, or raw lab number may ever leave our server or reach an external AI API.
- **Ready for Week 4 AI Extraction:** By replacing raw lab numbers with a deterministic salted hash token (`[LAB_HASH:<sha256>]`) and protecting clinical terms (organisms, antibiotics, specimens, facility names) from accidental redaction, Week 4 can extract structured rows and detect duplicate submissions accurately without ever seeing real patient identities.
- **Zero Database Migration Needed:** The `upload_batches` table already has `status`, `upload_state`, `scrub_report_json`, and `scrubbed_text`.

---

## 2. Sprint Plan & Holiday Schedule (7 Issues, Finishing Thursday 31 Dec)

Because Monday 28 Dec was missed and **Friday 1 January 2027 is New Year's Day (Holiday — Off)**, Week 3 is organized into **7 focused, day-assigned issues** across **Tuesday 29 Dec, Wednesday 30 Dec, and Thursday 31 Dec**.

| Day | Issues Scheduled | Focus | End-of-Day Goal |
|---|---|---|---|
| **Day 1 — Tue 29 Dec** | **Issue 1** (`W3-1`) & **Issue 2** (`W3-2`) | Lock milestone & technical contracts; add runtime parsing/OCR deps + structured parsers (CSV, Excel, Word, digital PDF) | Week 3 rules locked; all digital report formats parse cleanly in tests and CI |
| **Day 2 — Wed 30 Dec** | **Issue 3** (`W3-3`), **Issue 4** (`W3-4`) & **Issue 5** (`W3-5`) | Local CPU OCR (images & scanned PDFs), salted lab hashing + EN/SW PII scrubber, Celery pipeline wiring & batch detail/reprocess APIs | Full backend pipeline runs `uploaded -> parsing -> scrubbed` end to end in Docker |
| **Day 3 — Thu 31 Dec *(Final Day)*** | **Issue 6** (`W3-6`) & **Issue 7** (`W3-7`) | Zero-PII-leakage proof across all 7 synthetic reports, 8 GB RAM benchmark, frontend status polling + scrub summary modal, and Week 3 E2E sign-off | All 7 issues merged to `dev`, CI green, Week 3 signed off before New Year holiday |
| **Fri 1 Jan *(Holiday)*** | — | **New Year's Day — Off** | Rest day (no meetings or scheduled work) |
| **Sat 2 – Sun 3 Jan *(Optional Buffer)*** | — | Optional light review & confirm Week 4 OpenAI API key + `LLM_MODEL` with Alfred | Ready to start Week 4 (Extraction & Validation) on Monday 4 Jan |

### Engineering Tracks
- **Backend Track (Issues 1–6):** Runtime deps & Docker/CI Tesseract setup, format parsers, CPU-local OCR, salted hashing + EN/SW PII scrubber, Celery worker orchestration, batch detail/reprocess API, zero-PII tests, and RAM benchmark.
- **Frontend Track (Issue 7 + Contract Review on Day 1–2):** OpenAPI client sync, lightweight conditional polling on `/upload` while batches are processing, non-identifying Scrub Summary modal, failed-batch retry button, Vitest tests, and mobile (`360x640`) E2E sign-off.

---

## 3. The 7 Week 3 Issues (Day by Day)

### Day 1 — Tuesday 29 December 2026

#### Issue 1 (`W3-1` / `BE-W3-0`): Lock Week 3 Milestone Plan & Technical Contracts
- **Owner:** Backend & Frontend Lead
- **Branch:** `week3milstone` (or `chore/w3-milestone-contracts` targeting `dev`)
- **Goal:** Give the whole team a clear, shared plan and lock the exact parsing, OCR, PII-scrubbing, and API contracts before writing code.
- **Deliverables:**
  - Create this human-readable Week 3 milestone plan (`docs/milstone/third_week/week3.md`).
  - Create the technical contracts reference (`docs/milstone/third_week/week3_contracts.md`) locking:
    - OCR engine (`Tesseract eng+swa` + `pypdfium2` + Pillow preprocessing behind a swappable `OCREngine` interface)
    - Salted hash token format (`[LAB_HASH:<64-char-sha256>]`)
    - Non-identifying `scrub_report_json` structure
    - Failure handling via existing `upload_state = "failed"` (no DB migration required)
    - `GET /api/v1/uploads/batches/{batch_id}` and `POST /api/v1/uploads/batches/{batch_id}/reprocess` API contracts
  - Sync [SKILL.md](../../../.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md) to reflect Week 2 PR `#36` merged on `dev`.
- **Done When:** Contracts are merged to `dev` and both tracks agree on schemas, error handling, and test expectations.

#### Issue 2 (`W3-2` / `BE-W3-1`): Runtime Dependencies, Docker/CI OCR Setup & Structured Format Parsers
- **Owner:** Backend Engineer
- **Dependencies:** Issue 1
- **Branch:** `feat/w3-be-format-parsers`
- **Goal:** Make the backend able to read every digital report format (CSV, Excel, Word, digital PDF) reliably and install the CPU-light Tesseract OCR runtime cleanly in Docker and CI.
- **Deliverables:**
  - Move `openpyxl`, `python-docx`, `Pillow`, and `pypdf` into runtime `backend/requirements.txt`; add `xlrd` (for legacy `.xls`), `pypdfium2` (for PDF page rendering without Poppler), and `pytesseract`.
  - Install `tesseract-ocr`, `tesseract-ocr-eng`, and `tesseract-ocr-swa` in `backend/Dockerfile` and in the `backend` job of `.github/workflows/ci.yml`.
  - Create `backend/app/services/parsing/` with a clean `ParsedDocument` model (holding structured rows/key-value pairs plus plain text) and format parsers:
    - **CSV parser:** Handles UTF-8 (with/without BOM) and Latin-1 fallback, delimiter sniffing, and flexible English/Swahili headers.
    - **Excel parser (`.xlsx` & `.xls`):** Reads non-empty sheets (`openpyxl` `read_only=True` for `.xlsx`; `xlrd` for `.xls`) with flexible column mapping.
    - **Word parser (`.docx`):** Extracts paragraphs and tables in document order (supporting multi-slip tables like `en_culture_slips.docx`).
    - **Digital PDF parser (`.pdf`):** Extracts selectable text via `pypdf` and automatically detects image-only/low-text pages that need OCR fallback.
  - Unit tests (`backend/tests/test_parsers.py`) covering `en_weekly_table.csv`, `sw_weekly_table.xlsx`, `en_culture_slips.docx`, `en_digital_report.pdf`, synthetic `.xls`, empty/corrupted files, and scanned-PDF detection.
- **Done When:** Docker builds cleanly with Tesseract `eng+swa`, CI stays green, and every digital synthetic report parses into structured text without errors.

---

### Day 2 — Wednesday 30 December 2026

#### Issue 3 (`W3-3` / `BE-W3-2`): CPU-Friendly Local OCR for Phone Photos, Scans & Scanned PDFs
- **Owner:** Backend Engineer
- **Dependencies:** Issue 2
- **Branch:** `feat/w3-be-local-ocr`
- **Goal:** Convert phone-camera lab slip photos, PNG scans, and image-only scanned PDFs into readable text strictly on our CPU-only server without exhausting RAM.
- **Deliverables:**
  - Create `backend/app/services/parsing/ocr.py` with a swappable `OCREngine` interface and `TesseractOCREngine` (`eng+swa`).
  - Add lightweight `Pillow` image preprocessing before OCR: EXIF auto-rotation, grayscale conversion, autocontrast/thresholding, and gentle border/tilt handling so tilted scans and uneven phone lighting remain readable.
  - Render scanned PDF pages using `pypdfium2` at a sensible CPU DPI (e.g., `200` DPI) with strict safety limits on maximum pages and image pixel count to prevent decompression bombs or OOM crashes on an `8 GB RAM` VPS.
  - Wire PDF parser auto-fallback so scanned or hybrid PDFs seamlessly run OCR on image-only pages.
  - Unit tests (`backend/tests/test_ocr.py`) proving OCR recovers core clinical fields (facility, organism, antibiotic, result, date) from all 3 raster synthetic fixtures: `sw_scanned_report.pdf`, `en_scanned_slip.png`, and `sw_phone_photo_slip.jpg`.
- **Done When:** All 3 synthetic scanned/photo reports produce accurate OCR text locally on CPU with zero external network calls and enforce page/pixel safety caps.

#### Issue 4 (`W3-4` / `BE-W3-3`): Salted Lab-Number Hashing & Local EN/SW PII Scrubber
- **Owner:** Backend Engineer
- **Dependencies:** Issue 2, Issue 3
- **Branch:** `feat/w3-be-pii-scrubber`
- **Goal:** Strip every piece of patient-identifying information in both English and Swahili while keeping a secure, one-way deduplication hash of lab numbers and preserving clinical surveillance fields.
- **Deliverables:**
  - Create `backend/app/services/pii/hashing.py`:
    - `hash_lab_identifier(raw_id, salt)` computing `SHA-256(f"{salt}:{normalized}")` using `settings.pii_hash_salt` from environment config (rejects empty identifier or missing salt; never logs raw IDs or salt).
  - Create `backend/app/services/pii/patterns.py` and `backend/app/services/pii/scrubber.py` using a 3-layer local approach:
    1. **Structured/Column-Aware Scrubbing:** For CSV, Excel, and DOCX key-value tables, hash lab-number fields into `[LAB_HASH:<sha256>]` and redact patient name/phone/email/ID columns before text serialization.
    2. **Label-Anchored EN/SW Rules:** Detect and redact values following English and Swahili labels (`Patient Name`, `Name`, `Jina la Mgonjwa`, `Jina`, `Phone`, `Tel`, `Simu`, `Namba ya Simu`, `Lab No`, `Specimen ID`, `Namba ya Maabara`, `Namba ya Faili`, `NIDA`, `NHIF`, `Email`, `Barua pepe`, `Address`, `Makazi`/`Anuani`).
    3. **Unlabelled Pattern & Name Safety Pass:** Redact Tanzanian phone numbers (`+255[67]...`, `0[67]...`, spaced/dashed variants), emails, national/insurance IDs, and unlabelled person names while applying an **AMR & Mbeya clinical allowlist** so organism names (`Escherichia coli`, `Klebsiella pneumoniae`, etc.), antibiotics, specimens (`Mkojo`, `Damu`, `Kidonda`), and Mbeya facility names are never mistakenly wiped out.
  - Generate non-identifying `scrub_report_json` (entity counts and parser/OCR metadata only — **never** raw PII strings).
  - Run `assert_text_only_payload(scrubbed_text)` before returning from the scrubber.
  - Unit tests (`backend/tests/test_pii_scrubber.py`) covering EN/SW labels, phone variations, duplicate lab-ID hash consistency, clinical-term preservation, and salt validation.
- **Done When:** All patient names, phone numbers, and raw lab numbers are scrubbed cleanly, duplicate lab IDs produce identical `[LAB_HASH:...]` tokens, and clinical terms stay intact.

#### Issue 5 (`W3-5` / `BE-W3-4`): Celery Pipeline Wiring, Batch Detail/Reprocess API & Audit Hooks
- **Owner:** Backend Engineer
- **Dependencies:** Issue 2, Issue 3, Issue 4
- **Branch:** `feat/w3-be-ingestion-pipeline`
- **Goal:** Connect the upload endpoint, background Celery worker, parsers, OCR, and PII scrubber into a real end-to-end processing pipeline with safe visibility and retry support.
- **Deliverables:**
  - Create `backend/app/services/ingestion_pipeline.py` and update `backend/app/worker/tasks.py` (`uploads.process_batch(batch_id)`):
    - Validate `upload_state == "completed"` and active `report_type` (`amr_culture`) via `ReportTypeRegistry`; stay idempotent if already `scrubbed` or beyond.
    - Transition `status` from `uploaded` -> `parsing`, decrypt `.enc` file **in memory only** (`read_encrypted_batch()`), parse/OCR, scrub PII, verify `assert_text_only_payload()`, save `scrubbed_text` and `scrub_report_json`, and set `status = "scrubbed"`.
    - On unrecoverable parse/OCR errors, set `upload_state = "failed"`, save a sanitized error code/message in `scrub_report_json`, and never leak raw file text into logs or exceptions.
    - Record sanitized `audit_logs` events (`batch.scrubbed`, `batch.parse_failed`, `batch.reprocess_requested`).
  - Extend `backend/app/api/v1/uploads.py` & `backend/app/schemas/uploads.py`:
    - `GET /api/v1/uploads/batches/{batch_id}` (role/facility-scoped, returns batch metadata + non-identifying `scrub_report_json`; does **not** return raw PII or internal `scrubbed_text`).
    - `POST /api/v1/uploads/batches/{batch_id}/reprocess` (`lab_tech` / `lab_supervisor` for own facility; re-queues `failed` or stuck `uploaded` batches by `batch_id` only).
    - Include lightweight `scrub_summary` metadata on batch responses where helpful, and regenerate `backend/openapi.json`.
  - Integration tests (`backend/tests/test_ingestion_pipeline.py`) covering state transitions, idempotency, RBAC scoping on detail/reprocess, failure handling, and audit log sanitization.
- **Done When:** Completing an upload automatically triggers Celery (`uploaded -> parsing -> scrubbed`), batch detail returns the non-identifying scrub report, failed batches can be safely reprocessed, and OpenAPI exports cleanly.

---

### Day 3 — Thursday 31 December 2026 (Final Sprint Day Before Holiday)

#### Issue 6 (`W3-6` / `BE-W3-5`): Zero-PII-Leakage Proof Suite & 8 GB VPS Memory Benchmark
- **Owner:** Backend Engineer
- **Dependencies:** Issue 5
- **Branch:** `feat/w3-be-pii-verification-benchmark`
- **Goal:** Prove with automated tests that zero PII leaks anywhere out of the server across every supported file format, and verify the worker fits comfortably inside our `4 vCPU / 8 GB RAM` VPS memory budget.
- **Deliverables:**
  - Automated end-to-end leakage test suite (`backend/tests/test_pii_zero_leakage.py`) processing all **7 synthetic reports** from `fixtures/synthetic/reports/` through Fernet encryption -> Celery ingestion pipeline -> DB persistence -> `MockProvider.extract_lab_records()` and asserting:
    - **0 of 42 `planted_pii` values** (plus individual phone digit groups, surname/given-name fragments where applicable, and raw `SYN-*` lab IDs) appear in `upload_batches.scrubbed_text`, `upload_batches.scrub_report_json`, `audit_logs.metadata_json`, or the payload passed to `MockProvider`.
    - Every batch finishes with `status == "scrubbed"` and passes `assert_text_only_payload()`.
    - Duplicate lab ID (`SYN-RUA-2026-201` in `en_culture_slips.docx`) produces identical `[LAB_HASH:...]` tokens twice without leaking the raw ID.
    - Core clinical values (`Escherichia coli`, `Ciprofloxacin`, `Mkojo`, `Damu`, facility names, `S`/`I`/`R`, specimen dates) remain readable in `scrubbed_text`.
  - Add repeatable benchmark script `backend/scripts/benchmark_parsing_ram.py` running all 7 synthetic reports and printing per-format wall time and peak RSS memory (confirming comfortable headroom under `8 GB RAM`).
- **Done When:** `pytest -q` proves 0 PII leaks across all 7 files, `ruff check .` passes, and the peak RAM benchmark is recorded and within VPS limits.

#### Issue 7 (`W3-7` / `FE-W3-1` & `FE-W3-2`): Frontend Live Processing Status, Scrub Summary Modal & Week 3 E2E Sign-Off
- **Owner:** Frontend Engineer (with Backend Engineer for final E2E sign-off)
- **Dependencies:** Issue 5 (OpenAPI sync), Issue 6 (for final sign-off)
- **Branch:** `feat/w3-fe-batch-status-signoff`
- **Goal:** Let lab staff see their uploaded reports move from `Uploaded -> Parsing -> Scrubbed` (or retry if `Failed`), inspect a privacy-safe de-identification summary on mobile, and complete Week 3 end-to-end sign-off.
- **Deliverables:**
  - Regenerate `frontend/src/api/schema.d.ts` (`npm run gen:api`) with zero hand-written API types.
  - Update `frontend/src/pages/UploadPage.tsx` and `frontend/src/api/uploads.ts`:
    - Add lightweight conditional polling (~5s `refetchInterval`) **only while** any visible batch is `uploaded` or `parsing`, stopping automatically once settled (protects slow mobile connections).
    - Add a compact mobile-friendly **Processing & Privacy Summary** modal (reusing `Modal` and `StatusBadge`) backed by `GET /api/v1/uploads/batches/{batch_id}` displaying: pipeline status, parser/OCR method used, and redaction counts by category (e.g., names redacted, phones redacted, lab IDs hashed — zero raw PII).
    - Add a **Retry Processing** action calling `POST /api/v1/uploads/batches/{batch_id}/reprocess` for `failed` batches.
  - Update `frontend/src/Upload.test.tsx` covering live status updates, polling stop behavior, scrub summary modal (asserting zero raw PII), and retry flow.
  - Complete full-stack Docker Compose E2E verification across `360x640` mobile and `1280x800` desktop uploading all 6 formats, write `docs/milstone/third_week/week3_summary.md`, and update Week 3 checkmarks in `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md`.
- **Done When:** Frontend lint/tsc/tests/build pass, OpenAPI sync has zero drift, live Docker E2E shows all formats reaching `scrubbed` cleanly on mobile, and CI is green on `dev`.

---

## 4. Scope Guardrails (What Stays Out of Week 3)

To finish reliably by **Thursday 31 Dec** without cutting corners on privacy:
- **Do not pull in Week 4:** Stop the Celery pipeline at `status = "scrubbed"`. WHONET seeding, GPT-6 structured `lab_records` extraction, validation flags, and `eval_runs` belong to **Week 4 (4–10 Jan 2027)**.
- **Do not add heavy GPU/transformer ML models:** Stay strictly on CPU-light Tesseract (`eng+swa`) + Pillow + layered regex/clinical-allowlist scrubbing to protect our `4 vCPU / 8 GB RAM` VPS.
- **Do not touch `main`:** Branch every issue from `dev` and merge into `dev` via PR with green CI.
- **Never write decrypted files to disk or log raw PII:** Decrypt `.enc` files in memory only; sanitize all audit events, worker logs, and error messages.

---

## 5. External Inputs & Risks to Watch

| Item | Needed By | Owner | Impact & Fallback |
|---|---|---|---|
| **3–5 anonymized real EN/SW sample lab reports** | Week 3 (now — recommended) | Alfred | Helps tune OCR & Swahili regexes against real layouts; **unblocked** via our 7 synthetic reports in `fixtures/synthetic/reports/`. |
| **Official Mbeya 19-facility CSV** *(carried from Week 2)* | ASAP | Alfred | **Unblocked** via `fixtures/facilities/mbeya_facilities_synthetic.csv` until official CSV arrives. |
| **OpenAI API key + exact live `LLM_MODEL` string** | **Mon 4 Jan 2027 (Week 4 Day 1)** | Alfred | **Flag now!** Needed next Monday for live Week 4 extraction & accuracy benchmarking (offline CI stays on `LLM_PROVIDER=mock`). |

### Top Technical Risks & Mitigations
1. **Noisy / tilted phone photos (`sw_phone_photo_slip.jpg`) dropping OCR accuracy:** Mitigate with Pillow EXIF-orient + grayscale + autocontrast/thresholding and test directly against all 3 raster synthetic fixtures in Issue 3.
2. **Over-redaction erasing organisms, antibiotics, or Mbeya facility names:** Mitigate with a clinical & facility allowlist in Issue 4 and assert clinical-term preservation in Issue 6.
3. **Large multi-page PDFs causing OOM on 8 GB VPS:** Mitigate with hard page-count and pixel caps in `pypdfium2` rendering + streaming/closing pages one by one + RAM benchmark in Issue 6.

---

## 6. Week 3 Sign-Off Checklist (Target: Thursday 31 Dec 2026)

All items must pass on `dev` before Week 3 sign-off:

- [x] `docs/milstone/third_week/week3.md` and `week3_contracts.md` merged to `dev` *(Issue 1 / PR #39)*.
- [x] CSV, `.xlsx`, `.xls`, `.docx`, and digital `.pdf` parsers pass unit tests; Tesseract (`eng+swa`) runs cleanly in Docker & CI *(Issue 2 / PR #40)*.
- [x] Local CPU OCR accurately reads `sw_scanned_report.pdf`, `en_scanned_slip.png`, and `sw_phone_photo_slip.jpg` with page/pixel safety caps *(Issue 3 / PR #44)*.
- [x] Salted SHA-256 lab-number hashing (`PII_HASH_SALT` from env) runs *before* redaction, outputting `[LAB_HASH:<sha256>]` and preserving duplicate linkage without leaking raw lab IDs *(Issue 4 / PR #45)*.
- [x] Celery `uploads.process_batch` transitions `uploaded -> parsing -> scrubbed` (decrypting in memory only), persists `scrubbed_text` & non-identifying `scrub_report_json`, logs sanitized `audit_logs`, and handles failures cleanly *(Issue 5 / PR #46)*.
- [x] `GET /api/v1/uploads/batches/{batch_id}` and `POST /api/v1/uploads/batches/{batch_id}/reprocess` enforce RBAC & facility scoping and expose zero raw PII *(Issue 5 / PR #46)*.
- [x] Automated zero-PII-leakage suite proves **0 of 42 `planted_pii` values** survive across all 7 synthetic reports in `scrubbed_text`, `scrub_report_json`, `audit_logs`, or `MockProvider` input, and every output passes `assert_text_only_payload()` *(Issue 6 / PR #49)*.
- [x] Peak worker RAM benchmark runs across all 7 formats and confirms safe headroom within the `4 vCPU / 8 GB RAM` VPS budget *(Issue 6 / PR #49 — `245.30 MB` / `2.99%` of `8192 MB` RAM in Docker)*.
- [x] Mobile-first `/upload` UI (`360x640`) polls active batches cleanly, displays the non-identifying Scrub Summary modal, supports failed-batch retry, and passes `oxlint`, `tsc`, Vitest, and `vite build` *(Issue 7 / `#48`)*.
- [x] GitHub Actions CI (`backend`, `frontend`, `openapi-sync`) is green on `dev`, `week3_summary.md` is written, and `.agents/skills/afyacity-project-roadmap-and-progress/SKILL.md` is updated *(Issue 7 / `#48`; summary in [./week3_summary.md](./week3_summary.md))*.
