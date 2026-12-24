import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useMemo, useState } from 'react'

import {
  type BackupApproverResponse,
  type FacilityResponse,
  createBackupApprover,
  deleteBackupApprover,
  getFacilityDetail,
  listUsers,
  updateBackupApprover,
} from '../../api/admin'
import Modal from '../ui/Modal'
import StatusBadge from '../ui/StatusBadge'
import type { ToastVariant } from '../ui/Toast'

interface BackupApproversTabProps {
  facilities: readonly FacilityResponse[]
  facilityNameById: ReadonlyMap<string, string>
  onNotify: (variant: ToastVariant, message: string) => void
}

function toDatetimeLocalValue(isoString: string | null | undefined): string {
  if (!isoString) {
    return ''
  }
  const parsed = new Date(isoString)
  if (Number.isNaN(parsed.getTime())) {
    return ''
  }
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}T${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`
}

function toUtcIsoString(localValue: string): string | null {
  if (!localValue.trim()) {
    return null
  }
  const parsed = new Date(localValue)
  if (Number.isNaN(parsed.getTime())) {
    return null
  }
  return parsed.toISOString()
}

function formatDateWindow(startsAt: string | null | undefined, endsAt: string | null | undefined): string {
  if (!startsAt && !endsAt) {
    return 'Open-ended'
  }
  const format = (value: string) => {
    const parsed = new Date(value)
    if (Number.isNaN(parsed.getTime())) {
      return value
    }
    return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
      parsed,
    )
  }
  return `${startsAt ? format(startsAt) : 'Immediate'} → ${endsAt ? format(endsAt) : 'No end date'}`
}

export default function BackupApproversTab({
  facilities,
  facilityNameById,
  onNotify,
}: BackupApproversTabProps) {
  const queryClient = useQueryClient()

  const [selectedFacilityId, setSelectedFacilityId] = useState('')
  const effectiveFacilityId =
    selectedFacilityId && facilities.some((f) => f.id === selectedFacilityId)
      ? selectedFacilityId
      : (facilities[0]?.id ?? '')

  const [assignOpen, setAssignOpen] = useState(false)
  const [assignUserId, setAssignUserId] = useState('')
  const [assignStartsAt, setAssignStartsAt] = useState('')
  const [assignEndsAt, setAssignEndsAt] = useState('')
  const [assignIsActive, setAssignIsActive] = useState(true)
  const [assignError, setAssignError] = useState<string | null>(null)
  const [isAssigning, setIsAssigning] = useState(false)

  const [editingAssignment, setEditingAssignment] = useState<BackupApproverResponse | null>(null)
  const [editStartsAt, setEditStartsAt] = useState('')
  const [editEndsAt, setEditEndsAt] = useState('')
  const [editIsActive, setEditIsActive] = useState(true)
  const [editError, setEditError] = useState<string | null>(null)
  const [isUpdating, setIsUpdating] = useState(false)

  const [removingAssignment, setRemovingAssignment] = useState<BackupApproverResponse | null>(null)
  const [removeError, setRemoveError] = useState<string | null>(null)
  const [isRemoving, setIsRemoving] = useState(false)
  const [togglingId, setTogglingId] = useState<string | null>(null)

  const {
    data: facilityDetail,
    error: detailError,
    isPending: isDetailPending,
    isFetching: isDetailFetching,
    refetch: refetchDetail,
  } = useQuery({
    queryKey: ['admin-facility-detail', effectiveFacilityId],
    queryFn: ({ signal }) => getFacilityDetail(effectiveFacilityId, signal),
    enabled: Boolean(effectiveFacilityId),
    staleTime: 10_000,
  })

  const { data: supervisorUsersData } = useQuery({
    queryKey: ['admin-backup-candidates'],
    queryFn: ({ signal }) =>
      listUsers(
        { page: 1, limit: 100, role: 'lab_supervisor', is_active: true, sort_by: 'full_name', order: 'asc' },
        signal,
      ),
    staleTime: 15_000,
  })

  const assignments = useMemo(
    () => facilityDetail?.backup_approvers ?? [],
    [facilityDetail?.backup_approvers],
  )

  const eligibleCandidates = useMemo(() => {
    const assignedUserIds = new Set(assignments.map((item) => item.user_id))
    return (supervisorUsersData?.items ?? []).filter(
      (candidate) =>
        candidate.is_active &&
        candidate.role_key === 'lab_supervisor' &&
        candidate.facility_id !== effectiveFacilityId &&
        !assignedUserIds.has(candidate.id),
    )
  }, [assignments, effectiveFacilityId, supervisorUsersData?.items])

  const invalidateDetail = () => {
    void queryClient.invalidateQueries({ queryKey: ['admin-facility-detail', effectiveFacilityId] })
  }

  const openAssignModal = () => {
    setAssignUserId(eligibleCandidates[0]?.id ?? '')
    setAssignStartsAt('')
    setAssignEndsAt('')
    setAssignIsActive(true)
    setAssignError(null)
    setAssignOpen(true)
  }

  const openEditModal = (assignment: BackupApproverResponse) => {
    setEditingAssignment(assignment)
    setEditStartsAt(toDatetimeLocalValue(assignment.starts_at))
    setEditEndsAt(toDatetimeLocalValue(assignment.ends_at))
    setEditIsActive(assignment.is_active)
    setEditError(null)
  }

  const handleAssignSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!effectiveFacilityId) {
      return
    }
    setAssignError(null)
    if (!assignUserId) {
      setAssignError('Select an eligible lab supervisor.')
      return
    }
    const startsAtIso = toUtcIsoString(assignStartsAt)
    const endsAtIso = toUtcIsoString(assignEndsAt)
    if (startsAtIso && endsAtIso && startsAtIso > endsAtIso) {
      setAssignError('Start date cannot be after end date.')
      return
    }

    setIsAssigning(true)
    try {
      await createBackupApprover(effectiveFacilityId, {
        user_id: assignUserId,
        is_active: assignIsActive,
        starts_at: startsAtIso,
        ends_at: endsAtIso,
      })
      setAssignOpen(false)
      invalidateDetail()
      onNotify('success', 'Backup approver assigned.')
    } catch (error) {
      setAssignError(error instanceof Error ? error.message : 'Unable to assign backup approver.')
    } finally {
      setIsAssigning(false)
    }
  }

  const handleEditSubmit = async (event: FormEvent<HTMLFormElement>) => {
    if (!editingAssignment || !effectiveFacilityId) {
      return
    }
    event.preventDefault()
    setEditError(null)
    const startsAtIso = toUtcIsoString(editStartsAt)
    const endsAtIso = toUtcIsoString(editEndsAt)
    if (startsAtIso && endsAtIso && startsAtIso > endsAtIso) {
      setEditError('Start date cannot be after end date.')
      return
    }

    setIsUpdating(true)
    try {
      await updateBackupApprover(effectiveFacilityId, editingAssignment.id, {
        is_active: editIsActive,
        starts_at: startsAtIso,
        ends_at: endsAtIso,
      })
      setEditingAssignment(null)
      invalidateDetail()
      onNotify('success', `Updated backup approver ${editingAssignment.user_full_name}.`)
    } catch (error) {
      setEditError(
        error instanceof Error ? error.message : 'Unable to update backup approver assignment.',
      )
    } finally {
      setIsUpdating(false)
    }
  }

  const handleToggleActive = async (assignment: BackupApproverResponse) => {
    if (!effectiveFacilityId || togglingId) {
      return
    }
    setTogglingId(assignment.id)
    try {
      await updateBackupApprover(effectiveFacilityId, assignment.id, {
        is_active: !assignment.is_active,
      })
      invalidateDetail()
      onNotify(
        'success',
        !assignment.is_active
          ? `Reactivated ${assignment.user_full_name}.`
          : `Paused ${assignment.user_full_name}.`,
      )
    } catch (error) {
      onNotify(
        'error',
        error instanceof Error ? error.message : 'Unable to update backup approver status.',
      )
    } finally {
      setTogglingId(null)
    }
  }

  const handleRemoveSubmit = async (event: FormEvent<HTMLFormElement>) => {
    if (!removingAssignment || !effectiveFacilityId) {
      return
    }
    event.preventDefault()
    setRemoveError(null)
    setIsRemoving(true)
    try {
      await deleteBackupApprover(effectiveFacilityId, removingAssignment.id)
      setRemovingAssignment(null)
      invalidateDetail()
      onNotify('success', `Removed ${removingAssignment.user_full_name} as backup approver.`)
    } catch (error) {
      setRemoveError(
        error instanceof Error ? error.message : 'Unable to remove backup approver assignment.',
      )
    } finally {
      setIsRemoving(false)
    }
  }

  const selectedFacilityName = facilityNameById.get(effectiveFacilityId) ?? 'Selected facility'

  return (
    <>
      <section className="panel data-table-card" aria-labelledby="backup-approvers-heading">
        <div className="data-table-header">
          <div>
            <h2 id="backup-approvers-heading">Backup Approvers</h2>
            <p className="muted data-table-subtitle">
              Assign active lab supervisors from another facility to cover batch approvals during
              leave.
            </p>
          </div>
          <button
            type="button"
            className="btn-primary data-table-create-btn"
            disabled={!effectiveFacilityId}
            onClick={openAssignModal}
          >
            Assign Backup Approver
          </button>
        </div>

        <div className="admin-filter-row backup-facility-selector">
          <div className="form-field">
            <label htmlFor="backup-facility-select">Facility</label>
            <select
              id="backup-facility-select"
              className="text-input"
              value={effectiveFacilityId}
              onChange={(event) => setSelectedFacilityId(event.target.value)}
            >
              {facilities.length === 0 ? (
                <option value="">No facilities available</option>
              ) : (
                facilities.map((facility) => (
                  <option key={facility.id} value={facility.id}>
                    {facility.name} ({facility.code})
                  </option>
                ))
              )}
            </select>
          </div>
        </div>

        {detailError && (
          <div className="alert-error data-table-error" role="alert">
            <span>{detailError instanceof Error ? detailError.message : 'Unable to load backup approvers.'}</span>
            <button
              type="button"
              className="btn-secondary btn-inline"
              onClick={() => void refetchDetail()}
            >
              Retry
            </button>
          </div>
        )}

        {!effectiveFacilityId ? (
          <div className="table-state-panel">
            <strong className="table-empty-title">No facility selected</strong>
            <p className="table-empty-desc">Add a facility first to manage backup approvers.</p>
          </div>
        ) : isDetailPending || (isDetailFetching && assignments.length === 0) ? (
          <div className="table-state-panel" aria-busy="true">
            <p className="table-empty-desc">Loading backup approvers…</p>
          </div>
        ) : assignments.length === 0 ? (
          <div className="table-state-panel">
            <strong className="table-empty-title">No backup approvers assigned</strong>
            <p className="table-empty-desc">
              {selectedFacilityName} has no backup lab supervisors assigned yet.
            </p>
          </div>
        ) : (
          <div className="table-scroll">
            <table className="data-table" aria-busy={isDetailFetching}>
              <thead>
                <tr>
                  <th scope="col">Supervisor</th>
                  <th scope="col">Status</th>
                  <th scope="col">Active Window</th>
                  <th scope="col" className="table-actions-col">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody>
                {assignments.map((assignment) => {
                  const isToggling = togglingId === assignment.id
                  return (
                    <tr key={assignment.id}>
                      <td>
                        <div className="batch-file-cell">
                          <strong className="batch-file-name">{assignment.user_full_name}</strong>
                          <span className="batch-file-meta">
                            <code>@{assignment.user_username}</code> • {assignment.user_email}
                          </span>
                        </div>
                      </td>
                      <td>
                        <StatusBadge
                          tone={assignment.is_active ? 'susceptible' : 'neutral'}
                          label={assignment.is_active ? 'Active' : 'Paused'}
                        />
                      </td>
                      <td className="cell-nowrap">
                        {formatDateWindow(assignment.starts_at, assignment.ends_at)}
                      </td>
                      <td className="table-actions-cell">
                        <div className="row-action-group">
                          <button
                            type="button"
                            className="btn-secondary btn-inline btn-sm"
                            onClick={() => openEditModal(assignment)}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="btn-secondary btn-inline btn-sm"
                            disabled={isToggling}
                            onClick={() => void handleToggleActive(assignment)}
                          >
                            {isToggling
                              ? 'Saving…'
                              : assignment.is_active
                                ? 'Pause'
                                : 'Reactivate'}
                          </button>
                          <button
                            type="button"
                            className="btn-danger-outline btn-inline btn-sm"
                            onClick={() => {
                              setRemoveError(null)
                              setRemovingAssignment(assignment)
                            }}
                          >
                            Remove
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <Modal
        open={assignOpen}
        title="Assign Backup Approver"
        description={`Select an active lab supervisor whose primary facility is not ${selectedFacilityName}.`}
        onClose={() => setAssignOpen(false)}
        onSubmit={handleAssignSubmit}
        submitLabel="Assign Approver"
        submitting={isAssigning}
      >
        <div className="form-stack">
          {assignError && (
            <div className="alert-error" role="alert">
              {assignError}
            </div>
          )}

          <div className="form-field">
            <label htmlFor="assign-backup-user">Lab supervisor</label>
            <select
              id="assign-backup-user"
              className="text-input"
              value={assignUserId}
              onChange={(event) => setAssignUserId(event.target.value)}
            >
              {eligibleCandidates.length === 0 ? (
                <option value="">No eligible lab supervisors available</option>
              ) : (
                <>
                  <option value="">Select a lab supervisor…</option>
                  {eligibleCandidates.map((candidate) => (
                    <option key={candidate.id} value={candidate.id}>
                      {candidate.full_name} (@{candidate.username})
                    </option>
                  ))}
                </>
              )}
            </select>
          </div>

          <div className="admin-form-grid">
            <div className="form-field">
              <label htmlFor="assign-starts-at">Starts at (optional)</label>
              <input
                id="assign-starts-at"
                className="text-input"
                type="datetime-local"
                value={assignStartsAt}
                onChange={(event) => setAssignStartsAt(event.target.value)}
              />
            </div>
            <div className="form-field">
              <label htmlFor="assign-ends-at">Ends at (optional)</label>
              <input
                id="assign-ends-at"
                className="text-input"
                type="datetime-local"
                value={assignEndsAt}
                onChange={(event) => setAssignEndsAt(event.target.value)}
              />
            </div>
          </div>

          <label className="admin-checkbox-row" htmlFor="assign-is-active">
            <input
              id="assign-is-active"
              type="checkbox"
              checked={assignIsActive}
              onChange={(event) => setAssignIsActive(event.target.checked)}
            />
            <span>Assignment active immediately</span>
          </label>
        </div>
      </Modal>

      <Modal
        open={Boolean(editingAssignment)}
        title="Edit Backup Approver"
        description={
          editingAssignment
            ? `Adjust schedule or status for ${editingAssignment.user_full_name}.`
            : undefined
        }
        onClose={() => setEditingAssignment(null)}
        onSubmit={handleEditSubmit}
        submitLabel="Save Changes"
        submitting={isUpdating}
      >
        <div className="form-stack">
          {editError && (
            <div className="alert-error" role="alert">
              {editError}
            </div>
          )}

          <div className="admin-form-grid">
            <div className="form-field">
              <label htmlFor="edit-backup-starts-at">Starts at (optional)</label>
              <input
                id="edit-backup-starts-at"
                className="text-input"
                type="datetime-local"
                value={editStartsAt}
                onChange={(event) => setEditStartsAt(event.target.value)}
              />
            </div>
            <div className="form-field">
              <label htmlFor="edit-backup-ends-at">Ends at (optional)</label>
              <input
                id="edit-backup-ends-at"
                className="text-input"
                type="datetime-local"
                value={editEndsAt}
                onChange={(event) => setEditEndsAt(event.target.value)}
              />
            </div>
          </div>

          <label className="admin-checkbox-row" htmlFor="edit-backup-is-active">
            <input
              id="edit-backup-is-active"
              type="checkbox"
              checked={editIsActive}
              onChange={(event) => setEditIsActive(event.target.checked)}
            />
            <span>Assignment active</span>
          </label>
        </div>
      </Modal>

      <Modal
        open={Boolean(removingAssignment)}
        title="Remove Backup Approver"
        description={
          removingAssignment
            ? `Remove ${removingAssignment.user_full_name} from ${selectedFacilityName}?`
            : undefined
        }
        onClose={() => setRemovingAssignment(null)}
        onSubmit={handleRemoveSubmit}
        submitLabel="Remove Assignment"
        submitVariant="danger"
        submitting={isRemoving}
      >
        {removeError && (
          <div className="alert-error" role="alert">
            {removeError}
          </div>
        )}
        <p className="muted">
          They will immediately lose backup approval access for this facility. This change is
          recorded in the audit log.
        </p>
      </Modal>
    </>
  )
}
