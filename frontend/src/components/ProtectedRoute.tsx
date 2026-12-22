import type { ReactNode } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'

import { getDefaultRouteForRole, useAuth } from '../context/authState'

interface ProtectedRouteProps {
  allowedRoles?: readonly string[]
  children: ReactNode
}

export default function ProtectedRoute({ allowedRoles, children }: ProtectedRouteProps) {
  const { user, isLoading } = useAuth()
  const location = useLocation()

  if (isLoading) {
    return (
      <section className="panel muted" aria-busy="true">
        Checking session…
      </section>
    )
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  if (allowedRoles && !allowedRoles.includes(user.role_key)) {
    return (
      <section className="panel" role="alert">
        <h2>Access restricted</h2>
        <p className="muted">
          Your role (<code>{user.role_key}</code>) does not have permission to view this page.
        </p>
        <Link to={getDefaultRouteForRole(user.role_key)} className="back-link">
          Go to my workspace
        </Link>
      </section>
    )
  }

  return <>{children}</>
}
