import { useQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'

import {
  AUDIT_ACTION_OPTIONS,
  type AuditLogResponse,
  type AuditLogsQuery,
  type FacilityResponse,
  listAuditLogs,
} from '../../api/admin'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import DataTable, { type DataTableColumn } from '../ui/DataTable'
import Modal from '../ui/Modal'

interface AuditLogsTabProps {
  facilities: readonly FacilityResponse[]
  facilityNameById: ReadonlyMap<string, string>
}

const PAGE_LIMIT = 10

function formatTimestamp(isoTimestamp: string): string {
  const parsed = new Date(isoTimestamp)
  if (Number.isNaN(parsed.getTime())) {
    return isoTimestamp
  }
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(parsed)
}

function formatResourceLabel(resourceType: string): string {
  if (resourceType === 'all') {
    return 'All'
  }
  return resourceType.replace(/_/g, ' ')
}

export default function AuditLogsTab({ facilities, facilityNameById }: AuditLogsTabProps) {
  const [page, setPage] = useState(1)
  const [searchInput, setSearchInput] = useState('')
  const [resourceFilter, setResourceFilter] = useState('all')
  const [actionFilter, setActionFilter] = useState('')
  const [facilityFilter, setFacilityFilter] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [inspectingEntry, setInspectingEntry] = useState<AuditLogResponse | null>(null)

  const resetPage = useCallback(() => {
    setPage(1)
  }, [])
  const debouncedSearch = useDebouncedValue(searchInput.trim(), 300, resetPage)
  const dateRangeInvalid = Boolean(dateFrom && dateTo && dateFrom > dateTo)

  const queryParams: AuditLogsQuery = {
    page,
    limit: PAGE_LIMIT,
    sort_by: 'created_at',
    order: 'desc',
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
    ...(resourceFilter !== 'all' ? { resource_type: resourceFilter } : {}),
    ...(actionFilter ? { action: actionFilter } : {}),
    ...(facilityFilter ? { facility_id: facilityFilter } : {}),
    ...(dateFrom && !dateRangeInvalid ? { date_from: `${dateFrom}T00:00:00Z` } : {}),
    ...(dateTo && !dateRangeInvalid ? { date_to: `${dateTo}T23:59:59Z` } : {}),
  }

  const {
    data: logsData,
    error: logsError,
    isPending,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ['admin-audit-logs', queryParams],
    queryFn: ({ signal }) => listAuditLogs(queryParams, signal),
    enabled: !dateRangeInvalid,
    staleTime: 10_000,
  })

  const counts = logsData?.counts
  const resourceKeys = useMemo(() => {
    const dynamicKeys = Object.keys(counts ?? {})
      .filter((key) => key !== 'all')
      .sort()
    const keys = ['all', ...dynamicKeys]
    if (resourceFilter !== 'all' && !keys.includes(resourceFilter)) {
      keys.push(resourceFilter)
    }
    return keys
  }, [counts, resourceFilter])

  const columns = useMemo<readonly DataTableColumn<AuditLogResponse>[]>(
    () => [
      {
        key: 'created_at',
        header: 'Timestamp',
        className: 'cell-nowrap',
        render: (entry) => formatTimestamp(entry.created_at),
      },
      {
        key: 'action',
        header: 'Action',
        render: (entry) => <code>{entry.action}</code>,
      },
      {
        key: 'resource',
        header: 'Resource',
        render: (entry) => (
          <div className="batch-file-cell">
            <strong className="batch-file-name">{formatResourceLabel(entry.resource_type)}</strong>
            {entry.resource_id && (
              <span className="batch-file-meta">
                <code>{entry.resource_id}</code>
              </span>
            )}
          </div>
        ),
      },
      {
        key: 'facility',
        header: 'Facility',
        render: (entry) =>
          entry.facility_id
            ? (facilityNameById.get(entry.facility_id) ?? 'Facility record')
            : '—',
      },
      {
        key: 'ip',
        header: 'IP Address',
        className: 'cell-nowrap cell-mono',
        render: (entry) => entry.ip_address ?? '—',
      },
      {
        key: 'metadata',
        header: 'Metadata',
        render: (entry) =>
          entry.metadata_json ? (
            <button
              type="button"
              className="btn-secondary btn-inline btn-sm"
              onClick={() => setInspectingEntry(entry)}
            >
              Inspect
            </button>
          ) : (
            '—'
          ),
      },
    ],
    [facilityNameById],
  )

  const hasFilters =
    resourceFilter !== 'all' ||
    Boolean(actionFilter) ||
    Boolean(facilityFilter) ||
    Boolean(dateFrom) ||
    Boolean(dateTo) ||
    Boolean(debouncedSearch)

  const clearFilters = () => {
    setSearchInput('')
    setResourceFilter('all')
    setActionFilter('')
    setFacilityFilter('')
    setDateFrom('')
    setDateTo('')
    setPage(1)
  }

  return (
    <>
      <DataTable
        title="Immutable Audit Logs"
        subtitle="Read-only record of authentication, user, facility, backup approver, and upload events."
        columns={columns}
        data={dateRangeInvalid ? [] : (logsData?.items ?? [])}
        rowKey={(entry) => entry.id}
        loading={!dateRangeInvalid && (isPending || isFetching)}
        page={logsData?.page ?? page}
        totalPages={dateRangeInvalid ? 1 : (logsData?.total_pages ?? 1)}
        totalItems={dateRangeInvalid ? 0 : (logsData?.total ?? 0)}
        pageSize={logsData?.limit ?? PAGE_LIMIT}
        onPageChange={setPage}
        searchValue={searchInput}
        onSearchChange={setSearchInput}
        searchPlaceholder="Search action, resource, ID, or IP…"
        errorMessage={
          dateRangeInvalid
            ? 'Start date cannot be after end date.'
            : logsError instanceof Error
              ? logsError.message
              : null
        }
        onRetry={dateRangeInvalid ? undefined : () => void refetch()}
        emptyTitle={hasFilters ? 'No matching audit events' : 'No audit events recorded'}
        emptyDescription={
          hasFilters
            ? 'Adjust your filters or date range to inspect other audit events.'
            : 'Security and workflow events will appear here automatically.'
        }
        filterSlot={
          <div className="admin-filter-stack">
            <div
              className="filter-chip-strip"
              role="group"
              aria-label="Filter audit logs by resource type"
            >
              {resourceKeys.map((key) => {
                const isActive = resourceFilter === key
                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={isActive}
                    className={isActive ? 'filter-chip filter-chip-active' : 'filter-chip'}
                    onClick={() => {
                      setResourceFilter(key)
                      setPage(1)
                    }}
                  >
                    <span className="filter-chip-label">{formatResourceLabel(key)}</span>
                    <span className="filter-chip-count">{counts?.[key] ?? 0}</span>
                  </button>
                )
              })}
            </div>

            <div className="admin-filter-row audit-filter-grid">
              <div className="form-field">
                <label htmlFor="audit-action-filter" className="sr-only">
                  Filter by action
                </label>
                <select
                  id="audit-action-filter"
                  className="text-input"
                  value={actionFilter}
                  onChange={(event) => {
                    setActionFilter(event.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">All actions</option>
                  {AUDIT_ACTION_OPTIONS.map((action) => (
                    <option key={action} value={action}>
                      {action}
                    </option>
                  ))}
                </select>
              </div>

              <div className="form-field">
                <label htmlFor="audit-facility-filter" className="sr-only">
                  Filter by facility
                </label>
                <select
                  id="audit-facility-filter"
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

              <div className="form-field">
                <label htmlFor="audit-date-from" className="sr-only">
                  From date
                </label>
                <input
                  id="audit-date-from"
                  type="date"
                  className="text-input"
                  aria-label="From date"
                  value={dateFrom}
                  onChange={(event) => {
                    setDateFrom(event.target.value)
                    setPage(1)
                  }}
                />
              </div>

              <div className="form-field">
                <label htmlFor="audit-date-to" className="sr-only">
                  To date
                </label>
                <input
                  id="audit-date-to"
                  type="date"
                  className="text-input"
                  aria-label="To date"
                  value={dateTo}
                  onChange={(event) => {
                    setDateTo(event.target.value)
                    setPage(1)
                  }}
                />
              </div>

              {hasFilters && (
                <button
                  type="button"
                  className="btn-secondary btn-inline"
                  onClick={clearFilters}
                >
                  Clear filters
                </button>
              )}
            </div>
          </div>
        }
      />

      <Modal
        open={Boolean(inspectingEntry)}
        title="Audit Event Metadata"
        description={
          inspectingEntry
            ? `${inspectingEntry.action} • ${formatTimestamp(inspectingEntry.created_at)}`
            : undefined
        }
        onClose={() => setInspectingEntry(null)}
      >
        {inspectingEntry && (
          <div className="form-stack">
            <dl className="audit-detail-grid">
              <div>
                <dt>Resource</dt>
                <dd>
                  <code>{inspectingEntry.resource_type}</code>
                  {inspectingEntry.resource_id ? ` (${inspectingEntry.resource_id})` : ''}
                </dd>
              </div>
              <div>
                <dt>Actor User ID</dt>
                <dd>
                  <code>{inspectingEntry.actor_user_id ?? 'system'}</code>
                </dd>
              </div>
              <div>
                <dt>IP Address</dt>
                <dd>
                  <code>{inspectingEntry.ip_address ?? '—'}</code>
                </dd>
              </div>
            </dl>
            <pre className="metadata-pre">
              {JSON.stringify(inspectingEntry.metadata_json, null, 2)}
            </pre>
          </div>
        )}
      </Modal>
    </>
  )
}
