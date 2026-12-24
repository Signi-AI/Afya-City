---
name: afyacity-frontend-mobile
description: >-
  Guides AfyaCity AI's mobile-first (360px low-end Android, slow connection)
  React + TypeScript + Vite frontend architecture, openapi-fetch + TanStack
  Query data layer, race-free AuthContext, server-side paginated tables,
  chunked phone camera uploads, and Recharts/Leaflet conventions. Activate when
  building or modifying anything under frontend/.
---

# AfyaCity Mobile-First Frontend & UI Guidelines

## Overview

Lab technicians and supervisors at Mbeya health facilities frequently use low-end Android phones over slow or intermittent mobile connections. Every page in `frontend/` must render cleanly at `360px` width, keep JavaScript bundle size small, consume FastAPI strictly through generated OpenAPI types, and avoid unnecessary frontend complexity.

## Dependencies

- **`AGENTS.md`**: Enforces clean formatting, zero unnecessary/multi-line comments, clear naming, and no over-engineering (no Redux, no full offline PWA).
- **`afyacity-frontend-patterns`**: Defines the SigniAI-aligned folder architecture, responsive clinical shell, reusable UI primitives (`DataTable`, `Modal`, `Toast`, `StatCard`, `FileUploadDropzone`, `StatusBadge`), and WCAG AA+ medical color tokens.
- **`afyacity-openapi-sync`**: Supplies `frontend/src/api/schema.d.ts` and `frontend/src/api/client.ts`.

## Quick Start

```powershell
cd frontend
npm run lint
npx tsc -b --noEmit
npm run build
```

Verify every screen at both `360x640` (mobile portrait) and `1280x800` (desktop) viewports.

## Workflow

### 1. Stack Discipline & Lightweight Bundle Rules
- Use the approved stack only: React 19, TypeScript (`strict: true`, `tsc -b`), `oxlint` (`.oxlintrc.json`), Vite, React Router, TanStack Query, `openapi-fetch`, Recharts (trend charts), and Leaflet / `react-leaflet` (PostGIS facility map).
- Do not add Redux, Bootstrap/jQuery, Moment.js, or heavy UI kits that bloat mobile payloads.
- Lazy-load heavier visualization routes (`DashboardPage` with Recharts/Leaflet) using `React.lazy` + `Suspense` so `/login` and `/upload` load fast on 3G.
- Avoid fixed-width cards (e.g., `w-[320px]`) that overflow `360px` screens; use fluid widths (`width: 100%`, responsive CSS grid/flex) and minimum `44px` touch targets on buttons and inputs.

### 2. Typed API Client, AuthContext & 401 Handling
- Keep all HTTP calls in `frontend/src/api/` using `openapi-fetch` + TanStack Query.
- Avoid post-login redirect race conditions (lesson from `signia_backend` & `AMAS-FARM`):
  - Inside `AuthContext.login()`, store the token and **`await fetchCurrentUser()`** before resolving and navigating to a protected route, so route guards never see `user === null` after login.
  - Handle global `401 Unauthorized` responses cleanly by clearing auth state and redirecting to `/login`.
  - Support signing in with **email or username** (`type="text"`, `autoComplete="username"`) with explicit accessible `<label htmlFor="...">` elements.
  - Include a TOTP code step for `admin` and `cmoh` users when the login challenge requires MFA.

### 3. Server-Side Paginated Tables & Filter Counts
- Bind every table (`UploadBatches`, `LabRecords`, `Alerts`, `Users`, `AuditLogs`) to server-side `page`, `limit`, `search`, and filter query params via TanStack Query keys (e.g., `['batches', { page, limit, search, status }]`).
- Debounce search input (`300ms`) and **always reset `page` to `1`** whenever `search` or any filter changes.
- Bind filter badge counts (`All`, `Needs Review`, `Approved`, `Rejected`) to the backend's `counts` object — never compute totals from `items.length` on the current page.
- After mutating/deleting the last item on `page > 1`, decrement `page` safely (`Math.max(1, page - 1)`) and invalidate the TanStack Query key.
- Render proper empty states when `items.length === 0` (the backend returns `200 OK`, not `404`).

### 4. Mobile Upload, Camera Capture & Supervisor Review UX
- **Upload Page (`/upload`)**:
  - Support both standard file picker (`.csv,.xlsx,.xls,.docx,.pdf,.png,.jpg,.jpeg`) and Android phone camera capture (`capture="environment"` option for lab slips).
  - Implement simple sequential chunked upload against backend `init -> chunk -> complete` endpoints with per-chunk retry and visible progress percentage over slow networks.
- **Supervisor Review Page (`/review`)**:
  - Display each extracted lab row beside its exact de-identified `source_snippet` and highlight low-confidence or validation-flagged fields clearly (not by color alone — include text badges/icons).
  - Support inline editing (triggering backend re-validation and before/after edit logging) plus explicit batch Approve / Reject actions with confirmation.

### 5. Dashboard Charts, Facility Map & Bilingual Readiness
- **Recharts**: Wrap charts in `ResponsiveContainer`, label axes clearly (`Resistance %`, `Week`, isolate count `n`), and surface when `n < 10` or in baseline-collection mode.
- **Leaflet**: Plot Mbeya City facilities from PostGIS GeoJSON/coordinates, distinguish the 6 pilot facilities visually, and ensure map height is bounded cleanly on mobile screens.
- Keep user-facing labels clear and structured so English/Swahili terminology (e.g., facility/lab headers) stays legible without overflowing narrow buttons.

### 6. Backend Authority Rule
- Never duplicate clinical validation, WHONET mapping, RBAC enforcement, or alert math in React. Frontend validation is purely UX convenience; backend responses are authoritative.

## Common Mistakes

1. **Navigating to `/dashboard` before `AuthContext` finishes loading `/me`**: Causes protected routes to bounce authenticated users back to `/login`.
2. **Computing filter tab badges from `data.items.length`**: Only shows current page count instead of global totals; always read `data.counts`.
3. **Nesting `<button>` inside `<Link>` or omitting `<label htmlFor>`**: Breaks keyboard and mobile screen-reader accessibility.
4. **Hardcoding `HealthResponse` or other API interfaces in `.tsx` files after `FE-3`**: Import types from `src/api/schema.d.ts` instead.
5. **Shipping heavy dashboard/chart chunks in the initial `/upload` bundle**: Lazy-load dashboard and map pages.

## Verification

```powershell
cd frontend
npm run lint
npx tsc -b --noEmit
npm run build
```
