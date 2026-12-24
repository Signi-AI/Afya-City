import { useQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'

import { listFacilities } from '../api/admin'
import AuditLogsTab from '../components/admin/AuditLogsTab'
import BackupApproversTab from '../components/admin/BackupApproversTab'
import FacilitiesTab from '../components/admin/FacilitiesTab'
import UsersTab from '../components/admin/UsersTab'
import PageHeader from '../components/ui/PageHeader'
import Toast, { type ToastMessage, type ToastVariant } from '../components/ui/Toast'
import { useAuth } from '../context/authState'

type AdminTabKey = 'users' | 'facilities' | 'backup-approvers' | 'audit-logs'

const ADMIN_TABS: readonly { key: AdminTabKey; label: string }[] = [
  { key: 'users', label: 'Users' },
  { key: 'facilities', label: 'Facilities' },
  { key: 'backup-approvers', label: 'Backup Approvers' },
  { key: 'audit-logs', label: 'Audit Logs' },
]

const EVALUATOR_TABS: readonly { key: AdminTabKey; label: string }[] = [
  { key: 'audit-logs', label: 'Audit Logs' },
]

export default function AdminPage() {
  const { user } = useAuth()
  const isAdmin = user?.role_key === 'admin'
  const visibleTabs = isAdmin ? ADMIN_TABS : EVALUATOR_TABS

  const [selectedTab, setSelectedTab] = useState<AdminTabKey>(isAdmin ? 'users' : 'audit-logs')
  const activeTab: AdminTabKey = isAdmin ? selectedTab : 'audit-logs'
  const [toast, setToast] = useState<ToastMessage | null>(null)

  const handleNotify = useCallback((variant: ToastVariant, message: string) => {
    setToast({ id: Date.now(), variant, message })
  }, [])

  const handleDismissToast = useCallback(() => {
    setToast(null)
  }, [])

  const { data: facilitiesLookup } = useQuery({
    queryKey: ['admin-facilities-lookup'],
    queryFn: ({ signal }) =>
      listFacilities({ page: 1, limit: 100, sort_by: 'name', order: 'asc' }, signal),
    staleTime: 30_000,
  })

  const facilities = useMemo(() => facilitiesLookup?.items ?? [], [facilitiesLookup?.items])
  const facilityNameById = useMemo(
    () => new Map(facilities.map((facility) => [facility.id, facility.name])),
    [facilities],
  )

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="ADMINISTRATION"
        title="Admin & Facilities"
        subtitle={
          isAdmin
            ? 'Provision staff accounts, manage Mbeya facilities and backup approvers, and review audit logs.'
            : 'Read-only access to the immutable AfyaCity AI audit trail.'
        }
      />

      <div className="tab-strip" role="tablist" aria-label="Administration sections">
        {visibleTabs.map((tab) => {
          const isActive = activeTab === tab.key
          return (
            <button
              key={tab.key}
              id={`admin-tab-${tab.key}`}
              type="button"
              role="tab"
              aria-selected={isActive}
              aria-controls={`admin-panel-${tab.key}`}
              className={isActive ? 'tab-btn tab-btn-active' : 'tab-btn'}
              onClick={() => setSelectedTab(tab.key)}
            >
              {tab.label}
            </button>
          )
        })}
      </div>

      <div
        id={`admin-panel-${activeTab}`}
        role="tabpanel"
        aria-labelledby={`admin-tab-${activeTab}`}
        className="admin-tab-panel"
      >
        {isAdmin && activeTab === 'users' && user && (
          <UsersTab
            currentUserId={user.id}
            facilities={facilities}
            facilityNameById={facilityNameById}
            onNotify={handleNotify}
          />
        )}
        {isAdmin && activeTab === 'facilities' && <FacilitiesTab onNotify={handleNotify} />}
        {isAdmin && activeTab === 'backup-approvers' && (
          <BackupApproversTab
            facilities={facilities}
            facilityNameById={facilityNameById}
            onNotify={handleNotify}
          />
        )}
        {activeTab === 'audit-logs' && (
          <AuditLogsTab facilities={facilities} facilityNameById={facilityNameById} />
        )}
      </div>

      <Toast toast={toast} onDismiss={handleDismissToast} />
    </div>
  )
}
