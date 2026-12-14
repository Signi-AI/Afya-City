# AfyaCity AI — Frontend

Mobile-first React web application designed for low-end Android phones (`360px` baseline) over slow connections:

- **Stack:** React, TypeScript (`strict: true`), Vite (`FRONTEND_PORT=5173`)
- **Routing & State:** React Router, TanStack Query
- **Visualizations:** Recharts (resistance trends), Leaflet (PostGIS facility map)
- **Type-Safe API Client:** Generated from FastAPI's OpenAPI schema via `openapi-typescript` and `openapi-fetch`
- **API Proxy:** Vite forwards `/api` to `VITE_API_PROXY_TARGET` (`http://backend:8000` in Docker, `http://localhost:8000` locally)

## Directory Map

```text
frontend/
├── src/
│   ├── api/             # client.ts (openapi-fetch) + generated schema.d.ts
│   ├── components/      # Shared UI components
│   ├── pages/           # /upload, /review, /dashboard, /alerts, /metrics, /admin
│   ├── App.tsx
│   └── index.css
├── Dockerfile
├── vite.config.ts
└── package.json
```

> Scaffolded in Week 1 Day 1 alignment; application code is implemented in `FE-1` through `FE-5`.
