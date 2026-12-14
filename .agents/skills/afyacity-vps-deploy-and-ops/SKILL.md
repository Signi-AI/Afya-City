---
name: afyacity-vps-deploy-and-ops
description: >-
  Guides AfyaCity AI's single-VPS (4 vCPU, 8 GB RAM, 80 GB SSD, CPU-only)
  production deployment, HTTPS/TLS reverse proxy, UFW firewall, API rate
  limiting, daily encrypted off-VPS backups with restore drills, Celery Beat
  30-day raw-file retention cleanup, and PDPA 2022 security auditing. Activate
  when working on Week 8 deployment, backups, retention jobs, or VPS hardening.
---

# AfyaCity Single-VPS Deployment, Backups & Operations

## Overview

Covers Week 8 production readiness for AfyaCity AI on a single CPU-only VPS (`4 vCPU, 8 GB RAM, 80 GB SSD`) running Docker Compose — without Kubernetes or microservices — while meeting Tanzania's Personal Data Protection Act (2022) and Mbeya City Council availability (`>= 95%`) and retention requirements.

## Dependencies

- **`AGENTS.md`**: Single-VPS hardware ceiling, 30-day raw-file retention policy, and `.env` protection.
- **`afyacity-stack-dev`**: Local Docker Compose architecture and PostGIS Alembic migration rules.
- **`afyacity-auth-rbac-and-audit`**: Immutable `audit_logs` and encrypted raw-file storage layout.

## Quick Start

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet
```

Verify TLS, health, and service states on the VPS after every release:

```bash
curl -fsS https://<afyacity-domain>/api/v1/health
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
```

## Workflow

### 1. Production Docker Compose Hardening
- Never run `uvicorn --reload` or Vite dev server in production. Serve built `frontend/dist/` static assets behind a lightweight reverse proxy (Caddy or Nginx) with automatic TLS (`HTTPS` on `443`, HTTP `80` redirecting to `443`).
- Keep `postgres` and `redis` bound to `127.0.0.1` or internal Docker networks only — never expose `5432` or `6379` publicly.
- Set explicit Docker container memory limits and restart policies (`unless-stopped`) so OCR/NER spikes stay within the 8 GB RAM envelope.
- Configure UFW firewall on the VPS to allow only SSH (key-only), HTTP (`80`), and HTTPS (`443`).
- Apply API rate limiting on `/api/v1/auth/*` and `/api/v1/uploads/*` at the reverse proxy or FastAPI middleware layer to prevent brute-force login and disk exhaustion.

### 2. Daily Encrypted Off-VPS Backups & Mandatory Restore Drill
- Run a daily automated backup job covering:
  1. Logical PostgreSQL/PostGIS dump (`pg_dump --format=custom`)
  2. Encrypted raw uploads directory (`UPLOAD_STORAGE_DIR`).
- Encrypt backup archives before transferring off-VPS (e.g., `age`, `gpg`, or `restic` with repository encryption). Never store unencrypted database dumps or `.env` secrets in off-VPS buckets.
- **Restore drill is mandatory before UAT sign-off**: restore a backup into a clean staging/test container and verify PostGIS tables, row counts, and `/api/v1/health` return `200 OK`.

### 3. Scheduled 30-Day Raw-File Retention Cleanup (Celery Beat)
- Run a daily Celery Beat task querying approved batches where `raw_delete_after <= now()` and `raw_deleted_at IS NULL`.
- Securely unlink the encrypted raw file from `UPLOAD_STORAGE_DIR`, set `upload_batches.raw_deleted_at = now()`, and append an immutable entry to `audit_logs` (`action="raw_file_retention_deleted"`).
- Retain de-identified `lab_records`, `scrub_report_json`, `ai_call_logs`, and `audit_logs`.
- Keep the task idempotent so re-running it after a partial failure never fails on already-deleted files.

### 4. PDPA 2022 Security Audit & Uptime Monitoring
Verify all six security gates before opening Week 8 UAT:
1. HTTPS enforced with valid certificate and HSTS enabled; `CORS_ORIGINS` restricted strictly to the production origin.
2. Default placeholder secrets (`change_me_*`) absent from production `.env`; `PII_HASH_SALT` and `FILE_ENCRYPTION_KEY` generated with cryptographic randomness and stored outside the database.
3. TOTP MFA active for all `admin` and `cmoh` accounts; `evaluator` verified read-only.
4. Zero raw PII in `ai_call_logs`, `audit_logs`, `scrub_report_json`, container logs, or Redis queues.
5. External uptime monitor polling `GET /api/v1/health` every 1–5 minutes with alerting on `503` / timeouts.
6. Off-VPS backup restore drill documented and passing.

## Common Mistakes

1. **Running dev Compose (`--reload`, Vite dev server, wildcard CORS) on the production VPS**: Wastes RAM, breaks TLS/caching, and widens attack surface.
2. **Backing up only PostgreSQL without testing a restore**: An untested backup is not a backup; always execute and verify a restore drill in Week 8.
3. **Exposing PostgreSQL (`5432`) or Redis (`6379`) on `0.0.0.0`**: Keep data stores strictly private to Docker's internal network or `127.0.0.1`.
4. **Deleting structured `lab_records` during the 30-day raw-file cleanup**: Delete only raw uploaded files; preserve de-identified surveillance records and audit trails.

## Verification

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet
docker stats --no-stream
curl -fsS https://<afyacity-domain>/api/v1/health
```
