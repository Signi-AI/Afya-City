import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { apiClient } from './api/client'
import type { components } from './api/schema'

type HealthResponse = components['schemas']['HealthResponse']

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
  afterEach(() => {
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

  it('renders primary navigation links and placeholder routes', () => {
    renderApp(['/upload'])

    const nav = screen.getByRole('navigation', { name: 'Primary' })
    const expectedLinks = [
      ['Health', '/'],
      ['Upload', '/upload'],
      ['Review', '/review'],
      ['Dashboard', '/dashboard'],
      ['Alerts', '/alerts'],
      ['Metrics', '/metrics'],
      ['Admin', '/admin'],
    ] as const

    for (const [label, href] of expectedLinks) {
      expect(within(nav).getByRole('link', { name: label })).toHaveAttribute('href', href)
    }

    expect(screen.getByRole('heading', { name: 'Upload Report' })).toBeInTheDocument()
    expect(screen.getByText('Week 2')).toBeInTheDocument()
  })
})
