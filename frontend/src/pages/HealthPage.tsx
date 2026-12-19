import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import { apiClient } from '../api/client'
import type { components } from '../api/schema'

type HealthResponse = components['schemas']['HealthResponse']

interface HealthQueryResult {
  ok: boolean
  statusCode: number
  data: HealthResponse
}

const UPCOMING_ROUTES = [
  { path: '/upload', label: 'Upload Report', week: 'Week 2' },
  { path: '/review', label: 'Supervisor Review', week: 'Week 5' },
  { path: '/dashboard', label: 'City Dashboard', week: 'Week 6' },
  { path: '/alerts', label: 'CMOH Alerts', week: 'Week 7' },
  { path: '/metrics', label: 'Pilot Metrics', week: 'Week 7' },
  { path: '/admin', label: 'Admin & Facilities', week: 'Week 2' },
] as const

function isHealthResponse(value: unknown): value is HealthResponse {
  if (typeof value !== 'object' || value === null) {
    return false
  }
  const candidate = value as Record<string, unknown>
  return (
    (candidate.status === 'ok' || candidate.status === 'degraded') &&
    typeof candidate.version === 'string' &&
    (candidate.database === 'ok' || candidate.database === 'error') &&
    (candidate.redis === 'ok' || candidate.redis === 'error') &&
    typeof candidate.llm_provider === 'string' &&
    typeof candidate.llm_model === 'string' &&
    Array.isArray(candidate.active_report_types)
  )
}

async function fetchHealth(signal?: AbortSignal): Promise<HealthQueryResult> {
  const { data, error, response } = await apiClient.GET('/api/v1/health', { signal })
  if (data) {
    return { ok: true, statusCode: response.status, data }
  }
  if (isHealthResponse(error)) {
    return { ok: false, statusCode: response.status, data: error }
  }
  throw new Error(`Health API returned HTTP ${response.status}`)
}

export default function HealthPage() {
  const { data, error, isPending, isFetching, refetch } = useQuery<HealthQueryResult, Error>({
    queryKey: ['system-health'],
    queryFn: ({ signal }) => fetchHealth(signal),
    staleTime: 30_000,
    retry: 1,
  })

  const health = data?.data ?? null
  const degradedMessage =
    data && !data.ok ? `API returned HTTP ${data.statusCode} (${data.data.status})` : null
  const errorMessage = error?.message ?? degradedMessage

  return (
    <>
      <section className="panel" aria-labelledby="system-status-heading">
        <div className="panel-header">
          <div className="panel-title-group">
            <h2 id="system-status-heading">System Health</h2>
            {health && (
              <span className={`badge badge-${health.status}`}>
                {health.status === 'ok' ? 'Healthy' : 'Degraded'}
              </span>
            )}
          </div>
          <button
            type="button"
            className="refresh-btn"
            onClick={() => void refetch()}
            disabled={isFetching}
          >
            {isFetching ? 'Checking…' : 'Refresh'}
          </button>
        </div>

        {errorMessage && (
          <div className="alert-error" role="alert">
            {errorMessage}
          </div>
        )}

        {isPending && !health ? (
          <p className="muted">Connecting to FastAPI backend via /api/v1/health…</p>
        ) : health ? (
          <dl className="status-grid">
            <div className="status-card">
              <dt>API Version</dt>
              <dd>{health.version}</dd>
            </div>
            <div className="status-card">
              <dt>PostgreSQL + PostGIS</dt>
              <dd className={health.database === 'ok' ? 'text-ok' : 'text-err'}>
                {health.database}
              </dd>
            </div>
            <div className="status-card">
              <dt>Redis Broker</dt>
              <dd className={health.redis === 'ok' ? 'text-ok' : 'text-err'}>{health.redis}</dd>
            </div>
            <div className="status-card">
              <dt>LLM Provider</dt>
              <dd>
                {health.llm_provider} / <code>{health.llm_model}</code>
              </dd>
            </div>
            <div className="status-card status-card-wide">
              <dt>Active Report Types</dt>
              <dd>{health.active_report_types.join(', ') || 'none'}</dd>
            </div>
          </dl>
        ) : null}
      </section>

      <section className="panel" aria-labelledby="roadmap-routes-heading">
        <h2 id="roadmap-routes-heading">Platform Modules</h2>
        <p className="muted">
          Mobile-first route shell is active. Feature modules roll out across Weeks 2–7:
        </p>
        <ul className="route-list">
          {UPCOMING_ROUTES.map((route) => (
            <li key={route.path}>
              <Link to={route.path} className="route-chip">
                <div>
                  <strong>{route.label}</strong>
                  <code>{route.path}</code>
                </div>
                <span className="week-tag">{route.week}</span>
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}
