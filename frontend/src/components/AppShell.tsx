import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'

import { useAuth } from '../context/authState'
import Footer from './Footer'
import Sidebar from './Sidebar'
import Topbar from './Topbar'

const PUBLIC_NAV_ITEMS = [
  { to: '/', label: 'Health', end: true },
  { to: '/login', label: 'Sign in', end: true },
] as const

export default function AppShell() {
  const { user, logout } = useAuth()
  const location = useLocation()
  const [openSidebarPath, setOpenSidebarPath] = useState<string | null>(null)
  const isSidebarOpen = openSidebarPath === location.pathname

  useEffect(() => {
    if (!isSidebarOpen) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpenSidebarPath(null)
      }
    }
    window.addEventListener('keydown', handleKeyDown)

    const isMobileViewport =
      typeof window.matchMedia === 'function' && window.matchMedia('(max-width: 1023px)').matches
    const previousOverflow = document.body.style.overflow
    if (isMobileViewport) {
      document.body.style.overflow = 'hidden'
    }

    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      if (isMobileViewport) {
        document.body.style.overflow = previousOverflow
      }
    }
  }, [isSidebarOpen])

  if (!user) {
    return (
      <div className="public-shell">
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
          {PUBLIC_NAV_ITEMS.map((item) => (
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

        <Footer />
      </div>
    )
  }

  return (
    <div className="clinical-shell">
      <Sidebar
        user={user}
        isOpen={isSidebarOpen}
        onClose={() => setOpenSidebarPath(null)}
        onLogout={logout}
      />

      {isSidebarOpen && (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={() => setOpenSidebarPath(null)}
        />
      )}

      <div className="shell-column">
        <Topbar
          user={user}
          isSidebarOpen={isSidebarOpen}
          onToggleSidebar={() =>
            setOpenSidebarPath((current) =>
              current === location.pathname ? null : location.pathname,
            )
          }
        />

        <main className="main-content shell-main">
          <Outlet />
        </main>

        <Footer />
      </div>
    </div>
  )
}
