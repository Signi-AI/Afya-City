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
  MAX_UPLOAD_BYTES,
  computeSha256Hex,
  resolveUploadContentType,
} from './api/uploads'

type CurrentUserResponse = components['schemas']['CurrentUserResponse']
type UploadBatchResponse = components['schemas']['UploadBatchResponse']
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
})
