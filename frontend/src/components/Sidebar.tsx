import { NavLink } from 'react-router-dom'

import { type CurrentUser, canAccessRoute } from '../context/authState'
import { NAV_ITEMS } from '../routes'

interface SidebarProps {
  user: CurrentUser
  isOpen: boolean
  onClose: () => void
  onLogout: () => Promise<void>
}

function getUserInitials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) {
    return 'AC'
  }
  if (parts.length === 1) {
    return parts[0].slice(0, 2).toUpperCase()
  }
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase()
}

function renderNavIcon(routePath: string) {
  switch (routePath) {
    case '/':
      return (
        <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M3 12h4l3-8 4 16 3-8h4" />
        </svg>
      )
    case '/upload':
      return (
        <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 16V4m0 0-4 4m4-4 4 4" />
          <path d="M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
        </svg>
      )
    case '/review':
      return (
        <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2" />
          <rect x="9" y="3" width="6" height="4" rx="1" />
          <path d="m9 14 2 2 4-4" />
        </svg>
      )
    case '/dashboard':
      return (
        <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="3" y="3" width="7" height="9" rx="1" />
          <rect x="14" y="3" width="7" height="5" rx="1" />
          <rect x="14" y="12" width="7" height="9" rx="1" />
          <rect x="3" y="16" width="7" height="5" rx="1" />
        </svg>
      )
    case '/alerts':
      return (
        <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
          <path d="M13.73 21a2 2 0 0 1-3.46 0" />
        </svg>
      )
    case '/metrics':
      return (
        <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m3 17 6-6 4 4 8-8" />
          <path d="M17 7h4v4" />
        </svg>
      )
    case '/admin':
      return (
        <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z" />
          <path d="m9 12 2 2 4-4" />
        </svg>
      )
    default:
      return (
        <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="9" />
        </svg>
      )
  }
}

export default function Sidebar({ user, isOpen, onClose, onLogout }: SidebarProps) {
  const visibleItems = NAV_ITEMS.filter(
    (item) => item.to === '/' || canAccessRoute(user.role_key, item.to),
  )

  return (
    <aside
      id="primary-sidebar"
      className={`sidebar${isOpen ? ' sidebar-open' : ''}`}
      aria-label="Workspace sidebar"
    >
      <div className="sidebar-brand">
        <div className="sidebar-brand-copy">
          <span className="sidebar-brand-mark" aria-hidden="true">
            AC
          </span>
          <div>
            <strong className="sidebar-brand-title">AfyaCity AI</strong>
            <span className="sidebar-brand-caption">Mbeya AMR Surveillance</span>
          </div>
        </div>
        <button
          type="button"
          className="sidebar-close-btn"
          aria-label="Close navigation"
          onClick={onClose}
        >
          ×
        </button>
      </div>

      <div className="sidebar-user-card">
        <span className="sidebar-avatar" aria-hidden="true">
          {getUserInitials(user.full_name)}
        </span>
        <div className="sidebar-user-meta">
          <span className="sidebar-user-name">{user.full_name}</span>
          <span className="sidebar-user-role">{user.role_name}</span>
          {user.facility_id && <span className="sidebar-user-scope">Facility-scoped access</span>}
        </div>
      </div>

      <nav className="sidebar-nav" aria-label="Primary">
        {visibleItems.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            onClick={onClose}
            className={({ isActive }) =>
              isActive ? 'sidebar-nav-link sidebar-nav-link-active' : 'sidebar-nav-link'
            }
          >
            {renderNavIcon(item.to)}
            <span>{item.label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="sidebar-footer">
        <button type="button" className="btn-secondary" onClick={() => void onLogout()}>
          <svg className="sidebar-nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
            <path d="m16 17 5-5-5-5" />
            <path d="M21 12H9" />
          </svg>
          <span>Sign out</span>
        </button>
      </div>
    </aside>
  )
}
