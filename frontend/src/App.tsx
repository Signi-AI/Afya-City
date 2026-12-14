import { useCallback, useEffect, useState } from 'react'

interface HealthResponse {
  status: 'ok' | 'degraded'
  version: string
  database: 'ok' | 'error'
  redis: 'ok' | 'error'
  llm_provider: string
  llm_model: string
  active_report_types: string[]
}

const UPCOMING_ROUTES = [
  { path: '/upload', label: 'Upload Report', week: 'Week 2' },
  { path: '/review', label: 'Supervisor Review', week: 'Week 5' },
  { path: '/dashboard', label: 'City Dashboard', week: 'Week 6' },
  { path: '/alerts', label: 'CMOH Alerts', week: 'Week 7' },
  { path: '/metrics', label: 'Pilot Metrics', week: 'Week 7' },
  { path: '/admin', label: 'Admin & Facilities', week: 'Week 2' },
] as const

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [loading, setLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)

  const fetchHealth = useCallback(async (signal?: AbortSignal) => {
    const response = await fetch('/api/v1/health', { signal })
    const data = (await response.json()) as HealthResponse
    return { ok: response.ok, status: response.status, data }
  }, [])

  const handleRefresh = useCallback(() => {
    setLoading(true)
    setError(null)
    fetchHealth()
      .then(({ ok, status, data }) => {
        setHealth(data)
        setError(ok ? null : `API returned HTTP ${status} (${data.status})`)
      })
      .catch((err: unknown) => {
        setHealth(null)
        setError(err instanceof Error ? err.message : 'Unable to reach /api/v1/health')
      })
      .finally(() => {
        setLoading(false)
      })
  }, [fetchHealth])

  useEffect(() => {
    const controller = new AbortController()
    fetchHealth(controller.signal)
      .then(({ ok, status, data }) => {
        setHealth(data)
        setError(ok ? null : `API returned HTTP ${status} (${data.status})`)
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }
        setHealth(null)
        setError(err instanceof Error ? err.message : 'Unable to reach /api/v1/health')
      })
      .finally(() => {
        setLoading(false)
      })
    return () => controller.abort()
  }, [fetchHealth])

  return (
    <div className="app-shell">
      <header className="top-bar">
        <div>
          <span className="eyebrow">Mbeya City Council • MUST CITT / signiAI</span>
          <h1>AfyaCity AI</h1>
          <p className="subtitle">
            Early-warning antimicrobial resistance (AMR) surveillance platform
          </p>
        </div>
        <button
          type="button"
          className="refresh-btn"
          onClick={handleRefresh}
          disabled={loading}
        >
          {loading ? 'Checking…' : 'Refresh'}
        </button>
      </header>

      <main className="main-content">
        <section className="panel" aria-labelledby="system-status-heading">
          <div className="panel-header">
            <h2 id="system-status-heading">System Health</h2>
            {health && (
              <span className={`badge badge-${health.status}`}>
                {health.status === 'ok' ? 'Healthy' : 'Degraded'}
              </span>
            )}
          </div>

          {error && (
            <div className="alert-error" role="alert">
              {error}
            </div>
          )}

          {loading && !health ? (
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
                <dd className={health.redis === 'ok' ? 'text-ok' : 'text-err'}>
                  {health.redis}
                </dd>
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
            Week 1 Day 1 scaffold is live. Upcoming feature routes are scheduled across Weeks 2–7:
          </p>
          <ul className="route-list">
            {UPCOMING_ROUTES.map((route) => (
              <li key={route.path} className="route-chip">
                <div>
                  <strong>{route.label}</strong>
                  <code>{route.path}</code>
                </div>
                <span className="week-tag">{route.week}</span>
              </li>
            ))}
          </ul>
        </section>
      </main>
    </div>
  )
}
