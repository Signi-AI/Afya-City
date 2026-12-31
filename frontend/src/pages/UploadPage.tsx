import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useCallback, useEffect, useRef, useState } from 'react'

import {
  ACTIVE_BATCH_POLL_INTERVAL_MS,
  ACTIVE_REPORT_TYPE,
  type BatchStatus,
  type ChunkedUploadProgress,
  UploadAbortedError,
  type UploadBatchDetailResponse,
  type UploadBatchResponse,
  type UploadBatchesQuery,
  type UploadState,
  abortUpload,
  formatByteSize,
  formatErrorCodeLabel,
  formatParserLabel,
  isBatchActivelyProcessing,
  isBatchReprocessable,
  isWebCryptoSha256Available,
  listUploadBatches,
  reprocessUploadBatch,
  uploadFileInChunks,
  validateSelectedUploadFile,
} from '../api/uploads'
import DataTable, { type DataTableColumn } from '../components/ui/DataTable'
import FileUploadDropzone from '../components/ui/FileUploadDropzone'
import PageHeader from '../components/ui/PageHeader'
import StatusBadge, { type StatusTone } from '../components/ui/StatusBadge'
import Toast, { type ToastMessage } from '../components/ui/Toast'
import BatchPrivacySummaryModal from '../components/uploads/BatchPrivacySummaryModal'
import { useAuth } from '../context/authState'
import { useDebouncedValue } from '../hooks/useDebouncedValue'

type BatchFilterKey =
  | 'all'
  | 'uploading'
  | 'aborted'
  | 'failed'
  | 'uploaded'
  | 'parsing'
  | 'scrubbed'
  | 'extracting'
  | 'needs_review'
  | 'approved'
  | 'rejected'

interface FilterOption {
  key: BatchFilterKey
  label: string
  alwaysVisible?: boolean
}

const UPLOAD_STATE_FILTERS = new Set<UploadState>(['uploading', 'aborted', 'failed'])
const BATCH_PAGE_LIMIT = 10

const FILTER_OPTIONS: readonly FilterOption[] = [
  { key: 'all', label: 'All', alwaysVisible: true },
  { key: 'uploaded', label: 'Uploaded', alwaysVisible: true },
  { key: 'parsing', label: 'Parsing', alwaysVisible: true },
  { key: 'scrubbed', label: 'Scrubbed', alwaysVisible: true },
  { key: 'needs_review', label: 'Needs Review', alwaysVisible: true },
  { key: 'approved', label: 'Approved', alwaysVisible: true },
  { key: 'rejected', label: 'Rejected', alwaysVisible: true },
  { key: 'uploading', label: 'Uploading', alwaysVisible: true },
  { key: 'aborted', label: 'Aborted', alwaysVisible: true },
  { key: 'failed', label: 'Failed', alwaysVisible: true },
  { key: 'extracting', label: 'Extracting' },
]

function getUploadBatchBadge(
  batch: Pick<UploadBatchResponse, 'upload_state' | 'status'>,
): { tone: StatusTone; label: string } {
  // upload_batches.status initializes to "uploaded" even while upload_state is not completed.
  if (batch.upload_state !== 'completed') {
    switch (batch.upload_state) {
      case 'uploading':
        return { tone: 'intermediate', label: 'Uploading' }
      case 'aborted':
        return { tone: 'resistant', label: 'Aborted' }
      case 'failed':
        return { tone: 'resistant', label: 'Failed' }
    }
  }

  switch (batch.status) {
    case 'uploaded':
      return { tone: 'susceptible', label: 'Uploaded' }
    case 'parsing':
      return { tone: 'info', label: 'Parsing' }
    case 'scrubbed':
      return { tone: 'info', label: 'Scrubbed' }
    case 'extracting':
      return { tone: 'info', label: 'Extracting' }
    case 'needs_review':
      return { tone: 'intermediate', label: 'Needs Review' }
    case 'approved':
      return { tone: 'susceptible', label: 'Approved' }
    case 'rejected':
      return { tone: 'resistant', label: 'Rejected' }
  }
}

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

function getProgressHeadline(progress: ChunkedUploadProgress): string {
  switch (progress.phase) {
    case 'hashing':
      return 'Calculating file SHA-256 checksum…'
    case 'initializing':
      return 'Initializing encrypted upload session…'
    case 'uploading':
      return `Chunk ${progress.currentChunk} of ${progress.totalChunks}`
    case 'finalizing':
      return 'Finalizing and verifying encrypted file…'
  }
}

const BATCH_COLUMNS: readonly DataTableColumn<UploadBatchResponse>[] = [
  {
    key: 'file',
    header: 'Report File',
    render: (batch) => (
      <div className="batch-file-cell">
        <strong className="batch-file-name">{batch.original_filename}</strong>
        <span className="batch-file-meta">
          {formatByteSize(batch.file_size_bytes)} • <code>{batch.report_type}</code>
        </span>
      </div>
    ),
  },
  {
    key: 'status',
    header: 'Status',
    render: (batch) => {
      const badge = getUploadBatchBadge(batch)
      const summary = batch.scrub_summary
      const redactionCount = summary?.total_redactions ?? 0
      return (
        <div className="cell-stack">
          <StatusBadge tone={badge.tone} label={badge.label} />
          {batch.upload_state === 'failed' ? (
            summary?.error_code ? (
              <span className="batch-summary-hint batch-summary-hint-error">
                {formatErrorCodeLabel(summary.error_code)}
              </span>
            ) : null
          ) : summary?.parser_used ? (
            <span className="batch-summary-hint">
              {formatParserLabel(summary.parser_used)} • {redactionCount}{' '}
              {redactionCount === 1 ? 'redaction' : 'redactions'}
            </span>
          ) : null}
        </div>
      )
    },
  },
  {
    key: 'reporting_week_start',
    header: 'Reporting Week',
    className: 'cell-nowrap cell-mono',
    render: (batch) => batch.reporting_week_start ?? '—',
  },
  {
    key: 'chunks',
    header: 'Chunks',
    className: 'cell-nowrap cell-mono',
    render: (batch) => `${batch.received_chunks}/${batch.total_chunks}`,
  },
  {
    key: 'created_at',
    header: 'Uploaded',
    className: 'cell-nowrap',
    render: (batch) => formatTimestamp(batch.created_at),
  },
]

export default function UploadPage() {
  const queryClient = useQueryClient()
  const { user } = useAuth()
  const cryptoSupported = isWebCryptoSha256Available()

  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [reportingWeekStart, setReportingWeekStart] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [isUploading, setIsUploading] = useState(false)
  const [isAborting, setIsAborting] = useState(false)
  const [progress, setProgress] = useState<ChunkedUploadProgress | null>(null)
  const [toast, setToast] = useState<ToastMessage | null>(null)
  const [selectedBatch, setSelectedBatch] = useState<{ id: string; filename: string } | null>(null)
  const [retryingBatchId, setRetryingBatchId] = useState<string | null>(null)

  const [page, setPage] = useState(1)
  const [searchInput, setSearchInput] = useState('')
  const [activeFilter, setActiveFilter] = useState<BatchFilterKey>('all')
  const handleDebouncedSearchChange = useCallback(() => {
    setPage(1)
  }, [])
  const debouncedSearch = useDebouncedValue(searchInput.trim(), 300, handleDebouncedSearchChange)

  const abortControllerRef = useRef<AbortController | null>(null)
  const activeBatchIdRef = useRef<string | null>(null)
  const abortRequestedRef = useRef(false)
  const mountedRef = useRef(true)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      abortControllerRef.current?.abort()
    }
  }, [])

  const showToast = useCallback((variant: ToastMessage['variant'], message: string) => {
    setToast({ id: Date.now(), variant, message })
  }, [])

  const dismissToast = useCallback(() => {
    setToast(null)
  }, [])

  const batchesQueryParams: UploadBatchesQuery = {
    page,
    limit: BATCH_PAGE_LIMIT,
    sort_by: 'created_at',
    order: 'desc',
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
    ...(activeFilter !== 'all'
      ? UPLOAD_STATE_FILTERS.has(activeFilter as UploadState)
        ? { upload_state: activeFilter as UploadState }
        : { status: activeFilter as BatchStatus }
      : {}),
  }

  const {
    data: batchesData,
    error: batchesError,
    isPending: isBatchesPending,
    isFetching: isBatchesFetching,
    refetch: refetchBatches,
  } = useQuery({
    queryKey: ['upload-batches', batchesQueryParams],
    queryFn: ({ signal }) => listUploadBatches(batchesQueryParams, signal),
    staleTime: 15_000,
    refetchInterval: (query) => {
      const items = query.state.data?.items
      if (!items || !items.some(isBatchActivelyProcessing)) {
        return false
      }
      return ACTIVE_BATCH_POLL_INTERVAL_MS
    },
  })

  const canRetryBatch = useCallback(
    (batch: Pick<UploadBatchResponse, 'upload_state' | 'status' | 'facility_id'>) => {
      if (!isBatchReprocessable(batch)) {
        return false
      }
      if (!user || (user.role_key !== 'lab_tech' && user.role_key !== 'lab_supervisor')) {
        return false
      }
      return user.facility_id === batch.facility_id
    },
    [user],
  )

  const reprocessMutation = useMutation({
    mutationFn: (batchId: string) => reprocessUploadBatch(batchId),
    onMutate: (batchId) => {
      setRetryingBatchId(batchId)
    },
    onSuccess: (updatedBatch, batchId) => {
      showToast(
        'success',
        'Batch queued for reprocessing. Live status updates will refresh automatically.',
      )
      queryClient.setQueryData<UploadBatchDetailResponse>(
        ['upload-batch-detail', batchId],
        (previous) =>
          previous
            ? {
                ...previous,
                ...updatedBatch,
                scrub_report_json: null,
              }
            : undefined,
      )
      void queryClient.invalidateQueries({ queryKey: ['upload-batches'] })
      void queryClient.invalidateQueries({ queryKey: ['upload-batch-detail', batchId] })
    },
    onError: (error) => {
      showToast(
        'error',
        error instanceof Error ? error.message : 'Unable to retry batch processing.',
      )
    },
    onSettled: () => {
      setRetryingBatchId(null)
    },
  })

  const handleRetryBatch = useCallback(
    (batchId: string) => {
      if (retryingBatchId !== null) {
        return
      }
      reprocessMutation.mutate(batchId)
    },
    [retryingBatchId, reprocessMutation],
  )

  const handleFileSelect = (file: File) => {
    if (isUploading) {
      return
    }
    setFormError(null)
    const validationError = validateSelectedUploadFile(file)
    if (validationError) {
      setSelectedFile(null)
      setFormError(validationError)
      return
    }
    setSelectedFile(file)
  }

  const handleFileClear = () => {
    if (isUploading) {
      return
    }
    setSelectedFile(null)
    setFormError(null)
  }

  const handleSearchChange = (value: string) => {
    setSearchInput(value)
  }

  const handleFilterChange = (nextFilter: BatchFilterKey) => {
    setActiveFilter(nextFilter)
    setPage(1)
  }

  const handleCancelUpload = () => {
    if (!isUploading || isAborting || progress?.phase === 'finalizing' || abortRequestedRef.current) {
      return
    }
    abortRequestedRef.current = true
    setIsAborting(true)
    abortControllerRef.current?.abort()
  }

  const handleUploadSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (isUploading) {
      return
    }
    setFormError(null)

    if (!cryptoSupported) {
      setFormError(
        'Secure browser hashing (Web Crypto SHA-256) is unavailable. Open AfyaCity AI over HTTPS to upload reports.',
      )
      return
    }
    if (!selectedFile) {
      setFormError('Select a report file or capture a lab slip photo before uploading.')
      return
    }
    const validationError = validateSelectedUploadFile(selectedFile)
    if (validationError) {
      setFormError(validationError)
      return
    }

    const controller = new AbortController()
    abortControllerRef.current = controller
    activeBatchIdRef.current = null
    abortRequestedRef.current = false
    setIsUploading(true)
    setIsAborting(false)
    setProgress({
      phase: 'hashing',
      batchId: null,
      currentChunk: 0,
      uploadedChunks: 0,
      totalChunks: 0,
      percent: 0,
      retryNotice: null,
    })

    try {
      await uploadFileInChunks({
        file: selectedFile,
        reportingWeekStart: reportingWeekStart || null,
        signal: controller.signal,
        onBatchCreated: (batch) => {
          activeBatchIdRef.current = batch.batch_id
        },
        onProgress: (nextProgress) => {
          if (mountedRef.current) {
            setProgress(nextProgress)
          }
        },
      })

      if (!mountedRef.current) {
        return
      }
      setSelectedFile(null)
      setReportingWeekStart('')
      setProgress(null)
      showToast('success', 'Report uploaded and queued for processing.')
      void queryClient.invalidateQueries({ queryKey: ['upload-batches'] })
    } catch (error) {
      const wasAborted = abortRequestedRef.current || error instanceof UploadAbortedError
      const batchIdToAbort = activeBatchIdRef.current

      if (wasAborted) {
        let abortNotice = 'Upload cancelled.'
        if (batchIdToAbort) {
          try {
            await abortUpload(batchIdToAbort)
          } catch (abortError) {
            abortNotice =
              abortError instanceof Error
                ? `Upload stopped locally, but server cancel failed: ${abortError.message}`
                : 'Upload stopped locally, but server cancel failed.'
          }
        }
        if (mountedRef.current) {
          setProgress(null)
          showToast(abortNotice === 'Upload cancelled.' ? 'info' : 'warning', abortNotice)
          void queryClient.invalidateQueries({ queryKey: ['upload-batches'] })
        }
      } else if (mountedRef.current) {
        const message =
          error instanceof Error ? error.message : 'Unable to upload report. Please try again.'
        setFormError(message)
        setProgress(null)
        void queryClient.invalidateQueries({ queryKey: ['upload-batches'] })
      }
    } finally {
      abortControllerRef.current = null
      activeBatchIdRef.current = null
      abortRequestedRef.current = false
      if (mountedRef.current) {
        setIsUploading(false)
        setIsAborting(false)
      }
    }
  }

  const counts = batchesData?.counts ?? {}
  const visibleFilterOptions = FILTER_OPTIONS.filter(
    (option) =>
      option.alwaysVisible || activeFilter === option.key || (counts[option.key] ?? 0) > 0,
  )
  const hasActiveFilterOrSearch = activeFilter !== 'all' || debouncedSearch.length > 0
  const hasActiveProcessingBatches = Boolean(batchesData?.items.some(isBatchActivelyProcessing))

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="WEEKLY SUBMISSION"
        title="Upload Report"
        subtitle="Encrypted, chunked facility uploads for CSV, Excel, Word, PDF, PNG, and JPEG lab reports."
      />

      {!cryptoSupported && (
        <div className="alert-warning" role="alert">
          <strong>HTTPS required for file verification:</strong> This browser context does not
          expose <code>crypto.subtle</code> for SHA-256 checksums. Reload AfyaCity AI over HTTPS (or
          localhost) to upload files.
        </div>
      )}

      <section className="panel upload-form-card" aria-labelledby="upload-form-heading">
        <div className="panel-header">
          <div className="panel-title-group">
            <h2 id="upload-form-heading">New Weekly Submission</h2>
            <StatusBadge tone="info" label={`AMR Culture (${ACTIVE_REPORT_TYPE})`} />
          </div>
        </div>
        <p className="muted">
          Files upload sequentially in verified chunks with automatic retries over slow mobile
          connections and are encrypted at rest on the server.
        </p>

        {formError && (
          <div className="alert-error" role="alert">
            {formError}
          </div>
        )}

        <form className="form-stack" onSubmit={handleUploadSubmit} noValidate>
          <FileUploadDropzone
            selectedFile={selectedFile}
            disabled={isUploading}
            onFileSelect={handleFileSelect}
            onFileClear={handleFileClear}
          />

          <div className="upload-meta-grid">
            <div className="form-field">
              <label htmlFor="reporting-week-start">Reporting week start (optional)</label>
              <input
                id="reporting-week-start"
                name="reporting_week_start"
                type="date"
                className="text-input"
                value={reportingWeekStart}
                onChange={(event) => setReportingWeekStart(event.target.value)}
                disabled={isUploading}
              />
            </div>

            <div className="form-field">
              <span className="field-label-static">Report type</span>
              <div className="readonly-field-box">
                <span>AMR Culture</span>
                <code>{ACTIVE_REPORT_TYPE}</code>
              </div>
            </div>
          </div>

          {isUploading && progress && (
            <div className="upload-progress-panel" aria-live="polite">
              <div className="upload-progress-header">
                <span className="upload-progress-label">{getProgressHeadline(progress)}</span>
                <span className="upload-progress-percent">{progress.percent}%</span>
              </div>
              <div
                className="progress-track"
                role="progressbar"
                aria-label="Upload progress"
                aria-valuenow={progress.percent}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <div className="progress-fill" style={{ width: `${progress.percent}%` }} />
              </div>

              {progress.retryNotice && (
                <p className="upload-retry-notice" role="status">
                  {progress.retryNotice}
                </p>
              )}

              <button
                type="button"
                className="btn-danger-outline"
                disabled={isAborting || progress.phase === 'finalizing'}
                onClick={handleCancelUpload}
              >
                {isAborting
                  ? 'Cancelling upload…'
                  : progress.phase === 'finalizing'
                    ? 'Finalizing upload…'
                    : 'Cancel upload'}
              </button>
            </div>
          )}

          <div className="upload-submit-row">
            <button
              type="submit"
              className="btn-primary upload-submit-btn"
              disabled={isUploading || !selectedFile || !cryptoSupported}
            >
              {isUploading ? 'Uploading…' : 'Upload Report'}
            </button>
          </div>
        </form>
      </section>

      <DataTable
        title="Recent Facility Uploads"
        subtitle={
          hasActiveProcessingBatches
            ? 'Auto-updating every 5 seconds while uploaded reports are parsing and scrubbing.'
            : 'Track chunked submissions and processing status for your facility.'
        }
        columns={BATCH_COLUMNS}
        data={batchesData?.items ?? []}
        rowKey={(batch) => batch.id}
        loading={isBatchesPending || (isBatchesFetching && !batchesData)}
        page={batchesData?.page ?? page}
        totalPages={batchesData?.total_pages ?? 1}
        totalItems={batchesData?.total ?? 0}
        pageSize={batchesData?.limit ?? BATCH_PAGE_LIMIT}
        onPageChange={setPage}
        searchValue={searchInput}
        onSearchChange={handleSearchChange}
        searchPlaceholder="Search by filename or MIME type…"
        errorMessage={batchesError instanceof Error ? batchesError.message : null}
        onRetry={() => void refetchBatches()}
        emptyTitle={hasActiveFilterOrSearch ? 'No matching uploads' : 'No uploads yet'}
        emptyDescription={
          hasActiveFilterOrSearch
            ? 'Adjust your status filter or search query to view other facility uploads.'
            : 'Uploaded weekly lab reports will appear here once submitted.'
        }
        actions={(batch) => {
          const isRowRetrying = retryingBatchId === batch.id
          return (
            <div className="row-action-group">
              <button
                type="button"
                className="btn-secondary btn-inline btn-sm"
                onClick={() =>
                  setSelectedBatch({ id: batch.id, filename: batch.original_filename })
                }
              >
                Privacy Summary
              </button>
              {canRetryBatch(batch) && (
                <button
                  type="button"
                  className="btn-primary btn-inline btn-sm"
                  disabled={retryingBatchId !== null}
                  onClick={() => handleRetryBatch(batch.id)}
                >
                  {isRowRetrying ? 'Retrying…' : 'Retry Processing'}
                </button>
              )}
            </div>
          )
        }}
        filterSlot={
          <div className="filter-chip-strip" role="group" aria-label="Filter uploads by status">
            {visibleFilterOptions.map((option) => {
              const count = counts[option.key] ?? 0
              const isActive = activeFilter === option.key
              return (
                <button
                  key={option.key}
                  type="button"
                  aria-pressed={isActive}
                  className={isActive ? 'filter-chip filter-chip-active' : 'filter-chip'}
                  onClick={() => handleFilterChange(option.key)}
                >
                  <span>{option.label}</span>
                  <span className="filter-chip-count">{count}</span>
                </button>
              )
            })}
          </div>
        }
      />

      <BatchPrivacySummaryModal
        batchId={selectedBatch?.id ?? null}
        fallbackFilename={selectedBatch?.filename ?? null}
        canRetryBatch={canRetryBatch}
        isRetrying={selectedBatch !== null && retryingBatchId === selectedBatch.id}
        disableRetry={retryingBatchId !== null}
        onRetry={handleRetryBatch}
        onClose={() => setSelectedBatch(null)}
        formatTimestamp={formatTimestamp}
        getBatchBadge={getUploadBatchBadge}
      />

      <Toast toast={toast} onDismiss={dismissToast} />
    </div>
  )
}
