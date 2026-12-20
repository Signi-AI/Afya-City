# AfyaCity AI

Early-warning antimicrobial resistance (AMR) surveillance platform for **Mbeya City Council, Department of Health** (Mbeya, Tanzania), led by **Mbeya University of Science and Technology (MUST)** through its Centre for Innovation and Technology Transfer (CITT) and the `signiAI` innovation hub.

---

## Overview

Public health facilities in Mbeya City generate microbiology and resistance reports across incompatible formats—scanned paper slips, phone photos, PDFs, spreadsheets, and Word documents—in English and Swahili. Compiling a city-wide resistance picture manually has taken up to 90 days, leaving clinicians prescribing without timely local evidence.

AfyaCity AI standardizes weekly facility submissions into a single validated city dashboard, detects rising resistance using deterministic statistical models, and equips the City Medical Officer of Health (CMOH) and clinicians to act within **48 hours** of upload.

---

## Project Status & Pilot Scope

- **Current Phase:** Pre-implementation planning (8-week delivery cycle: 14 December 2026 – 12 February 2027).
- **Pilot Footprint:** 6 of Mbeya City's 19 government health facilities (2 hospitals, 4 health centres).
- **Target Turnaround:** Report upload to approved dashboard visibility in `<= 48 hours`.
- **Extensibility:** Built with a `report_type` registry (`amr_culture` active in the pilot) so future surveillance streams such as cholera outbreak reporting can be added without re-architecting the pipeline.

---

## Weekly Surveillance Workflow

1. **Upload:** A facility lab technician uploads the week's culture report (phone photo, scanned or digital PDF, Excel, CSV, or Word) via a mobile-friendly resumable uploader.
2. **Local Parsing & PII Scrubbing:** On our server, format parsers or CPU-local OCR extract raw text. A salted one-way SHA-256 hash of any lab/patient number is computed for deduplication, and all patient identifiers are scrubbed before any external call.
3. **Structured Extraction:** A swappable language model extracts standardized fields (`facility`, `specimen`, `organism`, `antibiotic`, `result` [S/I/R], `date`, plus optional `age_group`, `sex`, and `patient_setting`) mapped to WHONET codes, with per-field confidence scores and exact source text snippets.
4. **Rule-Based Validation:** Deterministic rules check facility codes, WHONET vocabularies, date ranges, and duplicate fingerprints. Issues and low-confidence fields are flagged for review—never silently guessed or auto-fixed.
5. **Supervisor Approval:** The facility lab supervisor (or designated backup approver) reviews flagged rows beside source snippets, edits if needed (all edits logged with before/after values), and approves the batch. **Only approved records appear on the dashboard.**
6. **Statistical Alerting:** Deterministic trend models—rolling 4-week resistance rate vs. 12-week baseline using Wilson confidence intervals (`n >= 10` isolates per facility–organism–antibiotic pair, with city-level alerts when two or more facilities rise together)—detect anomalies.
7. **CMOH Review & Notification:** The language model drafts a plain-language summary of each alert. The CMOH reviews, classifies (`useful` / `false_alarm`), records actions (`prescribing_review`, `infection_control`, `none`, `other`), and dispatches in-app and email notifications to clinicians.

---

## AI Boundaries & Safeguards

- **Strict Text-Only Boundary:** Local OCR and PII scrubbing run strictly on our server. Only de-identified text is sent to the external LLM API; **images are never transmitted externally**.
- **Scope Limits:** The language model only extracts structured lab fields and drafts plain-language alert summaries. It **never** diagnoses patients, recommends individual treatment, or triggers alerts.
- **Provider Abstraction:** LLM integration sits behind a provider interface configured via `LLM_PROVIDER` and `LLM_MODEL`, with a deterministic `MockProvider` for offline development and CI.
- **Full Provenance:** Every AI call (provider, model, prompt version, input hash, token counts, latency) is logged for audit and evaluation.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend API | FastAPI, Pydantic, SQLAlchemy ORM, Alembic |
| Database | PostgreSQL with PostGIS |
| Background Jobs | Celery and Redis |
| Frontend | React, TypeScript, Vite, React Router, TanStack Query, Recharts, Leaflet |
| API Contract | OpenAPI schema -> `openapi-typescript` & `openapi-fetch` |
| Deployment | Docker Compose on a single VPS (4 vCPU, 8 GB RAM, 80 GB SSD) |

---

## Documentation

| Document | Purpose |
|---|---|
| [docs/decisions.md](docs/decisions.md) | Architectural decisions, adopted defaults, and 2-month scope (source of truth) |
| [docs/plan.md](docs/plan.md) | Full 8-week execution plan, team workstreams, external dependencies, and risks |
| [docs/milstone/first_week/week1.md](docs/milstone/first_week/week1.md) | Week 1 (Foundation) engineering milestone and task breakdown |
| [docs/milstone/first_week/week1_summary.md](docs/milstone/first_week/week1_summary.md) | Week 1 completion summary, verification record, and handover |
| [docs/milstone/second_week/week2.md](docs/milstone/second_week/week2.md) | Week 2 (Auth, Facilities, Audit & Upload) engineering milestone |
| [docs/agent.md](docs/agent.md) | Original project brief, evaluation thresholds, and 24-month grant context |

---

## Data Governance & Security

- **Regulatory Compliance:** Designed to comply with Tanzania's Personal Data Protection Act (2022), institutional ethics approvals, and City Council data-sharing agreements.
- **Access & Audit:** Role-based access control across 8 roles, TOTP multi-factor authentication required for `admin` and `cmoh` roles, and immutable audit logging for data access, edits, approvals, exports, and deletions.
- **Encryption & Retention:** Encrypted in transit (TLS) and at rest; daily encrypted off-VPS backups; raw uploaded files automatically deleted 30 days after batch approval.
- **Data Ownership:** Mbeya City Council and participating health facilities retain ownership of all contributed health data.
- **Repository Hygiene:** Never commit `.env`, API keys, cryptographic salts, or real patient records to this repository.

---

## Contributing

1. Branch from `dev` (the default branch; leave `main` untouched) using short-lived feature branches (for example, `feat/w2-be-auth` or `feat/w2-fe-upload`) and open pull requests against `dev`.
2. Keep commits small and focused; ensure linting, type checks, migrations, and automated tests pass in CI before opening or merging a pull request.
3. Use only synthetic, explicitly non-identifying test fixtures. Never introduce real patient data or facility credentials into tests or documentation.

---

## Partners & License

- **Lead Institution:** Mbeya University of Science and Technology (MUST) — CITT & `signiAI` Hub
- **Government Partner:** Mbeya City Council, Department of Health
- **Evaluation Partner:** NIMR-Mbeya Medical Research Centre
- **License:** [Apache License 2.0](LICENSE)
