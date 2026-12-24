import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useCallback, useMemo, useState } from 'react'

import {
  type FacilityResponse,
  ROLE_OPTIONS,
  type UserCreate,
  type UserResponse,
  type UserUpdate,
  type UsersQuery,
  createUser,
  getRoleOption,
  listUsers,
  updateUser,
} from '../../api/admin'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import DataTable, { type DataTableColumn } from '../ui/DataTable'
import Modal from '../ui/Modal'
import StatusBadge from '../ui/StatusBadge'
import type { ToastVariant } from '../ui/Toast'

interface UsersTabProps {
  currentUserId: string
  facilities: readonly FacilityResponse[]
  facilityNameById: ReadonlyMap<string, string>
  onNotify: (variant: ToastVariant, message: string) => void
}

type UserStatusFilter = 'all' | 'active' | 'inactive'

const PAGE_LIMIT = 10
const STATUS_FILTERS: readonly { key: UserStatusFilter; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'active', label: 'Active' },
  { key: 'inactive', label: 'Inactive' },
]

interface CreateFormState {
  username: string
  email: string
  fullName: string
  password: string
  roleKey: string
  facilityId: string
  isActive: boolean
}

interface EditFormState {
  fullName: string
  roleKey: string
  facilityId: string
  isActive: boolean
}

const INITIAL_CREATE_FORM: CreateFormState = {
  username: '',
  email: '',
  fullName: '',
  password: '',
  roleKey: 'lab_tech',
  facilityId: '',
  isActive: true,
}

function validateCreateForm(form: CreateFormState): string | null {
  const username = form.username.trim()
  if (username.length < 3 || /\s/.test(username)) {
    return 'Username must be at least 3 characters with no spaces.'
  }
  const email = form.email.trim()
  if (!email || !email.includes('@')) {
    return 'Enter a valid email address.'
  }
  if (!form.fullName.trim()) {
    return 'Full name is required.'
  }
  if (form.password.length < 8) {
    return 'Temporary password must be at least 8 characters.'
  }
  const roleOption = getRoleOption(form.roleKey)
  if (!roleOption) {
    return 'Select a valid role.'
  }
  if (roleOption.isFacilityScoped && !form.facilityId) {
    return 'Select a facility for facility-scoped roles.'
  }
  return null
}

function validateEditForm(form: EditFormState): string | null {
  if (!form.fullName.trim()) {
    return 'Full name is required.'
  }
  const roleOption = getRoleOption(form.roleKey)
  if (!roleOption) {
    return 'Select a valid role.'
  }
  if (roleOption.isFacilityScoped && !form.facilityId) {
    return 'Select a facility for facility-scoped roles.'
  }
  return null
}

export default function UsersTab({
  currentUserId,
  facilities,
  facilityNameById,
  onNotify,
}: UsersTabProps) {
  const queryClient = useQueryClient()

  const [page, setPage] = useState(1)
  const [searchInput, setSearchInput] = useState('')
  const [statusFilter, setStatusFilter] = useState<UserStatusFilter>('all')
  const [roleFilter, setRoleFilter] = useState('')
  const [facilityFilter, setFacilityFilter] = useState('')

  const [createOpen, setCreateOpen] = useState(false)
  const [createForm, setCreateForm] = useState<CreateFormState>(INITIAL_CREATE_FORM)
  const [createError, setCreateError] = useState<string | null>(null)
  const [isCreating, setIsCreating] = useState(false)

  const [editingUser, setEditingUser] = useState<UserResponse | null>(null)
  const [editForm, setEditForm] = useState<EditFormState>({
    fullName: '',
    roleKey: 'lab_tech',
    facilityId: '',
    isActive: true,
  })
  const [editError, setEditError] = useState<string | null>(null)
  const [isUpdating, setIsUpdating] = useState(false)

  const [resetMfaUser, setResetMfaUser] = useState<UserResponse | null>(null)
  const [resetMfaError, setResetMfaError] = useState<string | null>(null)
  const [isResettingMfa, setIsResettingMfa] = useState(false)
  const [togglingUserId, setTogglingUserId] = useState<string | null>(null)

  const resetPage = useCallback(() => {
    setPage(1)
  }, [])
  const debouncedSearch = useDebouncedValue(searchInput.trim(), 300, resetPage)

  const queryParams: UsersQuery = {
    page,
    limit: PAGE_LIMIT,
    sort_by: 'created_at',
    order: 'desc',
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
    ...(statusFilter === 'all' ? {} : { is_active: statusFilter === 'active' }),
    ...(roleFilter ? { role: roleFilter } : {}),
    ...(facilityFilter ? { facility_id: facilityFilter } : {}),
  }

  const {
    data: usersData,
    error: usersError,
    isPending,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ['admin-users', queryParams],
    queryFn: ({ signal }) => listUsers(queryParams, signal),
    staleTime: 15_000,
  })

  const openCreateModal = () => {
    setCreateForm(INITIAL_CREATE_FORM)
    setCreateError(null)
    setCreateOpen(true)
  }

  const openEditModal = (user: UserResponse) => {
    setEditingUser(user)
    setEditForm({
      fullName: user.full_name,
      roleKey: user.role_key,
      facilityId: user.facility_id ?? '',
      isActive: user.is_active,
    })
    setEditError(null)
  }

  const invalidateUserQueries = () => {
    void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
    void queryClient.invalidateQueries({ queryKey: ['admin-backup-candidates'] })
  }

  const handleCreateRoleChange = (nextRoleKey: string) => {
    const roleOption = getRoleOption(nextRoleKey)
    setCreateForm((current) => ({
      ...current,
      roleKey: nextRoleKey,
      facilityId: roleOption?.isFacilityScoped ? current.facilityId : '',
    }))
  }

  const handleEditRoleChange = (nextRoleKey: string) => {
    const roleOption = getRoleOption(nextRoleKey)
    setEditForm((current) => ({
      ...current,
      roleKey: nextRoleKey,
      facilityId: roleOption?.isFacilityScoped ? current.facilityId : '',
    }))
  }

  const handleCreateSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setCreateError(null)
    const validationError = validateCreateForm(createForm)
    if (validationError) {
      setCreateError(validationError)
      return
    }

    const roleOption = getRoleOption(createForm.roleKey)
    const payload: UserCreate = {
      username: createForm.username.trim(),
      email: createForm.email.trim(),
      full_name: createForm.fullName.trim(),
      password: createForm.password,
      role_key: createForm.roleKey,
      facility_id: roleOption?.isFacilityScoped ? createForm.facilityId : null,
      is_active: createForm.isActive,
    }

    setIsCreating(true)
    try {
      await createUser(payload)
      setCreateOpen(false)
      invalidateUserQueries()
      onNotify('success', `Created user account for ${payload.full_name}.`)
    } catch (error) {
      setCreateError(error instanceof Error ? error.message : 'Unable to create user account.')
    } finally {
      setIsCreating(false)
    }
  }

  const handleEditSubmit = async (event: FormEvent<HTMLFormElement>) => {
    if (!editingUser) {
      return
    }
    event.preventDefault()
    setEditError(null)
    const validationError = validateEditForm(editForm)
    if (validationError) {
      setEditError(validationError)
      return
    }

    const roleOption = getRoleOption(editForm.roleKey)
    const isSelf = editingUser.id === currentUserId
    const payload: UserUpdate = {
      full_name: editForm.fullName.trim(),
      ...(isSelf ? {} : { role_key: editForm.roleKey, is_active: editForm.isActive }),
      facility_id: roleOption?.isFacilityScoped ? editForm.facilityId : null,
    }

    setIsUpdating(true)
    try {
      await updateUser(editingUser.id, payload)
      if (
        statusFilter !== 'all' &&
        !isSelf &&
        editForm.isActive !== editingUser.is_active &&
        (usersData?.items.length ?? 0) === 1 &&
        page > 1
      ) {
        setPage((current) => Math.max(1, current - 1))
      }
      setEditingUser(null)
      invalidateUserQueries()
      onNotify('success', `Updated ${payload.full_name}.`)
    } catch (error) {
      setEditError(error instanceof Error ? error.message : 'Unable to update user account.')
    } finally {
      setIsUpdating(false)
    }
  }

  const handleToggleActive = async (target: UserResponse) => {
    if (target.id === currentUserId || togglingUserId) {
      return
    }
    setTogglingUserId(target.id)
    const nextActive = !target.is_active
    try {
      await updateUser(target.id, { is_active: nextActive })
      if (statusFilter !== 'all' && (usersData?.items.length ?? 0) === 1 && page > 1) {
        setPage((current) => Math.max(1, current - 1))
      }
      invalidateUserQueries()
      onNotify(
        'success',
        nextActive ? `Activated ${target.full_name}.` : `Deactivated ${target.full_name}.`,
      )
    } catch (error) {
      onNotify(
        'error',
        error instanceof Error ? error.message : 'Unable to update account status.',
      )
    } finally {
      setTogglingUserId(null)
    }
  }

  const handleResetMfaSubmit = async (event: FormEvent<HTMLFormElement>) => {
    if (!resetMfaUser) {
      return
    }
    event.preventDefault()
    setResetMfaError(null)
    setIsResettingMfa(true)
    try {
      await updateUser(resetMfaUser.id, { reset_totp: true })
      setResetMfaUser(null)
      invalidateUserQueries()
      onNotify('success', `Reset TOTP MFA for ${resetMfaUser.full_name}.`)
    } catch (error) {
      setResetMfaError(error instanceof Error ? error.message : 'Unable to reset TOTP MFA.')
    } finally {
      setIsResettingMfa(false)
    }
  }

  const columns = useMemo<readonly DataTableColumn<UserResponse>[]>(
    () => [
      {
        key: 'user',
        header: 'User',
        render: (user) => (
          <div className="batch-file-cell">
            <strong className="batch-file-name">{user.full_name}</strong>
            <span className="batch-file-meta">
              <code>@{user.username}</code> • {user.email}
            </span>
          </div>
        ),
      },
      {
        key: 'role',
        header: 'Role & MFA',
        render: (user) => (
          <div className="cell-stack">
            <span>{user.role_name}</span>
            {user.totp_enabled ? (
              <StatusBadge tone="info" label="MFA Active" />
            ) : user.requires_totp ? (
              <StatusBadge tone="intermediate" label="MFA Required" />
            ) : (
              <StatusBadge tone="neutral" label="MFA Optional" />
            )}
          </div>
        ),
      },
      {
        key: 'facility',
        header: 'Facility',
        render: (user) =>
          user.facility_id
            ? (facilityNameById.get(user.facility_id) ?? 'Assigned facility')
            : 'City-wide',
      },
      {
        key: 'status',
        header: 'Status',
        render: (user) => (
          <StatusBadge
            tone={user.is_active ? 'susceptible' : 'neutral'}
            label={user.is_active ? 'Active' : 'Inactive'}
          />
        ),
      },
    ],
    [facilityNameById],
  )

  const counts = usersData?.counts ?? {}
  const createRoleOption = getRoleOption(createForm.roleKey)
  const editRoleOption = getRoleOption(editForm.roleKey)
  const isEditingSelf = editingUser?.id === currentUserId
  const hasActiveFilterOrSearch =
    statusFilter !== 'all' || Boolean(roleFilter) || Boolean(facilityFilter) || Boolean(debouncedSearch)

  return (
    <>
      <DataTable
        title="Staff Accounts"
        subtitle="Provision staff accounts, assign roles and facilities, and manage TOTP MFA."
        columns={columns}
        data={usersData?.items ?? []}
        rowKey={(user) => user.id}
        loading={isPending || isFetching}
        page={usersData?.page ?? page}
        totalPages={usersData?.total_pages ?? 1}
        totalItems={usersData?.total ?? 0}
        pageSize={usersData?.limit ?? PAGE_LIMIT}
        onPageChange={setPage}
        searchValue={searchInput}
        onSearchChange={setSearchInput}
        searchPlaceholder="Search name, username, or email…"
        onCreateNew={openCreateModal}
        createButtonText="Create User"
        errorMessage={usersError instanceof Error ? usersError.message : null}
        onRetry={() => void refetch()}
        emptyTitle={hasActiveFilterOrSearch ? 'No matching users' : 'No user accounts yet'}
        emptyDescription={
          hasActiveFilterOrSearch
            ? 'Adjust the search query or filters to see other accounts.'
            : 'Create a staff account to grant access to AfyaCity AI.'
        }
        filterSlot={
          <div className="admin-filter-stack">
            <div className="filter-chip-strip" role="group" aria-label="Filter users by status">
              {STATUS_FILTERS.map((option) => {
                const isActive = statusFilter === option.key
                return (
                  <button
                    key={option.key}
                    type="button"
                    aria-pressed={isActive}
                    className={isActive ? 'filter-chip filter-chip-active' : 'filter-chip'}
                    onClick={() => {
                      setStatusFilter(option.key)
                      setPage(1)
                    }}
                  >
                    <span>{option.label}</span>
                    <span className="filter-chip-count">{counts[option.key] ?? 0}</span>
                  </button>
                )
              })}
            </div>

            <div className="admin-filter-row">
              <div className="form-field">
                <label htmlFor="users-role-filter" className="sr-only">
                  Filter by role
                </label>
                <select
                  id="users-role-filter"
                  className="text-input"
                  value={roleFilter}
                  onChange={(event) => {
                    setRoleFilter(event.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">All roles</option>
                  {ROLE_OPTIONS.map((role) => (
                    <option key={role.key} value={role.key}>
                      {role.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="form-field">
                <label htmlFor="users-facility-filter" className="sr-only">
                  Filter by facility
                </label>
                <select
                  id="users-facility-filter"
                  className="text-input"
                  value={facilityFilter}
                  onChange={(event) => {
                    setFacilityFilter(event.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">All facilities</option>
                  {facilities.map((facility) => (
                    <option key={facility.id} value={facility.id}>
                      {facility.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        }
        actions={(user) => {
          const isSelf = user.id === currentUserId
          const isToggling = togglingUserId === user.id
          return (
            <div className="row-action-group">
              <button
                type="button"
                className="btn-secondary btn-inline btn-sm"
                onClick={() => openEditModal(user)}
              >
                Edit
              </button>
              <button
                type="button"
                className={
                  user.is_active
                    ? 'btn-danger-outline btn-inline btn-sm'
                    : 'btn-secondary btn-inline btn-sm'
                }
                disabled={isSelf || isToggling}
                onClick={() => void handleToggleActive(user)}
              >
                {isToggling ? 'Saving…' : user.is_active ? 'Deactivate' : 'Activate'}
              </button>
              {(user.totp_enabled || user.requires_totp) && (
                <button
                  type="button"
                  className="btn-secondary btn-inline btn-sm"
                  onClick={() => {
                    setResetMfaError(null)
                    setResetMfaUser(user)
                  }}
                >
                  Reset MFA
                </button>
              )}
            </div>
          )
        }}
      />

      <Modal
        open={createOpen}
        title="Create User Account"
        description="Provision a staff account. Users receive a temporary password and can enable MFA after login."
        onClose={() => setCreateOpen(false)}
        onSubmit={handleCreateSubmit}
        submitLabel="Create User"
        submitting={isCreating}
      >
        <div className="form-stack">
          {createError && (
            <div className="alert-error" role="alert">
              {createError}
            </div>
          )}

          <div className="admin-form-grid">
            <div className="form-field">
              <label htmlFor="create-user-username">Username</label>
              <input
                id="create-user-username"
                className="text-input"
                type="text"
                autoComplete="off"
                value={createForm.username}
                onChange={(event) =>
                  setCreateForm((current) => ({ ...current, username: event.target.value }))
                }
              />
            </div>

            <div className="form-field">
              <label htmlFor="create-user-email">Email</label>
              <input
                id="create-user-email"
                className="text-input"
                type="email"
                autoComplete="off"
                value={createForm.email}
                onChange={(event) =>
                  setCreateForm((current) => ({ ...current, email: event.target.value }))
                }
              />
            </div>
          </div>

          <div className="form-field">
            <label htmlFor="create-user-full-name">Full name</label>
            <input
              id="create-user-full-name"
              className="text-input"
              type="text"
              value={createForm.fullName}
              onChange={(event) =>
                setCreateForm((current) => ({ ...current, fullName: event.target.value }))
              }
            />
          </div>

          <div className="form-field">
            <label htmlFor="create-user-password">Temporary password</label>
            <input
              id="create-user-password"
              className="text-input"
              type="password"
              autoComplete="new-password"
              value={createForm.password}
              onChange={(event) =>
                setCreateForm((current) => ({ ...current, password: event.target.value }))
              }
            />
          </div>

          <div className="form-field">
            <label htmlFor="create-user-role">Role</label>
            <select
              id="create-user-role"
              className="text-input"
              value={createForm.roleKey}
              onChange={(event) => handleCreateRoleChange(event.target.value)}
            >
              {ROLE_OPTIONS.map((role) => (
                <option key={role.key} value={role.key}>
                  {role.label}
                </option>
              ))}
            </select>
          </div>

          {createRoleOption?.isFacilityScoped ? (
            <div className="form-field">
              <label htmlFor="create-user-facility">Assigned facility</label>
              <select
                id="create-user-facility"
                className="text-input"
                value={createForm.facilityId}
                onChange={(event) =>
                  setCreateForm((current) => ({ ...current, facilityId: event.target.value }))
                }
              >
                <option value="">Select a facility…</option>
                {facilities.map((facility) => (
                  <option key={facility.id} value={facility.id}>
                    {facility.name} ({facility.code})
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <p className="muted">City-wide and system roles are not assigned to a single facility.</p>
          )}

          <label className="admin-checkbox-row" htmlFor="create-user-active">
            <input
              id="create-user-active"
              type="checkbox"
              checked={createForm.isActive}
              onChange={(event) =>
                setCreateForm((current) => ({ ...current, isActive: event.target.checked }))
              }
            />
            <span>Account is active</span>
          </label>
        </div>
      </Modal>

      <Modal
        open={Boolean(editingUser)}
        title="Edit User Account"
        description={
          editingUser ? `Updating @${editingUser.username} (${editingUser.email})` : undefined
        }
        onClose={() => setEditingUser(null)}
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

          <div className="form-field">
            <label htmlFor="edit-user-full-name">Full name</label>
            <input
              id="edit-user-full-name"
              className="text-input"
              type="text"
              value={editForm.fullName}
              onChange={(event) =>
                setEditForm((current) => ({ ...current, fullName: event.target.value }))
              }
            />
          </div>

          <div className="form-field">
            <label htmlFor="edit-user-role">Role</label>
            <select
              id="edit-user-role"
              className="text-input"
              disabled={isEditingSelf}
              value={editForm.roleKey}
              onChange={(event) => handleEditRoleChange(event.target.value)}
            >
              {ROLE_OPTIONS.map((role) => (
                <option key={role.key} value={role.key}>
                  {role.label}
                </option>
              ))}
            </select>
            {isEditingSelf && (
              <span className="field-hint">You cannot change your own admin role.</span>
            )}
          </div>

          {editRoleOption?.isFacilityScoped && (
            <div className="form-field">
              <label htmlFor="edit-user-facility">Assigned facility</label>
              <select
                id="edit-user-facility"
                className="text-input"
                value={editForm.facilityId}
                onChange={(event) =>
                  setEditForm((current) => ({ ...current, facilityId: event.target.value }))
                }
              >
                <option value="">Select a facility…</option>
                {facilities.map((facility) => (
                  <option key={facility.id} value={facility.id}>
                    {facility.name} ({facility.code})
                  </option>
                ))}
              </select>
            </div>
          )}

          <label className="admin-checkbox-row" htmlFor="edit-user-active">
            <input
              id="edit-user-active"
              type="checkbox"
              disabled={isEditingSelf}
              checked={editForm.isActive}
              onChange={(event) =>
                setEditForm((current) => ({ ...current, isActive: event.target.checked }))
              }
            />
            <span>Account is active</span>
          </label>
        </div>
      </Modal>

      <Modal
        open={Boolean(resetMfaUser)}
        title="Reset TOTP MFA"
        description={
          resetMfaUser
            ? `Clear the authenticator secret for ${resetMfaUser.full_name} (@${resetMfaUser.username})? They will need to re-enroll on next sign-in.`
            : undefined
        }
        onClose={() => setResetMfaUser(null)}
        onSubmit={handleResetMfaSubmit}
        submitLabel="Reset MFA"
        submitVariant="danger"
        submitting={isResettingMfa}
      >
        {resetMfaError && (
          <div className="alert-error" role="alert">
            {resetMfaError}
          </div>
        )}
        <p className="muted">
          This action is logged in the immutable audit trail. Use it when a user loses their
          authenticator device.
        </p>
      </Modal>
    </>
  )
}
