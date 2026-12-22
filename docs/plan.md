# AfyaCity AI — 2-Month Execution Plan (8 Weeks + Buffer)

> **Source of Truth:** [decisions.md](./decisions.md) supersedes [agent.md](./agent.md) wherever they differ.  
> **Timeline:** 11 December 2026 – 12 February 2027 (8 build weeks + 5-day UAT buffer)  
> **Lead:** Alfred (Project Manager & Lead Developer) — MUST CITT / `signiAI` Hub  
> **Partner:** Mbeya City Council, Department of Health (Pilot: 6 of 19 public health facilities)

---

## 1. Project Snapshot & Goal

AfyaCity AI is an open-source early-warning system for antimicrobial resistance (AMR) built from scratch for Mbeya City Council. Every week, pilot facilities (2 hospitals, 4 health centres) upload culture reports in varied formats (phone photos, scanned PDFs, digital PDFs, Excel, CSV, Word) in English or Swahili. The platform extracts structured susceptibility records, validates them against rule-based checks, requires lab-supervisor approval before publication, detects rising resistance statistically, and alerts the City Medical Officer of Health (CMOH) and clinicians.

**Primary Target:** Production-ready, UAT-verified system deployed on a single VPS by **12 February 2027**, reducing report-to-dashboard turnaround from up to 90 days to **≤ 48 hours**.

> **Open-Source & Privacy Rule:** All code and documentation are open-source (Apache 2.0). **Never** commit `.env`, API keys, salts, or real patient data to Git.

---

## 2. Tech Stack & Non-Negotiable Architecture Rules

- **Backend:** FastAPI, Pydantic, SQLAlchemy ORM, Alembic migrations
- **Database:** PostgreSQL + PostGIS (facility coordinates & spatial queries)
- **Background Jobs:** Celery (or lightweight queue) + Redis for async OCR, scrubbing, extraction, and scheduled retention cleanup
- **Frontend:** React + TypeScript + Vite, React Router, TanStack Query, Recharts (trends), Leaflet (facility map), mobile-first responsive UI for low-end Android phones over slow connections
- **Type Safety:** Generate TypeScript types directly from FastAPI OpenAPI schema (`openapi-typescript`)
- **Deployment:** Docker Compose on a single **VPS** (assumed **4 vCPU, 8 GB RAM, 80 GB SSD, CPU-only**) — no Kubernetes, no microservices

### Non-Negotiable Rules
1. **Strict PII Boundary (Day One):** Local OCR and local PII scrubbing (regex + NER) run strictly on our server. Before scrubbing, compute a salted one-way hash (`PII_HASH_SALT` in env, never in DB) of lab/patient numbers for deduplication. **Only de-identified text is sent to GPT-6. No images are ever sent to any external LLM API.**
2. **Swappable LLM Interface:** `LLM_PROVIDER` and `LLM_MODEL` (`gpt-6`) live in config—never hardcoded. Maintain an abstract provider interface with `OpenAIProvider` and `MockProvider` (for CI/tests).
3. **Human-in-the-Loop (HITL) Gates:**
   - Lab supervisor must approve a batch before records appear on the dashboard or feed alerts.
   - Missing, low-confidence, or out-of-dictionary values are flagged—never silently guessed.
   - Statistical models (not the LLM) trigger alerts; the LLM only drafts alert summaries for CMOH review.
4. **Controlled Vocabulary:** WHONET codes for organisms and antibiotics; core fields (`facility`, `specimen`, `organism`, `antibiotic`, `result`, `date`) plus optional `age_group`, `sex`, and `patient_setting` (`inpatient`/`outpatient`).
5. **Retention & Audit:** Log every access, batch approval, row edit (before/after JSON), AI call, and file deletion. Automatically delete raw uploaded files **30 days after batch approval** (configurable).
6. **Extensibility:** Route ingestion, extraction, validation, and alerts through a `report_type` registry with only `amr_culture` active during the pilot.

---

## 3. Team Collaboration & Parallel Workstreams

To finish in 8 weeks across the `signiAI` team, divide ownership into four parallel workstreams that sync daily:

| Workstream | Primary Ownership |
|---|---|
| **1. Backend & Data** | FastAPI APIs, Auth/RBAC/TOTP, SQLAlchemy/Alembic schema, audit middleware, validation rules, statistical alert engine, metrics, DHIS2 mock adapter |
| **2. Parsing & AI Pipeline** | Format parsers (CSV/XLSX/DOCX/PDF), CPU-friendly local OCR, Swahili/English PII scrubber + salted hashing, LLM provider interface (`Mock` & `OpenAI`), accuracy eval script |
| **3. Frontend & Mobile UX** | Mobile-first upload & camera capture, resumable chunked uploader, supervisor review/edit screen with source snippets, Recharts + Leaflet city dashboard, CMOH alert review & metrics UI |
| **4. DevOps & QA** | Docker Compose, GitHub Actions CI, OpenAPI-to-TS sync, synthetic multi-format fixtures, VPS provisioning, TLS, firewall, off-VPS encrypted backups & restore testing, UAT support |

### Team Git & Delivery Workflow
- **Branching:** `dev` is the default branch (protected; leave `main` untouched for explicit releases only); work on short-lived feature branches (`feat/w2-be-auth`, `feat/w3-pii-scrubber`, etc.) branched from `dev` and merge into `dev` via small PRs.
- **CI Gate:** Every PR must pass lint, unit/integration tests, Alembic migration checks, and OpenAPI-to-TypeScript drift checks before merge.
- **Daily Cadence:** Small atomic commits + short end-of-day summary of what is done, what is blocked, and what is next.

---

## 4. Week-by-Week Execution Plan (Weeks 1–8 + Buffer)

> Weeks run **Monday to Sunday**. **Week 2** includes Christmas and **Week 3** includes New Year—keep scope focused and avoid non-essential complexity in those two weeks.

### Week 1 (14–20 Dec 2026): Foundation
- **Goal:** Working local dev stack, CI pipeline, full DB schema, LLM abstraction, and synthetic test suite in all formats.
- **Deliverables:**
  - [ ] Repo scaffold: FastAPI, SQLAlchemy, Alembic, PostgreSQL + PostGIS, Redis + Celery worker, React + TypeScript + Vite, Docker Compose, `.env.example`
  - [ ] GitHub Actions CI: Python lint/tests, Alembic migration check, frontend lint/typecheck/build/tests, OpenAPI-to-TS sync check
  - [ ] OpenAPI schema export -> `openapi-typescript` client generation pipeline
  - [ ] LLM provider interface (`OpenAIProvider`, `MockProvider`) enforcing text-only payloads and config-driven `LLM_PROVIDER` / `LLM_MODEL`
  - [ ] `report_type` registry (`amr_culture` active)
  - [ ] Full initial database schema as Alembic migration `0001` (with PostGIS `geography` support)
  - [ ] Synthetic test reports (English & Swahili labels) in all 6 formats: CSV, XLSX, DOCX, digital PDF, scanned PDF, PNG/JPG phone photo + `ground_truth.json` with planted PII list
- **Dependencies:** None (all synthetic).
- **Done when:** `docker compose up` starts the full stack cleanly, CI passes, and Alembic migrates up and down cleanly.

### Week 2 (21–27 Dec 2026 — Christmas Week, Lower Capacity): Auth, Facilities, Upload
- **Goal:** Secure login, RBAC, seeded facilities, and reliable mobile/resumable report uploads.
- **Deliverables:**
  - [ ] Auth & RBAC for all 8 roles (`lab_tech`, `lab_supervisor`, `facility_manager`, `cmoh`, `city_health_staff`, `clinician`, `admin`, `evaluator`); admin account creation; login via email or username + password
  - [ ] TOTP MFA (required for `admin` and `cmoh`, optional for others)
  - [ ] Immutable audit log middleware recording auth, views, uploads, approvals, edits, and exports
  - [ ] Facility registry seeded from 19-facility CSV (PostGIS coordinates, pilot flag) + backup approver assignment table/endpoints
  - [ ] Lightweight chunked resumable upload API (`init` / `chunk` / `complete` with SHA-256 verification), encrypted file storage at rest, and batch status machine (`uploaded` -> `parsing` -> `scrubbed` -> `extracting` -> `needs_review` -> `approved` / `rejected`)
  - [ ] Mobile-first React upload page supporting file picker and direct Android phone camera capture over slow connections
- **Dependencies:** **19-facility CSV from Alfred** (pilot flags + coordinates + DHIS2 IDs if known).
- **Watch-out:** Keep resumable uploads simple (custom chunked endpoints rather than a heavy `tus` server) to fit holiday capacity.
- **Done when:** A lab technician can log in on a phone, upload a weekly report (file or camera photo), and the batch appears as `uploaded` with an entry in `audit_logs`.

### Week 3 (28 Dec 2026 – 3 Jan 2027 — New Year Week, Lower Capacity): Parsing & PII Scrubbing
- **Goal:** Convert every supported upload format into de-identified text on our server with provable zero PII leakage.
- **Deliverables:**
  - [ ] Format parsers: CSV/Excel (with flexible column mapping), digital PDF text extraction, Word (`.docx`) tables/paragraphs
  - [ ] CPU-friendly local OCR for scanned PDFs and phone photos/images (e.g., Tesseract or ONNX RapidOCR tuned for 4 vCPU / 8 GB RAM)
  - [ ] Salted one-way SHA-256 hashing of lab/patient numbers (`PII_HASH_SALT` from env) *before* redaction
  - [ ] Local PII scrubber (regex + lightweight NER + Tanzanian/Swahili patterns for names, `+255`/`06x`/`07x` phones, Swahili labels like `Jina la Mgonjwa`, `Namba ya Maabara`)
  - [ ] Scrub report persisted per batch (`scrub_report_json`); Celery task wiring (`uploaded` -> `parsing` -> `scrubbed`)
  - [ ] Automated PII leakage test suite verifying zero planted PII strings survive in any scrubbed output
- **Dependencies:** Week 2 upload storage; real/anonymized sample reports from Alfred (if available; synthetic suite unblocks development).
- **Watch-out:** Benchmark OCR + NER peak RAM on simulated 4 vCPU / 8 GB limits so Postgres/Redis/API are never OOM-killed.
- **Done when:** Every synthetic format converts to de-identified text, scrub reports are saved, and automated tests prove zero names, phone numbers, or raw lab numbers appear in anything leaving the server.

### Week 4 (4–10 Jan 2027): Extraction & Validation
- **Goal:** Structured GPT-6 extraction with provenance, WHONET mapping, rule-based validation, and accuracy benchmarking.
- **Deliverables:**
  - [ ] Seed WHONET organism & antibiotic dictionaries (with common abbreviations and Swahili aliases) + specimen types
  - [ ] Structured LLM extraction (`amr_culture`) returning core fields (`facility`, `specimen`, `organism`, `antibiotic`, `result`, `date`) + optional `age_group`, `sex`, `patient_setting`, per-field confidence scores, and exact source text snippets
  - [ ] Rule-based validator flagging (never auto-fixing): unknown facility, unknown organism/antibiotic, invalid S/I/R result, out-of-range dates, missing fields, low confidence, and duplicates (`facility + lab_number_hash + organism + antibiotic + specimen_date`)
  - [ ] AI call logging (`ai_call_logs`: provider, model, prompt version, input hash, token counts, latency, status)
  - [ ] Automated field-level accuracy & duplicate-detection evaluation script against `fixtures/synthetic/ground_truth.json`
- **Dependencies:** Week 3 scrubbed text; **OpenAI API key + exact live `LLM_MODEL` string from Alfred**.
- **Done when:** Synthetic batches produce structured `lab_records` with validation flags, AI calls are logged, and the accuracy script reports field-level extraction and duplicate detection metrics.

### Week 5 (11–17 Jan 2027): Review & Approval
- **Goal:** Complete human-in-the-loop review and approval workflow gating all dashboard data.
- **Deliverables:**
  - [ ] Mobile-friendly Review & Approval UI: extracted rows displayed alongside exact source text snippets, validation issues & low-confidence fields highlighted
  - [ ] Inline editing of flagged rows by lab supervisor (or assigned backup approver) with mandatory before/after JSON diff logged in `lab_record_edit_logs` and re-validation
  - [ ] Batch approve / reject actions transitioning `needs_review` -> `approved` / `rejected`, stamping `approved_by` and `approved_at` (for 48h turnaround SLA)
  - [ ] Strict query guard / DB scope ensuring **only approved records** feed dashboard analytics and alert calculations
- **Dependencies:** Week 4 extraction & validation; Week 2 backup approver assignment.
- **Done when:** Full end-to-end cycle works (upload -> parse/scrub -> extract/validate -> review/edit -> approve), and unapproved/rejected batches never appear in dashboard queries.

### Week 6 (18–24 Jan 2027): Dashboard & Alerts (+ Early VPS Prep)
- **Goal:** Live city AMR dashboard, statistical rising-resistance detector, and early VPS/UAT readiness.
- **Deliverables:**
  - [ ] City Dashboard UI (Recharts + Leaflet): resistance rate trends by organism, antibiotic, and facility; PostGIS city facility map; weekly reporting compliance tracker per pilot facility
  - [ ] Pluggable statistical alert engine with initial detector: rolling 4-week resistance rate vs. 12-week baseline, Wilson confidence interval, `n >= 10` isolates per facility/organism/antibiotic pair; city-level alert when ≥ 2 facilities rise for the same pair; baseline-collection mode when history is insufficient
  - [ ] Seed script generating 20+ weeks of synthetic multi-facility history with planted resistance spikes and realistic low-volume health-centre noise
  - [ ] **Early Ops Prep:** Provision VPS, DNS/subdomain, and schedule Week 8 UAT participants
- **Dependencies:** Week 5 approved records; **VPS access, domain, off-VPS backup target, and UAT booking from Alfred**.
- **Done when:** Planted spikes trigger facility/city alerts, low-volume noise does not trigger false alerts, and the dashboard accurately renders all 6 pilot facilities.

### Week 7 (25–31 Jan 2027): Alert Review, Metrics & DHIS2 Mock
- **Goal:** Complete CMOH alert action loop, clinician email notifications, evaluation metrics page, and DHIS2 mock export.
- **Deliverables:**
  - [ ] GPT-6 plain-language alert summary drafts triggered on new statistical alerts (logged in `ai_call_logs`)
  - [ ] CMOH alert review UI & API: classify (`useful` / `false_alarm`), record `action_taken` (`prescribing_review`, `infection_control`, `none`, `other`), add review note, and dispatch alerts
  - [ ] In-app notifications + SMTP email delivery to clinicians (no SMS/WhatsApp)
  - [ ] Evaluation Metrics page aligned with `docs/agent.md` thresholds: report-to-dashboard turnaround time (≤ 48h), weekly facility reporting rate (≥ 80%), extraction accuracy from eval runs, and alert usefulness / false-alarm rates
  - [ ] DHIS2 adapter interface + Mock implementation (`pull_mfl` & weekly `push_indicators` export with `dhis2_sync_logs`)
- **Dependencies:** Week 6 alert engine; **SMTP credentials and pilot user roster from Alfred**.
- **Done when:** CMOH can open an alert, read the LLM summary draft, submit a review decision, clinicians receive email notifications, and the Metrics page reflects all pilot KPIs.

### Week 8 (1–7 Feb 2027): Deploy, Harden & UAT
- **Goal:** Production VPS deployment, security/backup verification, documentation, and real-user UAT.
- **Deliverables:**
  - [ ] Production Docker Compose + reverse proxy with automatic TLS (HTTPS), UFW firewall, and API rate limiting
  - [ ] Daily encrypted off-VPS backup script + **tested restore drill** verifying DB + storage recovery
  - [ ] Scheduled Celery Beat job deleting raw uploaded files 30 days after `approved_at` (with audit log entries) + uptime/health monitoring
  - [ ] Security & privacy pass against Tanzania PDPA 2022 / `docs/agent.md` data rules (RBAC boundaries, encryption, audit completeness, zero PII in LLM/app logs)
  - [ ] Admin & user guides + sanitized demo dataset
  - [ ] **User Acceptance Testing (UAT)** with at least one real lab technician and one lab supervisor
- **Dependencies:** Week 7 completion; provisioned VPS/domain/backups and confirmed UAT staff.
- **Done when:** The full stack runs on the VPS over HTTPS, a backup restore test passes, and a real test user completes a full weekly reporting cycle unassisted.

### Buffer Week (8–12 Feb 2027): UAT Fixes & Handover
- **Goal:** Stabilize and sign off for 12 February 2027 delivery.
- **Rules:** **Feature freeze.** Only bug fixes, UX clarifications, and threshold/parser adjustments discovered during Week 8 UAT.

---

## 5. External Inputs Schedule (What Must Be Provided & When)

| Needed By | Item | Details / Format | Blocks |
|---|---|---|---|
| **Week 2 (Mon 21 Dec)** | **Mbeya 19-facility CSV** | Name, facility type (`hospital`/`health_centre`/`dispensary`), ward, lat/lng, DHIS2 `organisationUnit` ID (if known), `is_pilot` flag (6 facilities) | Facility seeding & PostGIS map |
| **Week 3 (Mon 28 Dec)** *(recommended)* | **3–5 anonymized sample reports** | Representative real layouts & Swahili headers (images, PDFs, Excel/CSV, Word) | Tuning real-world OCR & PII regexes |
| **Week 4 (Mon 4 Jan)** | **OpenAI API key & live model ID** | Active API key + exact `LLM_MODEL` string accessible on the account | Live GPT-6 extraction & accuracy testing |
| **Week 6 (Mon 18 Jan)** | **VPS, domain, backup target, UAT booking** | SSH access (4 vCPU / 8 GB RAM / 80 GB SSD), DNS subdomain, off-VPS encrypted backup destination, scheduled Week 8 lab tech & supervisor | On-time Week 8 deploy & UAT |
| **Week 7 (Mon 25 Jan)** | **SMTP credentials & pilot user roster** | SMTP host/port/user/password/from-address + initial pilot user names, emails/usernames, roles, facility assignments | Email alert notifications & UAT accounts |

---

## 6. Core Data Model Summary

| Domain | Tables |
|---|---|
| **Auth & Access** | `roles`, `users`, `facility_backup_approvers` |
| **Facilities & DHIS2** | `facilities` (PostGIS `Point`), `dhis2_sync_logs` |
| **WHONET Vocabularies** | `organisms`, `antibiotics`, `specimens` |
| **Ingestion & Review** | `upload_batches`, `upload_chunks`, `lab_records`, `lab_record_edit_logs`, `validation_issues` |
| **Surveillance** | `alerts`, `resident_messages` *(schema-only placeholder for post-pilot)* |
| **Governance & Eval** | `ai_call_logs`, `audit_logs`, `eval_runs` |

---

## 7. Key Technical Risks & Mitigations

| Risk | Why It Matters | Mitigation |
|---|---|---|
| **Holiday capacity (Weeks 2–3)** | Christmas & New Year reduce active team hours | Keep Week 2 resumable upload minimal; lock core schema in Week 1 so Week 2–3 work stays decoupled |
| **8 GB RAM CPU ceiling on VPS** | Heavy OCR + transformer NER alongside Postgres/Redis/API can OOM | Use CPU-light OCR (Tesseract or ONNX RapidOCR) + lightweight NER/regex; benchmark peak RSS in Week 3 |
| **PII leakage on scans/photos** | Patient names/IDs appear in headers or handwritten notes | Local OCR + PII scrubber runs on server before any LLM call; automated PII-leak CI tests; raw files deleted after 30 days |
| **Low-volume health-centre alert noise** | Small weekly isolate counts cause false resistance spikes | Enforce `n >= 10` isolates + Wilson CI + 12-week baseline + multi-facility confirmation rule |
| **Late VPS / UAT logistics** | Waiting until Week 8 to procure server or book lab staff slips the 12 Feb deadline | Pull VPS, DNS, backup credentials, and UAT scheduling forward into Week 6 |

---

## 8. Explicitly Out of Scope (2-Month Build)

Per [decisions.md](./decisions.md):
- Resident health messaging and local languages (Kinyakyusa, Bena, Safwa)
- Live DHIS2 connection (mocked behind adapter interface)
- SMS or WhatsApp notifications
- Full offline PWA
- Cholera or other outbreak report types (kept extensible via `report_type` registry only)
- Formal accuracy gates on real clinical data (requires real labelled reports and NIMR evaluation)
- Scaling beyond the 6 pilot facilities
