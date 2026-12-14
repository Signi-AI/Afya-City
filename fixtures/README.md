# AfyaCity AI — Test & Reference Fixtures

> **Privacy Rule:** All fixtures committed to this repository MUST be **100% synthetic and non-identifying**. Never commit real patient records, real lab numbers, or facility credentials.

## Subdirectories

- `synthetic/` — Synthetic multi-format AMR reports (`reports/` in CSV, XLSX, DOCX, digital PDF, scanned PDF, PNG, JPG with English & Swahili labels), `generate_fixtures.py`, and `ground_truth.json` (including planted PII for scrubber tests).
- `facilities/` — Mbeya City 19-facility registry CSV (with pilot flags and coordinates, added in Week 2).
- `whonet/` — WHONET organism, antibiotic, and specimen dictionaries with aliases (added in Week 4).
