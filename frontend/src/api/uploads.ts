import { apiClient } from './client'
import type { components, operations } from './schema'

export type UploadInitRequest = components['schemas']['UploadInitRequest']
export type UploadInitResponse = components['schemas']['UploadInitResponse']
export type UploadChunkResponse = components['schemas']['UploadChunkResponse']
export type UploadCompleteRequest = components['schemas']['UploadCompleteRequest']
export type ScrubRedactionCounts = components['schemas']['ScrubRedactionCounts']
export type ScrubSummaryResponse = components['schemas']['ScrubSummaryResponse']
export type ScrubReportResponse = components['schemas']['ScrubReportResponse']
export type UploadBatchResponse = components['schemas']['UploadBatchResponse']
export type UploadBatchDetailResponse = components['schemas']['UploadBatchDetailResponse']
export type PaginatedUploadBatchResponse =
  components['schemas']['PaginatedResponse_UploadBatchResponse_']
export type UploadBatchesQuery = NonNullable<
  operations['list_upload_batches_endpoint_api_v1_uploads_batches_get']['parameters']['query']
>
export type UploadState = UploadBatchResponse['upload_state']
export type BatchStatus = UploadBatchResponse['status']

export const ACTIVE_REPORT_TYPE = 'amr_culture'
export const ACCEPTED_UPLOAD_EXTENSIONS = '.csv,.xlsx,.xls,.docx,.pdf,.png,.jpg,.jpeg'
export const MAX_UPLOAD_BYTES = 26_214_400
export const MAX_CHUNK_RETRIES = 3
export const ACTIVE_BATCH_POLL_INTERVAL_MS = 5_000

const PARSER_LABELS: Record<string, string> = {
  csv: 'CSV Parser',
  xlsx: 'Excel (.xlsx)',
  xls: 'Excel (.xls)',
  docx: 'Word (.docx)',
  pdf_text: 'Digital PDF',
  pdf_ocr: 'Scanned PDF (OCR)',
  pdf_hybrid: 'Hybrid PDF (Text + OCR)',
  image_ocr: 'Image OCR',
}

const OCR_ENGINE_LABELS: Record<string, string> = {
  tesseract_eng_swa: 'Tesseract (EN + SW)',
}

const ALLOWED_EXTENSIONS = new Set([
  '.csv',
  '.xlsx',
  '.xls',
  '.docx',
  '.pdf',
  '.png',
  '.jpg',
  '.jpeg',
])

const FALLBACK_MIME_BY_EXTENSION: Record<string, string> = {
  '.csv': 'text/csv',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  '.xls': 'application/vnd.ms-excel',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.pdf': 'application/pdf',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
}

const MIME_ALIASES_BY_EXTENSION: Record<string, ReadonlySet<string>> = {
  '.csv': new Set(['text/comma-separated-values', 'text/x-csv', 'application/x-csv']),
  '.xlsx': new Set(['application/zip', 'application/x-zip-compressed']),
  '.xls': new Set(['application/msexcel', 'application/x-msexcel', 'application/x-excel']),
  '.docx': new Set(['application/zip', 'application/x-zip-compressed']),
  '.pdf': new Set(['application/x-pdf']),
  '.png': new Set(['image/x-png']),
  '.jpg': new Set(['image/pjpeg']),
  '.jpeg': new Set(['image/pjpeg']),
}

export class UploadApiError extends Error {
  readonly statusCode: number

  constructor(message: string, statusCode: number) {
    super(message)
    this.name = 'UploadApiError'
    this.statusCode = statusCode
  }
}

export class UploadAbortedError extends Error {
  constructor(message = 'Upload cancelled.') {
    super(message)
    this.name = 'UploadAbortedError'
  }
}

export function extractApiErrorMessage(
  error: unknown,
  response: Response,
  fallback: string,
): string {
  if (error && typeof error === 'object' && 'detail' in error) {
    const detail = (error as { detail?: unknown }).detail
    if (typeof detail === 'string' && detail.trim()) {
      return detail
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0]
      if (first && typeof first === 'object' && 'msg' in first && typeof first.msg === 'string') {
        return first.msg
      }
    }
  }
  if (response.status >= 500) {
    return `${fallback} (server error ${response.status}).`
  }
  return fallback
}

export function getFileExtension(filename: string): string {
  const trimmed = filename.trim()
  const dotIndex = trimmed.lastIndexOf('.')
  if (dotIndex <= 0 || dotIndex === trimmed.length - 1) {
    return ''
  }
  return trimmed.slice(dotIndex).toLowerCase()
}

export function resolveUploadContentType(file: Pick<File, 'name' | 'type'>): string {
  const extension = getFileExtension(file.name)
  const normalizedType = file.type.split(';', 1)[0]?.trim().toLowerCase() ?? ''
  const canonicalFallback = FALLBACK_MIME_BY_EXTENSION[extension]
  if (
    canonicalFallback &&
    (!normalizedType ||
      normalizedType === 'application/octet-stream' ||
      MIME_ALIASES_BY_EXTENSION[extension]?.has(normalizedType))
  ) {
    return canonicalFallback
  }
  return normalizedType || canonicalFallback || 'application/octet-stream'
}

export function validateSelectedUploadFile(file: File): string | null {
  if (!file.name.trim()) {
    return 'Selected file does not have a valid filename.'
  }
  const extension = getFileExtension(file.name)
  if (!ALLOWED_EXTENSIONS.has(extension)) {
    return `Unsupported file type (${extension || 'no extension'}). Allowed: CSV, Excel, Word, PDF, PNG, or JPEG.`
  }
  if (file.size <= 0) {
    return 'Selected file is empty. Choose a non-empty lab report.'
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return `File exceeds the ${formatByteSize(MAX_UPLOAD_BYTES)} maximum upload size.`
  }
  return null
}

export function formatByteSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export function isWebCryptoSha256Available(): boolean {
  return (
    typeof globalThis.crypto !== 'undefined' &&
    typeof globalThis.crypto.subtle !== 'undefined' &&
    typeof globalThis.crypto.subtle.digest === 'function'
  )
}

async function readBlobArrayBuffer(blob: Blob): Promise<ArrayBuffer> {
  if (typeof blob.arrayBuffer === 'function') {
    return blob.arrayBuffer()
  }
  return new Response(blob).arrayBuffer()
}

export async function computeSha256Hex(blob: Blob): Promise<string> {
  if (!isWebCryptoSha256Available()) {
    throw new Error(
      'SHA-256 verification is unavailable in this browser context. Open AfyaCity AI over HTTPS.',
    )
  }
  const buffer = await readBlobArrayBuffer(blob)
  const digest = await globalThis.crypto.subtle.digest('SHA-256', buffer)
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

function isPaginatedUploadBatchResponse(value: unknown): value is PaginatedUploadBatchResponse {
  if (typeof value !== 'object' || value === null) {
    return false
  }
  const candidate = value as Record<string, unknown>
  return (
    Array.isArray(candidate.items) &&
    typeof candidate.total === 'number' &&
    typeof candidate.page === 'number' &&
    typeof candidate.limit === 'number' &&
    typeof candidate.total_pages === 'number'
  )
}

export function isBatchActivelyProcessing(
  batch: Pick<UploadBatchResponse, 'upload_state' | 'status'>,
): boolean {
  return (
    batch.upload_state === 'completed' &&
    (batch.status === 'uploaded' || batch.status === 'parsing')
  )
}

export function isBatchReprocessable(
  batch: Pick<UploadBatchResponse, 'upload_state' | 'status'>,
): boolean {
  return (
    batch.upload_state === 'failed' ||
    (batch.upload_state === 'completed' && batch.status === 'uploaded')
  )
}

export function formatParserLabel(parserUsed: string | null | undefined): string {
  if (!parserUsed) {
    return 'Pending'
  }
  return PARSER_LABELS[parserUsed] ?? parserUsed.replace(/_/g, ' ')
}

export function formatOcrEngineLabel(
  ocrUsed: boolean,
  ocrEngine: string | null | undefined,
): string {
  if (!ocrUsed) {
    return 'Not required (direct text)'
  }
  if (!ocrEngine) {
    return 'Local CPU OCR'
  }
  return OCR_ENGINE_LABELS[ocrEngine] ?? ocrEngine.replace(/_/g, ' ')
}

export function formatErrorCodeLabel(errorCode: string | null | undefined): string {
  if (!errorCode) {
    return 'Processing failed'
  }
  return errorCode.replace(/_/g, ' ')
}

export async function listUploadBatches(
  query: UploadBatchesQuery,
  signal?: AbortSignal,
): Promise<PaginatedUploadBatchResponse> {
  const { data, error, response } = await apiClient.GET('/api/v1/uploads/batches', {
    params: { query },
    signal,
  })
  if (error || !isPaginatedUploadBatchResponse(data)) {
    throw new UploadApiError(
      extractApiErrorMessage(error, response, 'Unable to load recent facility uploads.'),
      response.status,
    )
  }
  return data
}

export async function getUploadBatchDetail(
  batchId: string,
  signal?: AbortSignal,
): Promise<UploadBatchDetailResponse> {
  const { data, error, response } = await apiClient.GET('/api/v1/uploads/batches/{batch_id}', {
    params: { path: { batch_id: batchId } },
    signal,
  })
  if (error || !data) {
    throw new UploadApiError(
      extractApiErrorMessage(error, response, 'Unable to load batch processing summary.'),
      response.status,
    )
  }
  return data
}

export async function reprocessUploadBatch(
  batchId: string,
  signal?: AbortSignal,
): Promise<UploadBatchResponse> {
  const { data, error, response } = await apiClient.POST(
    '/api/v1/uploads/batches/{batch_id}/reprocess',
    {
      params: { path: { batch_id: batchId } },
      signal,
    },
  )
  if (error || !data) {
    throw new UploadApiError(
      extractApiErrorMessage(error, response, 'Unable to retry batch processing.'),
      response.status,
    )
  }
  return data
}

export async function initUpload(
  body: UploadInitRequest,
  signal?: AbortSignal,
): Promise<UploadInitResponse> {
  const { data, error, response } = await apiClient.POST('/api/v1/uploads/init', {
    body,
    signal,
  })
  if (error || !data) {
    throw new UploadApiError(
      extractApiErrorMessage(error, response, 'Unable to start upload session.'),
      response.status,
    )
  }
  return data
}

export async function uploadChunk(
  batchId: string,
  chunkIndex: number,
  chunkBlob: Blob,
  chunkSha256: string,
  filename: string,
  signal?: AbortSignal,
): Promise<UploadChunkResponse> {
  const { data, error, response } = await apiClient.PUT(
    '/api/v1/uploads/{batch_id}/chunks/{chunk_index}',
    {
      params: { path: { batch_id: batchId, chunk_index: chunkIndex } },
      body: {
        // openapi-typescript types binary multipart parts as string; bodySerializer sends real FormData.
        chunk: chunkBlob as unknown as string,
        chunk_sha256: chunkSha256,
      },
      bodySerializer() {
        const formData = new FormData()
        formData.append('chunk', chunkBlob, filename)
        formData.append('chunk_sha256', chunkSha256)
        return formData
      },
      signal,
    },
  )
  if (error || !data) {
    throw new UploadApiError(
      extractApiErrorMessage(error, response, `Unable to upload chunk ${chunkIndex + 1}.`),
      response.status,
    )
  }
  return data
}

export async function completeUpload(
  batchId: string,
  body: UploadCompleteRequest,
  signal?: AbortSignal,
): Promise<UploadBatchResponse> {
  const { data, error, response } = await apiClient.POST('/api/v1/uploads/{batch_id}/complete', {
    params: { path: { batch_id: batchId } },
    body,
    signal,
  })
  if (error || !data) {
    throw new UploadApiError(
      extractApiErrorMessage(error, response, 'Unable to finalize uploaded report.'),
      response.status,
    )
  }
  return data
}

export async function abortUpload(batchId: string): Promise<UploadBatchResponse> {
  const { data, error, response } = await apiClient.POST('/api/v1/uploads/{batch_id}/abort', {
    params: { path: { batch_id: batchId } },
  })
  if (error || !data) {
    throw new UploadApiError(
      extractApiErrorMessage(error, response, 'Unable to cancel upload batch.'),
      response.status,
    )
  }
  return data
}

export type ChunkedUploadPhase = 'hashing' | 'initializing' | 'uploading' | 'finalizing'

export interface ChunkedUploadProgress {
  phase: ChunkedUploadPhase
  batchId: string | null
  currentChunk: number
  uploadedChunks: number
  totalChunks: number
  percent: number
  retryNotice: string | null
}

export interface ChunkedUploadOptions {
  file: File
  reportingWeekStart?: string | null
  signal?: AbortSignal
  maxChunkRetries?: number
  retryBaseDelayMs?: number
  onBatchCreated?: (batch: UploadInitResponse) => void
  onProgress?: (progress: ChunkedUploadProgress) => void
}

function isRetryableUploadError(error: unknown): boolean {
  if (error instanceof UploadAbortedError) {
    return false
  }
  if (error instanceof DOMException && error.name === 'AbortError') {
    return false
  }
  if (error instanceof UploadApiError) {
    return error.statusCode >= 500 || error.statusCode === 408 || error.statusCode === 429
  }
  return true
}

function waitForDelay(delayMs: number, signal?: AbortSignal): Promise<void> {
  if (delayMs <= 0) {
    return Promise.resolve()
  }
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new UploadAbortedError())
      return
    }
    const timer = window.setTimeout(() => {
      signal?.removeEventListener('abort', handleAbort)
      resolve()
    }, delayMs)
    const handleAbort = () => {
      window.clearTimeout(timer)
      reject(new UploadAbortedError())
    }
    signal?.addEventListener('abort', handleAbort, { once: true })
  })
}

function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) {
    throw new UploadAbortedError()
  }
}

function raceWithAbort<T>(promise: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) {
    return promise
  }
  if (signal.aborted) {
    return Promise.reject(new UploadAbortedError())
  }
  return new Promise<T>((resolve, reject) => {
    const handleAbort = () => {
      reject(new UploadAbortedError())
    }
    signal.addEventListener('abort', handleAbort, { once: true })
    promise.then(
      (value) => {
        signal.removeEventListener('abort', handleAbort)
        resolve(value)
      },
      (error) => {
        signal.removeEventListener('abort', handleAbort)
        reject(error)
      },
    )
  })
}

export async function uploadFileInChunks({
  file,
  reportingWeekStart,
  signal,
  maxChunkRetries = MAX_CHUNK_RETRIES,
  retryBaseDelayMs = 250,
  onBatchCreated,
  onProgress,
}: ChunkedUploadOptions): Promise<UploadBatchResponse> {
  throwIfAborted(signal)

  onProgress?.({
    phase: 'hashing',
    batchId: null,
    currentChunk: 0,
    uploadedChunks: 0,
    totalChunks: 0,
    percent: 0,
    retryNotice: null,
  })
  const fileSha256 = await raceWithAbort(computeSha256Hex(file), signal)
  throwIfAborted(signal)

  onProgress?.({
    phase: 'initializing',
    batchId: null,
    currentChunk: 0,
    uploadedChunks: 0,
    totalChunks: 0,
    percent: 0,
    retryNotice: null,
  })
  const initPromise = initUpload(
    {
      original_filename: file.name,
      content_type: resolveUploadContentType(file),
      file_size_bytes: file.size,
      report_type: ACTIVE_REPORT_TYPE,
      reporting_week_start: reportingWeekStart || null,
    },
    signal,
  ).then((batch) => {
    // Clean up any batch created on the server right as a client abort fired before init settled.
    if (signal?.aborted) {
      void abortUpload(batch.batch_id).catch(() => {})
    }
    return batch
  })
  const initData = await raceWithAbort(initPromise, signal)
  onBatchCreated?.(initData)
  throwIfAborted(signal)

  const totalChunks = initData.total_chunks
  const chunkSizeBytes = initData.chunk_size_bytes

  for (let chunkIndex = 0; chunkIndex < totalChunks; chunkIndex += 1) {
    throwIfAborted(signal)

    const start = chunkIndex * chunkSizeBytes
    const end = Math.min(file.size, start + chunkSizeBytes)
    const chunkBlob = file.slice(start, end)
    const chunkSha256 = await raceWithAbort(computeSha256Hex(chunkBlob), signal)
    throwIfAborted(signal)

    onProgress?.({
      phase: 'uploading',
      batchId: initData.batch_id,
      currentChunk: chunkIndex + 1,
      uploadedChunks: chunkIndex,
      totalChunks,
      percent: Math.round((chunkIndex / totalChunks) * 95),
      retryNotice: null,
    })

    let attempt = 0
    while (true) {
      throwIfAborted(signal)
      try {
        await raceWithAbort(
          uploadChunk(
            initData.batch_id,
            chunkIndex,
            chunkBlob,
            chunkSha256,
            file.name,
            signal,
          ),
          signal,
        )
        break
      } catch (error) {
        if (signal?.aborted || error instanceof UploadAbortedError) {
          throw new UploadAbortedError()
        }
        attempt += 1
        if (!isRetryableUploadError(error) || attempt > maxChunkRetries) {
          throw error
        }
        onProgress?.({
          phase: 'uploading',
          batchId: initData.batch_id,
          currentChunk: chunkIndex + 1,
          uploadedChunks: chunkIndex,
          totalChunks,
          percent: Math.round((chunkIndex / totalChunks) * 95),
          retryNotice: `Connection dropped on chunk ${chunkIndex + 1} of ${totalChunks}. Retrying (${attempt} of ${maxChunkRetries})…`,
        })
        await waitForDelay(retryBaseDelayMs * attempt, signal)
      }
    }

    onProgress?.({
      phase: 'uploading',
      batchId: initData.batch_id,
      currentChunk: chunkIndex + 1,
      uploadedChunks: chunkIndex + 1,
      totalChunks,
      percent: Math.min(95, Math.round(((chunkIndex + 1) / totalChunks) * 95)),
      retryNotice: null,
    })
  }

  throwIfAborted(signal)
  onProgress?.({
    phase: 'finalizing',
    batchId: initData.batch_id,
    currentChunk: totalChunks,
    uploadedChunks: totalChunks,
    totalChunks,
    percent: 98,
    retryNotice: null,
  })

  const completed = await raceWithAbort(
    completeUpload(initData.batch_id, { file_sha256: fileSha256 }, signal),
    signal,
  )

  onProgress?.({
    phase: 'finalizing',
    batchId: initData.batch_id,
    currentChunk: totalChunks,
    uploadedChunks: totalChunks,
    totalChunks,
    percent: 100,
    retryNotice: null,
  })

  return completed
}
