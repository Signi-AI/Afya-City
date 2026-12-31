import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'

import {
  ACTIVE_BATCH_POLL_INTERVAL_MS,
  type BatchStatus,
  type ScrubRedactionCounts,
  type UploadBatchDetailResponse,
  type UploadBatchResponse,
  type UploadState,
  formatByteSize,
  formatOcrEngineLabel,
  formatParserLabel,
  getUploadBatchDetail,
  isBatchActivelyProcessing,
} from '../../api/uploads'
import Modal from '../ui/Modal'
import StatusBadge, { type StatusTone } from '../ui/StatusBadge'

interface BatchPrivacySummaryModalProps {
  batchId: string | null
  fallbackFilename?: string | null
  canRetryBatch: (
    batch: Pick<UploadBatchResponse, 'upload_state' | 'status' | 'facility_id'>,
  ) => boolean
  isRetrying: boolean
  disableRetry?: boolean
  onRetry: (batchId: string) => void
  onClose: () => void
  formatTimestamp: (isoTimestamp: string) => string
  getBatchBadge: (batch: Pick<UploadBatchResponse, 'upload_state' | 'status'>) => {
    tone: StatusTone
    label: string
  }
}

const REDACTION_CATEGORIES: ReadonlyArray<{
  key: keyof ScrubRedactionCounts
  label: string
}> = [
  { key: 'person', label: 'Person' },
  { key: 'phone', label: 'Phone' },
  { key: 'lab_number', label: 'Lab Number' },
  { key: 'email', label: 'Email' },
  { key: 'id_number', label: 'ID Number' },
  { key: 'address', label: 'Address' },
]

function getPendingSummaryMessage(detail: UploadBatchDetailResponse): string {
  if (detail.upload_state === 'uploading') {
    return 'Upload is still in progress. Processing starts once all chunks finish uploading.'
  }
  if (detail.upload_state === 'aborted') {
    return 'This upload was cancelled before processing started.'
  }
  if (detail.status === 'parsing') {
    return 'Server is currently parsing, running local OCR if needed, and scrubbing patient identifiers. This summary updates automatically.'
  }
  return 'Queued for server-side parsing and PII scrubbing. This summary updates automatically.'
}

export default function BatchPrivacySummaryModal({
  batchId,
  fallbackFilename,
  canRetryBatch,
  isRetrying,
  disableRetry = false,
  onRetry,
  onClose,
  formatTimestamp,
  getBatchBadge,
}: BatchPrivacySummaryModalProps) {
  const queryClient = useQueryClient()
  const previousStatusRef = useRef<{
    id: string
    uploadState: UploadState
    status: BatchStatus
  } | null>(null)

  const {
    data: detail,
    error,
    isPending,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ['upload-batch-detail', batchId],
    queryFn: ({ signal }) => getUploadBatchDetail(batchId as string, signal),
    enabled: Boolean(batchId),
    refetchInterval: (query) => {
      const current = query.state.data
      if (!current || !isBatchActivelyProcessing(current)) {
        return false
      }
      return ACTIVE_BATCH_POLL_INTERVAL_MS
    },
  })

  useEffect(() => {
    if (!detail) {
      if (!batchId) {
        previousStatusRef.current = null
      }
      return
    }
    const previous = previousStatusRef.current
    previousStatusRef.current = {
      id: detail.id,
      uploadState: detail.upload_state,
      status: detail.status,
    }
    if (
      previous &&
      previous.id === detail.id &&
      (previous.uploadState !== detail.upload_state || previous.status !== detail.status)
    ) {
      void queryClient.invalidateQueries({ queryKey: ['upload-batches'] })
    }
  }, [batchId, detail, queryClient])

  const report = detail?.scrub_report_json ?? null
  const badge = detail ? getBatchBadge(detail) : null
  const hasFailure =
    detail?.upload_state === 'failed' || Boolean(report?.error_code || report?.error_message)
  const showRetryAction = Boolean(detail && canRetryBatch(detail))
  const parserLabel =
    detail?.upload_state === 'aborted' ? 'Not run' : formatParserLabel(report?.parser_used)
  const ocrEngineLabel =
    detail?.upload_state === 'aborted'
      ? 'Not run'
      : report
        ? hasFailure && !report.ocr_used
          ? 'Not run'
          : formatOcrEngineLabel(report.ocr_used, report.ocr_engine)
        : 'Pending'
  const processedTimestampLabel = hasFailure
    ? 'Failed At'
    : report?.completed_at
      ? 'Processed'
      : 'Last Updated'

  return (
    <Modal
      open={Boolean(batchId)}
      title="Processing & Privacy Summary"
      description={detail?.original_filename ?? fallbackFilename ?? undefined}
      submitting={isRetrying}
      onClose={onClose}
    >
      {isPending ? (
        <p className="muted" role="status">
          Loading processing and privacy summary…
        </p>
      ) : error && !detail ? (
        <div className="alert-error data-table-error" role="alert">
          <span>
            {error instanceof Error ? error.message : 'Unable to load batch processing summary.'}
          </span>
          <button
            type="button"
            className="btn-secondary btn-inline btn-sm"
            disabled={isFetching}
            onClick={() => void refetch()}
          >
            {isFetching ? 'Reloading…' : 'Reload summary'}
          </button>
        </div>
      ) : detail && badge ? (
        <div className="privacy-summary-stack">
          {error && (
            <div className="alert-error data-table-error" role="alert">
              <span>
                {error instanceof Error
                  ? error.message
                  : 'Unable to refresh batch processing summary.'}
              </span>
              <button
                type="button"
                className="btn-secondary btn-inline btn-sm"
                disabled={isFetching}
                onClick={() => void refetch()}
              >
                {isFetching ? 'Reloading…' : 'Reload summary'}
              </button>
            </div>
          )}

          <p className="privacy-summary-note">
            Count-only privacy summary. Raw patient identifiers and scrubbed report text are never
            returned or displayed here.
          </p>

          {hasFailure && (
            <div className="alert-error privacy-error-box" role="alert">
              <div className="privacy-error-header">
                <strong>Processing failed</strong>
                {report?.error_code && <code>{report.error_code}</code>}
              </div>
              <p className="privacy-error-message">
                {report?.error_message ??
                  'Processing failed before de-identification completed. Retry processing or upload a clearer file.'}
              </p>
            </div>
          )}

          <dl className="privacy-meta-grid">
            <div>
              <dt>Pipeline Status</dt>
              <dd>
                <StatusBadge tone={badge.tone} label={badge.label} />
              </dd>
            </div>
            <div>
              <dt>Report Type</dt>
              <dd>
                <code>{detail.report_type}</code>
              </dd>
            </div>
            <div>
              <dt>File Size</dt>
              <dd className="cell-mono">
                {formatByteSize(detail.file_size_bytes)} ({detail.received_chunks}/
                {detail.total_chunks} chunks)
              </dd>
            </div>
            <div>
              <dt>Parser</dt>
              <dd>{parserLabel}</dd>
            </div>
            <div>
              <dt>OCR Engine</dt>
              <dd>{ocrEngineLabel}</dd>
            </div>
            <div>
              <dt>Uploaded</dt>
              <dd>{formatTimestamp(detail.created_at)}</dd>
            </div>
            <div>
              <dt>{processedTimestampLabel}</dt>
              <dd>{formatTimestamp(report?.completed_at ?? detail.updated_at)}</dd>
            </div>
            {report && !hasFailure && (
              <div>
                <dt>Document Metrics</dt>
                <dd className="cell-mono">
                  {report.page_count} {report.page_count === 1 ? 'page' : 'pages'} •{' '}
                  {report.row_count} {report.row_count === 1 ? 'row' : 'rows'} • {report.duration_ms}
                  ms
                </dd>
              </div>
            )}
          </dl>

          {report && !hasFailure ? (
            <section className="privacy-redactions-section" aria-label="Privacy de-identification counts">
              <h3 className="privacy-section-title">De-Identification Summary</h3>
              <div className="privacy-stat-grid">
                <div className="privacy-stat-card">
                  <span className="privacy-stat-label">Total Redactions</span>
                  <strong className="privacy-stat-value cell-mono">{report.total_redactions}</strong>
                </div>
                <div className="privacy-stat-card">
                  <span className="privacy-stat-label">Lab IDs Hashed</span>
                  <strong className="privacy-stat-value cell-mono">
                    {report.lab_hashes_generated}
                  </strong>
                </div>
              </div>

              <dl className="privacy-category-grid">
                {REDACTION_CATEGORIES.map(({ key, label }) => (
                  <div key={key} className="privacy-category-item">
                    <dt>{label}</dt>
                    <dd className="cell-mono">{report.redaction_counts?.[key] ?? 0}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ) : (
            !hasFailure && (
              <div className="privacy-pending-panel" role="status">
                {getPendingSummaryMessage(detail)}
              </div>
            )
          )}

          {showRetryAction && (
            <div className="privacy-retry-bar">
              <p className="muted privacy-retry-copy">
                {detail.upload_state === 'failed'
                  ? 'Re-queue this encrypted report to retry parsing, local OCR, and PII scrubbing.'
                  : 'This completed upload is waiting to be processed. You can re-queue it now.'}
              </p>
              <button
                type="button"
                className="btn-primary btn-inline"
                disabled={isRetrying || disableRetry}
                onClick={() => onRetry(detail.id)}
              >
                {isRetrying ? 'Retrying…' : 'Retry Processing'}
              </button>
            </div>
          )}
        </div>
      ) : null}
    </Modal>
  )
}
