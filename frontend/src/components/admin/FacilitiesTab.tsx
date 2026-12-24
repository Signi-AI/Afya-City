import { useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useCallback, useMemo, useState } from 'react'

import {
  FACILITY_TYPE_OPTIONS,
  type FacilitiesQuery,
  type FacilityCreate,
  type FacilityResponse,
  type FacilityType,
  type FacilityUpdate,
  createFacility,
  getFacilityTypeLabel,
  listFacilities,
  updateFacility,
} from '../../api/admin'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import DataTable, { type DataTableColumn } from '../ui/DataTable'
import Modal from '../ui/Modal'
import StatusBadge from '../ui/StatusBadge'
import type { ToastVariant } from '../ui/Toast'

interface FacilitiesTabProps {
  onNotify: (variant: ToastVariant, message: string) => void
}

type FacilityChipFilter = 'all' | 'pilot' | 'non_pilot' | 'active' | 'inactive'

interface FacilityFormState {
  code: string
  name: string
  facilityType: FacilityType
  ward: string
  dhis2OrgUnitId: string
  lat: string
  lng: string
  isPilot: boolean
  isActive: boolean
}

const PAGE_LIMIT = 10
const CHIP_FILTERS: readonly { key: FacilityChipFilter; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'pilot', label: 'Pilot' },
  { key: 'non_pilot', label: 'Non-pilot' },
  { key: 'active', label: 'Active' },
  { key: 'inactive', label: 'Inactive' },
]

const EMPTY_FORM: FacilityFormState = {
  code: '',
  name: '',
  facilityType: 'health_centre',
  ward: '',
  dhis2OrgUnitId: '',
  lat: '',
  lng: '',
  isPilot: false,
  isActive: true,
}

function validateFacilityForm(form: FacilityFormState): {
  error: string | null
  lat: number | null
  lng: number | null
} {
  const code = form.code.trim()
  if (!code || /\s/.test(code)) {
    return { error: 'Facility code is required and cannot contain spaces.', lat: null, lng: null }
  }
  if (!form.name.trim()) {
    return { error: 'Facility name is required.', lat: null, lng: null }
  }
  const dhis2 = form.dhis2OrgUnitId.trim()
  if (dhis2 && /\s/.test(dhis2)) {
    return { error: 'DHIS2 org unit ID cannot contain spaces.', lat: null, lng: null }
  }

  const latRaw = form.lat.trim()
  const lngRaw = form.lng.trim()
  if ((latRaw === '') !== (lngRaw === '')) {
    return {
      error: 'Provide both latitude and longitude, or leave both blank.',
      lat: null,
      lng: null,
    }
  }
  if (latRaw === '' && lngRaw === '') {
    return { error: null, lat: null, lng: null }
  }

  const lat = Number(latRaw)
  const lng = Number(lngRaw)
  if (!Number.isFinite(lat) || lat < -90 || lat > 90) {
    return { error: 'Latitude must be a number between -90 and 90.', lat: null, lng: null }
  }
  if (!Number.isFinite(lng) || lng < -180 || lng > 180) {
    return { error: 'Longitude must be a number between -180 and 180.', lat: null, lng: null }
  }
  return { error: null, lat, lng }
}

function formatCoordinates(lat: number | null | undefined, lng: number | null | undefined): string {
  if (typeof lat !== 'number' || typeof lng !== 'number') {
    return '—'
  }
  return `${lat.toFixed(4)}, ${lng.toFixed(4)}`
}

export default function FacilitiesTab({ onNotify }: FacilitiesTabProps) {
  const queryClient = useQueryClient()

  const [page, setPage] = useState(1)
  const [searchInput, setSearchInput] = useState('')
  const [chipFilter, setChipFilter] = useState<FacilityChipFilter>('all')
  const [typeFilter, setTypeFilter] = useState<FacilityType | ''>('')

  const [modalOpen, setModalOpen] = useState(false)
  const [editingFacility, setEditingFacility] = useState<FacilityResponse | null>(null)
  const [form, setForm] = useState<FacilityFormState>(EMPTY_FORM)
  const [formError, setFormError] = useState<string | null>(null)
  const [isSaving, setIsSaving] = useState(false)

  const resetPage = useCallback(() => {
    setPage(1)
  }, [])
  const debouncedSearch = useDebouncedValue(searchInput.trim(), 300, resetPage)

  const queryParams: FacilitiesQuery = {
    page,
    limit: PAGE_LIMIT,
    sort_by: 'name',
    order: 'asc',
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
    ...(typeFilter ? { facility_type: typeFilter } : {}),
    ...(chipFilter === 'pilot' ? { is_pilot: true } : {}),
    ...(chipFilter === 'non_pilot' ? { is_pilot: false } : {}),
    ...(chipFilter === 'active' ? { is_active: true } : {}),
    ...(chipFilter === 'inactive' ? { is_active: false } : {}),
  }

  const {
    data: facilitiesData,
    error: facilitiesError,
    isPending,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ['admin-facilities', queryParams],
    queryFn: ({ signal }) => listFacilities(queryParams, signal),
    staleTime: 15_000,
  })

  const openCreateModal = () => {
    setEditingFacility(null)
    setForm(EMPTY_FORM)
    setFormError(null)
    setModalOpen(true)
  }

  const openEditModal = (facility: FacilityResponse) => {
    setEditingFacility(facility)
    setForm({
      code: facility.code,
      name: facility.name,
      facilityType: facility.facility_type,
      ward: facility.ward ?? '',
      dhis2OrgUnitId: facility.dhis2_org_unit_id ?? '',
      lat: typeof facility.lat === 'number' ? String(facility.lat) : '',
      lng: typeof facility.lng === 'number' ? String(facility.lng) : '',
      isPilot: facility.is_pilot,
      isActive: facility.is_active,
    })
    setFormError(null)
    setModalOpen(true)
  }

  const invalidateFacilityQueries = () => {
    void queryClient.invalidateQueries({ queryKey: ['admin-facilities'] })
    void queryClient.invalidateQueries({ queryKey: ['admin-facilities-lookup'] })
    void queryClient.invalidateQueries({ queryKey: ['admin-facility-detail'] })
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)
    const { error: validationError, lat, lng } = validateFacilityForm(form)
    if (validationError) {
      setFormError(validationError)
      return
    }

    setIsSaving(true)
    try {
      if (editingFacility) {
        const payload: FacilityUpdate = {
          code: form.code.trim(),
          name: form.name.trim(),
          facility_type: form.facilityType,
          ward: form.ward.trim() || null,
          dhis2_org_unit_id: form.dhis2OrgUnitId.trim() || null,
          lat,
          lng,
          is_pilot: form.isPilot,
          is_active: form.isActive,
        }
        await updateFacility(editingFacility.id, payload)
        onNotify('success', `Updated ${payload.name}.`)
      } else {
        const payload: FacilityCreate = {
          code: form.code.trim(),
          name: form.name.trim(),
          facility_type: form.facilityType,
          ward: form.ward.trim() || null,
          dhis2_org_unit_id: form.dhis2OrgUnitId.trim() || null,
          lat,
          lng,
          is_pilot: form.isPilot,
          is_active: form.isActive,
        }
        await createFacility(payload)
        onNotify('success', `Added facility ${payload.name}.`)
      }
      setModalOpen(false)
      invalidateFacilityQueries()
    } catch (error) {
      setFormError(error instanceof Error ? error.message : 'Unable to save facility.')
    } finally {
      setIsSaving(false)
    }
  }

  const columns = useMemo<readonly DataTableColumn<FacilityResponse>[]>(
    () => [
      {
        key: 'facility',
        header: 'Facility',
        render: (facility) => (
          <div className="batch-file-cell">
            <strong className="batch-file-name">{facility.name}</strong>
            <span className="batch-file-meta">
              <code>{facility.code}</code>
              {facility.dhis2_org_unit_id ? ` • DHIS2: ${facility.dhis2_org_unit_id}` : ''}
            </span>
          </div>
        ),
      },
      {
        key: 'type',
        header: 'Type',
        className: 'cell-nowrap',
        render: (facility) => getFacilityTypeLabel(facility.facility_type),
      },
      {
        key: 'ward',
        header: 'Ward',
        render: (facility) => facility.ward ?? '—',
      },
      {
        key: 'pilot',
        header: 'Pilot',
        render: (facility) => (
          <StatusBadge
            tone={facility.is_pilot ? 'info' : 'neutral'}
            label={facility.is_pilot ? 'Pilot' : 'Non-pilot'}
          />
        ),
      },
      {
        key: 'status',
        header: 'Status',
        render: (facility) => (
          <StatusBadge
            tone={facility.is_active ? 'susceptible' : 'neutral'}
            label={facility.is_active ? 'Active' : 'Inactive'}
          />
        ),
      },
      {
        key: 'coordinates',
        header: 'Coordinates',
        className: 'cell-nowrap cell-mono',
        render: (facility) => formatCoordinates(facility.lat, facility.lng),
      },
    ],
    [],
  )

  const counts = facilitiesData?.counts ?? {}
  const hasActiveFilterOrSearch =
    chipFilter !== 'all' || Boolean(typeFilter) || Boolean(debouncedSearch)

  return (
    <>
      <DataTable
        title="Mbeya Health Facilities"
        subtitle="Manage facility metadata, PostGIS coordinates, pilot membership, and active status."
        columns={columns}
        data={facilitiesData?.items ?? []}
        rowKey={(facility) => facility.id}
        loading={isPending || isFetching}
        page={facilitiesData?.page ?? page}
        totalPages={facilitiesData?.total_pages ?? 1}
        totalItems={facilitiesData?.total ?? 0}
        pageSize={facilitiesData?.limit ?? PAGE_LIMIT}
        onPageChange={setPage}
        searchValue={searchInput}
        onSearchChange={setSearchInput}
        searchPlaceholder="Search name, code, ward, or DHIS2 ID…"
        onCreateNew={openCreateModal}
        createButtonText="Add Facility"
        errorMessage={facilitiesError instanceof Error ? facilitiesError.message : null}
        onRetry={() => void refetch()}
        emptyTitle={hasActiveFilterOrSearch ? 'No matching facilities' : 'No facilities seeded'}
        emptyDescription={
          hasActiveFilterOrSearch
            ? 'Adjust the search query or filters to view other facilities.'
            : 'Add a health facility to begin assigning users and receiving lab reports.'
        }
        filterSlot={
          <div className="admin-filter-stack">
            <div className="filter-chip-strip" role="group" aria-label="Filter facilities">
              {CHIP_FILTERS.map((option) => {
                const isActive = chipFilter === option.key
                return (
                  <button
                    key={option.key}
                    type="button"
                    aria-pressed={isActive}
                    className={isActive ? 'filter-chip filter-chip-active' : 'filter-chip'}
                    onClick={() => {
                      setChipFilter(option.key)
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
                <label htmlFor="facilities-type-filter" className="sr-only">
                  Filter by facility type
                </label>
                <select
                  id="facilities-type-filter"
                  className="text-input"
                  value={typeFilter}
                  onChange={(event) => {
                    setTypeFilter(event.target.value as FacilityType | '')
                    setPage(1)
                  }}
                >
                  <option value="">All facility types</option>
                  {FACILITY_TYPE_OPTIONS.map((option) => (
                    <option key={option.key} value={option.key}>
                      {option.label} ({counts[option.key] ?? 0})
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        }
        actions={(facility) => (
          <div className="row-action-group">
            <button
              type="button"
              className="btn-secondary btn-inline btn-sm"
              onClick={() => openEditModal(facility)}
            >
              Edit
            </button>
          </div>
        )}
      />

      <Modal
        open={modalOpen}
        title={editingFacility ? 'Edit Facility' : 'Add Facility'}
        description={
          editingFacility
            ? `Updating ${editingFacility.code} — ${editingFacility.name}`
            : 'Register a Mbeya health facility with optional PostGIS coordinates.'
        }
        onClose={() => setModalOpen(false)}
        onSubmit={handleSubmit}
        submitLabel={editingFacility ? 'Save Changes' : 'Add Facility'}
        submitting={isSaving}
      >
        <div className="form-stack">
          {formError && (
            <div className="alert-error" role="alert">
              {formError}
            </div>
          )}

          <div className="admin-form-grid">
            <div className="form-field">
              <label htmlFor="facility-code">Facility code</label>
              <input
                id="facility-code"
                className="text-input"
                type="text"
                value={form.code}
                onChange={(event) =>
                  setForm((current) => ({ ...current, code: event.target.value }))
                }
              />
            </div>

            <div className="form-field">
              <label htmlFor="facility-type">Facility type</label>
              <select
                id="facility-type"
                className="text-input"
                value={form.facilityType}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    facilityType: event.target.value as FacilityType,
                  }))
                }
              >
                {FACILITY_TYPE_OPTIONS.map((option) => (
                  <option key={option.key} value={option.key}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="form-field">
            <label htmlFor="facility-name">Facility name</label>
            <input
              id="facility-name"
              className="text-input"
              type="text"
              value={form.name}
              onChange={(event) =>
                setForm((current) => ({ ...current, name: event.target.value }))
              }
            />
          </div>

          <div className="admin-form-grid">
            <div className="form-field">
              <label htmlFor="facility-ward">Ward (optional)</label>
              <input
                id="facility-ward"
                className="text-input"
                type="text"
                value={form.ward}
                onChange={(event) =>
                  setForm((current) => ({ ...current, ward: event.target.value }))
                }
              />
            </div>

            <div className="form-field">
              <label htmlFor="facility-dhis2">DHIS2 org unit ID (optional)</label>
              <input
                id="facility-dhis2"
                className="text-input"
                type="text"
                value={form.dhis2OrgUnitId}
                onChange={(event) =>
                  setForm((current) => ({ ...current, dhis2OrgUnitId: event.target.value }))
                }
              />
            </div>
          </div>

          <div className="admin-form-grid">
            <div className="form-field">
              <label htmlFor="facility-lat">Latitude (optional)</label>
              <input
                id="facility-lat"
                className="text-input"
                type="number"
                step="any"
                placeholder="-8.9094"
                value={form.lat}
                onChange={(event) =>
                  setForm((current) => ({ ...current, lat: event.target.value }))
                }
              />
            </div>

            <div className="form-field">
              <label htmlFor="facility-lng">Longitude (optional)</label>
              <input
                id="facility-lng"
                className="text-input"
                type="number"
                step="any"
                placeholder="33.4608"
                value={form.lng}
                onChange={(event) =>
                  setForm((current) => ({ ...current, lng: event.target.value }))
                }
              />
            </div>
          </div>

          <div className="admin-checkbox-group">
            <label className="admin-checkbox-row" htmlFor="facility-is-pilot">
              <input
                id="facility-is-pilot"
                type="checkbox"
                checked={form.isPilot}
                onChange={(event) =>
                  setForm((current) => ({ ...current, isPilot: event.target.checked }))
                }
              />
              <span>Pilot facility</span>
            </label>

            <label className="admin-checkbox-row" htmlFor="facility-is-active">
              <input
                id="facility-is-active"
                type="checkbox"
                checked={form.isActive}
                onChange={(event) =>
                  setForm((current) => ({ ...current, isActive: event.target.checked }))
                }
              />
              <span>Active facility</span>
            </label>
          </div>
        </div>
      </Modal>
    </>
  )
}
