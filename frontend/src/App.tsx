import { Suspense, lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'

import AppShell from './components/AppShell'
import ProtectedRoute from './components/ProtectedRoute'
import { AuthProvider } from './context/AuthContext'
import { ROUTE_ALLOWED_ROLES } from './context/authState'
import HealthPage from './pages/HealthPage'
import LoginPage from './pages/LoginPage'
import ModulePlaceholderPage from './pages/ModulePlaceholderPage'

const DashboardPlaceholderPage = lazy(() => import('./pages/DashboardPlaceholderPage'))

export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<HealthPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/upload"
            element={
              <ProtectedRoute allowedRoles={ROUTE_ALLOWED_ROLES['/upload']}>
                <ModulePlaceholderPage
                  title="Upload Report"
                  routePath="/upload"
                  scheduledWeek="Week 2"
                  summary="Resumable chunked report uploader and Android phone camera capture for weekly facility submissions."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/review"
            element={
              <ProtectedRoute allowedRoles={ROUTE_ALLOWED_ROLES['/review']}>
                <ModulePlaceholderPage
                  title="Supervisor Review"
                  routePath="/review"
                  scheduledWeek="Week 5"
                  summary="Human-in-the-loop review queue displaying extracted susceptibility rows beside source snippets and validation flags."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute allowedRoles={ROUTE_ALLOWED_ROLES['/dashboard']}>
                <Suspense fallback={<div className="panel muted">Loading dashboard module…</div>}>
                  <DashboardPlaceholderPage />
                </Suspense>
              </ProtectedRoute>
            }
          />
          <Route
            path="/alerts"
            element={
              <ProtectedRoute allowedRoles={ROUTE_ALLOWED_ROLES['/alerts']}>
                <ModulePlaceholderPage
                  title="CMOH Alerts"
                  routePath="/alerts"
                  scheduledWeek="Week 7"
                  summary="Rising-resistance statistical alerts with AI summary drafts and CMOH classification and action review."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/metrics"
            element={
              <ProtectedRoute allowedRoles={ROUTE_ALLOWED_ROLES['/metrics']}>
                <ModulePlaceholderPage
                  title="Pilot Metrics"
                  routePath="/metrics"
                  scheduledWeek="Week 7"
                  summary="Pilot KPI tracking for 48h turnaround SLA, 80% weekly reporting rate, extraction accuracy, and alert outcomes."
                />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin"
            element={
              <ProtectedRoute allowedRoles={ROUTE_ALLOWED_ROLES['/admin']}>
                <ModulePlaceholderPage
                  title="Admin & Facilities"
                  routePath="/admin"
                  scheduledWeek="Week 2"
                  summary="Admin account provisioning, 8-role RBAC assignments, Mbeya facility registry, and backup approver management."
                />
              </ProtectedRoute>
            }
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </AuthProvider>
  )
}
