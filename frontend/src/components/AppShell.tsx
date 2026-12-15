import { NavLink, Outlet } from 'react-router-dom'

const NAV_ITEMS = [
  { to: '/', label: 'Health', end: true },
  { to: '/upload', label: 'Upload', end: false },
  { to: '/review', label: 'Review', end: false },
  { to: '/dashboard', label: 'Dashboard', end: false },
  { to: '/alerts', label: 'Alerts', end: false },
  { to: '/metrics', label: 'Metrics', end: false },
  { to: '/admin', label: 'Admin', end: false },
] as const

export default function AppShell() {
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
      </header>

      <nav className="primary-nav" aria-label="Primary">
        {NAV_ITEMS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}
          >
            {item.label}
          </NavLink>
        ))}
      </nav>

      <main className="main-content">
        <Outlet />
      </main>
    </div>
  )
}
