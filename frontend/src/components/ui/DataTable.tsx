import { type ReactNode, useId } from 'react'

export interface DataTableColumn<T> {
  key: string
  header: string
  render: (row: T) => ReactNode
  className?: string
}

interface DataTableProps<T> {
  title: string
  subtitle?: string
  columns: readonly DataTableColumn<T>[]
  data: readonly T[]
  rowKey: (row: T) => string
  loading: boolean
  page: number
  totalPages: number
  totalItems: number
  pageSize?: number
  onPageChange: (nextPage: number) => void
  searchValue?: string
  onSearchChange?: (value: string) => void
  searchPlaceholder?: string
  filterSlot?: ReactNode
  onCreateNew?: () => void
  createButtonText?: string
  actions?: (row: T) => ReactNode
  emptyTitle?: string
  emptyDescription?: string
  errorMessage?: string | null
  onRetry?: () => void
}

export default function DataTable<T>({
  title,
  subtitle,
  columns,
  data,
  rowKey,
  loading,
  page,
  totalPages,
  totalItems,
  pageSize = 10,
  onPageChange,
  searchValue,
  onSearchChange,
  searchPlaceholder = 'Search records…',
  filterSlot,
  onCreateNew,
  createButtonText = 'Add new',
  actions,
  emptyTitle = 'No matching records',
  emptyDescription = 'No records match the active search or filter criteria.',
  errorMessage,
  onRetry,
}: DataTableProps<T>) {
  const searchId = useId()
  const headingId = useId()
  const safeTotalPages = Math.max(1, totalPages)
  const hasVisibleRows = totalItems > 0 && data.length > 0
  const startIndex = hasVisibleRows ? (page - 1) * pageSize + 1 : 0
  const endIndex = hasVisibleRows ? Math.min(totalItems, startIndex + data.length - 1) : 0

  return (
    <section className="panel data-table-card" aria-labelledby={headingId}>
      <div className="data-table-header">
        <div>
          <h2 id={headingId}>{title}</h2>
          {subtitle && <p className="muted data-table-subtitle">{subtitle}</p>}
        </div>
        {onCreateNew && (
          <button type="button" className="btn-primary data-table-create-btn" onClick={onCreateNew}>
            {createButtonText}
          </button>
        )}
      </div>

      {(onSearchChange || filterSlot) && (
        <div className="data-table-toolbar">
          {onSearchChange && (
            <div className="data-table-search">
              <label htmlFor={searchId} className="sr-only">
                Search {title}
              </label>
              <input
                id={searchId}
                type="search"
                className="text-input"
                value={searchValue ?? ''}
                placeholder={searchPlaceholder}
                onChange={(event) => onSearchChange(event.target.value)}
              />
            </div>
          )}
          {filterSlot && <div className="data-table-filters">{filterSlot}</div>}
        </div>
      )}

      {errorMessage && (
        <div className="alert-error data-table-error" role="alert">
          <span>{errorMessage}</span>
          {onRetry && (
            <button type="button" className="btn-secondary btn-inline" onClick={onRetry}>
              Retry
            </button>
          )}
        </div>
      )}

      {data.length === 0 ? (
        <div className="table-state-panel" aria-busy={loading}>
          {loading ? (
            <p className="table-empty-desc">Loading records…</p>
          ) : (
            <>
              <strong className="table-empty-title">{emptyTitle}</strong>
              <p className="table-empty-desc">{emptyDescription}</p>
            </>
          )}
        </div>
      ) : (
        <div className="table-scroll">
          <table className="data-table" aria-busy={loading}>
            <thead>
              <tr>
                {columns.map((column) => (
                  <th key={column.key} scope="col" className={column.className}>
                    {column.header}
                  </th>
                ))}
                {actions && (
                  <th scope="col" className="table-actions-col">
                    Actions
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={rowKey(row)}>
                  {columns.map((column) => (
                    <td key={column.key} className={column.className}>
                      {column.render(row)}
                    </td>
                  ))}
                  {actions && <td className="table-actions-cell">{actions(row)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="data-table-footer">
        <p className="data-table-summary">
          {!hasVisibleRows
            ? `Showing 0 of ${totalItems} records`
            : `Showing ${startIndex}–${endIndex} of ${totalItems} records`}
        </p>
        <div className="pagination-controls">
          <button
            type="button"
            className="btn-secondary pagination-btn"
            aria-label="Previous page"
            disabled={loading || page <= 1}
            onClick={() => onPageChange(Math.max(1, page - 1))}
          >
            Previous
          </button>
          <span className="pagination-indicator">
            Page {page} of {safeTotalPages}
          </span>
          <button
            type="button"
            className="btn-secondary pagination-btn"
            aria-label="Next page"
            disabled={loading || page >= safeTotalPages}
            onClick={() => onPageChange(Math.min(safeTotalPages, page + 1))}
          >
            Next
          </button>
        </div>
      </div>
    </section>
  )
}
