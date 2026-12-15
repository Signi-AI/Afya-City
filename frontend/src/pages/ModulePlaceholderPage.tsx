import { Link } from 'react-router-dom'

interface ModulePlaceholderPageProps {
  title: string
  routePath: string
  scheduledWeek: string
  summary: string
}

export default function ModulePlaceholderPage({
  title,
  routePath,
  scheduledWeek,
  summary,
}: ModulePlaceholderPageProps) {
  return (
    <section className="panel" aria-labelledby="module-placeholder-heading">
      <div className="panel-header">
        <h2 id="module-placeholder-heading">{title}</h2>
        <span className="week-tag">{scheduledWeek}</span>
      </div>
      <p className="muted">{summary}</p>
      <p className="muted">
        Route: <code>{routePath}</code>
      </p>
      <Link to="/" className="back-link">
        Back to System Health
      </Link>
    </section>
  )
}
