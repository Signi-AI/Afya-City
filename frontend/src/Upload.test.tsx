import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { ACCESS_TOKEN_KEY, apiClient } from './api/client'
import type { components } from './api/schema'
import {
  ACCEPTED_UPLOAD_EXTENSIONS,
  ACTIVE_BATCH_POLL_INTERVAL_MS,
  MAX_UPLOAD_BYTES,
  computeSha256Hex,
  resolveUploadContentType,
} from './api/uploads'

type CurrentUserResponse = components['schemas']['CurrentUserResponse']
type UploadBatchResponse = components['schemas']['UploadBatchResponse']
type UploadBatchDetailResponse = components['schemas']['UploadBatchDetailResponse']
type PaginatedUploadBatchResponse =
  components['schemas']['PaginatedResponse_UploadBatchResponse_']
type UploadInitResponse = components['schemas']['UploadInitResponse']
type UploadChunkResponse = components['schemas']['UploadChunkResponse']

const FACILITY_ID = '22222222-2222-2222-2222-222222222222'
const USER_ID = '11111111-1111-1111-1111-111111111111'
const BATCH_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'

const LAB_TECH_USER: CurrentUserResponse = {
  id: USER_ID,
  username: 'labtech1',
  email: 'labtech1@afyacity.test',
  full_name: 'Sample Lab Tech',
  role_key: 'lab_tech',
  role_name: 'Lab Technician',
  facility_id: FACILITY_ID,
  is_active: true,
  requires_totp: false,
  totp_enabled: false,
  last_login_at: '2026-12-23T08:00:00Z',
}

const EMPTY_BATCHES_PAGE: PaginatedUploadBatchResponse = {
  items: [],
  total: 0,
  total_pages: 1,
  page: 1,
  limit: 10,
  counts: {
    all: 0,
    uploading: 0,
    aborted: 0,
    failed: 0,
    uploaded: 0,
    parsing: 0,
    scrubbed: 0,
    extracting: 0,
    needs_review: 0,
    approved: 0,
    rejected: 0,
  },
}

const SAMPLE_BATCH_UPLOADED: UploadBatchResponse = {
  id: BATCH_ID,
  facility_id: FACILITY_ID,
  uploaded_by_user_id: USER_ID,
  report_type: 'amr_culture',
  original_filename: 'weekly_amr_w51.csv',
  content_type: 'text/csv',
  file_size_bytes: 2048,
  file_sha256: 'a'.repeat(64),
  total_chunks: 2,
  received_chunks: 2,
  upload_state: 'completed',
  status: 'uploaded',
  reporting_week_start: '2026-12-21',
  created_at: '2026-12-23T09:15:00Z',
  updated_at: '2026-12-23T09:15:05Z',
}

const SAMPLE_BATCH_ABORTED: UploadBatchResponse = {
  id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
  facility_id: FACILITY_ID,
  uploaded_by_user_id: USER_ID,
  report_type: 'amr_culture',
  original_filename: 'interrupted_slip.jpg',
  content_type: 'image/jpeg',
  file_size_bytes: 51200,
  file_sha256: null,
  total_chunks: 3,
  received_chunks: 1,
  upload_state: 'aborted',
  status: 'uploaded',
  reporting_week_start: null,
  created_at: '2026-12-23T08:40:00Z',
  updated_at: '2026-12-23T08:41:00Z',
}

const SAMPLE_BATCH_SCRUBBED: UploadBatchResponse = {
  id: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
  facility_id: FACILITY_ID,
  uploaded_by_user_id: USER_ID,
  report_type: 'amr_culture',
  original_filename: 'sw_scanned_report.pdf',
  content_type: 'application/pdf',
  file_size_bytes: 184320,
  file_sha256: 'c'.repeat(64),
  total_chunks: 1,
  received_chunks: 1,
  upload_state: 'completed',
  status: 'scrubbed',
  reporting_week_start: '2026-12-28',
  scrub_summary: {
    parser_used: 'pdf_ocr',
    ocr_used: true,
    total_redactions: 12,
    error_code: null,
  },
  created_at: '2026-12-30T09:10:00Z',
  updated_at: '2026-12-30T09:10:08Z',
}

const SAMPLE_BATCH_FAILED: UploadBatchResponse = {
  id: 'dddddddd-dddd-dddd-dddd-dddddddddddd',
  facility_id: FACILITY_ID,
  uploaded_by_user_id: USER_ID,
  report_type: 'amr_culture',
  original_filename: 'corrupt_scan.pdf',
  content_type: 'application/pdf',
  file_size_bytes: 8192,
  file_sha256: 'd'.repeat(64),
  total_chunks: 1,
  received_chunks: 1,
  upload_state: 'failed',
  status: 'parsing',
  reporting_week_start: '2026-12-28',
  scrub_summary: {
    parser_used: 'pdf_text',
    ocr_used: false,
    total_redactions: 0,
    error_code: 'corrupted_file',
  },
  created_at: '2026-12-30T08:50:00Z',
  updated_at: '2026-12-30T08:50:04Z',
}

const SAMPLE_SCRUBBED_DETAIL: UploadBatchDetailResponse = {
  ...SAMPLE_BATCH_SCRUBBED,
  scrub_report_json: {
    schema_version: '1.0',
    parser_used: 'pdf_ocr',
    ocr_used: true,
    ocr_engine: 'tesseract_eng_swa',
    page_count: 2,
    row_count: 4,
    char_count: 912,
    redaction_counts: {
      person: 4,
      phone: 4,
      lab_number: 4,
      email: 0,
      id_number: 0,
      address: 0,
    },
    total_redactions: 12,
    lab_hashes_generated: 4,
    duration_ms: 840,
    completed_at: '2026-12-30T09:10:08Z',
    error_code: null,
    error_message: null,
  },
}

const SAMPLE_FAILED_DETAIL: UploadBatchDetailResponse = {
  ...SAMPLE_BATCH_FAILED,
  scrub_report_json: {
    schema_version: '1.0',
    parser_used: 'pdf_text',
    ocr_used: false,
    ocr_engine: null,
    page_count: 0,
    row_count: 0,
    char_count: 0,
    redaction_counts: {
      person: 0,
      phone: 0,
      lab_number: 0,
      email: 0,
      id_number: 0,
      address: 0,
    },
    total_redactions: 0,
    lab_hashes_generated: 0,
    duration_ms: 35,
    completed_at: '2026-12-30T08:50:04Z',
    error_code: 'corrupted_file',
    error_message: 'Uploaded file could not be read or appears corrupted.',
  },
}

function asGetResult(result: unknown): Awaited<ReturnType<typeof apiClient.GET>> {
  return result as Awaited<ReturnType<typeof apiClient.GET>>
}

function asPostResult(result: unknown): Awaited<ReturnType<typeof apiClient.POST>> {
  return result as Awaited<ReturnType<typeof apiClient.POST>>
}

function asPutResult(result: unknown): Awaited<ReturnType<typeof apiClient.PUT>> {
  return result as Awaited<ReturnType<typeof apiClient.PUT>>
}

function renderUploadPage() {
  localStorage.setItem(ACCESS_TOKEN_KEY, 'valid-lab-tech-token')
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        retryDelay: 0,
      },
    },
  })

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/upload']}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function mockAuthenticatedGets(batchesPage: PaginatedUploadBatchResponse = EMPTY_BATCHES_PAGE) {
  return vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
    if (path === '/api/v1/auth/me') {
      return asGetResult({
        data: LAB_TECH_USER,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    }
    return asGetResult({
      data: batchesPage,
      error: undefined,
      response: new Response(null, { status: 200 }),
    })
  })
}

describe('UploadPage (/upload)', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('exposes accepted file picker and Android rear-camera capture attributes with preview cleanup', async () => {
    mockAuthenticatedGets()
    const createObjectUrlSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:mock-lab-slip-preview')
    const revokeObjectUrlSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()

    const fileInput = screen.getByLabelText('Choose lab report file')
    expect(fileInput).toHaveAttribute('type', 'file')
    expect(fileInput).toHaveAttribute('accept', ACCEPTED_UPLOAD_EXTENSIONS)

    const cameraInput = screen.getByLabelText('Take photo of lab slip')
    expect(cameraInput).toHaveAttribute('type', 'file')
    expect(cameraInput).toHaveAttribute('accept', 'image/*')
    expect(cameraInput).toHaveAttribute('capture', 'environment')

    const photoFile = new File(['fake-jpeg-bytes'], 'lab_slip_01.jpg', { type: 'image/jpeg' })
    await user.upload(cameraInput, photoFile)

    expect(createObjectUrlSpy).toHaveBeenCalledWith(photoFile)
    expect(screen.getByAltText('Preview of lab_slip_01.jpg')).toHaveAttribute(
      'src',
      'blob:mock-lab-slip-preview',
    )
    expect(screen.getByText('lab_slip_01.jpg')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Remove' }))
    expect(revokeObjectUrlSpy).toHaveBeenCalledWith('blob:mock-lab-slip-preview')
    expect(screen.queryByText('lab_slip_01.jpg')).not.toBeInTheDocument()
  })

  it('rejects unsupported file extensions and empty files inline, then clears errors on valid pick', async () => {
    mockAuthenticatedGets()
    renderUploadPage()

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()

    const fileInput = screen.getByLabelText('Choose lab report file')

    const badFile = new File(['binary'], 'malware.exe', { type: 'application/octet-stream' })
    fireEvent.change(fileInput, { target: { files: [badFile] } })
    expect(screen.getByRole('alert')).toHaveTextContent('Unsupported file type (.exe)')
    expect(screen.getByRole('button', { name: 'Upload Report' })).toBeDisabled()

    const emptyCsv = new File([], 'empty.csv', { type: 'text/csv' })
    fireEvent.change(fileInput, { target: { files: [emptyCsv] } })
    expect(screen.getByRole('alert')).toHaveTextContent('Selected file is empty')

    const validCsv = new File(['specimen,organism\nurine,eco\n'], 'weekly.csv', {
      type: 'text/csv',
    })
    fireEvent.change(fileInput, { target: { files: [validCsv] } })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload Report' })).toBeEnabled()
  })

  it('runs sequential init -> chunks -> complete with SHA-256 verification and refreshes batches', async () => {
    let currentBatches = EMPTY_BATCHES_PAGE
    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return asGetResult({
        data: currentBatches,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const fileContent = 'ABCDEFGHIJ1234567890'
    const csvFile = new File([fileContent], 'weekly_amr_w51.csv', { type: 'text/csv' })
    const expectedFullHash = await computeSha256Hex(csvFile)
    const expectedChunk0Hash = await computeSha256Hex(csvFile.slice(0, 10))
    const expectedChunk1Hash = await computeSha256Hex(csvFile.slice(10, 20))

    const postSpy = vi.spyOn(apiClient, 'POST').mockImplementation(async (path) => {
      if (path === '/api/v1/uploads/init') {
        return asPostResult({
          data: {
            batch_id: BATCH_ID,
            facility_id: FACILITY_ID,
            report_type: 'amr_culture',
            original_filename: 'weekly_amr_w51.csv',
            content_type: 'text/csv',
            file_size_bytes: fileContent.length,
            chunk_size_bytes: 10,
            total_chunks: 2,
            upload_state: 'uploading',
            status: 'uploaded',
            created_at: '2026-12-23T09:15:00Z',
          } satisfies UploadInitResponse,
          error: undefined,
          response: new Response(null, { status: 201 }),
        })
      }

      currentBatches = {
        ...EMPTY_BATCHES_PAGE,
        items: [SAMPLE_BATCH_UPLOADED],
        total: 1,
        counts: { ...EMPTY_BATCHES_PAGE.counts, all: 1, uploaded: 1 },
      }
      return asPostResult({
        data: SAMPLE_BATCH_UPLOADED,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const receivedFormPayloads: Array<{ index: number; sha256: string; chunkSize: number }> = []
    const putSpy = vi.spyOn(apiClient, 'PUT').mockImplementation(async (_path, options) => {
      const typedOptions = options as {
        params: { path: { batch_id: string; chunk_index: number } }
        body: { chunk_sha256: string }
        bodySerializer?: () => FormData
      }
      const chunkIndex = typedOptions.params.path.chunk_index
      const formData = typedOptions.bodySerializer?.()
      const uploadedBlob = formData?.get('chunk')
      receivedFormPayloads.push({
        index: chunkIndex,
        sha256: String(formData?.get('chunk_sha256') ?? ''),
        chunkSize: uploadedBlob instanceof Blob ? uploadedBlob.size : -1,
      })

      return asPutResult({
        data: {
          batch_id: BATCH_ID,
          chunk_index: chunkIndex,
          chunk_size_bytes: 10,
          chunk_sha256: typedOptions.body.chunk_sha256,
          received_chunks: chunkIndex + 1,
          total_chunks: 2,
          received_at: '2026-12-23T09:15:02Z',
        } satisfies UploadChunkResponse,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByText('No uploads yet')).toBeInTheDocument()

    await user.upload(screen.getByLabelText('Choose lab report file'), csvFile)
    fireEvent.change(screen.getByLabelText('Reporting week start (optional)'), {
      target: { value: '2026-12-21' },
    })
    await user.click(screen.getByRole('button', { name: 'Upload Report' }))

    expect(
      await screen.findByText('Report uploaded and queued for processing.'),
    ).toBeInTheDocument()

    expect(postSpy).toHaveBeenNthCalledWith(
      1,
      '/api/v1/uploads/init',
      expect.objectContaining({
        body: {
          original_filename: 'weekly_amr_w51.csv',
          content_type: 'text/csv',
          file_size_bytes: 20,
          report_type: 'amr_culture',
          reporting_week_start: '2026-12-21',
        },
      }),
    )
    expect(putSpy).toHaveBeenCalledTimes(2)
    expect(receivedFormPayloads).toEqual([
      { index: 0, sha256: expectedChunk0Hash, chunkSize: 10 },
      { index: 1, sha256: expectedChunk1Hash, chunkSize: 10 },
    ])
    expect(postSpy).toHaveBeenNthCalledWith(
      2,
      '/api/v1/uploads/{batch_id}/complete',
      expect.objectContaining({
        params: { path: { batch_id: BATCH_ID } },
        body: { file_sha256: expectedFullHash },
      }),
    )

    expect(await screen.findByText('weekly_amr_w51.csv')).toBeInTheDocument()
  })

  it('retries transient chunk failures automatically and surfaces retry notice', async () => {
    mockAuthenticatedGets()

    const csvFile = new File(['1234567890'], 'flaky_network.csv', { type: 'text/csv' })
    vi.spyOn(apiClient, 'POST').mockImplementation(async (path) => {
      if (path === '/api/v1/uploads/init') {
        return asPostResult({
          data: {
            batch_id: BATCH_ID,
            facility_id: FACILITY_ID,
            report_type: 'amr_culture',
            original_filename: 'flaky_network.csv',
            content_type: 'text/csv',
            file_size_bytes: 10,
            chunk_size_bytes: 10,
            total_chunks: 1,
            upload_state: 'uploading',
            status: 'uploaded',
            created_at: '2026-12-23T09:15:00Z',
          } satisfies UploadInitResponse,
          error: undefined,
          response: new Response(null, { status: 201 }),
        })
      }
      return asPostResult({
        data: SAMPLE_BATCH_UPLOADED,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    let putAttempts = 0
    const putSpy = vi.spyOn(apiClient, 'PUT').mockImplementation(async () => {
      putAttempts += 1
      if (putAttempts === 1) {
        throw new TypeError('Network request failed')
      }
      return asPutResult({
        data: {
          batch_id: BATCH_ID,
          chunk_index: 0,
          chunk_size_bytes: 10,
          chunk_sha256: 'b'.repeat(64),
          received_chunks: 1,
          total_chunks: 1,
          received_at: '2026-12-23T09:15:02Z',
        } satisfies UploadChunkResponse,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()
    await user.upload(screen.getByLabelText('Choose lab report file'), csvFile)
    await user.click(screen.getByRole('button', { name: 'Upload Report' }))

    expect(
      await screen.findByText(/Connection dropped on chunk 1 of 1\. Retrying \(1 of 3\)/i),
    ).toBeInTheDocument()
    expect(
      await screen.findByText('Report uploaded and queued for processing.'),
    ).toBeInTheDocument()
    expect(putSpy).toHaveBeenCalledTimes(2)
  })

  it('aborts an active chunked upload via /abort without calling /complete', async () => {
    mockAuthenticatedGets()

    const csvFile = new File(['ABCDEFGHIJ1234567890'], 'abort_me.csv', { type: 'text/csv' })
    const postSpy = vi.spyOn(apiClient, 'POST').mockImplementation(async (path) => {
      if (path === '/api/v1/uploads/init') {
        return asPostResult({
          data: {
            batch_id: BATCH_ID,
            facility_id: FACILITY_ID,
            report_type: 'amr_culture',
            original_filename: 'abort_me.csv',
            content_type: 'text/csv',
            file_size_bytes: 20,
            chunk_size_bytes: 10,
            total_chunks: 2,
            upload_state: 'uploading',
            status: 'uploaded',
            created_at: '2026-12-23T09:15:00Z',
          } satisfies UploadInitResponse,
          error: undefined,
          response: new Response(null, { status: 201 }),
        })
      }
      return asPostResult({
        data: { ...SAMPLE_BATCH_ABORTED, id: BATCH_ID },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    let resolvePendingChunk!: (value: Awaited<ReturnType<typeof apiClient.PUT>>) => void
    const pendingChunk = new Promise<Awaited<ReturnType<typeof apiClient.PUT>>>((resolve) => {
      resolvePendingChunk = resolve
    })
    vi.spyOn(apiClient, 'PUT').mockReturnValue(pendingChunk)

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()
    await user.upload(screen.getByLabelText('Choose lab report file'), csvFile)
    await user.click(screen.getByRole('button', { name: 'Upload Report' }))

    const cancelButton = await screen.findByRole('button', { name: 'Cancel upload' })
    expect(screen.getByRole('progressbar', { name: 'Upload progress' })).toBeInTheDocument()

    await user.click(cancelButton)

    expect(await screen.findByText('Upload cancelled.')).toBeInTheDocument()
    expect(postSpy).toHaveBeenCalledWith(
      '/api/v1/uploads/{batch_id}/abort',
      expect.objectContaining({ params: { path: { batch_id: BATCH_ID } } }),
    )
    expect(postSpy).not.toHaveBeenCalledWith(
      '/api/v1/uploads/{batch_id}/complete',
      expect.anything(),
    )

    // Cleanly settle deferred mock promise so Vitest exits without open handles.
    await act(async () => {
      resolvePendingChunk(
        asPutResult({
          data: undefined,
          error: undefined,
          response: new Response(null, { status: 499 }),
        }),
      )
    })
  })

  it('shows warning banner and disables upload when crypto.subtle is unavailable', async () => {
    mockAuthenticatedGets()
    vi.stubGlobal('crypto', {})

    renderUploadPage()

    expect(await screen.findByText(/HTTPS required for file verification/i)).toBeInTheDocument()
    const fileInput = screen.getByLabelText('Choose lab report file')
    const validCsv = new File(['a,b\n1,2\n'], 'report.csv', { type: 'text/csv' })
    fireEvent.change(fileInput, { target: { files: [validCsv] } })

    expect(screen.getByRole('button', { name: 'Upload Report' })).toBeDisabled()
  })

  it('renders backend counts, distinguishes upload_state from status, and resets page on filter/search', async () => {
    const batchesPage: PaginatedUploadBatchResponse = {
      items: [SAMPLE_BATCH_UPLOADED, SAMPLE_BATCH_ABORTED],
      total: 14,
      total_pages: 2,
      page: 1,
      limit: 10,
      counts: {
        all: 14,
        uploading: 1,
        aborted: 2,
        failed: 0,
        uploaded: 6,
        parsing: 0,
        scrubbed: 0,
        extracting: 0,
        needs_review: 3,
        approved: 2,
        rejected: 0,
      },
    }

    const getSpy = vi.spyOn(apiClient, 'GET').mockImplementation(async (path, options) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      const query = (options as { params?: { query?: { page?: number } } } | undefined)?.params
        ?.query
      return asGetResult({
        data: { ...batchesPage, page: query?.page ?? 1 },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByText('weekly_amr_w51.csv')).toBeInTheDocument()
    expect(screen.getByText('interrupted_slip.jpg')).toBeInTheDocument()

    // Verify filter badges come from backend counts (14), not items.length (2).
    const filterGroup = screen.getByRole('group', { name: 'Filter uploads by status' })
    expect(within(filterGroup).getByRole('button', { name: /All\s*14/i })).toBeInTheDocument()
    expect(within(filterGroup).getByRole('button', { name: /Aborted\s*2/i })).toBeInTheDocument()
    expect(
      within(filterGroup).getByRole('button', { name: /Needs Review\s*3/i }),
    ).toBeInTheDocument()

    // Aborted batch has status="uploaded" in DB, but UI must render "Aborted" from upload_state.
    const abortedRow = screen.getByText('interrupted_slip.jpg').closest('tr')
    expect(abortedRow).not.toBeNull()
    expect(within(abortedRow as HTMLElement).getByText('Aborted')).toBeInTheDocument()
    expect(within(abortedRow as HTMLElement).queryByText('Uploaded')).not.toBeInTheDocument()

    // Advance to page 2, then verify clicking a filter resets page back to 1 with upload_state param.
    await user.click(screen.getByRole('button', { name: 'Next page' }))
    await waitFor(() => {
      expect(getSpy).toHaveBeenLastCalledWith(
        '/api/v1/uploads/batches',
        expect.objectContaining({
          params: { query: expect.objectContaining({ page: 2 }) },
        }),
      )
    })

    await user.click(within(filterGroup).getByRole('button', { name: /Aborted\s*2/i }))
    await waitFor(() => {
      expect(getSpy).toHaveBeenLastCalledWith(
        '/api/v1/uploads/batches',
        expect.objectContaining({
          params: { query: expect.objectContaining({ page: 1, upload_state: 'aborted' }) },
        }),
      )
    })

    await user.type(screen.getByPlaceholderText('Search by filename or MIME type…'), 'weekly')
    await waitFor(
      () => {
        expect(getSpy).toHaveBeenLastCalledWith(
          '/api/v1/uploads/batches',
          expect.objectContaining({
            params: { query: expect.objectContaining({ page: 1, search: 'weekly' }) },
          }),
        )
      },
      { timeout: 1500 },
    )
  })

  it('shows clean empty state without error banners when facility has no uploads', async () => {
    mockAuthenticatedGets(EMPTY_BATCHES_PAGE)
    renderUploadPage()

    expect(await screen.findByText('No uploads yet')).toBeInTheDocument()
    expect(screen.getByText('Showing 0 of 0 records')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('does not retry non-retryable 400 chunk errors and surfaces server detail', async () => {
    mockAuthenticatedGets()
    const csvFile = new File(['1234567890'], 'bad_checksum.csv', { type: 'text/csv' })
    vi.spyOn(apiClient, 'POST').mockResolvedValue(
      asPostResult({
        data: {
          batch_id: BATCH_ID,
          facility_id: FACILITY_ID,
          report_type: 'amr_culture',
          original_filename: 'bad_checksum.csv',
          content_type: 'text/csv',
          file_size_bytes: 10,
          chunk_size_bytes: 10,
          total_chunks: 1,
          upload_state: 'uploading',
          status: 'uploaded',
          created_at: '2026-12-23T09:15:00Z',
        } satisfies UploadInitResponse,
        error: undefined,
        response: new Response(null, { status: 201 }),
      }),
    )
    const putSpy = vi.spyOn(apiClient, 'PUT').mockResolvedValue(
      asPutResult({
        data: undefined,
        error: { detail: 'Chunk SHA-256 checksum mismatch.' },
        response: new Response(null, { status: 400 }),
      }),
    )

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()
    await user.upload(screen.getByLabelText('Choose lab report file'), csvFile)
    await user.click(screen.getByRole('button', { name: 'Upload Report' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Chunk SHA-256 checksum mismatch.')
    expect(putSpy).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: 'Upload Report' })).toBeEnabled()
  })

  it('stops after exhausting 3 chunk retries on persistent server failures', async () => {
    mockAuthenticatedGets()
    const csvFile = new File(['1234567890'], 'server_down.csv', { type: 'text/csv' })
    vi.spyOn(apiClient, 'POST').mockResolvedValue(
      asPostResult({
        data: {
          batch_id: BATCH_ID,
          facility_id: FACILITY_ID,
          report_type: 'amr_culture',
          original_filename: 'server_down.csv',
          content_type: 'text/csv',
          file_size_bytes: 10,
          chunk_size_bytes: 10,
          total_chunks: 1,
          upload_state: 'uploading',
          status: 'uploaded',
          created_at: '2026-12-23T09:15:00Z',
        } satisfies UploadInitResponse,
        error: undefined,
        response: new Response(null, { status: 201 }),
      }),
    )
    const putSpy = vi.spyOn(apiClient, 'PUT').mockResolvedValue(
      asPutResult({
        data: undefined,
        error: undefined,
        response: new Response(null, { status: 503 }),
      }),
    )

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()
    await user.upload(screen.getByLabelText('Choose lab report file'), csvFile)
    await user.click(screen.getByRole('button', { name: 'Upload Report' }))

    expect(await screen.findByRole('alert', undefined, { timeout: 3500 })).toHaveTextContent(
      'Unable to upload chunk 1. (server error 503).',
    )
    expect(putSpy).toHaveBeenCalledTimes(4)
  })

  it('infers valid MIME types for Android pickers and rejects files over 25 MB inline', async () => {
    expect(resolveUploadContentType({ name: 'report.csv', type: '' })).toBe('text/csv')
    expect(
      resolveUploadContentType({ name: 'report.csv', type: 'text/comma-separated-values' }),
    ).toBe('text/csv')
    expect(
      resolveUploadContentType({ name: 'weekly.xlsx', type: 'application/octet-stream' }),
    ).toBe('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    expect(resolveUploadContentType({ name: 'weekly.xlsx', type: 'application/zip' })).toBe(
      'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    expect(resolveUploadContentType({ name: 'slip.jpg', type: 'image/pjpeg' })).toBe('image/jpeg')
    expect(resolveUploadContentType({ name: 'disguised.png', type: 'application/pdf' })).toBe(
      'application/pdf',
    )

    mockAuthenticatedGets()
    const postSpy = vi.spyOn(apiClient, 'POST')
    renderUploadPage()

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()

    const oversizedFile = new File(['x'], 'huge.pdf', { type: 'application/pdf' })
    Object.defineProperty(oversizedFile, 'size', { value: MAX_UPLOAD_BYTES + 1 })
    fireEvent.change(screen.getByLabelText('Choose lab report file'), {
      target: { files: [oversizedFile] },
    })

    expect(screen.getByRole('alert')).toHaveTextContent('maximum upload size')
    expect(screen.getByRole('button', { name: 'Upload Report' })).toBeDisabled()
    expect(postSpy).not.toHaveBeenCalled()
  })

  it('displays error banner with retry when recent batches fail to load and toggles mobile drawer', async () => {
    let batchFetchAttempts = 0
    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      batchFetchAttempts += 1
      if (batchFetchAttempts === 1) {
        return asGetResult({
          data: undefined,
          error: { detail: 'Database temporarily unavailable.' },
          response: new Response(null, { status: 503 }),
        })
      }
      return asGetResult({
        data: {
          ...EMPTY_BATCHES_PAGE,
          items: [SAMPLE_BATCH_UPLOADED],
          total: 1,
          counts: { ...EMPTY_BATCHES_PAGE.counts, all: 1, uploaded: 1 },
        },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Database temporarily unavailable.',
    )

    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('weekly_amr_w51.csv')).toBeInTheDocument()

    const menuButton = screen.getByRole('button', { name: 'Open navigation' })
    expect(menuButton).toHaveAttribute('aria-expanded', 'false')
    await user.click(menuButton)
    expect(menuButton).toHaveAttribute('aria-expanded', 'true')
    await user.keyboard('{Escape}')
    expect(menuButton).toHaveAttribute('aria-expanded', 'false')
  })

  it('ignores file replacement mid-upload and cleans up server batch if init resolves after abort', async () => {
    mockAuthenticatedGets()

    const firstFile = new File(['ABCDEFGHIJ'], 'first_report.csv', { type: 'text/csv' })
    const secondFile = new File(['1234567890'], 'second_report.csv', { type: 'text/csv' })

    let resolveInit!: (value: Awaited<ReturnType<typeof apiClient.POST>>) => void
    const pendingInit = new Promise<Awaited<ReturnType<typeof apiClient.POST>>>((resolve) => {
      resolveInit = resolve
    })

    const postSpy = vi.spyOn(apiClient, 'POST').mockImplementation(async (path) => {
      if (path === '/api/v1/uploads/init') {
        return pendingInit
      }
      return asPostResult({
        data: { ...SAMPLE_BATCH_ABORTED, id: BATCH_ID },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()
    await user.upload(screen.getByLabelText('Choose lab report file'), firstFile)
    await user.click(screen.getByRole('button', { name: 'Upload Report' }))

    const cancelButton = await screen.findByRole('button', { name: 'Cancel upload' })
    fireEvent.change(screen.getByLabelText('Choose lab report file'), {
      target: { files: [secondFile] },
    })
    expect(screen.getByText('first_report.csv')).toBeInTheDocument()
    expect(screen.queryByText('second_report.csv')).not.toBeInTheDocument()

    await user.click(cancelButton)
    expect(await screen.findByText('Upload cancelled.')).toBeInTheDocument()

    await act(async () => {
      resolveInit(
        asPostResult({
          data: {
            batch_id: BATCH_ID,
            facility_id: FACILITY_ID,
            report_type: 'amr_culture',
            original_filename: 'first_report.csv',
            content_type: 'text/csv',
            file_size_bytes: 10,
            chunk_size_bytes: 10,
            total_chunks: 1,
            upload_state: 'uploading',
            status: 'uploaded',
            created_at: '2026-12-23T09:15:00Z',
          } satisfies UploadInitResponse,
          error: undefined,
          response: new Response(null, { status: 201 }),
        }),
      )
    })

    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith(
        '/api/v1/uploads/{batch_id}/abort',
        expect.objectContaining({ params: { path: { batch_id: BATCH_ID } } }),
      )
    })
  })

  it('shows accurate 0-of-N summary for empty slices and debounces search reset from page 2 in one request', async () => {
    const batchQueries: Array<{ page?: number; search?: string } | undefined> = []
    vi.spyOn(apiClient, 'GET').mockImplementation(async (path, options) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      const query = (
        options as { params?: { query?: { page?: number; search?: string } } } | undefined
      )?.params?.query
      batchQueries.push(query)
      const page = query?.page ?? 1
      return asGetResult({
        data: {
          items: page === 1 && !query?.search ? [SAMPLE_BATCH_UPLOADED] : [],
          total: 14,
          total_pages: 2,
          page,
          limit: 10,
          counts: { ...EMPTY_BATCHES_PAGE.counts, all: 14, uploaded: 14 },
        } satisfies PaginatedUploadBatchResponse,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByText('Showing 1–1 of 14 records')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Next page' }))
    expect(await screen.findByText('Showing 0 of 14 records')).toBeInTheDocument()
    expect(screen.queryByText(/Showing \d+–0 of 14 records/)).not.toBeInTheDocument()

    const callsBeforeSearch = batchQueries.length

    await user.type(screen.getByPlaceholderText('Search by filename or MIME type…'), 'csv')
    await waitFor(
      () => {
        expect(batchQueries).toHaveLength(callsBeforeSearch + 1)
        expect(batchQueries[batchQueries.length - 1]).toEqual(
          expect.objectContaining({ page: 1, search: 'csv' }),
        )
      },
      { timeout: 1500 },
    )
  })

  it('polls actively processing batches every 5s and stops automatically once all batches settle', async () => {
    vi.useFakeTimers()
    try {
      let pollCallCount = 0
      vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
        if (path === '/api/v1/auth/me') {
          return asGetResult({
            data: LAB_TECH_USER,
            error: undefined,
            response: new Response(null, { status: 200 }),
          })
        }
        pollCallCount += 1
        if (pollCallCount === 1) {
          return asGetResult({
            data: {
              ...EMPTY_BATCHES_PAGE,
              items: [SAMPLE_BATCH_UPLOADED],
              total: 1,
              counts: { ...EMPTY_BATCHES_PAGE.counts, all: 1, uploaded: 1 },
            },
            error: undefined,
            response: new Response(null, { status: 200 }),
          })
        }
        if (pollCallCount === 2) {
          return asGetResult({
            data: {
              ...EMPTY_BATCHES_PAGE,
              items: [{ ...SAMPLE_BATCH_UPLOADED, status: 'parsing' }],
              total: 1,
              counts: { ...EMPTY_BATCHES_PAGE.counts, all: 1, parsing: 1 },
            },
            error: undefined,
            response: new Response(null, { status: 200 }),
          })
        }
        return asGetResult({
          data: {
            ...EMPTY_BATCHES_PAGE,
            items: [
              {
                ...SAMPLE_BATCH_UPLOADED,
                status: 'scrubbed',
                scrub_summary: {
                  parser_used: 'csv',
                  ocr_used: false,
                  total_redactions: 9,
                  error_code: null,
                },
              },
            ],
            total: 1,
            counts: { ...EMPTY_BATCHES_PAGE.counts, all: 1, scrubbed: 1 },
          },
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      })

      renderUploadPage()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(screen.getByText('weekly_amr_w51.csv')).toBeInTheDocument()
      expect(pollCallCount).toBe(1)
      expect(
        screen.getByText(/Auto-updating every 5 seconds while uploaded reports are parsing/i),
      ).toBeInTheDocument()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(ACTIVE_BATCH_POLL_INTERVAL_MS)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(pollCallCount).toBe(2)
      const rowDuringParsing = screen.getByText('weekly_amr_w51.csv').closest('tr') as HTMLElement
      expect(within(rowDuringParsing).getByText('Parsing')).toBeInTheDocument()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(ACTIVE_BATCH_POLL_INTERVAL_MS)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(pollCallCount).toBe(3)
      const settledRow = screen.getByText('weekly_amr_w51.csv').closest('tr') as HTMLElement
      expect(within(settledRow).getByText('Scrubbed')).toBeInTheDocument()
      expect(within(settledRow).getByText('CSV Parser • 9 redactions')).toBeInTheDocument()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(ACTIVE_BATCH_POLL_INTERVAL_MS * 3)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(pollCallCount).toBe(3)
    } finally {
      vi.useRealTimers()
    }
  })

  it('opens count-only Processing & Privacy Summary modal without rendering raw PII or scrubbed_text', async () => {
    const getSpy = vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      if (path === '/api/v1/uploads/batches/{batch_id}') {
        return asGetResult({
          data: {
            ...SAMPLE_SCRUBBED_DETAIL,
            scrubbed_text: 'SYNTHETIC_INTERNAL_TEXT_MUST_NEVER_RENDER Juma Mwakalinga +255712000111',
          },
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return asGetResult({
        data: {
          ...EMPTY_BATCHES_PAGE,
          items: [SAMPLE_BATCH_SCRUBBED],
          total: 1,
          counts: { ...EMPTY_BATCHES_PAGE.counts, all: 1, scrubbed: 1 },
        },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByText('sw_scanned_report.pdf')).toBeInTheDocument()
    expect(screen.getByText('Scanned PDF (OCR) • 12 redactions')).toBeInTheDocument()

    const scrubbedRow = screen.getByText('sw_scanned_report.pdf').closest('tr') as HTMLElement
    expect(
      within(scrubbedRow).queryByRole('button', { name: 'Retry Processing' }),
    ).not.toBeInTheDocument()

    await user.click(within(scrubbedRow).getByRole('button', { name: 'Privacy Summary' }))

    const dialog = await screen.findByRole('dialog', { name: 'Processing & Privacy Summary' })
    expect(getSpy).toHaveBeenCalledWith(
      '/api/v1/uploads/batches/{batch_id}',
      expect.objectContaining({
        params: { path: { batch_id: SAMPLE_BATCH_SCRUBBED.id } },
      }),
    )

    expect(await within(dialog).findByText('Scanned PDF (OCR)')).toBeInTheDocument()
    expect(within(dialog).getByText('Tesseract (EN + SW)')).toBeInTheDocument()
    expect(within(dialog).getByText('Total Redactions')).toBeInTheDocument()
    expect(within(dialog).getByText('12')).toBeInTheDocument()
    expect(within(dialog).getByText('Lab IDs Hashed')).toBeInTheDocument()
    expect(within(dialog).getByText('Person')).toBeInTheDocument()
    expect(within(dialog).getByText('Phone')).toBeInTheDocument()
    expect(within(dialog).getByText('Lab Number')).toBeInTheDocument()
    expect(within(dialog).getByText('Email')).toBeInTheDocument()
    expect(within(dialog).getByText('ID Number')).toBeInTheDocument()
    expect(within(dialog).getByText('Address')).toBeInTheDocument()

    expect(dialog.textContent).not.toContain('SYNTHETIC_INTERNAL_TEXT_MUST_NEVER_RENDER')
    expect(dialog.textContent).not.toContain('Juma Mwakalinga')
    expect(dialog.textContent).not.toContain('+255712000111')

    await user.click(within(dialog).getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows sanitized failure details in modal and retries failed batch cleanly with toast & refresh', async () => {
    let reprocessed = false
    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      if (path === '/api/v1/uploads/batches/{batch_id}') {
        return asGetResult({
          data: reprocessed
            ? {
                ...SAMPLE_FAILED_DETAIL,
                upload_state: 'completed',
                status: 'uploaded',
                scrub_summary: null,
                scrub_report_json: null,
              }
            : SAMPLE_FAILED_DETAIL,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return asGetResult({
        data: {
          ...EMPTY_BATCHES_PAGE,
          items: [
            reprocessed
              ? {
                  ...SAMPLE_BATCH_FAILED,
                  upload_state: 'completed',
                  status: 'uploaded',
                  scrub_summary: null,
                }
              : SAMPLE_BATCH_FAILED,
          ],
          total: 1,
          counts: {
            ...EMPTY_BATCHES_PAGE.counts,
            all: 1,
            failed: reprocessed ? 0 : 1,
            uploaded: reprocessed ? 1 : 0,
          },
        },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    let resolveReprocess!: (value: Awaited<ReturnType<typeof apiClient.POST>>) => void
    const pendingReprocess = new Promise<Awaited<ReturnType<typeof apiClient.POST>>>((resolve) => {
      resolveReprocess = resolve
    })
    const postSpy = vi.spyOn(apiClient, 'POST').mockImplementation(async () => pendingReprocess)

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByText('corrupt_scan.pdf')).toBeInTheDocument()
    const failedRow = screen.getByText('corrupt_scan.pdf').closest('tr') as HTMLElement
    expect(within(failedRow).getByText('Failed')).toBeInTheDocument()
    expect(within(failedRow).getByText('corrupted file')).toBeInTheDocument()

    await user.click(within(failedRow).getByRole('button', { name: 'Privacy Summary' }))
    const dialog = await screen.findByRole('dialog', { name: 'Processing & Privacy Summary' })
    expect(
      await within(dialog).findByText('Uploaded file could not be read or appears corrupted.'),
    ).toBeInTheDocument()
    expect(within(dialog).getByText('corrupted_file')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Retry Processing' }))
    expect(within(dialog).getByRole('button', { name: 'Retrying…' })).toBeDisabled()
    expect(postSpy).toHaveBeenCalledWith(
      '/api/v1/uploads/batches/{batch_id}/reprocess',
      expect.objectContaining({
        params: { path: { batch_id: SAMPLE_BATCH_FAILED.id } },
      }),
    )

    reprocessed = true
    await act(async () => {
      resolveReprocess(
        asPostResult({
          data: {
            ...SAMPLE_BATCH_FAILED,
            upload_state: 'completed',
            status: 'uploaded',
            scrub_summary: null,
          },
          error: undefined,
          response: new Response(null, { status: 202 }),
        }),
      )
    })

    expect(
      await screen.findByText(
        'Batch queued for reprocessing. Live status updates will refresh automatically.',
      ),
    ).toBeInTheDocument()

    await waitFor(() => {
      const table = screen.getByRole('table')
      const updatedRow = within(table).getByText('corrupt_scan.pdf').closest('tr') as HTMLElement
      expect(within(updatedRow).getByText('Uploaded')).toBeInTheDocument()
      expect(within(dialog).getByText('Uploaded', { selector: '.status-badge' })).toBeInTheDocument()
      expect(
        within(dialog).getByText(/Queued for server-side parsing and PII scrubbing/i),
      ).toBeInTheDocument()
    })
  })

  it('polls inside the open Privacy Summary modal while processing and handles detail fetch errors', async () => {
    vi.useFakeTimers()
    try {
      let detailCalls = 0
      vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
        if (path === '/api/v1/auth/me') {
          return asGetResult({
            data: LAB_TECH_USER,
            error: undefined,
            response: new Response(null, { status: 200 }),
          })
        }
        if (path === '/api/v1/uploads/batches/{batch_id}') {
          detailCalls += 1
          if (detailCalls === 1) {
            return asGetResult({
              data: undefined,
              error: { detail: 'Temporary summary fetch error.' },
              response: new Response(null, { status: 503 }),
            })
          }
          if (detailCalls === 2) {
            return asGetResult({
              data: {
                ...SAMPLE_BATCH_UPLOADED,
                status: 'parsing',
                scrub_report_json: null,
              } satisfies UploadBatchDetailResponse,
              error: undefined,
              response: new Response(null, { status: 200 }),
            })
          }
          return asGetResult({
            data: {
              ...SAMPLE_SCRUBBED_DETAIL,
              id: SAMPLE_BATCH_UPLOADED.id,
              original_filename: SAMPLE_BATCH_UPLOADED.original_filename,
            },
            error: undefined,
            response: new Response(null, { status: 200 }),
          })
        }
        return asGetResult({
          data: {
            ...EMPTY_BATCHES_PAGE,
            items: [{ ...SAMPLE_BATCH_UPLOADED, status: 'scrubbed' }],
            total: 1,
            counts: { ...EMPTY_BATCHES_PAGE.counts, all: 1, scrubbed: 1 },
          },
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      })

      renderUploadPage()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })

      const row = within(screen.getByRole('table'))
        .getByText('weekly_amr_w51.csv')
        .closest('tr') as HTMLElement
      fireEvent.click(within(row).getByRole('button', { name: 'Privacy Summary' }))

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })

      const dialog = screen.getByRole('dialog', { name: 'Processing & Privacy Summary' })
      expect(within(dialog).getByRole('alert')).toHaveTextContent('Temporary summary fetch error.')

      fireEvent.click(within(dialog).getByRole('button', { name: 'Reload summary' }))
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(detailCalls).toBe(2)
      expect(within(dialog).getByText(/Server is currently parsing/i)).toBeInTheDocument()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(ACTIVE_BATCH_POLL_INTERVAL_MS)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(detailCalls).toBe(3)
      expect(within(dialog).getByText('De-Identification Summary')).toBeInTheDocument()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(ACTIVE_BATCH_POLL_INTERVAL_MS * 3)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(detailCalls).toBe(3)
    } finally {
      vi.useRealTimers()
    }
  })

  it('surfaces error toast when retry processing fails and hides retry for cross-facility backup batches', async () => {
    const crossFacilityFailedBatch: UploadBatchResponse = {
      ...SAMPLE_BATCH_FAILED,
      id: 'eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee',
      facility_id: '99999999-9999-9999-9999-999999999999',
      original_filename: 'backup_facility_failed.pdf',
    }

    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: { ...LAB_TECH_USER, role_key: 'lab_supervisor', role_name: 'Lab Supervisor' },
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      if (path === '/api/v1/uploads/batches/{batch_id}') {
        return asGetResult({
          data: {
            ...SAMPLE_FAILED_DETAIL,
            ...crossFacilityFailedBatch,
          },
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return asGetResult({
        data: {
          ...EMPTY_BATCHES_PAGE,
          items: [SAMPLE_BATCH_FAILED, crossFacilityFailedBatch],
          total: 2,
          counts: { ...EMPTY_BATCHES_PAGE.counts, all: 2, failed: 2 },
        },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    vi.spyOn(apiClient, 'POST').mockResolvedValue(
      asPostResult({
        data: undefined,
        error: { detail: 'Cannot reprocess batch without an encrypted uploaded file.' },
        response: new Response(null, { status: 400 }),
      }),
    )

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByText('corrupt_scan.pdf')).toBeInTheDocument()
    expect(screen.getByText('backup_facility_failed.pdf')).toBeInTheDocument()

    const backupRow = screen.getByText('backup_facility_failed.pdf').closest('tr') as HTMLElement
    expect(
      within(backupRow).queryByRole('button', { name: 'Retry Processing' }),
    ).not.toBeInTheDocument()
    await user.click(within(backupRow).getByRole('button', { name: 'Privacy Summary' }))
    const backupDialog = await screen.findByRole('dialog', { name: 'Processing & Privacy Summary' })
    expect(
      await within(backupDialog).findByText('Uploaded file could not be read or appears corrupted.'),
    ).toBeInTheDocument()
    expect(
      within(backupDialog).queryByRole('button', { name: 'Retry Processing' }),
    ).not.toBeInTheDocument()
    await user.click(within(backupDialog).getByRole('button', { name: 'Close' }))

    const ownRow = screen.getByText('corrupt_scan.pdf').closest('tr') as HTMLElement
    await user.click(within(ownRow).getByRole('button', { name: 'Retry Processing' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Cannot reprocess batch without an encrypted uploaded file.',
    )
    expect(within(ownRow).getByRole('button', { name: 'Retry Processing' })).toBeEnabled()
  })

  it('locks modal dismissal during retry and refreshes filtered table counts when modal settles', async () => {
    vi.useFakeTimers()
    try {
      let stage: 'failed' | 'uploaded' | 'parsing' | 'scrubbed' = 'failed'
      let detailFetchesAfterRetry = 0

      vi.spyOn(apiClient, 'GET').mockImplementation(async (path, options) => {
        if (path === '/api/v1/auth/me') {
          return asGetResult({
            data: LAB_TECH_USER,
            error: undefined,
            response: new Response(null, { status: 200 }),
          })
        }
        if (path === '/api/v1/uploads/batches/{batch_id}') {
          if (stage !== 'failed') {
            detailFetchesAfterRetry += 1
            if (detailFetchesAfterRetry === 2) {
              stage = 'parsing'
            } else if (detailFetchesAfterRetry >= 3) {
              stage = 'scrubbed'
            }
          }
          if (stage === 'failed') {
            return asGetResult({
              data: SAMPLE_FAILED_DETAIL,
              error: undefined,
              response: new Response(null, { status: 200 }),
            })
          }
          if (stage === 'uploaded' || stage === 'parsing') {
            return asGetResult({
              data: {
                ...SAMPLE_FAILED_DETAIL,
                upload_state: 'completed',
                status: stage,
                scrub_summary: null,
                scrub_report_json: null,
              },
              error: undefined,
              response: new Response(null, { status: 200 }),
            })
          }
          return asGetResult({
            data: {
              ...SAMPLE_SCRUBBED_DETAIL,
              id: SAMPLE_BATCH_FAILED.id,
              original_filename: SAMPLE_BATCH_FAILED.original_filename,
            },
            error: undefined,
            response: new Response(null, { status: 200 }),
          })
        }

        const query = (
          options as { params?: { query?: { upload_state?: string } } } | undefined
        )?.params?.query
        const isFailedTab = query?.upload_state === 'failed'
        const counts = {
          ...EMPTY_BATCHES_PAGE.counts,
          all: 1,
          failed: stage === 'failed' ? 1 : 0,
          uploaded: stage === 'uploaded' ? 1 : 0,
          parsing: stage === 'parsing' ? 1 : 0,
          scrubbed: stage === 'scrubbed' ? 1 : 0,
        }
        const items =
          stage === 'failed'
            ? [SAMPLE_BATCH_FAILED]
            : isFailedTab
              ? []
              : [
                  {
                    ...SAMPLE_BATCH_FAILED,
                    upload_state: 'completed' as const,
                    status: stage,
                    scrub_summary: stage === 'scrubbed' ? SAMPLE_BATCH_SCRUBBED.scrub_summary : null,
                  },
                ]

        return asGetResult({
          data: {
            ...EMPTY_BATCHES_PAGE,
            items,
            total: items.length,
            counts,
          },
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      })

      let resolveReprocess!: (value: Awaited<ReturnType<typeof apiClient.POST>>) => void
      const pendingReprocess = new Promise<Awaited<ReturnType<typeof apiClient.POST>>>((resolve) => {
        resolveReprocess = resolve
      })
      vi.spyOn(apiClient, 'POST').mockImplementation(async () => pendingReprocess)

      renderUploadPage()
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })

      const filterGroup = screen.getByRole('group', { name: 'Filter uploads by status' })
      fireEvent.click(within(filterGroup).getByRole('button', { name: /Failed\s*1/i }))
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })

      const failedRow = within(screen.getByRole('table'))
        .getByText('corrupt_scan.pdf')
        .closest('tr') as HTMLElement
      fireEvent.click(within(failedRow).getByRole('button', { name: 'Privacy Summary' }))
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })

      const dialog = screen.getByRole('dialog', { name: 'Processing & Privacy Summary' })
      fireEvent.click(within(dialog).getByRole('button', { name: 'Retry Processing' }))

      expect(within(dialog).getByRole('button', { name: 'Close' })).toBeDisabled()
      expect(within(dialog).getByRole('button', { name: 'Close dialog' })).toBeDisabled()
      fireEvent.keyDown(window, { key: 'Escape' })
      expect(screen.getByRole('dialog', { name: 'Processing & Privacy Summary' })).toBeInTheDocument()

      stage = 'uploaded'
      await act(async () => {
        resolveReprocess(
          asPostResult({
            data: {
              ...SAMPLE_BATCH_FAILED,
              upload_state: 'completed',
              status: 'uploaded',
              scrub_summary: null,
            },
            error: undefined,
            response: new Response(null, { status: 202 }),
          }),
        )
        await vi.advanceTimersByTimeAsync(0)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })

      expect(within(dialog).getByRole('button', { name: 'Close' })).toBeEnabled()
      expect(within(filterGroup).getByRole('button', { name: /Uploaded\s*1/i })).toBeInTheDocument()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(ACTIVE_BATCH_POLL_INTERVAL_MS)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(within(filterGroup).getByRole('button', { name: /Parsing\s*1/i })).toBeInTheDocument()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(ACTIVE_BATCH_POLL_INTERVAL_MS)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(within(dialog).getByText('De-Identification Summary')).toBeInTheDocument()
      expect(within(filterGroup).getByRole('button', { name: /Scrubbed\s*1/i })).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows accurate failure metadata for failed image uploads and disables cross-batch retry while busy', async () => {
    const failedImageBatch: UploadBatchResponse = {
      ...SAMPLE_BATCH_FAILED,
      id: 'ffffffff-ffff-ffff-ffff-ffffffffffff',
      original_filename: 'corrupt_photo.png',
      content_type: 'image/png',
      scrub_summary: {
        parser_used: 'image_ocr',
        ocr_used: false,
        total_redactions: 0,
        error_code: null,
      },
    }

    const failedImageDetail: UploadBatchDetailResponse = {
      ...failedImageBatch,
      scrub_report_json: {
        ...SAMPLE_FAILED_DETAIL.scrub_report_json!,
        parser_used: 'image_ocr',
        ocr_used: false,
        ocr_engine: null,
        error_code: 'corrupted_file',
        error_message: 'Uploaded file could not be read or appears corrupted.',
      },
    }

    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      if (path === '/api/v1/uploads/batches/{batch_id}') {
        return asGetResult({
          data: failedImageDetail,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return asGetResult({
        data: {
          ...EMPTY_BATCHES_PAGE,
          items: [SAMPLE_BATCH_FAILED, failedImageBatch],
          total: 2,
          counts: { ...EMPTY_BATCHES_PAGE.counts, all: 2, failed: 2 },
        },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    let resolveRetry!: (value: Awaited<ReturnType<typeof apiClient.POST>>) => void
    const pendingRetry = new Promise<Awaited<ReturnType<typeof apiClient.POST>>>((resolve) => {
      resolveRetry = resolve
    })
    vi.spyOn(apiClient, 'POST').mockImplementation(async () => pendingRetry)

    const user = userEvent.setup()
    renderUploadPage()

    expect(await screen.findByText('corrupt_photo.png')).toBeInTheDocument()
    const imageRow = screen.getByText('corrupt_photo.png').closest('tr') as HTMLElement
    expect(within(imageRow).queryByText(/Image OCR • 0 redactions/i)).not.toBeInTheDocument()

    const pdfRow = screen.getByText('corrupt_scan.pdf').closest('tr') as HTMLElement
    await user.click(within(pdfRow).getByRole('button', { name: 'Retry Processing' }))

    await user.click(within(imageRow).getByRole('button', { name: 'Privacy Summary' }))
    const dialog = await screen.findByRole('dialog', { name: 'Processing & Privacy Summary' })
    expect(await within(dialog).findByText('Image OCR')).toBeInTheDocument()
    expect(within(dialog).getByText('Not run')).toBeInTheDocument()
    expect(within(dialog).queryByText('Not required (direct text)')).not.toBeInTheDocument()
    expect(within(dialog).getByText('Failed At')).toBeInTheDocument()
    expect(within(dialog).queryByText('Processed')).not.toBeInTheDocument()

    expect(within(dialog).getByRole('button', { name: 'Retry Processing' })).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: 'Close' })).toBeEnabled()

    await user.click(within(dialog).getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    await act(async () => {
      resolveRetry(
        asPostResult({
          data: {
            ...SAMPLE_BATCH_FAILED,
            upload_state: 'completed',
            status: 'uploaded',
            scrub_summary: null,
          },
          error: undefined,
          response: new Response(null, { status: 202 }),
        }),
      )
    })
  })
})
