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
            {item.label}
          </NavLink>
        ))}
      </nav>

      <div className="sidebar-footer">
        <button type="button" className="btn-secondary" onClick={() => void onLogout()}>
          Sign out
        </button>
      </div>
    </aside>
  )
}
