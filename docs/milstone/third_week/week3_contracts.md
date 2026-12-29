# Week 3 Technical & API Contracts: Parsing, Local OCR & PII Scrubbing

> **Scope:** Issue 1 (`W3-1` / `BE-W3-0`) — Locks Week 3 technical decisions, internal module boundaries, `scrub_report_json` schema, and API contracts before implementation.
> **Base Branch:** `dev` (all Week 3 branches start from `dev` and open PRs targeting `dev`; `main` stays untouched)
> **Sources of Truth:** [../../decisions.md](../../decisions.md), [../../plan.md](../../plan.md), [./week3.md](./week3.md), [../../../.agents/skills/afyacity-pii-and-llm-safety/SKILL.md](../../../.agents/skills/afyacity-pii-and-llm-safety/SKILL.md)

---

## 1. Format Parsing & Local CPU OCR Contract

All parsing and OCR run **strictly inside the backend/Celery container on our own server**. No image, PDF, or raw file bytes may ever leave the server or be written back to disk in decrypted plaintext.

| Extension | Primary Parser | OCR Fallback | Key Safety Rules |
|---|---|---|---|
| `.csv` | Python `csv` (`utf-8-sig` -> `latin-1` fallback, dialect sniff) | None | Trim BOM/whitespace; map flexible EN/SW headers; cap row/cell size |
| `.xlsx` | `openpyxl` (`read_only=True`, `data_only=True`) | None | Read all non-empty worksheets; close workbook immediately to free RAM |
| `.xls` | `xlrd` | None | Read all non-empty worksheets; convert Excel serial dates cleanly |
| `.docx` | `python-docx` | None | Preserve paragraphs and tables in document order |
| `.pdf` | `pypdf` text extraction per page | **Yes:** per-page fallback to `pypdfium2` + `OCREngine` when extracted text is empty or below threshold (`< 30` non-whitespace chars) | Enforce `MAX_PDF_PAGES` (default `25`) and render DPI (`200`) to protect `8 GB RAM` VPS; close each page bitmap immediately |
| `.png`, `.jpg`, `.jpeg` | `Pillow` preprocessing + `OCREngine` | Always OCR | Enforce `MAX_OCR_IMAGE_PIXELS` (e.g., `25_000_000`); apply EXIF orient, grayscale, autocontrast/thresholding before OCR |

### Locked OCR Engine (`backend/app/services/parsing/ocr.py`)
- **Interface:** Swappable `OCREngine` protocol (`extract_text(image: PIL.Image.Image) -> OCRPageResult`).
- **Default Implementation:** `TesseractOCREngine` using system `tesseract-ocr` with English + Swahili traineddata (`eng+swa`) via `pytesseract`.
- **Docker & CI Alignment:** Install `tesseract-ocr`, `tesseract-ocr-eng`, and `tesseract-ocr-swa` in `backend/Dockerfile` and in the `backend` job of `.github/workflows/ci.yml`. (`openapi-sync` does not execute OCR and needs only `backend/requirements.txt`.)

---

## 2. Salted Lab-Number Hashing & EN/SW PII Scrubber Contract

### Mandatory Pipeline Sequence (Never Reorder)
1. Decrypt `.enc` file into memory (`read_encrypted_batch()`).
2. Parse file (or run local CPU OCR).
3. **Before PII redaction:** Compute `hash_lab_identifier(raw_lab_id, settings.pii_hash_salt)`:
   - Normalize: `raw_lab_id.strip().upper()`.
   - Reject empty identifier or empty `PII_HASH_SALT`.
   - Digest: `hashlib.sha256(f"{salt}:{normalized}".encode("utf-8")).hexdigest()`.
   - Replace the raw lab number in `scrubbed_text` with the deterministic non-identifying token:
     ```text
     [LAB_HASH:<64-char-lowercase-sha256>]
     ```
   - *Why:* Zero raw lab numbers appear in `scrubbed_text`, while identical raw lab numbers across duplicate slips (e.g., `en_culture_slips.docx`) produce identical hashes ready for Week 4 `lab_records.lab_number_hash` and `duplicate_fingerprint`.
4. **Redact Patient PII across 3 layers:**
   - **Layer 1 (Structured tables / key-value rows):** Match EN/SW column/field headers before text flattening.
     - Lab ID columns (`Lab No`, `Lab Number`, `Specimen ID`, `Patient ID`, `Namba ya Maabara`, `Namba ya Faili`) -> replace value with `[LAB_HASH:<sha256>]`.
     - Person name columns (`Patient Name`, `Name`, `Full Name`, `Jina la Mgonjwa`, `Jina`) -> `[REDACTED_PERSON]`.
     - Phone columns (`Phone`, `Mobile`, `Tel`, `Telephone`, `Simu`, `Namba ya Simu`) -> `[REDACTED_PHONE]`.
     - Email / ID / Address columns (`Email`, `Barua pepe`, `NIDA`, `NHIF`, `Address`, `Makazi`, `Anuani`) -> `[REDACTED_EMAIL]` / `[REDACTED_ID]` / `[REDACTED_ADDRESS]`.
   - **Layer 2 (Label-anchored EN/SW regex on free text & OCR output):** Same English and Swahili labels followed by `:`, `-`, or whitespace up to delimiter (`|`, newline, or next clinical label).
   - **Layer 3 (Pattern regex + clinical-allowlist-protected name pass):**
     - Tanzanian phones (`+255[67]\d{8}`, `255[67]\d{8}`, `0[67]\d{8}` including optional spaces/hyphens) -> `[REDACTED_PHONE]`.
     - Emails -> `[REDACTED_EMAIL]`.
     - National/insurance/lab ID patterns (`NIDA` 20-digit, `SYN-...` or facility-coded lab IDs) -> `[REDACTED_ID]` or `[LAB_HASH:<sha256>]`.
     - **Clinical & Facility Allowlist:** Explicitly protect organism names, antibiotics, specimens (English & Swahili like `Mkojo`, `Damu`, `Kidonda`), Mbeya facility names, `S`/`I`/`R` results, age groups, sex, and dates from over-redaction.
5. **Final Text-Only Guard:** Call `assert_text_only_payload(scrubbed_text)` before saving to PostgreSQL.

---

## 3. Batch State Machine & Error Handling (Zero DB Migration)

`upload_batches` already enforces:
- `upload_state IN ('uploading', 'completed', 'failed', 'aborted')`
- `status IN ('uploaded', 'parsing', 'scrubbed', 'extracting', 'needs_review', 'approved', 'rejected')`

Week 3 transitions for `uploads.process_batch(batch_id)`:

| Starting State | Action | Resulting State |
|---|---|---|
| `upload_state="completed"`, `status="uploaded"` | Worker picks up `batch_id` | `status="parsing"` |
| `status="parsing"` -> Parse + OCR + Scrub succeed | Save `scrubbed_text` & `scrub_report_json`, log `batch.scrubbed` | `upload_state="completed"`, `status="scrubbed"` |
| `status="parsing"` -> Unrecoverable error (corrupt file, decryption error, page cap exceeded, empty text) | Save sanitized `error_code` + `error_message` in `scrub_report_json`, log `batch.parse_failed` | `upload_state="failed"` *(keeps existing DB constraint; renders as red `Failed` badge in `/upload`)* |
| `status IN ('scrubbed', 'extracting', 'needs_review', 'approved', 'rejected')` | Idempotency guard | No-op (returns current status) |
| `POST /api/v1/uploads/batches/{batch_id}/reprocess` on `upload_state="failed"` or `status="uploaded"` | Reset `upload_state="completed"`, `status="uploaded"`, log `batch.reprocess_requested`, enqueue `process_batch.delay(str(batch.id))` | Re-queued cleanly (`batch_id` only) |

---

## 4. Non-Identifying `scrub_report_json` Contract

Saved on `upload_batches.scrub_report_json`. **STRICT RULE: Never include raw PII strings, raw filenames with patient names, raw lab numbers, `PII_HASH_SALT`, or `scrubbed_text` excerpts.**

```json
{
  "schema_version": "1.0",
  "parser_used": "csv | xlsx | xls | docx | pdf_text | pdf_ocr | pdf_hybrid | image_ocr",
  "ocr_used": false,
  "ocr_engine": "tesseract_eng_swa | null",
  "page_count": 1,
  "row_count": 4,
  "char_count": 812,
  "redaction_counts": {
    "person": 4,
    "phone": 4,
    "lab_number": 4,
    "email": 0,
    "id_number": 0,
    "address": 0
  },
  "total_redactions": 12,
  "lab_hashes_generated": 4,
  "duration_ms": 42,
  "completed_at": "2026-12-30T09:15:00Z",
  "error_code": null,
  "error_message": null
}
```

---

## 5. Week 3 API Additions & RBAC

All endpoints live under `/api/v1/uploads` and follow the Week 2 explicit-allowlist `RoleChecker` rules (zero implicit `admin` bypass).

| Method & Path | Allowed Roles | Facility Scoping | Response / Behavior |
|---|---|---|---|
| `GET /api/v1/uploads/batches` *(existing)* | `lab_tech`, `lab_supervisor`, `facility_manager`, `cmoh`, `city_health_staff`, `admin`, `evaluator` | Facility-scoped roles restricted to own (+ active backup for `lab_supervisor`) | Adds optional `scrub_summary` (safe subset of `scrub_report_json`: `parser_used`, `ocr_used`, `total_redactions`, `error_code`) to each `UploadBatchResponse` item |
| `GET /api/v1/uploads/batches/{batch_id}` *(new)* | Same as `UPLOAD_BATCH_READER_ROLES` | Same as above (`403` cross-facility, `404` not found) | `200 OK` `UploadBatchDetailResponse`: all `UploadBatchResponse` fields plus full non-identifying `scrub_report_json`. Does **not** expose `scrubbed_text` or any raw PII |
| `POST /api/v1/uploads/batches/{batch_id}/reprocess` *(new)* | `lab_tech`, `lab_supervisor` | Strictly own `facility_id` (`allow_backup_approver=False`) | Allowed when `upload_state == "failed"` or (`upload_state == "completed"` and `status == "uploaded"`). Rejects other states with `400`. Resets to `completed`/`uploaded`, logs `batch.reprocess_requested`, enqueues `uploads.process_batch(batch_id)`, returns `202 Accepted` with `UploadBatchResponse` |

### New Audit Log Actions (`backend/app/services/audit.py`)
- `batch.scrubbed` — metadata: `parser_used`, `ocr_used`, `total_redactions`, `lab_hashes_generated`, `duration_ms`
- `batch.parse_failed` — metadata: `error_code`, `parser_used` (sanitized; zero raw text)
- `batch.reprocess_requested` — metadata: `previous_upload_state`, `previous_status`

---

## 6. Configuration Defaults (`backend/app/core/config.py` & `.env.example`)

New optional settings with safe `4 vCPU / 8 GB RAM` defaults (documented in `.env.example` during Issue 2):
- `OCR_ENGINE=tesseract`
- `OCR_LANGUAGES=eng+swa`
- `OCR_PDF_DPI=200`
- `OCR_MAX_PDF_PAGES=25`
- `OCR_MAX_IMAGE_PIXELS=25000000`
