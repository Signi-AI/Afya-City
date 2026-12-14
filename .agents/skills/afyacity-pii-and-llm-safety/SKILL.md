---
name: afyacity-pii-and-llm-safety
description: >-
  Enforces AfyaCity AI's strict server-side OCR, English/Swahili PII scrubbing,
  salted SHA-256 lab-number hashing, text-only external LLM boundary
  (assert_text_only_payload), swappable LLM_PROVIDER/LLM_MODEL architecture,
  ai_call_logs provenance, 30-day raw-file retention, and synthetic-only test
  fixtures. Activate when working on parsers, OCR, PII scrubbing, LLM
  providers, extraction prompts, or fixtures.
---

# AfyaCity PII Boundary & Swappable LLM Safety

## Overview

Enforces Tanzania's Personal Data Protection Act (2022) and AfyaCity's non-negotiable privacy boundary from day one — even on synthetic data. All format parsing, CPU-local OCR, salted hashing, and PII scrubbing execute strictly on AfyaCity's VPS before any text reaches an external LLM API.

## Dependencies

- **`AGENTS.md`**: Core privacy rules and 4 vCPU / 8 GB RAM CPU-only budget.
- **`afyacity-amr-surveillance-and-alerts`**: Defines WHONET vocabularies, core/optional extracted fields, and validation flags.

## Quick Start

### Mandatory Pipeline Sequence (Never Reorder)

```text
Raw Upload (encrypted at rest)
  -> Format Parser (CSV/XLSX/DOCX/Digital PDF) OR CPU-Local OCR (Images/Scanned PDF)
  -> Extract Lab/Patient Number -> Salted SHA-256 Hash (PII_HASH_SALT from env)
  -> Local PII Scrubber (EN + SW regex + lightweight NER) -> Persist scrub_report_json
  -> assert_text_only_payload(scrubbed_text)
  -> LLMProvider (MockProvider | OpenAIProvider via LLM_PROVIDER & LLM_MODEL)
  -> Log provenance to ai_call_logs
  -> Rule-Based Validator -> Supervisor Review (HITL)
```

## Workflow

### 1. Hard Text-Only Guard (`assert_text_only_payload`)
Every external LLM adapter must call `assert_text_only_payload` before sending a request. Reject:
- Non-string values (`bytes`, `bytearray`, `memoryview`, `dict`, multimodal payload objects containing `image_url`, `input_image`, or `file_data`)
- Empty or whitespace-only text
- Image or PDF data URIs (`data:image/...`, `data:application/pdf...`, base64 or inline such as SVG)
- Binary magic headers (`\x89PNG`, `\xff\xd8\xff`, `%PDF-`) and null bytes (`\x00`).

```python
import re

DATA_URI_RE = re.compile(r"data:(?:image|application/pdf)[^,\s]*,", re.IGNORECASE)
BINARY_MAGIC_PREFIXES = ("%PDF-", "\x89PNG", "\xff\xd8\xff")


def assert_text_only_payload(payload: object) -> str:
    if not isinstance(payload, str):
        raise ValueError("LLM payload must be plain text; binary or media inputs are forbidden.")
    if not payload.strip():
        raise ValueError("LLM payload must be non-empty plain text.")
    if "\x00" in payload:
        raise ValueError("Null bytes detected; refusing to send binary content to external LLM.")
    stripped_start = payload.lstrip()
    if any(stripped_start.startswith(prefix) for prefix in BINARY_MAGIC_PREFIXES):
        raise ValueError("Binary file header detected; refusing to send raw file to external LLM.")
    if DATA_URI_RE.search(payload):
        raise ValueError("Embedded image or PDF data URIs cannot be sent to external LLMs.")
    return payload
```

**No image or raw file is ever transmitted to OpenAI or any external API.**

### 2. Salted One-Way Deduplication Hash
- Compute `lab_number_hash` on the server **before** PII redaction using `settings.pii_hash_salt` (`PII_HASH_SALT` in env, never persisted in PostgreSQL):
  ```python
  import hashlib


  def hash_lab_identifier(raw_identifier: str, salt: str) -> str:
      normalized = raw_identifier.strip().upper()
      if not normalized:
          raise ValueError("Lab identifier cannot be empty when computing deduplication hash.")
      if not salt:
          raise ValueError("PII_HASH_SALT must be configured before hashing lab identifiers.")
      return hashlib.sha256(f"{salt}:{normalized}".encode("utf-8")).hexdigest()
  ```
- Compute `duplicate_fingerprint` from `facility_id + lab_number_hash + organism_code + antibiotic_code + specimen_date`.
- Never log `raw_identifier` or `PII_HASH_SALT`.

### 3. Local Parsing, CPU-Light OCR & EN/SW PII Scrubbing
- **Parsers**: Handle CSV, Excel (`.xlsx`/`.xls` with flexible header mapping), Word (`.docx` paragraphs & tables), digital PDF text, and CPU-local OCR (Tesseract or ONNX RapidOCR) for images and scanned PDFs.
- **VPS Memory Budget**: Benchmark peak RSS under 4 vCPU / 8 GB RAM limits so OCR/NER never OOM-kills PostgreSQL, Redis, or FastAPI.
- **English & Swahili PII Patterns**: Redact patient names, phone numbers (`+255`, `06x`, `07x`), emails, national/insurance IDs, residential addresses, and raw lab/patient numbers labeled in English or Swahili (`Patient Name`, `Jina la Mgonjwa`, `Lab No`, `Namba ya Maabara`, `Namba ya Faili`, `Simu`).
- Persist a non-identifying summary (`scrub_report_json`: entity categories and counts redacted, never the raw PII values) on `upload_batches`.

### 4. Swappable LLM Interface & Strict AI Scope
- Read `settings.llm_provider` (`mock` | `openai`) and `settings.llm_model` (`gpt-6`) from `app/core/config.py`. Never hardcode model names or API keys in services or prompts.
- Implement one abstract `LLMProvider` interface with exactly two methods:
  1. `extract_lab_records(scrubbed_text: str, report_type: str) -> ExtractionResult`
  2. `draft_alert_summary(summary_input: AlertSummaryInput) -> AlertSummaryResult`
- `ExtractedLabRecord` must include per-field confidence scores (`field_confidences`) and the exact de-identified `source_snippet` shown beside each row in the supervisor review UI.
- Missing or uncertain fields must remain `None` / low-confidence — prompt the model never to invent or guess values.
- Never allow the LLM to diagnose patients, prescribe treatment, or decide alert triggers.
- Persist every invocation to `ai_call_logs` (`provider`, `model`, `prompt_version`, `input_sha256`, `input_tokens`, `output_tokens`, `latency_ms`, `status`, `error_code`).

### 5. Raw-File Retention & Synthetic Fixture Rules
- Schedule raw uploaded file deletion `RAW_FILE_RETENTION_DAYS` (default `30`) days after `approved_at`, updating `raw_deleted_at` and recording an entry in `audit_logs`.
- Keep all test fixtures under `fixtures/synthetic/` strictly synthetic (fake names, fake `+255` numbers, fake lab IDs) generated reproducibly by `fixtures/synthetic/generate_fixtures.py` with `ground_truth.json` containing an explicit `planted_pii` array.
- Automated tests must assert **zero** `planted_pii` strings survive in any scrubbed text or outbound LLM payload.

## Common Mistakes

1. **Sending phone photos or scanned PDFs directly to a vision-capable LLM**: Explicitly prohibited by `docs/decisions.md`. Always run local OCR + local PII scrubbing first.
2. **Storing `PII_HASH_SALT` in the database or logging raw lab numbers**: Defeats pseudonymization. Keep the salt strictly in environment config and never log raw PII.
3. **Logging raw PII inside `scrub_report_json` or application logs**: Only store redaction counts and entity types (e.g., `{"person": 3, "phone": 2}`), never the redacted strings.
4. **Hardcoding `"gpt-6"` or calling OpenAI in unit tests**: Always route through `get_llm_provider(settings)` and run CI/tests offline with `LLM_PROVIDER=mock`.
5. **Using heavy GPU-oriented OCR/transformer stacks**: Will exceed the 8 GB RAM CPU-only VPS budget.

## Verification

```powershell
docker compose exec -e LLM_PROVIDER=mock backend pytest -q tests/test_llm* tests/test_pii* tests/test_fixtures*
```

On a Windows host `.venv`, run `$env:LLM_PROVIDER="mock"; pytest -q tests/test_llm* tests/test_pii* tests/test_fixtures*` from `backend/` (in Linux/CI shells, use `LLM_PROVIDER=mock pytest -q ...`).
