import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { ACCESS_TOKEN_KEY, apiClient } from './api/client'
import type { components } from './api/schema'

type HealthResponse = components['schemas']['HealthResponse']
type CurrentUserResponse = components['schemas']['CurrentUserResponse']

const HEALTHY_PAYLOAD: HealthResponse = {
  status: 'ok',
  version: '0.1.0',
  database: 'ok',
  redis: 'ok',
  llm_provider: 'mock',
  llm_model: 'gpt-6',
  active_report_types: ['amr_culture'],
}

const DEGRADED_PAYLOAD: HealthResponse = {
  status: 'degraded',
  version: '0.1.0',
  database: 'error',
  redis: 'ok',
  llm_provider: 'mock',
  llm_model: 'gpt-6',
  active_report_types: ['amr_culture'],
}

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

function mockGetResult(result: unknown): Awaited<ReturnType<typeof apiClient.GET>> {
  return result as Awaited<ReturnType<typeof apiClient.GET>>
}

function renderApp(initialEntries: string[] = ['/']) {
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

describe('App', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it('renders healthy system status from the typed health API', async () => {
    vi.spyOn(apiClient, 'GET').mockResolvedValue(
      mockGetResult({
        data: HEALTHY_PAYLOAD,
        error: undefined,
        response: new Response(null, { status: 200 }),
      }),
    )

    renderApp()

    expect(await screen.findByText('Healthy')).toBeInTheDocument()
    expect(screen.getByText('0.1.0')).toBeInTheDocument()
    expect(screen.getAllByText('ok')).toHaveLength(2)
    expect(screen.getByText(/mock/)).toBeInTheDocument()
    expect(screen.getByText('gpt-6')).toBeInTheDocument()
    expect(screen.getByText('amr_culture')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('renders degraded status and error alert on HTTP 503', async () => {
    vi.spyOn(apiClient, 'GET').mockResolvedValue(
      mockGetResult({
        data: undefined,
        error: DEGRADED_PAYLOAD,
        response: new Response(null, { status: 503 }),
      }),
    )

    renderApp()

    expect(await screen.findByText('Degraded')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('API returned HTTP 503 (degraded)')
    expect(screen.getByText('error')).toBeInTheDocument()
  })

  it('renders error alert when the health request fails', async () => {
    vi.spyOn(apiClient, 'GET').mockRejectedValue(new Error('Backend unreachable'))

    renderApp()

    expect(await screen.findByRole('alert')).toHaveTextContent('Backend unreachable')
  })

  it('refetches system health when Refresh is clicked', async () => {
    const getSpy = vi.spyOn(apiClient, 'GET').mockResolvedValue(
      mockGetResult({
        data: HEALTHY_PAYLOAD,
        error: undefined,
        response: new Response(null, { status: 200 }),
      }),
    )

    const user = userEvent.setup()
    renderApp()

    expect(await screen.findByText('Healthy')).toBeInTheDocument()
    expect(getSpy).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Refresh' }))

    await waitFor(() => {
      expect(getSpy).toHaveBeenCalledTimes(2)
    })
    expect(getSpy).toHaveBeenNthCalledWith(1, '/api/v1/health', expect.any(Object))
    expect(getSpy).toHaveBeenNthCalledWith(2, '/api/v1/health', expect.any(Object))
  })

  it('redirects unauthenticated protected routes to /login and shows minimal nav', () => {
    renderApp(['/upload'])

    expect(screen.getByRole('heading', { name: 'Sign in to AfyaCity AI' })).toBeInTheDocument()

    const nav = screen.getByRole('navigation', { name: 'Primary' })
    expect(within(nav).getByRole('link', { name: 'Health' })).toHaveAttribute('href', '/')
    expect(within(nav).getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/login')
    expect(within(nav).queryByRole('link', { name: 'Admin' })).not.toBeInTheDocument()
  })

  it('renders authorized nav links and protected page for authenticated lab_tech', async () => {
    localStorage.setItem(ACCESS_TOKEN_KEY, 'valid-lab-tech-token')
    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return mockGetResult({
          data: LAB_TECH_USER,
          error: undefined,
          response: new Response(null, { status: 200 }),
        })
      }
      return mockGetResult({
        data: {
          items: [],
          total: 0,
          total_pages: 1,
          page: 1,
          limit: 10,
          counts: { all: 0 },
        },
        error: undefined,
        response: new Response(null, { status: 200 }),
      })
    })

    renderApp(['/upload'])

    expect(await screen.findByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'New Weekly Submission' })).toBeInTheDocument()

    const nav = screen.getByRole('navigation', { name: 'Primary' })
    expect(within(nav).getByRole('link', { name: 'Health' })).toHaveAttribute('href', '/')
    expect(within(nav).getByRole('link', { name: 'Upload' })).toHaveAttribute('href', '/upload')
    expect(within(nav).getByRole('link', { name: 'Review' })).toHaveAttribute('href', '/review')
    expect(within(nav).queryByRole('link', { name: 'Admin' })).not.toBeInTheDocument()
  })
})
