import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { ACCESS_TOKEN_KEY, apiClient, authMiddleware } from './api/client'
import type { components } from './api/schema'

type CurrentUserResponse = components['schemas']['CurrentUserResponse']
type LoginResponse =
  | components['schemas']['TokenLoginResponse']
  | components['schemas']['MfaChallengeResponse']
type TotpSetupResponse = components['schemas']['TotpSetupResponse']
type TotpVerifyResponse = components['schemas']['TotpVerifyResponse']

const LAB_TECH_USER: CurrentUserResponse = {
  id: '11111111-1111-1111-1111-111111111111',
  username: 'labtech1',
  email: 'labtech1@afyacity.test',
  full_name: 'Sample Lab Tech',
  role_key: 'lab_tech',
  role_name: 'Lab Technician',
  facility_id: '22222222-2222-2222-2222-222222222222',
  is_active: true,
  requires_totp: false,
  totp_enabled: false,
  last_login_at: '2026-12-22T10:00:00Z',
}

const ADMIN_USER: CurrentUserResponse = {
  id: '33333333-3333-3333-3333-333333333333',
  username: 'sysadmin',
  email: 'admin@afyacity.test',
  full_name: 'System Admin',
  role_key: 'admin',
  role_name: 'System Administrator',
  facility_id: null,
  is_active: true,
  requires_totp: true,
  totp_enabled: true,
  last_login_at: '2026-12-22T10:00:00Z',
}

const CMOH_USER: CurrentUserResponse = {
  id: '44444444-4444-4444-4444-444444444444',
  username: 'cmoh1',
  email: 'cmoh@afyacity.test',
  full_name: 'City Medical Officer',
  role_key: 'cmoh',
  role_name: 'City Medical Officer of Health',
  facility_id: null,
  is_active: true,
  requires_totp: true,
  totp_enabled: true,
  last_login_at: '2026-12-22T10:00:00Z',
}

function asGetResult(result: unknown): Awaited<ReturnType<typeof apiClient.GET>> {
  return result as Awaited<ReturnType<typeof apiClient.GET>>
}

function asPostResult(result: unknown): Awaited<ReturnType<typeof apiClient.POST>> {
  return result as Awaited<ReturnType<typeof apiClient.POST>>
}

function renderApp(initialEntries: string[] = ['/login']) {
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
      <MemoryRouter initialEntries={initialEntries}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Auth flow and route guards', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it('awaits /api/v1/auth/me before navigating lab_tech to /upload without redirect race', async () => {
    let resolveMe!: (value: Awaited<ReturnType<typeof apiClient.GET>>) => void
    const mePromise = new Promise<Awaited<ReturnType<typeof apiClient.GET>>>((resolve) => {
      resolveMe = resolve
    })

    const postSpy = vi.spyOn(apiClient, 'POST').mockResolvedValue(
      asPostResult({
        data: {
          mfa_required: false,
          access_token: 'lab-tech-jwt',
          token_type: 'bearer',
          expires_in: 28800,
        } satisfies LoginResponse,
        error: undefined,
        response: new Response(null, { status: 200 }),
      }),
    )
    const getSpy = vi.spyOn(apiClient, 'GET').mockReturnValue(mePromise)

    const user = userEvent.setup()
    renderApp(['/login'])

    await user.type(screen.getByLabelText('Email or username'), 'labtech1')
    await user.type(screen.getByLabelText('Password'), 'SyntheticPass123!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith('/api/v1/auth/login', {
        body: { identifier: 'labtech1', password: 'SyntheticPass123!' },
      })
      expect(getSpy).toHaveBeenCalledWith('/api/v1/auth/me')
    })

    expect(localStorage.getItem(ACCESS_TOKEN_KEY)).toBe('lab-tech-jwt')
    expect(screen.getByRole('button', { name: 'Signing in…' })).toBeDisabled()

    await act(async () => {
      resolveMe(
        asGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        }),
      )
    })

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()
    expect(screen.getByText('Sample Lab Tech')).toBeInTheDocument()
  })

  it('guides unenrolled admin through mandatory TOTP setup and verify without storing mfa_token', async () => {
    const setupData: TotpSetupResponse = {
      secret: 'JBSWY3DPEHPK3PXP',
      provisioning_uri: 'otpauth://totp/AfyaCity%20AI:admin@afyacity.test?secret=JBSWY3DPEHPK3PXP',
    }

    const postSpy = vi.spyOn(apiClient, 'POST').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/login') {
        return asPostResult({
          data: {
            mfa_required: true,
            totp_enrolled: false,
            mfa_token: 'short-lived-mfa-token',
            token_type: 'mfa_challenge',
            expires_in: 600,
          } satisfies LoginResponse,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      if (path === '/api/v1/auth/totp/setup') {
        return asPostResult({
          data: setupData,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return asPostResult({
        data: {
          access_token: 'admin-full-jwt',
          token_type: 'bearer',
          expires_in: 28800,
        } satisfies TotpVerifyResponse,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })
    vi.spyOn(apiClient, 'GET').mockResolvedValue(
      asGetResult({
        data: ADMIN_USER,
        error: undefined,
        response: new Response(null, { status: 200 }),
      }),
    )

    const user = userEvent.setup()
    renderApp(['/login'])

    await user.type(screen.getByLabelText('Email or username'), 'admin@afyacity.test')
    await user.type(screen.getByLabelText('Password'), 'AdminPassword123!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(
      await screen.findByRole('heading', { name: 'Set up two-factor authentication' }),
    ).toBeInTheDocument()
    const qrCode = screen.getByRole('img', { name: 'Authenticator app QR code' })
    expect(qrCode).toBeInTheDocument()
    expect(qrCode.tagName.toLowerCase()).toBe('svg')
    expect(screen.getByText(setupData.secret)).toBeInTheDocument()
    expect(screen.getByText(setupData.provisioning_uri)).toBeInTheDocument()
    expect(localStorage.getItem(ACCESS_TOKEN_KEY)).toBeNull()
    expect(postSpy).toHaveBeenCalledWith('/api/v1/auth/totp/setup', {
      headers: { Authorization: 'Bearer short-lived-mfa-token' },
    })

    await user.type(screen.getByLabelText('6-digit authenticator code'), '123456')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))

    expect(await screen.findByRole('heading', { name: 'Admin & Facilities' })).toBeInTheDocument()
    expect(postSpy).toHaveBeenCalledWith('/api/v1/auth/totp/verify', {
      body: { code: '123456' },
      headers: { Authorization: 'Bearer short-lived-mfa-token' },
    })
    expect(localStorage.getItem(ACCESS_TOKEN_KEY)).toBe('admin-full-jwt')
  })

  it('skips /totp/setup for enrolled cmoh and routes to /alerts after verification', async () => {
    const postSpy = vi.spyOn(apiClient, 'POST').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/login') {
        return asPostResult({
          data: {
            mfa_required: true,
            totp_enrolled: true,
            mfa_token: 'cmoh-mfa-token',
            token_type: 'mfa_challenge',
            expires_in: 600,
          } satisfies LoginResponse,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return asPostResult({
        data: {
          access_token: 'cmoh-full-jwt',
          token_type: 'bearer',
          expires_in: 28800,
        } satisfies TotpVerifyResponse,
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })
    vi.spyOn(apiClient, 'GET').mockResolvedValue(
      asGetResult({
        data: CMOH_USER,
        error: undefined,
        response: new Response(null, { status: 200 }),
      }),
    )

    const user = userEvent.setup()
    renderApp(['/login'])

    await user.type(screen.getByLabelText('Email or username'), 'cmoh1')
    await user.type(screen.getByLabelText('Password'), 'CmohPassword123!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(
      await screen.findByRole('heading', { name: 'Two-factor verification' }),
    ).toBeInTheDocument()
    expect(postSpy).not.toHaveBeenCalledWith('/api/v1/auth/totp/setup', expect.anything())

    await user.type(screen.getByLabelText('6-digit authenticator code'), '654321')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))

    expect(await screen.findByRole('heading', { name: 'CMOH Alerts' })).toBeInTheDocument()
    expect(localStorage.getItem(ACCESS_TOKEN_KEY)).toBe('cmoh-full-jwt')
  })

  it('shows inline error alerts on 401/429 login failures and invalid TOTP code', async () => {
    vi.spyOn(apiClient, 'POST')
      .mockResolvedValueOnce(
        asPostResult({
          data: undefined,
          error: { detail: 'Invalid credentials.' },
          response: new Response(null, { status: 401 }),
        }),
      )
      .mockResolvedValueOnce(
        asPostResult({
          data: undefined,
          error: { detail: 'Too many failed authentication attempts.' },
          response: new Response(null, {
            status: 429,
            headers: { 'Retry-After': '120' },
          }),
        }),
      )
      .mockResolvedValueOnce(
        asPostResult({
          data: {
            mfa_required: true,
            totp_enrolled: true,
            mfa_token: 'retry-mfa-token',
            token_type: 'mfa_challenge',
            expires_in: 600,
          } satisfies LoginResponse,
          error: undefined,
          response: new Response(null, { status: 200 }),
        }),
      )
      .mockResolvedValueOnce(
        asPostResult({
          data: undefined,
          error: { detail: 'Invalid TOTP code.' },
          response: new Response(null, { status: 401 }),
        }),
      )

    const user = userEvent.setup()
    renderApp(['/login'])

    await user.type(screen.getByLabelText('Email or username'), 'labtech1')
    await user.type(screen.getByLabelText('Password'), 'WrongPassword!')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid credentials.')

    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Too many attempts. Please wait 120 seconds and try again.',
    )

    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(
      await screen.findByRole('heading', { name: 'Two-factor verification' }),
    ).toBeInTheDocument()

    await user.type(screen.getByLabelText('6-digit authenticator code'), '000000')
    await user.click(screen.getByRole('button', { name: 'Verify code' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid TOTP code.')
    expect(screen.getByRole('heading', { name: 'Two-factor verification' })).toBeInTheDocument()
  })

  it('clears session and redirects to /login on global auth:unauthorized event', async () => {
    localStorage.setItem(ACCESS_TOKEN_KEY, 'active-token')
    vi.spyOn(apiClient, 'GET').mockResolvedValue(
      asGetResult({
        data: LAB_TECH_USER,
        error: undefined,
        response: new Response(null, { status: 200 }),
      }),
    )

    renderApp(['/upload'])
    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()

    act(() => {
      window.dispatchEvent(new Event('auth:unauthorized'))
    })

    expect(
      await screen.findByRole('heading', { name: 'Sign in to AfyaCity AI' }),
    ).toBeInTheDocument()
    expect(localStorage.getItem(ACCESS_TOKEN_KEY)).toBeNull()
  })

  it('blocks unauthorized role access and clears session on Sign out', async () => {
    localStorage.setItem(ACCESS_TOKEN_KEY, 'lab-tech-jwt')
    vi.spyOn(apiClient, 'GET').mockResolvedValue(
      asGetResult({
        data: LAB_TECH_USER,
        error: undefined,
        response: new Response(null, { status: 200 }),
      }),
    )
    const postSpy = vi.spyOn(apiClient, 'POST').mockResolvedValue(
      asPostResult({
        data: { status: 'logged_out' },
        error: undefined,
        response: new Response(null, { status: 200 }),
      }),
    )

    const user = userEvent.setup()
    renderApp(['/admin'])

    expect(await screen.findByRole('heading', { name: 'Access restricted' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to my workspace' })).toHaveAttribute(
      'href',
      '/upload',
    )

    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(postSpy).toHaveBeenCalledWith('/api/v1/auth/logout')
    expect(
      await screen.findByRole('heading', { name: 'Sign in to AfyaCity AI' }),
    ).toBeInTheDocument()
    expect(localStorage.getItem(ACCESS_TOKEN_KEY)).toBeNull()
  })

  it('clears cached facility queries on logout so a second user never sees the prior facility batches', async () => {
    const FACILITY_B_LAB_TECH: CurrentUserResponse = {
      ...LAB_TECH_USER,
      id: '55555555-5555-5555-5555-555555555555',
      username: 'labtech2',
      email: 'labtech2@afyacity.test',
      full_name: 'Facility B Lab Tech',
      facility_id: '66666666-6666-6666-6666-666666666666',
    }

    let activeSession: 'a' | 'b' = 'a'
    vi.spyOn(apiClient, 'POST').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/login') {
        return asPostResult({
          data: {
            mfa_required: false,
            access_token: activeSession === 'a' ? 'token-a' : 'token-b',
            token_type: 'bearer',
            expires_in: 28800,
          } satisfies LoginResponse,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return asPostResult({
        data: { detail: 'Signed out' },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return asGetResult({
          data: activeSession === 'a' ? LAB_TECH_USER : FACILITY_B_LAB_TECH,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      if (path === '/api/v1/uploads/batches') {
        if (activeSession === 'a') {
          return asGetResult({
            data: {
              items: [
                {
                  id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
                  facility_id: LAB_TECH_USER.facility_id!,
                  uploaded_by_user_id: LAB_TECH_USER.id,
                  report_type: 'amr_culture',
                  original_filename: 'facility_a_secret_batch.csv',
                  content_type: 'text/csv',
                  file_size_bytes: 512,
                  file_sha256: '0'.repeat(64),
                  total_chunks: 1,
                  received_chunks: 1,
                  upload_state: 'completed',
                  status: 'uploaded',
                  reporting_week_start: '2026-12-21',
                  created_at: '2026-12-22T10:00:00Z',
                  updated_at: '2026-12-22T10:00:00Z',
                },
              ],
              total: 1,
              total_pages: 1,
              page: 1,
              limit: 10,
              counts: { all: 1, uploaded: 1 },
            },
            error: undefined,
            response: new Response(null, { status: 200 }),
          })
        }
        return asGetResult({
          data: {
            items: [],
            total: 0,
            total_pages: 0,
            page: 1,
            limit: 10,
            counts: { all: 0 },
          },
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      throw new Error(`Unexpected GET ${path}`)
    })

    const user = userEvent.setup()
    renderApp(['/login'])

    await user.type(screen.getByLabelText('Email or username'), 'labtech1')
    await user.type(screen.getByLabelText('Password'), 'SyntheticPass!2026')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('facility_a_secret_batch.csv')).toBeInTheDocument()

    activeSession = 'b'
    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(
      await screen.findByRole('heading', { name: 'Sign in to AfyaCity AI' }),
    ).toBeInTheDocument()

    await user.type(screen.getByLabelText('Email or username'), 'labtech2')
    await user.type(screen.getByLabelText('Password'), 'SyntheticPass!2026')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('No uploads yet')).toBeInTheDocument()
    expect(screen.queryByText('facility_a_secret_batch.csv')).not.toBeInTheDocument()
  })
})

describe('authMiddleware', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it('preserves explicit Authorization headers and attaches stored token when absent', () => {
    localStorage.setItem(ACCESS_TOKEN_KEY, 'stored-session-token')

    const explicitRequest = new Request('http://localhost/api/v1/auth/totp/setup', {
      method: 'POST',
      headers: { Authorization: 'Bearer mfa-challenge-token' },
    })
    const processedExplicit = authMiddleware.onRequest?.({
      request: explicitRequest,
      schemaPath: '/api/v1/auth/totp/setup',
      params: {},
      id: '1',
      options: {} as never,
    })
    expect((processedExplicit as Request).headers.get('Authorization')).toBe(
      'Bearer mfa-challenge-token',
    )

    const normalRequest = new Request('http://localhost/api/v1/auth/me', { method: 'GET' })
    const processedNormal = authMiddleware.onRequest?.({
      request: normalRequest,
      schemaPath: '/api/v1/auth/me',
      params: {},
      id: '2',
      options: {} as never,
    })
    expect((processedNormal as Request).headers.get('Authorization')).toBe(
      'Bearer stored-session-token',
    )
  })

  it('ignores expected auth 401s and dispatches auth:unauthorized on protected 401s', () => {
    const unauthorizedListener = vi.fn()
    window.addEventListener('auth:unauthorized', unauthorizedListener)
    localStorage.setItem(ACCESS_TOKEN_KEY, 'stored-session-token')

    const callOnResponse = (url: string, headers?: Record<string, string>) =>
      authMiddleware.onResponse?.({
        request: new Request(url, { method: 'POST', headers }),
        response: new Response(null, { status: 401 }),
        schemaPath: '/api/v1/auth/login',
        params: {},
        id: '1',
        options: {} as never,
      })

    callOnResponse('http://localhost/api/v1/auth/login')
    callOnResponse('http://localhost/api/v1/auth/totp/verify', {
      Authorization: 'Bearer mfa-challenge-token',
    })
    callOnResponse('http://localhost/api/v1/auth/totp/setup', {
      Authorization: 'Bearer mfa-challenge-token',
    })

    expect(unauthorizedListener).not.toHaveBeenCalled()
    expect(localStorage.getItem(ACCESS_TOKEN_KEY)).toBe('stored-session-token')

    callOnResponse('http://localhost/api/v1/auth/me', {
      Authorization: 'Bearer stored-session-token',
    })

    expect(unauthorizedListener).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem(ACCESS_TOKEN_KEY)).toBeNull()

    window.removeEventListener('auth:unauthorized', unauthorizedListener)
  })
})
