import { NavLink, Outlet } from 'react-router-dom'

import { canAccessRoute, useAuth } from '../context/authState'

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
  const { user, logout } = useAuth()

  const visibleItems = user
    ? NAV_ITEMS.filter((item) => item.to === '/' || canAccessRoute(user.role_key, item.to))
    : [NAV_ITEMS[0], { to: '/login', label: 'Sign in', end: true } as const]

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

        {user && (
          <div className="user-session-bar">
            <div className="user-session-meta">
              <span className="user-name">{user.full_name}</span>
              <span className="user-role">{user.role_name}</span>
            </div>
            <button type="button" className="btn-header" onClick={() => void logout()}>
              Sign out
            </button>
          </div>
        )}
      </header>

      <nav className="primary-nav" aria-label="Primary">
        {visibleItems.map((item) => (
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
