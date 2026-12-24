import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { ACCESS_TOKEN_KEY, apiClient } from './api/client'
import type { components } from './api/schema'

type CurrentUserResponse = components['schemas']['CurrentUserResponse']
type UserResponse = components['schemas']['UserResponse']
type FacilityResponse = components['schemas']['FacilityResponse']
type FacilityDetailResponse = components['schemas']['FacilityDetailResponse']
type BackupApproverResponse = components['schemas']['BackupApproverResponse']
type AuditLogResponse = components['schemas']['AuditLogResponse']

const ADMIN_ID = '00000000-0000-0000-0000-000000000001'
const EVALUATOR_ID = '00000000-0000-0000-0000-000000000002'
const FAC_1_ID = '11111111-1111-1111-1111-111111111111'
const FAC_2_ID = '22222222-2222-2222-2222-222222222222'
const LAB_TECH_ID = '33333333-3333-3333-3333-333333333333'
const SUP_1_ID = '44444444-4444-4444-4444-444444444444'
const SUP_2_ID = '55555555-5555-5555-5555-555555555555'
const ASSIGNMENT_ID = '66666666-6666-6666-6666-666666666666'
const AUDIT_ID = '77777777-7777-7777-7777-777777777777'

const ADMIN_USER: CurrentUserResponse = {
  id: ADMIN_ID,
  username: 'admin1',
  email: 'admin1@afyacity.test',
  full_name: 'Admin One',
  role_key: 'admin',
  role_name: 'System Administrator',
  facility_id: null,
  is_active: true,
  requires_totp: true,
  totp_enabled: true,
  last_login_at: '2026-12-24T08:00:00Z',
}

const EVALUATOR_USER: CurrentUserResponse = {
  id: EVALUATOR_ID,
  username: 'evaluator1',
  email: 'evaluator1@afyacity.test',
  full_name: 'Pilot Evaluator',
  role_key: 'evaluator',
  role_name: 'Pilot Evaluator',
  facility_id: null,
  is_active: true,
  requires_totp: false,
  totp_enabled: false,
  last_login_at: '2026-12-24T08:00:00Z',
}

const FACILITY_1: FacilityResponse = {
  id: FAC_1_ID,
  code: 'MBY-001',
  name: 'Mbeya Zonal Referral Hospital',
  facility_type: 'hospital',
  ward: 'Iyunga',
  dhis2_org_unit_id: 'TZ-MBY-001',
  lat: -8.9094,
  lng: 33.4608,
  is_pilot: true,
  is_active: true,
  created_at: '2026-12-20T08:00:00Z',
  updated_at: '2026-12-20T08:00:00Z',
}

const FACILITY_2: FacilityResponse = {
  id: FAC_2_ID,
  code: 'MBY-002',
  name: 'Igawilo Health Centre',
  facility_type: 'health_centre',
  ward: 'Igawilo',
  dhis2_org_unit_id: null,
  lat: -8.9212,
  lng: 33.5021,
  is_pilot: false,
  is_active: true,
  created_at: '2026-12-20T08:05:00Z',
  updated_at: '2026-12-20T08:05:00Z',
}

const SAMPLE_ADMIN_ROW: UserResponse = {
  id: ADMIN_ID,
  username: 'admin1',
  email: 'admin1@afyacity.test',
  full_name: 'Admin One',
  role_key: 'admin',
  role_name: 'System Administrator',
  facility_id: null,
  is_active: true,
  requires_totp: true,
  totp_enabled: true,
  last_login_at: '2026-12-24T08:00:00Z',
  created_at: '2026-12-20T08:00:00Z',
  updated_at: '2026-12-20T08:00:00Z',
}

const SAMPLE_TECH_ROW: UserResponse = {
  id: LAB_TECH_ID,
  username: 'labtech1',
  email: 'labtech1@afyacity.test',
  full_name: 'Amina Hassan',
  role_key: 'lab_tech',
  role_name: 'Lab Technician',
  facility_id: FAC_1_ID,
  is_active: true,
  requires_totp: false,
  totp_enabled: false,
  last_login_at: null,
  created_at: '2026-12-21T08:00:00Z',
  updated_at: '2026-12-21T08:00:00Z',
}

const SUPERVISOR_PRIMARY_FAC_1: UserResponse = {
  id: SUP_1_ID,
  username: 'sup_fac1',
  email: 'sup1@afyacity.test',
  full_name: 'Primary Supervisor',
  role_key: 'lab_supervisor',
  role_name: 'Lab Supervisor',
  facility_id: FAC_1_ID,
  is_active: true,
  requires_totp: false,
  totp_enabled: false,
  last_login_at: null,
  created_at: '2026-12-21T08:00:00Z',
  updated_at: '2026-12-21T08:00:00Z',
}

const SUPERVISOR_PRIMARY_FAC_2: UserResponse = {
  id: SUP_2_ID,
  username: 'sup_fac2',
  email: 'sup2@afyacity.test',
  full_name: 'Backup Supervisor',
  role_key: 'lab_supervisor',
  role_name: 'Lab Supervisor',
  facility_id: FAC_2_ID,
  is_active: true,
  requires_totp: false,
  totp_enabled: false,
  last_login_at: null,
  created_at: '2026-12-21T08:00:00Z',
  updated_at: '2026-12-21T08:00:00Z',
}

const SAMPLE_ASSIGNMENT: BackupApproverResponse = {
  id: ASSIGNMENT_ID,
  facility_id: FAC_1_ID,
  user_id: SUP_2_ID,
  user_username: 'sup_fac2',
  user_full_name: 'Backup Supervisor',
  user_email: 'sup2@afyacity.test',
  assigned_by_user_id: ADMIN_ID,
  is_active: true,
  starts_at: '2026-12-24T08:00:00Z',
  ends_at: '2026-12-31T17:00:00Z',
  created_at: '2026-12-24T08:00:00Z',
  updated_at: '2026-12-24T08:00:00Z',
}

const SAMPLE_AUDIT_LOG: AuditLogResponse = {
  id: AUDIT_ID,
  actor_user_id: ADMIN_ID,
  action: 'user.created',
  resource_type: 'user',
  resource_id: LAB_TECH_ID,
  facility_id: FAC_1_ID,
  ip_address: '10.0.0.5',
  metadata_json: { role_key: 'lab_tech', is_active: true },
  created_at: '2026-12-24T09:00:00Z',
}

function makeOkResponse(status = 200): Response {
  return new Response(null, { status })
}

function renderAdminApp(initialPath = '/admin') {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('AdminPage (/admin)', () => {
  beforeEach(() => {
    localStorage.setItem(ACCESS_TOKEN_KEY, 'test-token')
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
    localStorage.clear()
  })

  it('renders sidebar SVG icons while preserving exact nav accessible names', async () => {
    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return { data: ADMIN_USER, error: undefined, response: makeOkResponse() } as never
      }
      if (path === '/api/v1/facilities') {
        return {
          data: { items: [FACILITY_1], total: 1, total_pages: 1, page: 1, limit: 100, counts: { all: 1 } },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      return {
        data: { items: [], total: 0, total_pages: 1, page: 1, limit: 10, counts: { all: 0, active: 0, inactive: 0 } },
        error: undefined,
        response: makeOkResponse(),
      } as never
    })

    renderAdminApp()
    const adminLink = await screen.findByRole('link', { name: 'Admin' })
    const nav = screen.getByRole('navigation', { name: 'Primary' })
    expect(adminLink.querySelector('svg[aria-hidden="true"]')).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Health' }).querySelector('svg[aria-hidden="true"]')).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Metrics' }).querySelector('svg[aria-hidden="true"]')).toBeInTheDocument()
  })

  it('renders backend user counts, empty state, and debounces search reset from page 2 to page 1', async () => {
    const userQueries: Array<Record<string, unknown>> = []
    vi.spyOn(apiClient, 'GET').mockImplementation(async (path, options) => {
      if (path === '/api/v1/auth/me') {
        return { data: ADMIN_USER, error: undefined, response: makeOkResponse() } as never
      }
      if (path === '/api/v1/facilities') {
        return {
          data: {
            items: [FACILITY_1, FACILITY_2],
            total: 2,
            total_pages: 1,
            page: 1,
            limit: 100,
            counts: { all: 2, pilot: 1, non_pilot: 1, active: 2, inactive: 0, hospital: 1, health_centre: 1, dispensary: 0 },
          },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      if (path === '/api/v1/users') {
        const query = ((options as { params?: { query?: Record<string, unknown> } })?.params?.query ?? {})
        userQueries.push(query)
        if (query.search === 'nobody') {
          return {
            data: { items: [], total: 0, total_pages: 1, page: 1, limit: 10, counts: { all: 12, active: 10, inactive: 2 } },
            error: undefined,
            response: makeOkResponse(),
          } as never
        }
        return {
          data: {
            items: [SAMPLE_TECH_ROW],
            total: 12,
            total_pages: 2,
            page: Number(query.page ?? 1),
            limit: 10,
            counts: { all: 12, active: 10, inactive: 2 },
          },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      throw new Error(`Unexpected GET ${String(path)}`)
    })

    const user = userEvent.setup()
    renderAdminApp()

    expect(await screen.findByText('Amina Hassan')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /All\s*12/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Active\s*10/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Inactive\s*2/i })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Next page' }))
    await waitFor(() => {
      expect(userQueries.some((q) => q.page === 2)).toBe(true)
    })

    const beforeSearchCount = userQueries.length
    const searchInput = screen.getByPlaceholderText(/Search name, username, or email/i)
    await user.type(searchInput, 'nobody')

    await waitFor(() => {
      expect(screen.getByText('No matching users')).toBeInTheDocument()
    })

    const afterSearchQueries = userQueries.slice(beforeSearchCount)
    expect(afterSearchQueries).toHaveLength(1)
    expect(afterSearchQueries[0]).toMatchObject({ page: 1, search: 'nobody' })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('validates and creates facility-scoped and city-wide users, updates, and resets MFA', async () => {
    const postCalls: Array<{ path: string; body: unknown }> = []
    const patchCalls: Array<{ path: string; body: unknown }> = []

    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return { data: ADMIN_USER, error: undefined, response: makeOkResponse() } as never
      }
      if (path === '/api/v1/facilities') {
        return {
          data: { items: [FACILITY_1, FACILITY_2], total: 2, total_pages: 1, page: 1, limit: 100, counts: { all: 2 } },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      if (path === '/api/v1/users') {
        return {
          data: {
            items: [SAMPLE_ADMIN_ROW, SAMPLE_TECH_ROW],
            total: 2,
            total_pages: 1,
            page: 1,
            limit: 10,
            counts: { all: 2, active: 2, inactive: 0 },
          },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      throw new Error(`Unexpected GET ${String(path)}`)
    })

    vi.spyOn(apiClient, 'POST').mockImplementation(async (path, options) => {
      const body = (options as { body?: unknown })?.body
      postCalls.push({ path: String(path), body })
      return { data: SAMPLE_TECH_ROW, error: undefined, response: makeOkResponse(201) } as never
    })

    vi.spyOn(apiClient, 'PATCH').mockImplementation(async (path, options) => {
      const body = (options as { body?: unknown })?.body
      patchCalls.push({ path: String(path), body })
      return { data: { ...SAMPLE_TECH_ROW, is_active: false }, error: undefined, response: makeOkResponse() } as never
    })

    const user = userEvent.setup()
    renderAdminApp()
    await screen.findByText('Amina Hassan')

    await user.click(screen.getByRole('button', { name: 'Create User' }))
    const dialog = screen.getByRole('dialog', { name: 'Create User Account' })

    await user.click(within(dialog).getByRole('button', { name: 'Create User' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent(/Username must be at least 3/i)

    await user.type(within(dialog).getByLabelText('Username'), 'newtech')
    await user.type(within(dialog).getByLabelText('Email'), 'newtech@mbeya.local')
    await user.type(within(dialog).getByLabelText('Full name'), 'New Tech')
    await user.type(within(dialog).getByLabelText('Temporary password'), 'StrongPass!1')
    await user.click(within(dialog).getByRole('button', { name: 'Create User' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent(/Select a facility/i)

    await user.selectOptions(within(dialog).getByLabelText('Assigned facility'), FAC_1_ID)
    await user.click(within(dialog).getByRole('button', { name: 'Create User' }))

    await waitFor(() => {
      expect(postCalls).toHaveLength(1)
    })
    expect(postCalls[0]).toEqual({
      path: '/api/v1/users',
      body: {
        username: 'newtech',
        email: 'newtech@mbeya.local',
        full_name: 'New Tech',
        password: 'StrongPass!1',
        role_key: 'lab_tech',
        facility_id: FAC_1_ID,
        is_active: true,
      },
    })

    await user.click(screen.getByRole('button', { name: 'Create User' }))
    const cityDialog = screen.getByRole('dialog', { name: 'Create User Account' })
    await user.type(within(cityDialog).getByLabelText('Username'), 'citystaff2')
    await user.type(within(cityDialog).getByLabelText('Email'), 'citystaff2@mbeya.local')
    await user.type(within(cityDialog).getByLabelText('Full name'), 'City Staff')
    await user.type(within(cityDialog).getByLabelText('Temporary password'), 'StrongPass!1')
    await user.selectOptions(within(cityDialog).getByLabelText('Role'), 'city_health_staff')
    await user.click(within(cityDialog).getByRole('button', { name: 'Create User' }))

    await waitFor(() => {
      expect(postCalls).toHaveLength(2)
    })
    expect(postCalls[1].body).toMatchObject({ role_key: 'city_health_staff', facility_id: null })

    const techRow = screen.getByText('Amina Hassan').closest('tr')!
    await user.click(within(techRow).getByRole('button', { name: 'Deactivate' }))
    await waitFor(() => {
      expect(patchCalls.some((c) => JSON.stringify(c.body) === JSON.stringify({ is_active: false }))).toBe(true)
    })

    const adminRow = within(screen.getByRole('table')).getByText('Admin One').closest('tr')!
    await user.click(within(adminRow).getByRole('button', { name: 'Reset MFA' }))
    const resetDialog = screen.getByRole('dialog', { name: 'Reset TOTP MFA' })
    await user.click(within(resetDialog).getByRole('button', { name: 'Reset MFA' }))
    await waitFor(() => {
      expect(patchCalls.some((c) => JSON.stringify(c.body) === JSON.stringify({ reset_totp: true }))).toBe(true)
    })
  }, 15_000)

  it('validates paired coordinates and creates/edits facilities', async () => {
    const postCalls: unknown[] = []
    const patchCalls: unknown[] = []

    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return { data: ADMIN_USER, error: undefined, response: makeOkResponse() } as never
      }
      if (path === '/api/v1/users') {
        return {
          data: { items: [], total: 0, total_pages: 1, page: 1, limit: 10, counts: { all: 0, active: 0, inactive: 0 } },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      if (path === '/api/v1/facilities') {
        return {
          data: {
            items: [FACILITY_1, FACILITY_2],
            total: 2,
            total_pages: 1,
            page: 1,
            limit: 10,
            counts: { all: 2, pilot: 1, non_pilot: 1, active: 2, inactive: 0, hospital: 1, health_centre: 1, dispensary: 0 },
          },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      throw new Error(`Unexpected GET ${String(path)}`)
    })

    vi.spyOn(apiClient, 'POST').mockImplementation(async (_path, options) => {
      postCalls.push((options as { body?: unknown })?.body)
      return { data: FACILITY_2, error: undefined, response: makeOkResponse(201) } as never
    })

    vi.spyOn(apiClient, 'PATCH').mockImplementation(async (_path, options) => {
      patchCalls.push((options as { body?: unknown })?.body)
      return { data: { ...FACILITY_1, name: 'Updated Hospital' }, error: undefined, response: makeOkResponse() } as never
    })

    const user = userEvent.setup()
    renderAdminApp()
    await user.click(await screen.findByRole('tab', { name: 'Facilities' }))

    expect(await screen.findByText('-8.9094, 33.4608')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Pilot\s*1$/i })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Add Facility' }))
    const dialog = screen.getByRole('dialog', { name: 'Add Facility' })
    await user.type(within(dialog).getByLabelText('Facility code'), 'MBY-003')
    await user.type(within(dialog).getByLabelText('Facility name'), 'Ruanda Health Centre')
    await user.type(within(dialog).getByLabelText('Latitude (optional)'), '-8.91')
    await user.click(within(dialog).getByRole('button', { name: 'Add Facility' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent(/both latitude and longitude/i)

    await user.type(within(dialog).getByLabelText('Longitude (optional)'), '33.47')
    await user.click(within(dialog).getByLabelText('Pilot facility'))
    await user.click(within(dialog).getByRole('button', { name: 'Add Facility' }))

    await waitFor(() => {
      expect(postCalls).toHaveLength(1)
    })
    expect(postCalls[0]).toMatchObject({
      code: 'MBY-003',
      name: 'Ruanda Health Centre',
      lat: -8.91,
      lng: 33.47,
      is_pilot: true,
      is_active: true,
    })

    const facRow = screen.getByText('Mbeya Zonal Referral Hospital').closest('tr')!
    await user.click(within(facRow).getByRole('button', { name: 'Edit' }))
    const editDialog = screen.getByRole('dialog', { name: 'Edit Facility' })
    const nameInput = within(editDialog).getByLabelText('Facility name')
    await user.clear(nameInput)
    await user.type(nameInput, 'Updated Hospital')
    await user.click(within(editDialog).getByRole('button', { name: 'Save Changes' }))

    await waitFor(() => {
      expect(patchCalls).toHaveLength(1)
    })
    expect(patchCalls[0]).toMatchObject({ name: 'Updated Hospital' })
  })

  it('manages backup approvers via facility detail endpoint and excludes primary facility supervisor', async () => {
    let assignedList: BackupApproverResponse[] = []
    const postCalls: unknown[] = []
    const patchCalls: unknown[] = []
    const deleteCalls: string[] = []

    vi.spyOn(apiClient, 'GET').mockImplementation(async (path) => {
      if (path === '/api/v1/auth/me') {
        return { data: ADMIN_USER, error: undefined, response: makeOkResponse() } as never
      }
      if (path === '/api/v1/facilities') {
        return {
          data: { items: [FACILITY_1, FACILITY_2], total: 2, total_pages: 1, page: 1, limit: 100, counts: { all: 2 } },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      if (path === '/api/v1/users') {
        return {
          data: {
            items: [SUPERVISOR_PRIMARY_FAC_1, SUPERVISOR_PRIMARY_FAC_2],
            total: 2,
            total_pages: 1,
            page: 1,
            limit: 100,
            counts: { all: 2, active: 2, inactive: 0 },
          },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      if (path === '/api/v1/facilities/{facility_id}') {
        const detail: FacilityDetailResponse = { ...FACILITY_1, backup_approvers: assignedList }
        return { data: detail, error: undefined, response: makeOkResponse() } as never
      }
      throw new Error(`Unexpected GET ${String(path)}`)
    })

    vi.spyOn(apiClient, 'POST').mockImplementation(async (_path, options) => {
      postCalls.push((options as { body?: unknown })?.body)
      assignedList = [SAMPLE_ASSIGNMENT]
      return { data: SAMPLE_ASSIGNMENT, error: undefined, response: makeOkResponse(201) } as never
    })

    vi.spyOn(apiClient, 'PATCH').mockImplementation(async (_path, options) => {
      patchCalls.push((options as { body?: unknown })?.body)
      assignedList = [{ ...SAMPLE_ASSIGNMENT, is_active: false }]
      return { data: assignedList[0], error: undefined, response: makeOkResponse() } as never
    })

    vi.spyOn(apiClient, 'DELETE').mockImplementation(async (path) => {
      deleteCalls.push(String(path))
      assignedList = []
      return { data: undefined, error: undefined, response: makeOkResponse(204) } as never
    })

    const user = userEvent.setup()
    renderAdminApp()
    await user.click(await screen.findByRole('tab', { name: 'Backup Approvers' }))

    expect(await screen.findByText('No backup approvers assigned')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Assign Backup Approver' }))
    const assignDialog = screen.getByRole('dialog', { name: 'Assign Backup Approver' })
    const select = within(assignDialog).getByLabelText('Lab supervisor')
    expect(within(select).queryByRole('option', { name: /Primary Supervisor/i })).not.toBeInTheDocument()
    expect(within(select).getByRole('option', { name: /Backup Supervisor/i })).toBeInTheDocument()

    await user.click(within(assignDialog).getByRole('button', { name: 'Assign Approver' }))
    await waitFor(() => {
      expect(postCalls).toHaveLength(1)
    })
    expect(postCalls[0]).toMatchObject({ user_id: SUP_2_ID, is_active: true })

    expect(await screen.findByText('Backup Supervisor')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Pause' }))
    await waitFor(() => {
      expect(patchCalls).toEqual([{ is_active: false }])
    })

    await user.click(screen.getByRole('button', { name: 'Remove' }))
    const removeDialog = screen.getByRole('dialog', { name: 'Remove Backup Approver' })
    await user.click(within(removeDialog).getByRole('button', { name: 'Remove Assignment' }))
    await waitFor(() => {
      expect(deleteCalls).toHaveLength(1)
    })
    expect(await screen.findByText('No backup approvers assigned')).toBeInTheDocument()
  })

  it('restricts evaluator to read-only Audit Logs, never calls GET /api/v1/users, filters, and inspects metadata', async () => {
    const calledPaths: string[] = []
    const auditQueries: Array<Record<string, unknown>> = []

    vi.spyOn(apiClient, 'GET').mockImplementation(async (path, options) => {
      calledPaths.push(String(path))
      if (path === '/api/v1/auth/me') {
        return { data: EVALUATOR_USER, error: undefined, response: makeOkResponse() } as never
      }
      if (path === '/api/v1/facilities') {
        return {
          data: { items: [FACILITY_1], total: 1, total_pages: 1, page: 1, limit: 100, counts: { all: 1 } },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      if (path === '/api/v1/audit-logs') {
        const query = ((options as { params?: { query?: Record<string, unknown> } })?.params?.query ?? {})
        auditQueries.push(query)
        if (query.action === 'upload.aborted') {
          return {
            data: { items: [], total: 0, total_pages: 1, page: 1, limit: 10, counts: { all: 1, user: 1 } },
            error: undefined,
            response: makeOkResponse(),
          } as never
        }
        return {
          data: {
            items: [SAMPLE_AUDIT_LOG],
            total: 1,
            total_pages: 1,
            page: 1,
            limit: 10,
            counts: { all: 1, user: 1 },
          },
          error: undefined,
          response: makeOkResponse(),
        } as never
      }
      throw new Error(`Unexpected GET ${String(path)}`)
    })

    const user = userEvent.setup()
    renderAdminApp()

    const inspectButton = await screen.findByRole('button', { name: 'Inspect' })
    expect(screen.queryByRole('tab', { name: 'Users' })).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Facilities' })).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Backup Approvers' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create User' })).not.toBeInTheDocument()
    expect(calledPaths).not.toContain('/api/v1/users')

    await user.click(inspectButton)
    const modal = screen.getByRole('dialog', { name: 'Audit Event Metadata' })
    expect(within(modal).getByText(/"role_key": "lab_tech"/)).toBeInTheDocument()
    expect(within(modal).queryByRole('button', { name: /Save|Delete/i })).not.toBeInTheDocument()
    await act(async () => {
      fireEvent.keyDown(window, { key: 'Escape' })
    })
    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Audit Event Metadata' })).not.toBeInTheDocument()
    })

    await user.selectOptions(screen.getByLabelText('Filter by action'), 'upload.aborted')
    await waitFor(() => {
      expect(screen.getByText('No matching audit events')).toBeInTheDocument()
    })
    expect(auditQueries.at(-1)).toMatchObject({ page: 1, action: 'upload.aborted' })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(calledPaths).not.toContain('/api/v1/users')
  })
})
