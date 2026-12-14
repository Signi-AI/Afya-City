---
name: afyacity-git-workflow
description: >-
  Guides AfyaCity AI's issue-to-PR workflow, branch naming, atomic commits,
  pre-PR verification checklist (lint, tests, Alembic migration check, OpenAPI
  drift check, PII/secret scan), and end-of-day team sync format. Activate
  before creating branches, committing changes, opening PRs, or preparing
  handover summaries.
---

# AfyaCity Git & PR Workflow

## Overview

Keeps `main` always deployable across parallel `signiAI` engineering tracks (Backend/Data, Parsing/AI, Frontend/Mobile, DevOps/QA) while preventing accidental commits of secrets, `.env` files, real patient data, or internal documents.

## Dependencies

- **`AGENTS.md`**: Source of code quality and repository hygiene rules.
- **`afyacity-stack-dev`**: Used for Alembic migration and stack health checks before PRs.
- **`afyacity-openapi-sync`**: Used for OpenAPI-to-TypeScript drift verification before PRs.

## Quick Start

Check your active branch and working tree before editing any file:

```powershell
git branch --show-current
git status -sb
```

If you are on `main`, stop and create a focused branch from `main` first:

```powershell
git checkout main
git pull origin main
git checkout -b feat/w1-be-schema
```

## Workflow

### 1. Branch Naming Convention
- Feature work: `feat/w<week>-<track>-<short-topic>` (e.g., `feat/w1-be-schema`, `feat/w2-auth-rbac`, `feat/w3-pii-scrubber`, `feat/w5-fe-review`)
- Bug fixes: `fix/<short-topic>` (e.g., `fix/postgis-alembic-filter`)
- Tooling, docs, or DX: `chore/<short-topic>` (e.g., `chore/w1-agent-skills`)

Never push directly to `main`.

### 2. Commit Hygiene
- Keep commits small, atomic, and scoped to one logical change.
- Write concise, imperative commit messages referencing the issue when applicable (e.g., `feat(backend): add initial postgis schema migration (#3)`).
- Inspect `git diff --cached` before committing to ensure no debug code, stray comments, or temporary files are staged.

### 3. Mandatory Pre-PR Verification Checklist
Run every applicable check before opening or updating a PR:

1. **Backend lint & tests** (via Docker Compose or an activated `.venv`):
   ```powershell
   docker compose exec backend ruff check .
   docker compose exec -e LLM_PROVIDER=mock backend pytest -q
   ```
   On a Windows host `.venv`, run `$env:LLM_PROVIDER="mock"; pytest -q` from `backend/` (in Linux/CI shells, use `LLM_PROVIDER=mock pytest -q`).
2. **Alembic migration round-trip** (whenever models or migrations changed):
   ```powershell
   docker compose exec backend alembic upgrade head
   docker compose exec backend alembic downgrade base
   docker compose exec backend alembic upgrade head
   ```
3. **Frontend lint, typecheck, tests & build**:
   ```powershell
   cd frontend
   npm run lint
   npx tsc -b --noEmit
   npm run build
   ```
   (Run `npm test` once Vitest is configured in `FE-4`.)
4. **OpenAPI drift check** (whenever backend routes/schemas changed):
   Regenerate `openapi.json` and `frontend/src/api/schema.d.ts`, then confirm `git diff --exit-code frontend/src/api/schema.d.ts` after committing regenerated types.
5. **Privacy, secret & hygiene scan**:
   ```powershell
   git status --ignored -s
   git diff --cached --name-only
   ```
   Verify none of these are staged: `.env`, `storage/*` (except `storage/.gitkeep`), `docs/other/*`, real patient names/phones/lab numbers, or live API keys/salts.
6. **Code quality self-check**:
   Confirm diff has clean formatting, clear variable/function names, zero unnecessary/multi-line/nonsense comments, and no speculative over-engineering.

### 4. PR Description & End-of-Day Sync Format
Link the GitHub issue (`Closes #<id>` or `Refs #<id>`) and include a concise test summary. For daily team syncs, use:

```markdown
- **Done:** <completed items + PR/commit links>
- **Blocked:** <external inputs or cross-track blockers, or None>
- **Next:** <immediate next task>
```

## Common Mistakes

1. **Working directly on `main`**: Always check `git branch --show-current` first; switch to a short-lived feature branch.
2. **Staging `docs/other/` or `.env` via `git add .`**: Stage specific paths (`git add backend/app/...`) and review `git status -sb` before committing.
3. **Opening a PR with stale `frontend/src/api/schema.d.ts`**: Whenever a backend Pydantic model or route changes, regenerate OpenAPI types in the same PR.
4. **Using Windows `gh` CLI API commands when corporate/local TLS breaks Go certs**: Use `git` for branch/push operations; if GitHub REST API automation fails under `gh` due to `x509: certificate signed by unknown authority`, use Python `urllib.request` with the token from `gh auth token` (never print the token).

## Verification

```powershell
git branch --show-current
git status -sb
git diff --stat
```
