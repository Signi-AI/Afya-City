# AfyaCity AI — Decisions and 2-Month Execution Plan

> **Status:** Active source of truth (supersedes `docs/agent.md` wherever they differ).
> **Date:** 11 December 2026
> **Target Completion:** ~12 February 2027 (8-week build + 5-day UAT buffer)
> **Project Lead:** Alfred (Project Manager & Lead Developer)

---

## 1. Core Architectural & Scope Decisions

| # | Area | Decision |
|---|---|---|
| 1 | Codebase & Data | Start completely from scratch. No code, dictionaries, or data to import from the earlier hospital platform. |
| 2 | Input Formats | Facilities submit **weekly** in whatever format they use. Must accept: scanned images, phone photos, digital PDFs, scanned PDFs, Excel (`.xlsx`/`.xls`), CSV, and Word (`.docx`). A single upload may contain anything from one lab slip to a full weekly table. |
| 6 | LLM Configuration | Use **GPT-6** for now. Model provider and ID must live in config (`LLM_PROVIDER`, `LLM_MODEL`), never hardcoded. Keep behind a provider interface with a `MockProvider` for tests. |
| 9 | Local Languages & Resident Messaging | Local-language integration and resident messaging are **out of scope** for the 2-month build. Keep the database design flexible enough to add `resident_messages` later, but build nothing for it now. |
| 15 | Mobile & Connectivity | Support resumable uploads, phone camera capture/upload, and lightweight responsive pages that work on a low-end Android phone over a slow connection. No full offline PWA. |
| 18 | Hosting | Host on a single **VPS** until further notice. |

---

## 2. Adopted Defaults (Changeable Later)

| # | Area | Default |
|---|---|---|
| 3 | Deduplication | Before PII redaction, compute a salted one-way SHA-256 hash of the lab number / patient number on the server (`PII_HASH_SALT` in env, never in DB). Store only the hash. Duplicate fingerprint = `facility_id + hashed_lab_number + organism + antibiotic + specimen_date`. |
| 4 | Controlled Vocabulary | WHONET codes for organisms and antibiotics. Keep core fields (`facility`, `specimen`, `organism`, `antibiotic`, `result`, `date`) plus optional `age_group`, `sex`, and `patient_setting` (`inpatient`/`outpatient`). Nothing else. |
| 5 | Retention & Deletion | Raw uploaded files are automatically deleted **30 days after batch approval** (configurable via `RAW_FILE_RETENTION_DAYS`). Structured de-identified records are retained. Deletion runs as a scheduled job, and every deletion is recorded in the audit log. |
| 7 | PII Boundary | Local OCR + local PII scrubbing run strictly on our server. **Only de-identified text goes to GPT-6. No images are ever sent to the external LLM API.** Enforced from day one even on synthetic data. |
| 8 | Uncertainty & Provenance | Store per-field confidence scores from structured LLM output plus the exact source text snippet shown beside each extracted row in the review UI. Missing, low-confidence, or out-of-dictionary values are flagged—never guessed. |
| 10 | Statistical Alerts | Pluggable detector interface. Initial method: rolling 4-week resistance rate vs. a 12-week baseline using Wilson confidence intervals, minimum 10 isolates per facility per organism–antibiotic pair. City-level alert triggers when 2 or more facilities show rising resistance for the same pair. Runs in baseline-collection mode until enough historical weeks exist. |
| 11 | Alert Delivery | In-app notifications plus email. No SMS or WhatsApp in this phase. |
| 12 | Alert Feedback | CMOH alert review form capturing: classification (`useful` / `false_alarm`), `action_taken` (`prescribing_review`, `infection_control`, `none`, `other`), and a free-text note. |
| 13 | Authentication | Admin creates accounts. Login via email or username + password. TOTP MFA required for `admin` and `cmoh` roles, optional for other roles. |
| 14 | Batch Approval & Backup | Lab supervisor can edit flagged rows directly; every edit logs before/after JSON values. Admin can assign a backup approver per facility. |
| 16–17 | DHIS2 Integration | Seed Mbeya City's 19 facilities from a static CSV. Implement DHIS2 sync behind an adapter interface with a mock implementation; live DHIS2 connection waits for credentials. |
| 19 | VPS Sizing & Backups | Assume **4 vCPU, 8 GB RAM, 80 GB SSD, CPU-only**. OCR and NER must run acceptably on CPU within this memory budget. Daily encrypted backups shipped off-VPS. |
| 20 | Start Date | Start immediately (Week 1 begins 14 Dec 2026; setup/scaffold starts 11 Dec 2026). |
| 21 | Future Extensibility | Include a `report_type` registry across ingestion/extraction/validation/alerts with only `amr_culture` active during the pilot. |

---

## 3. 8-Week Delivery Plan (14 Dec 2026 – 12 Feb 2027)

Weeks run Monday to Sunday. Week 2 includes Christmas and Week 3 includes New Year (plan for lower capacity).

### Week 1 (14–20 Dec 2026): Foundation
- **Deliverables:** Repo scaffold (FastAPI, SQLAlchemy, Alembic, PostgreSQL + PostGIS, Redis + Celery worker, React + TypeScript + Vite, Docker Compose). CI with lint and tests. OpenAPI -> TypeScript type generation. LLM provider interface with OpenAI and Mock adapters. Full database schema as first migration. Synthetic test reports in every format (English and Swahili labels).
- **Done when:** `docker compose up` runs the whole stack, CI passes, and the schema is migrated.

### Week 2 (21–27 Dec 2026): Auth, Facilities, Upload
- **Deliverables:** Auth, RBAC for all 8 roles, TOTP for `admin`/`cmoh`, audit log middleware. Facility registry seeded from CSV with PostGIS map coordinates. Upload batch flow: resumable chunked upload, phone camera upload, file SHA-256 hashing, encrypted file storage, batch status machine.
- **Done when:** A lab technician can log in on a phone and upload a weekly report; the batch appears with status `uploaded` and the action is in the audit log.

### Week 3 (28 Dec 2026 – 3 Jan 2027): Parsing and PII Scrubbing
- **Deliverables:** Parsers per format: CSV/Excel with column mapping, digital PDF text, Word (`.docx`), and CPU-friendly local OCR for images and scanned PDFs. PII scrubber (regex + NER) with salted hashing of lab numbers. Scrub report saved per batch.
- **Done when:** Every synthetic format becomes de-identified text, and automated tests prove no names, phone numbers, or raw lab numbers appear in anything leaving the server.

### Week 4 (4–10 Jan 2027): Extraction and Validation
- **Deliverables:** GPT-6 structured extraction into lab records with per-field confidence and source snippets. WHONET dictionaries with aliases. Rule-based validation: unknown facility, unknown organism/antibiotic, invalid result, date out of range, duplicates. AI call logging.
- **Done when:** Synthetic batches produce lab records with flags, and an accuracy script reports field-level accuracy against the synthetic ground truth.

### Week 5 (11–17 Jan 2027): Review and Approval
- **Deliverables:** Review UI: extracted rows beside source snippets, flags highlighted, inline edit with logged before/after, approve or reject batch, backup approver support.
- **Done when:** End-to-end cycle works: upload -> extract -> review -> approve. Only approved records are visible to dashboard queries.

### Week 6 (18–24 Jan 2027): Dashboard and Alerts
- **Deliverables:** City dashboard: resistance trends by organism, antibiotic, and facility; PostGIS facility map; weekly reporting compliance per facility. Statistical alert engine (4-week rolling vs. 12-week baseline, Wilson CI, `n >= 10`, >= 2 facilities city-level). Seed 20+ weeks of synthetic history with planted resistance spikes.
- **Done when:** Planted spikes trigger alerts, low-volume noise does not, and the dashboard displays all 6 pilot facilities.

### Week 7 (25–31 Jan 2027): Alert Review, Metrics, DHIS2 Mock
- **Deliverables:** GPT-6 alert summary drafts. CMOH review and feedback workflow. Email notifications. Metrics page: turnaround time, weekly reporting rate, extraction accuracy, alert outcomes. DHIS2 mock adapter and indicator export.
- **Done when:** The CMOH can open an alert, read the draft summary, record a decision, and clinicians receive email notifications. Metrics align with the success thresholds in `docs/agent.md`.

### Week 8 (1–7 Feb 2027): Deploy and Harden
- **Deliverables:** VPS deployment: TLS, firewall, encrypted off-VPS backups with tested restore, scheduled 30-day raw-file retention/deletion job, uptime monitoring, rate limiting. Security audit against data rules. Admin and user documentation. Demo dataset. User acceptance testing (UAT) with at least one real lab technician and supervisor.
- **Done when:** The system runs on the VPS, a backup restore succeeds, and a test user completes a full weekly cycle unassisted.

### Buffer (8–12 Feb 2027)
- Fixes from UAT only. No new features.

---

## 4. Explicitly Out of Scope (2-Month Build)

- Resident health messaging and local languages (Kinyakyusa, Bena, Safwa)
- Live DHIS2 connection (mocked behind adapter interface)
- SMS or WhatsApp notifications
- Full offline PWA
- Cholera or other outbreak report types (kept extensible via `report_type` registry only)
- Formal accuracy gates on real clinical data (pending real labelled reports and NIMR evaluation)
- Scaling beyond the 6 pilot facilities
