# AfyaCity AI: project brief for the coding agent

Read this whole brief before doing anything. Do not write code in this first session. Your job right now is to understand the project, tell me what you understood, list what is unclear, and then help me plan a roadmap.

I'm Alfred, project manager and lead developer. The system does not exist yet. We are building it from scratch.

---

## 1. What the project is

AfyaCity AI is an early-warning system for antibiotic resistance (AMR) for **Mbeya City Council, Department of Health**, in Mbeya, Tanzania. It is led by Mbeya University of Science and Technology (MUST) through its Centre for Innovation and Technology Transfer (CITT) and the signiAI hub. It is funded through the "Cities Deliver: AI Solutions for Public Service Delivery" open call (Rockefeller Foundation and OpenAI Foundation), Seed track, 24 months, May 2027 to April 2029.

In one line: collect AMR lab results from city health facilities, clean them into one format, track the resistance trend across the city, and alert the City Health Department early so they can act.

The point is the last part. A report nobody acts on is useless. When the dashboard shows that, say, *Klebsiella pneumoniae* resistance to an antibiotic is rising in three facilities at once, the City Medical Officer of Health reviews it and tells clinicians to review prescribing and tighten infection control across the city.

## 2. The problem

- Mbeya City has 19 government health facilities serving about 541,603 residents (2022 census).
- Facilities report lab results in different formats: scanned paper, PDFs, spreadsheets, in English or Swahili.
- Compiling a resistance report by hand took up to 90 days. By then, clinicians had been prescribing without local evidence for three months.
- Common organisms in local data: *E. coli*, *K. pneumoniae*, *S. aureus*. 86% of priority isolates resistant to ampicillin, 66% to amoxicillin-clavulanic acid.
- Data problems seen before: inconsistent formats, missing facility IDs, duplicate records.

## 3. Scope of the pilot

- **6 facilities** out of 19: 2 hospitals and 4 health centres. Mbeya Referral Regional Hospital is expected to be one of them.
- Target reach: about 162,000 residents (this figure was a placeholder in the application; treat as approximate).
- At month 24, decide whether to expand to all 19 facilities.

## 4. How one weekly cycle works

1. A **lab technician** at a facility uploads that week's culture results (often a scanned report listing bacteria and antibiotic results).
2. The **language model** extracts structured fields: facility, specimen, organism, antibiotic, result (S/I/R), date. Patient identifiers are removed **before** any text is sent to the model.
3. **Rule-based checks** validate each record: facility exists in the DHIS2 master facility list, IDs present, no duplicates, values in allowed ranges. Problems are flagged, not silently fixed.
4. The **lab supervisor** reviews and approves the batch. Nothing reaches the dashboard without approval.
5. Approved records feed the **city dashboard**, which combines all facilities.
6. **Statistical trend models** (not the language model) detect rising resistance and raise an alert.
7. The language model drafts a **plain-language summary** of the alert.
8. The **City Medical Officer of Health** reviews the summary and decides what action to take and who to alert.
9. Optional: health messages for residents, drafted by the model from Department-approved guidance, in Swahili and local languages (Kinyakyusa, Bena, Safwa). A message goes out only after Department approval and native-speaker review. If a local-language version fails review, use Swahili.

The same pipeline should be extendable later to outbreak reports such as cholera. Design for that, but don't build it in the pilot unless I say so.

## 5. What the AI does and does not do

The language model (the application names OpenAI's GPT-6.2 Sol, called through the API) does three jobs only:

- extract and standardise lab report data into structured records
- draft plain-language summaries of alerts for managers
- draft resident health messages from approved guidance

It **never** diagnoses, never recommends treatment for an individual patient, and never triggers alerts. Alerts come from statistics. Every model output is reviewed by a person and logged. No invented values may ever reach the dashboard: if the model isn't sure, the record goes to human review.

Keep the model behind a provider interface. The application also mentions Meta Llama as a possible model, so swapping providers must be a config change, not a rewrite.

## 6. Users and roles

| Role | What they do |
|---|---|
| Lab technician (per facility) | Uploads reports, fixes flagged records |
| Lab supervisor (per facility) | Approves batches before they go to the dashboard |
| Facility manager | Views own facility's data and reporting status |
| City Medical Officer of Health | Views city dashboard, reviews alerts and summaries, approves actions and resident messages |
| City Health Department staff | Views dashboard, monthly reviews |
| Clinicians | Receive alerts and guidance |
| Admin (MUST team) | Users, facilities, system settings |
| Evaluator (NIMR-Mbeya) | Read-only access to metrics and logs for evaluation |

Expect fewer than 1,000 users in total.

## 7. Tech stack (decided)

- **Backend:** FastAPI, Pydantic, SQLAlchemy ORM, Alembic migrations
- **Database:** PostgreSQL with PostGIS (facility map)
- **Background jobs:** Celery or a simple queue with Redis, because extraction of a scanned report can take seconds and must not block the upload request
- **Frontend:** React + TypeScript, Vite, React Router, TanStack Query, Recharts for trend charts, Leaflet for the facility map
- **Types:** generate frontend types from FastAPI's OpenAPI schema (e.g. `openapi-typescript`) so backend and frontend stay in sync
- **Deployment:** Docker Compose on a single server. Hosting (MUST servers or a cloud provider and region) is not decided yet.

No microservices, no Kubernetes. Keep it simple enough for student developers from signiAI to maintain.

## 8. Integrations

- **DHIS2:** read the master facility list to validate records; push validated indicators back so we complement the national system instead of running a parallel one. Access permissions are not obtained yet.
- **OCR:** scanned reports need text extraction before the model, or a model that reads images directly. Not decided.

## 9. Data rules (non-negotiable)

- Tanzania Personal Data Protection Act, 2022, plus ethics approvals and a data-sharing agreement with the City Council.
- Remove or pseudonymise patient identifiers before storage where possible, and always before sending anything to an external model.
- Encrypt in transit and at rest. Role-based access. Audit log of every access and every AI call.
- Agreed retention periods and secure deletion.
- Mbeya City Council and facilities own their data. The Council owns the dashboard.
- Grant requirement: our code, models and documentation are published under an open-source licence. Never commit secrets or real patient data to the repo.

## 10. Success thresholds (from the application, these define "done")

Model, the gate before real users rely on it:
- ≥ 95% extraction accuracy on key fields (organism, specimen, antibiotic result) against expert-verified records
- ≥ 90% accuracy on Swahili reports
- ≥ 95% duplicate detection
- ≥ 90% sensitivity for rising-resistance alerts, with false alerts tracked

Product:
- ≥ 95% system availability
- report-to-dashboard time ≤ 48 hours (baseline: 90 days)
- ≥ 80% of pilot facilities reporting weekly
- ≥ 80% of users rating it useful and easy to use
- ≥ 90% comprehension of resident messages in testing

The system must therefore produce these metrics itself: extraction accuracy against a labelled test set, upload and approval timestamps, reporting rates per facility, alert logs with outcomes.

## 11. Grant timeline

- **Months 1–6:** city MoU, data-sharing agreement, ethics approvals, DHIS2 connection, labelled English and Swahili test sets
- **Months 7–18:** weekly reporting from the 6 pilot facilities, monthly dashboard reviews with the City Medical Officer
- **Months 19–24:** independent evaluation by NIMR-Mbeya Medical Research Centre, then the decision on scaling to 19 facilities
- Progress reports at months 12 and 24

The software has to be usable for real weekly reporting by month 7.

## 12. Known gaps and inconsistencies

The application is already submitted and won't change. Plan around these:
- The application names GPT-6.2 Sol in most places and Meta Llama in one place.
- One section says "beyond five facilities"; the pilot is six.
- Reach figure (162,000) and the specific pilot facilities are placeholders.
- Hosting location not chosen.
- No method chosen yet for the statistical alert model.
- Real report samples from the facilities are not in hand yet.

---

## What I want from you in this session

1. **Play it back.** Summarise the project in your own words in under 200 words, so I can check you understood it.
2. **Questions.** List everything that is unclear or that you need decided before building. Group them: data, AI, alerts, users, integrations, hosting, other.
3. **Architecture.** Propose the components and how data flows between them (a Mermaid diagram is fine). Keep it to what the pilot needs.
4. **Data model draft.** Main tables and key fields only (facility, upload batch, lab record, organism, antibiotic, result, alert, user, role, audit log, and anything else you think is needed).
5. **Roadmap.** Break the build into phases with milestones, mapped to the grant timeline in section 11. For each phase: what gets built, what it depends on, and how we know it's done. Flag which phases are blocked by things outside our control (approvals, DHIS2 access, sample reports).
6. **Risks.** The technical risks you see, and what we should prototype first to reduce them.

Don't start coding until I approve the roadmap.