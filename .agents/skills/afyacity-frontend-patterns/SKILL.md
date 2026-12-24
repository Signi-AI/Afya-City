---
name: afyacity-frontend-patterns
description: >-
  Defines AfyaCity AI's SigniAI-aligned frontend folder architecture,
  responsive clinical shell (collapsible sidebar, sticky header, footer),
  reusable UI primitives (DataTable, Modal, Toast, StatCard,
  FileUploadDropzone, StatusBadge), and WCAG AA+ medical color and theme tokens
  distilled from SigniAI's signiai_admin and AMR-CDSS repositories. Activate
  whenever creating or refactoring frontend layouts, styles, shared components,
  /upload, /admin, /review, /dashboard, /alerts, or /metrics pages under
  frontend/.
---

# AfyaCity Frontend Architecture, UI Patterns & Medical Theme

## Overview

Establishes one clean, consistent frontend structure across `frontend/src/` by combining the strongest production UI patterns from SigniAI's repositories:
- **`tajirdev/signiai_admin`**: Responsive collapsible sidebar layout, sticky topbar, centralized route registry, domain-separated `api/` modules, and reusable management primitives (`DataTable`, `Modal`, `Toast`, `StatCard`, `QuickActionCard`) with server-side pagination and backend `counts`.
- **`Signi-AI/AMR-CDSS` (`IMR_frontend`)**: Light clinical canvas (`slate-50` + crisp white cards), medical-teal brand accents, route-driven page headers, sectioned clinical form cards, dashed file/image upload dropzone with live preview and file metadata, and high-contrast clinical status banners.

All patterns are adapted to AfyaCity AI's strict TypeScript + React 19 + Vite + `openapi-fetch` + TanStack Query + `360px` mobile-first stack and clinical surveillance scope.

## Dependencies

- **`AGENTS.md`**: Clean formatting (`oxlint`, `tsc -b`), `PascalCase` components/types, `camelCase` functions/variables, zero unnecessary/multi-line/banner comments, and no over-engineering.
- **`afyacity-frontend-mobile`**: Mobile-first `360x640` constraints, lightweight 3G bundle discipline, race-free `AuthContext`, and lazy-loaded Recharts/Leaflet routes.
- **`afyacity-openapi-sync`**: Generated `frontend/src/api/schema.d.ts` and typed `apiClient` in `frontend/src/api/client.ts`.
- **`afyacity-auth-rbac-and-audit`**: Canonical 8-role route gating (`ROUTE_ALLOWED_ROLES`), mandatory TOTP for `admin` and `cmoh`, and read-only enforcement for `evaluator`.

## Quick Start

### Canonical Directory Structure (`frontend/src/`)

Follow this flat, predictable SigniAI layout (never create speculative multi-layer wrappers or feature-sliced boilerplate):

```text
frontend/src/
  App.tsx                        # Router tree, AuthProvider, lazy heavy routes
  main.tsx                       # QueryClientProvider + BrowserRouter entrypoint
  index.css                      # :root medical design tokens + shared layout/component styles
  routes.ts                      # Centralized route paths, nav metadata, and PAGE_META titles
  api/
    client.ts                    # Shared openapi-fetch client + authMiddleware
    schema.d.ts                  # Auto-generated OpenAPI types (never edit by hand)
    uploads.ts                   # Thin typed domain wrappers around apiClient (as modules grow)
    admin.ts                     # Users, facilities, backup approvers, audit-log API wrappers
  context/
    AuthContext.tsx              # Auth provider (race-free login/verifyTotp -> fetchCurrentUser)
    authState.ts                 # Role-route matrix, default routes, AuthContext types
  hooks/
    useDebouncedValue.ts         # Shared 300ms search debounce hook
  components/
    AppShell.tsx                 # Responsive clinical shell (Sidebar + Topbar + Outlet + Footer)
    Sidebar.tsx                  # Collapsible mobile drawer + fixed lg: sidebar (role-filtered)
    Topbar.tsx                   # Sticky header: mobile drawer trigger, route title, user menu
    Footer.tsx                   # Minimal clinical institutional footer
    ProtectedRoute.tsx           # Session loading, auth redirect, explicit Access Restricted card
    ui/
      PageHeader.tsx             # Clinical eyebrow + H1 + muted subtitle + optional action slot
      StatCard.tsx               # KPI metric card (tabular numerals, semantic icon pill)
      QuickActionCard.tsx        # Secondary workflow navigation card
      DataTable.tsx              # Generic server-side paginated table with toolbar & counts slot
      Modal.tsx                  # Accessible dialog (Esc, backdrop close, scroll lock, spinner)
      Toast.tsx                  # Fixed feedback banner (success / error / warning / info)
      StatusBadge.tsx            # Color + text clinical/workflow badge (S/I/R, batch, pilot, TOTP)
      FileUploadDropzone.tsx     # Dashed report dropzone + Android camera capture + file preview
  pages/
    HealthPage.tsx
    LoginPage.tsx
    UploadPage.tsx               # Issue #29 (FE-W2-2)
    AdminPage.tsx                # Issue #32 (FE-W2-3)
    ReviewPage.tsx               # Week 5
    DashboardPage.tsx            # Week 6 (React.lazy)
    AlertsPage.tsx               # Week 7
    MetricsPage.tsx              # Week 7
  test/
    setup.ts
```

### Naming Discipline
- **Components, pages, layouts, and types**: `PascalCase` (`FileUploadDropzone.tsx`, `StatCard.tsx`, `UploadBatchRow`).
- **Hooks, API wrappers, utilities, constants files**: `camelCase` (`useDebouncedValue.ts`, `routes.ts`, `authState.ts`).
- **Tests**: Colocated `<Feature>.test.tsx` (`App.test.tsx`, `Auth.test.tsx`, `Upload.test.tsx`, `Admin.test.tsx`).

## Workflow

### 1. AfyaCity Medical Color Palette & Clinical Theme Tokens

AfyaCity uses a **light clinical theme by default** so lab staff can read tables and upload forms clearly under bright hospital fluorescent lighting and on low-brightness Android phones. Define all colors, surfaces, radii, and touch targets as CSS custom properties in `frontend/src/index.css` rather than scattering raw hex literals across components.

```css
:root {
  color-scheme: light;

  /* Clinical Teal Brand (trust, public health, sterile clarity) */
  --color-brand-900: #082f3a;
  --color-brand-800: #0b3b47;
  --color-brand-700: #0f4c5c;
  --color-brand-600: #0f766e;
  --color-brand-500: #14b8a6;
  --color-brand-100: #ccfbf1;
  --color-brand-50: #f0fdfa;

  /* Neutral Clinical Surfaces */
  --color-bg-canvas: #f4f7f9;
  --color-bg-surface: #ffffff;
  --color-bg-subtle: #f8fafc;
  --color-border: #e2e8f0;
  --color-border-strong: #cbd5e1;
  --color-border-control: #7c8b9e;

  /* Typography Ink (WCAG AA+ >= 4.5:1 on white/subtle surfaces) */
  --color-text-primary: #0f172a;
  --color-text-secondary: #475569;
  --color-text-muted: #526277;
  --color-text-inverse: #ffffff;

  /* Semantic AMR & Workflow Statuses (always pair with text labels) */
  --color-susceptible-bg: #dcfce7;
  --color-susceptible-border: #bbf7d0;
  --color-susceptible-text: #166534;
  --color-susceptible-solid: #15803d;

  --color-intermediate-bg: #fef3c7;
  --color-intermediate-border: #fde68a;
  --color-intermediate-text: #92400e;
  --color-intermediate-solid: #b45309;

  --color-resistant-bg: #fee2e2;
  --color-resistant-border: #fecaca;
  --color-resistant-text: #991b1b;
  --color-resistant-solid: #dc2626;
  --color-resistant-hover: #b91c1c;

  --color-info-bg: #e0f2fe;
  --color-info-border: #bae6fd;
  --color-info-text: #075985;
  --color-info-solid: #0369a1;

  --color-neutral-bg: #f1f5f9;
  --color-neutral-border: #e2e8f0;
  --color-neutral-text: #334155;

  /* Layout, Shape & Accessibility Tokens */
  --sidebar-width: 16rem;
  --topbar-height: 4rem;
  --radius-card: 12px;
  --radius-control: 8px;
  --radius-pill: 999px;
  --shadow-card: 0 1px 2px rgba(15, 23, 42, 0.05);
  --shadow-modal: 0 20px 40px rgba(8, 47, 58, 0.22);
  --touch-target-min: 44px;
  --focus-ring: 3px solid #0369a1;
}
```

#### Clinical Status Color Mapping (`StatusBadge.tsx`)

| Clinical / Workflow State | Visual Token Family | Mandatory Visible Label |
|---|---|---|
| Susceptible (`S`), `approved`, `healthy`, `active`, `uploaded` | `susceptible` (clinical emerald) | `S — Susceptible`, `Approved`, `Healthy`, `Active`, `Uploaded` |
| Intermediate (`I`), `needs_review`, `uploading`, `baseline_mode`, flagged field | `intermediate` (medical amber) | `I — Intermediate`, `Needs Review`, `Uploading`, `Baseline Mode` |
| Resistant (`R`), `rejected`, `failed`, `degraded`, `aborted`, alert spike | `resistant` (clinical crimson) | `R — Resistant`, `Rejected`, `Failed`, `Degraded`, `Rising Resistance` |
| Pilot facility, `parsing`/`extracting`, `totp_enabled`, system metadata | `info` (clinical cerulean) | `Pilot`, `Processing`, `MFA Active` |
| Inactive user, archived, unflagged neutral metadata | `neutral` (cool slate) | `Inactive`, `Archived` |

Non-negotiable theme and bundle rules:
- **Never convey clinical status by color alone** — always pair color with explicit text labels or letter codes (`S`, `I`, `R`).
- **Strict contrast boundaries**: `--color-brand-500` (`#14b8a6`) has only `2.49:1` contrast on white; use it **only** as an accent/eyebrow on `--color-brand-900` dark clinical banners (`5.71:1` AA), never as a button background with white text or as text/border on light surfaces. Use `--color-brand-700` (hover `--color-brand-800`) or `--color-brand-600` on light surfaces, and `--color-border-control` (`>= 3.2:1`, WCAG 2.1 SC 1.4.11) on interactive form inputs, selects, pagination buttons, and dropzone outlines.
- **Keep bundles light for 3G Android**: use CSS custom properties + semantic CSS classes in `src/index.css` (migrating existing `.panel`, `.btn-primary`, `.btn-secondary`, `.alert-error`, `.text-input` rules onto `:root` tokens) and small inline SVGs (like `AMR-CDSS`). Do not install `@fortawesome/*`, Bootstrap, MUI, or heavy icon packs.
- **Typography**: system sans-serif UI stack for fast zero-font-download first paint; `ui-monospace` (`font-variant-numeric: tabular-nums`) for WHONET codes, SHA-256 previews, TOTP codes, isolate counts (`n`), and resistance percentages.
- **Accessibility**: `min-height: var(--touch-target-min)` (`44px`) on every button, input, nav item, tab, and pagination control; visible `:focus-visible` ring (`var(--focus-ring)`).

### 2. Responsive Clinical Shell (`AppShell` + `Sidebar` + `Topbar` + `Footer`)

Combine `signiai_admin`'s mobile-safe drawer layout with `AMR-CDSS`'s crisp white/teal clinical sidebar and route-aware header:

- **Centralized `src/routes.ts`**: Define canonical route paths, nav labels, role gates (synced with `ROUTE_ALLOWED_ROLES`), and `PAGE_META` (`eyebrow`, `title`, `subtitle`) in one place so `Sidebar`, `Topbar`, and `App.tsx` never drift.
- **Authenticated Shell (`AppShell.tsx`)**:
  - **Desktop (`>= 1024px`)**: Fixed `256px` (`--sidebar-width`) left white clinical sidebar (`border-right: 1px solid var(--color-border)`) with `padding-left: var(--sidebar-width)` on the main column.
  - **Mobile (`360px–1023px`)**: Off-canvas slide-over `Sidebar` toggled from the sticky `Topbar` menu button, backed by a translucent click-to-dismiss backdrop (`rgba(8, 47, 58, 0.45)`) and an explicit close button (`aria-label="Close navigation"`). Close the drawer automatically on route selection.
  - **Sidebar sections**:
    1. Brand header (`AfyaCity AI` with medical teal accent + `Mbeya AMR Surveillance` caption).
    2. Signed-in user summary card (initials avatar in `--color-brand-100` / `--color-brand-700`, `user.full_name`, `user.role_name`, and facility label when facility-scoped).
    3. Role-filtered `<nav aria-label="Primary">` showing only routes authorized by `canAccessRoute(user.role_key, item.to)` (active item uses `--color-brand-50` background, `--color-brand-700` text, and `3px` `--color-brand-600` left accent).
    4. Bottom `Sign out` button (`>= 44px` height).
  - **Topbar (`Topbar.tsx`)**: Sticky (`position: sticky; top: 0`), `64px` height, white surface with subtle bottom border, mobile menu button (`aria-expanded`, `aria-controls`), current route title/subtitle from `PAGE_META[pathname]`, and concise role/MFA badge.
  - **Public `/login` layout**: Render a centered medical auth card (`max-width: 460px`) with a deep clinical-teal header strip (`--color-brand-700`) and minimal top navigation (`<nav aria-label="Primary">` with `Health` -> `/` and `Sign in` -> `/login`) — do not show an empty sidebar on `/login`.
  - **Shell test & a11y continuity**: Keep `Sidebar` mounted in the DOM (toggled off-canvas via CSS transform on mobile, like `signiai_admin/Sidebar.jsx`) rather than conditionally unmounting it, and preserve `aria-label="Primary"`, existing nav link labels (`Health`, `Upload`, `Review`, `Dashboard`, `Alerts`, `Metrics`, `Admin`), and the `Sign out` button so `App.test.tsx` and `Auth.test.tsx` stay green.
  - **Footer (`Footer.tsx`)**: Compact institutional line (`Mbeya City Council • MUST CITT / signiAI — AMR Surveillance Pilot`).

### 3. Reusable Org UI Primitives (`frontend/src/components/ui/`)

Build shared components once in `components/ui/` and reuse them across `/upload`, `/admin`, `/review`, `/dashboard`, `/alerts`, and `/metrics`:

- **`PageHeader`**: Renders an uppercase `--color-brand-600` eyebrow, `<h1>`, muted description, and optional right-aligned action slot (`flex-wrap` so mobile stacks cleanly).
- **`StatCard` & `QuickActionCard`**: Bordered white card (`--radius-card`), uppercase label (`--color-text-secondary`), bold `tabular-nums` metric (`--color-text-primary`), helper subtext, and semantic icon well (`--color-brand-50` or status surface).
- **`DataTable<T>`** (distilled from `signiai_admin/DataTable.jsx`, strictly typed):
  - Props: `title`, `subtitle?`, `columns`, `data`, `rowKey`, `loading`, `page`, `totalPages`, `totalItems`, `onPageChange`, `searchValue?`, `onSearchChange?`, `searchPlaceholder?`, `filterSlot?`, `onCreateNew?`, `createButtonText?`, `actions?`, `emptyTitle?`, `emptyDescription?`.
  - Stack the toolbar vertically on mobile (`< 768px`) with a full-width search input (avoid fixed widths like `w-48`), wrap `<table>` in `.table-scroll` (`overflow-x: auto; max-width: 100%`) so wide columns scroll inside the card instead of overflowing `<body>` on `360px` screens, and give Prev/Next pagination buttons `44px` height plus `aria-label="Previous page"` / `aria-label="Next page"`.
  - Always pass `totalItems={data.total}` so the footer renders accurate `Showing X of Y records` copy.
  - Bind status/filter pills in `filterSlot` exclusively to backend `counts` (`counts.all`, `counts.uploaded`, etc.).
  - Render a clean loading row (`aria-busy="true"`) and an explicit empty state when `data.length === 0` (backend returns `200 OK`, never raise a toast for empty lists). Default `emptyDescription` neutrally (e.g., `"No matching records."`) — never hardcode `"Click Add New..."` on read-only tables.
- **`Modal`** (distilled from `signiai_admin/Modal.jsx`):
  - Accessible attributes (`role="dialog"`, `aria-modal="true"`, `aria-labelledby`), `Escape` key handler, backdrop click dismissal (both disabled while `submitting` is `true` to prevent losing in-flight mutations), body scroll lock that restores the previous `overflow` value on cleanup, `max-height: 90vh` with scrollable body, and sticky header/footer.
  - Support both **form mode** (`onSubmit` provided -> wraps body and Cancel/Submit footer in `<form>`) and **read-only detail mode** (`onSubmit` omitted -> renders a single `Close` button, e.g., for inspecting `audit_logs.metadata_json`).
  - Provide `submitVariant?: 'primary' | 'danger'` (`--color-brand-700` hover `--color-brand-800` for save/create, `--color-resistant-solid` hover `--color-resistant-hover` for destructive removals/deactivations) and disable submit while `submitting` is true.
- **`Toast`** (distilled from `signiai_admin/Toast.jsx`):
  - Fixed bottom-right on desktop (`inset-inline: 1rem` on `360px` mobile so it never clips off-screen), semantic `success`/`error`/`warning`/`info` styling, `role="alert"` for errors and `role="status"` for confirmations, plus an accessible `44px` close button. Auto-dismiss `success`/`info` toasts after ~4s, but keep `error`/`warning` open until manually dismissed so mobile users can read failure details.
- **`FileUploadDropzone`** (distilled from `AMR-CDSS/imageUploader.jsx` + AfyaCity mobile requirements):
  - Dashed clinical dropzone (`border: 2px dashed var(--color-border-control)`, `--color-bg-subtle`, hover border `--color-brand-600` on `--color-brand-50`) accepting `.csv,.xlsx,.xls,.docx,.pdf,.png,.jpg,.jpeg`.
  - Dedicated secondary `44px+` Android camera capture control (`<input type="file" accept="image/*" capture="environment" />`) for paper lab slips.
  - When a file is selected, display a clean preview card (image thumbnail for PNG/JPEG via `URL.createObjectURL` with mandatory `URL.revokeObjectURL` cleanup in `useEffect`, or document type icon for CSV/XLSX/PDF/DOCX), filename, formatted file size (`KB` / `MB`), and `Change` / `Remove` actions.
  - Reset `event.target.value = ''` inside `onChange` so removing and re-selecting the same file works reliably.

### 4. Typed Domain API Modules & Server-Side Table State

Mirror `signiai_admin`'s clean per-domain `src/api/` files while keeping 100% OpenAPI type safety:
- Put all endpoint calls in `frontend/src/api/<domain>.ts` (e.g., `uploads.ts`, `admin.ts`) calling `apiClient.GET/POST/PATCH/PUT/DELETE` and importing types from `components['schemas'][...]`. Never duplicate backend DTO interfaces by hand.
- Use TanStack Query with full parameter keys: `['admin-users', { page, limit, search: debouncedSearch, role, isActive }]`.
- Debounce search inputs by `300ms` via `useDebouncedValue`, and **always reset `page` to `1`** whenever `search` or any filter changes.
- After deleting or deactivating the last visible row on `page > 1`, decrement `page` with `Math.max(1, page - 1)` and invalidate the query key.

### 5. Page Composition Blueprints

#### Blueprint A — Report Upload Page (`/upload`, Issue #29)
- `PageHeader` (`WEEKLY SUBMISSION` / `Upload Lab Report` / concise facility scope subtitle).
- **Primary Upload Card** (modeled on `AMR-CDSS/NewAnalysis.jsx` sectioned form):
  - `FileUploadDropzone` (file picker + Android camera capture), optional `reporting_week_start` date input, and read-only `Report Type: AMR Culture (amr_culture)` pill.
  - Client-side SHA-256 hashing via `crypto.subtle.digest` (per-chunk `chunk_sha256` in `multipart/form-data` `PUT /api/v1/uploads/{batch_id}/chunks/{chunk_index}` and full `file_sha256` in `POST /api/v1/uploads/{batch_id}/complete`), displaying an inline warning banner if `crypto.subtle` is unavailable (e.g., non-HTTPS LAN origin).
  - Inline validation error clearing on file change.
  - Active upload progress panel: percentage bar (`--color-brand-600`), chunk progress (`Chunk 2 of 5`), retry notice on transient mobile drops (up to 3 retries per chunk), and `Cancel upload` button calling `POST /api/v1/uploads/{batch_id}/abort`.
  - Primary submit CTA (`Upload Report`, `min-height: 44px`, disabled with spinner while uploading to prevent double-submit).
- **Recent Facility Uploads Card**: `<DataTable>` bound to `GET /api/v1/uploads/batches` with filter chips backed by `data.counts` (`all`, `uploading`, `aborted`, `failed`, `uploaded`, `parsing`, `scrubbed`, `extracting`, `needs_review`, `approved`, `rejected`), filename, timestamp, and clean empty state. Display `StatusBadge` from `batch.upload_state` whenever `batch.upload_state !== 'completed'` (`uploading`/`aborted`/`failed`), and from `batch.status` only once `batch.upload_state === 'completed'`.

#### Blueprint B — Admin Console (`/admin`, Issue #32)
- `PageHeader` (`ADMINISTRATION` / `Admin & Facilities` / role-aware subtitle).
- Accessible horizontal-scrollable tab strip (`role="tablist"`, `>= 44px` tabs):
  - `Users` (`admin` only): `<DataTable>` bound to `GET /api/v1/users` with debounced search, `role`/`facility_id`/`is_active` filters, backend `counts` (`all`, `active`, `inactive`), `+ Create User` `<Modal>` (`POST /api/v1/users`), and row actions via `PATCH /api/v1/users/{user_id}` (edit `full_name`/`role_key`/`facility_id`, activate/deactivate, and **Reset TOTP MFA** via `reset_totp: true` with confirmation `<Modal>`).
  - `Facilities` (`admin` only): `<DataTable>` bound to `GET /api/v1/facilities` showing code, name, type, ward, `StatusBadge` for `is_pilot` (`Pilot` / `Non-pilot`) and `is_active` (`Active` / `Inactive`), and `lat`/`lng` coordinates; filterable by `facility_type`/`is_pilot`/`is_active` using backend `counts` (`all`, `pilot`, `non_pilot`, `active`, `inactive`, `hospital`, `health_centre`, `dispensary`); plus `+ Add Facility` (`POST /api/v1/facilities`) and `Edit Facility` (`PATCH /api/v1/facilities/{facility_id}`) `<Modal>` flows.
  - `Backup Approvers` (`admin` only): Facility selector calling `GET /api/v1/facilities/{facility_id}` (`FacilityDetailResponse.backup_approvers` — there is no separate paginated `GET` endpoint), rendering active and paused assignments with `starts_at`/`ends_at` date windows, plus Assign (`POST`, candidate must be an active `lab_supervisor` whose primary facility differs), Pause/Reactivate & Edit Dates (`PATCH`), and Remove (`DELETE`, `204`) `<Modal>` flows.
  - `Audit Logs` (`admin` and `evaluator`, strictly read-only): `<DataTable>` bound to `GET /api/v1/audit-logs` with `action`, `resource_type`, `facility_id`, `date_from`, `date_to`, and debounced `search` filters, backend `counts` (`all` + per `resource_type`), optional read-only `<Modal>` to inspect `metadata_json`, and zero create/edit/delete controls.
- **Evaluator RBAC guard**: When `user.role_key === 'evaluator'`, render only the read-only `Audit Logs` tab (default active tab `audit-logs`), omit all write tabs/buttons, and **never** fire `GET /api/v1/users` (which returns `403`).

#### Blueprint C — Clinical Surveillance & Review Pages (`/review`, `/dashboard`, `/alerts`, `/metrics`)
- Follow `AMR-CDSS/Dashboard.jsx` + `signiai_admin/Overview.jsx`:
  - `PageHeader` -> responsive 2–4 column `StatCard` KPI grid -> optional deep clinical-teal (`--color-brand-900`) callout banner with `--color-brand-500` eyebrow for the primary role action -> structured `<DataTable>` or side-by-side review cards with `StatusBadge` indicators.
  - Keep Recharts/Leaflet routes lazy-loaded (`React.lazy` + `Suspense`) so `/login`, `/upload`, and `/admin` stay fast on 3G.

### 6. Org Repo Anti-Patterns NOT to Carry Into AfyaCity

When referencing `tajirdev/signiai_admin` or `Signi-AI/AMR-CDSS`, explicitly **do not** copy these legacy patterns:
1. **Plain `.jsx` + `axios` + hand-written response shapes**: AfyaCity requires strict TypeScript + `openapi-fetch` + generated `schema.d.ts` + TanStack Query.
2. **FontAwesome runtime icon packages (`@fortawesome/*`)**: Avoid heavy icon bundles; use small crisp inline SVGs.
3. **Desktop-only hidden sidebar (`hidden lg:block` in `AMR-CDSS` without mobile drawer)**: Always provide the `Topbar` menu trigger + slide-over mobile drawer for `360px` phones.
4. **Unrevoked `URL.createObjectURL` previews (`AMR-CDSS/imageUploader.jsx`)**: Always call `URL.revokeObjectURL(url)` on cleanup to prevent memory leaks on low-RAM Android devices.
5. **Hardcoded clinician identity (`Dr. Alfred`) or diagnosis/treatment recommendation copy (`AMR-CDSS`)**: Always read user identity from `useAuth()`; AfyaCity is a surveillance platform and never diagnoses or recommends treatment.
6. **Dark-mode glassmorphism, `KineticGrid` canvas animations, self-service password reset (`signiai_admin/Login.jsx`), or `super_admin`-only checks**: Use AfyaCity's light clinical theme, admin-managed TOTP reset (`reset_totp: true`), and the canonical 8-role matrix (`ROUTE_ALLOWED_ROLES`).
7. **Low-contrast teal buttons (`bg-teal-500 text-white` in `AMR-CDSS`, `2.49:1` WCAG fail)**: Always use `--color-brand-700` or `--color-brand-600` for primary CTAs with white text.
8. **Section banner comments (`// =======`), multi-line narration comments, or inconsistent filenames (`imageUploader.jsx`, `statcard.jsx`)**: Follow `AGENTS.md` zero-bloat comment and strict `PascalCase`/`camelCase` naming rules.

## Common Mistakes

1. **Omitting `totalItems` on `<DataTable />`**: Causes pagination footers to display `Showing 10 of 0 records` instead of the real backend total.
2. **Allowing page-level horizontal scroll at `360px`**: Wide tables and tab bars must scroll inside their own container (`.table-scroll` / `.tab-strip`), never overflow `<body>`.
3. **Color-only AMR indicators**: Using red/green dots without `R — Resistant` / `S — Susceptible` text fails clinical accessibility and color-blindness checks.
4. **Forgetting `setPage(1)` on search or filter change**: Leaves users on an empty out-of-range page after narrowing a table filter.
5. **Displaying `batch.status` before upload completion**: `upload_batches.status` initializes to `'uploaded'` while `upload_state` is `'uploading'`/`'aborted'`/`'failed'`; always check `upload_state !== 'completed'` first.
6. **Firing `GET /api/v1/users` or showing mutation buttons to `evaluator` on `/admin`**: `GET /api/v1/users` returns `403` for `evaluator`, and read-only roles must only see read-only audit views with zero Create/Edit/Delete controls.

## Verification

```powershell
cd frontend
npm run lint
npx tsc -b --noEmit
npm test
npm run build
```

Manually verify every new or refactored screen at both `360x640` (mobile portrait, zero horizontal page overflow, `>= 44px` tap targets) and `1280x800` (desktop sidebar + sticky header).
