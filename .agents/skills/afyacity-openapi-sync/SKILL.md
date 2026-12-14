---
name: afyacity-openapi-sync
description: >-
  Keeps FastAPI OpenAPI schemas and frontend TypeScript API types strictly in
  sync via backend/scripts/export_openapi.py, openapi-typescript
  (frontend/src/api/schema.d.ts), openapi-fetch, and CI drift checks. Activate
  whenever adding or modifying FastAPI routes, query parameters, request
  bodies, or Pydantic response models.
---

# AfyaCity OpenAPI-to-TypeScript Contract Sync

## Overview

FastAPI is the single source of truth for the HTTP API contract. Frontend TypeScript types are generated directly from FastAPI's OpenAPI 3.x schema into `frontend/src/api/schema.d.ts` and consumed via `openapi-fetch` in `frontend/src/api/client.ts`. Hand-written duplicate API interfaces are temporary scaffolding only and must be replaced by generated types once `BE-4` and `FE-3` land.

## Dependencies

- **`afyacity-backend-patterns`**: Ensures every route defines explicit `response_model` and typed Pydantic v2 schemas.
- **`afyacity-frontend-mobile`**: Consumes the typed `apiClient` with TanStack Query.

## Quick Start

```powershell
python backend/scripts/export_openapi.py --output backend/openapi.json
cd frontend
npm run gen:api
npm run lint
npm run build
```

## Workflow

### 1. Offline OpenAPI Export (`backend/scripts/export_openapi.py`)
- Export directly from `app.openapi()` without starting `uvicorn`, PostgreSQL, or Redis.
- Write deterministic JSON (`json.dumps(schema, indent=2, sort_keys=True) + "\n"`) so git diffs stay minimal and reproducible across Windows and Linux CI runners.
- Ensure every FastAPI endpoint has:
  - Explicit `response_model=...`
  - Clean `operation_id` or descriptive function name
  - Explicit Pydantic models (avoid untyped `dict[str, Any]` responses).

```python
import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app


def export_openapi_schema(output_path: Path) -> None:
    schema = app.openapi()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(schema, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=BACKEND_DIR / "openapi.json")
    args = parser.parse_args()
    export_openapi_schema(args.output)


if __name__ == "__main__":
    main()
```

### 2. Generate Frontend Types & Wire Typed Client
- Configure `"gen:api": "openapi-typescript ../backend/openapi.json -o src/api/schema.d.ts"` in `frontend/package.json`.
- Exclude `src/api/schema.d.ts` in `frontend/.oxlintrc.json` (`"ignorePatterns": ["src/api/schema.d.ts"]`) because it is auto-generated.
- Never hand-edit `frontend/src/api/schema.d.ts`; always regenerate from FastAPI.
- Use `openapi-fetch` with typed auth middleware in `frontend/src/api/client.ts` (replacing Axios interceptors from `AMAS-FARM`):

```ts
import createClient, { type Middleware } from 'openapi-fetch'
import type { paths } from './schema'

export const apiClient = createClient<paths>({
  baseUrl: '',
})

const authMiddleware: Middleware = {
  onRequest({ request }) {
    const token = localStorage.getItem('access_token')
    if (token) {
      request.headers.set('Authorization', `Bearer ${token}`)
    }
    return request
  },
  onResponse({ response }) {
    if (response.status === 401) {
      localStorage.removeItem('access_token')
      window.dispatchEvent(new Event('auth:unauthorized'))
    }
    return response
  },
}

apiClient.use(authMiddleware)
```

Use relative `/api/v1/...` paths (empty `baseUrl`) so Vite's dev proxy and production reverse proxy both work without CORS hacks.

### 3. Typecheck, Tests & CI Drift Gate
Whenever any backend route or schema changes:
1. Run `export_openapi.py` and `npm run gen:api`.
2. Fix any TypeScript breakage caught by `npm run build` (`tsc -b && vite build`) and update frontend mocks/tests.
3. Commit regenerated `frontend/src/api/schema.d.ts` (and `backend/openapi.json` if tracked) in the same PR.
4. CI `openapi-sync` job must run export + `npm run gen:api` and fail on `git diff --exit-code frontend/src/api/schema.d.ts`.

## Common Mistakes

1. **Returning raw Python `dict` from FastAPI routes**: Produces `Record<string, unknown>` in TypeScript and breaks end-to-end type safety. Always use a Pydantic `BaseModel` `response_model`.
2. **Importing database/Redis connections at module import time in a way that fails offline**: `export_openapi.py` must run cleanly without a live DB or Redis container.
3. **Editing `frontend/src/api/schema.d.ts` manually**: Manual edits are wiped on the next regeneration and fail CI drift checks.
4. **Hardcoding `http://localhost:8000` in `client.ts`**: Breaks Docker and VPS deployments; always route through `/api/...`.

## Verification

```powershell
cd frontend
npm run gen:api
npm run lint
npm run build
git diff --exit-code src/api/schema.d.ts
```
