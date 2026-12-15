import { Suspense, lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'

import AppShell from './components/AppShell'
import HealthPage from './pages/HealthPage'
import ModulePlaceholderPage from './pages/ModulePlaceholderPage'

const DashboardPlaceholderPage = lazy(() => import('./pages/DashboardPlaceholderPage'))

export default function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<HealthPage />} />
        <Route
          path="/upload"
          element={
            <ModulePlaceholderPage
              title="Upload Report"
              routePath="/upload"
              scheduledWeek="Week 2"
              summary="Resumable chunked report uploader and Android phone camera capture for weekly facility submissions."
            />
          }
        />
        <Route
          path="/review"
          element={
            <ModulePlaceholderPage
              title="Supervisor Review"
              routePath="/review"
              scheduledWeek="Week 5"
              summary="Human-in-the-loop review queue displaying extracted susceptibility rows beside source snippets and validation flags."
            />
          }
        />
        <Route
          path="/dashboard"
          element={
            <Suspense fallback={<div className="panel muted">Loading dashboard module…</div>}>
              <DashboardPlaceholderPage />
            </Suspense>
          }
        />
        <Route
          path="/alerts"
          element={
            <ModulePlaceholderPage
              title="CMOH Alerts"
              routePath="/alerts"
              scheduledWeek="Week 7"
              summary="Rising-resistance statistical alerts with AI summary drafts and CMOH classification and action review."
            />
          }
        />
        <Route
          path="/metrics"
          element={
            <ModulePlaceholderPage
              title="Pilot Metrics"
              routePath="/metrics"
              scheduledWeek="Week 7"
              summary="Pilot KPI tracking for 48h turnaround SLA, 80% weekly reporting rate, extraction accuracy, and alert outcomes."
            />
          }
        />
        <Route
          path="/admin"
          element={
            <ModulePlaceholderPage
              title="Admin & Facilities"
              routePath="/admin"
              scheduledWeek="Week 2"
              summary="Admin account provisioning, 8-role RBAC assignments, Mbeya facility registry, and backup approver management."
            />
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
