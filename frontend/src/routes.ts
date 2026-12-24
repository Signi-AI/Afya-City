export interface NavRouteItem {
  to: string
  label: string
  end: boolean
}

export interface PageMeta {
  eyebrow: string
  title: string
  subtitle: string
}

export const NAV_ITEMS: readonly NavRouteItem[] = [
  { to: '/', label: 'Health', end: true },
  { to: '/upload', label: 'Upload', end: false },
  { to: '/review', label: 'Review', end: false },
  { to: '/dashboard', label: 'Dashboard', end: false },
  { to: '/alerts', label: 'Alerts', end: false },
  { to: '/metrics', label: 'Metrics', end: false },
  { to: '/admin', label: 'Admin', end: false },
] as const

export const PAGE_META: Record<string, PageMeta> = {
  '/': {
    eyebrow: 'SYSTEM STATUS',
    title: 'System Health',
    subtitle: 'Live status of database, queue broker, and active surveillance modules',
  },
  '/login': {
    eyebrow: 'CLINICAL ACCESS',
    title: 'Sign In',
    subtitle: 'Authenticate to access Mbeya City AMR surveillance tools',
  },
  '/upload': {
    eyebrow: 'WEEKLY SUBMISSION',
    title: 'Upload Report',
    subtitle: 'Submit weekly AMR culture files or photograph paper lab slips for your facility',
  },
  '/review': {
    eyebrow: 'SUPERVISOR QUEUE',
    title: 'Supervisor Review',
    subtitle: 'Inspect extracted lab records beside source snippets and approve batches',
  },
  '/dashboard': {
    eyebrow: 'SURVEILLANCE OVERVIEW',
    title: 'City Dashboard',
    subtitle: 'Resistance trends, facility reporting coverage, and Mbeya City facility map',
  },
  '/alerts': {
    eyebrow: 'EARLY WARNING',
    title: 'CMOH Alerts',
    subtitle: 'Rising-resistance statistical alerts and CMOH decision review',
  },
  '/metrics': {
    eyebrow: 'EVALUATION KPI',
    title: 'Pilot Metrics',
    subtitle: 'Turnaround SLA, reporting compliance, extraction accuracy, and alert outcomes',
  },
  '/admin': {
    eyebrow: 'ADMINISTRATION',
    title: 'Admin & Facilities',
    subtitle: 'User provisioning, facility registry, backup approvers, and audit logs',
  },
}

const DEFAULT_PAGE_META: PageMeta = {
  eyebrow: 'AFYACITY AI',
  title: 'Mbeya AMR Surveillance',
  subtitle: 'Early-warning antimicrobial resistance surveillance platform',
}

export function getPageMeta(pathname: string): PageMeta {
  return PAGE_META[pathname] ?? DEFAULT_PAGE_META
}
