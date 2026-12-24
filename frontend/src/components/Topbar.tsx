import { useLocation } from 'react-router-dom'

import type { CurrentUser } from '../context/authState'
import { getPageMeta } from '../routes'
import StatusBadge from './ui/StatusBadge'

interface TopbarProps {
  user: CurrentUser
  isSidebarOpen: boolean
  onToggleSidebar: () => void
}

export default function Topbar({ user, isSidebarOpen, onToggleSidebar }: TopbarProps) {
  const location = useLocation()
  const pageMeta = getPageMeta(location.pathname)

  return (
    <header className="clinical-topbar">
      <div className="topbar-left">
        <button
          type="button"
          className="topbar-menu-btn"
          aria-label="Open navigation"
          aria-expanded={isSidebarOpen}
          aria-controls="primary-sidebar"
          onClick={onToggleSidebar}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path strokeLinecap="round" d="M4 6h16M4 12h16M4 18h16" />
          </svg>
        </button>
        <div className="topbar-heading-group">
          <span className="topbar-title">{pageMeta.title}</span>
          <span className="topbar-subtitle">{pageMeta.subtitle}</span>
        </div>
      </div>

      <div className="topbar-right">
        <StatusBadge tone="neutral" label={user.role_name} />
        {user.totp_enabled && <StatusBadge tone="info" label="MFA Active" />}
      </div>
    </header>
  )
}
