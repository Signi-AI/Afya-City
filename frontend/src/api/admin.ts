import { apiClient } from './client'
import type { components, operations } from './schema'
import { extractApiErrorMessage } from './uploads'

export type UserCreate = components['schemas']['UserCreate']
export type UserUpdate = components['schemas']['UserUpdate']
export type UserResponse = components['schemas']['UserResponse']
export type PaginatedUserResponse = components['schemas']['PaginatedResponse_UserResponse_']
export type UsersQuery = NonNullable<
  operations['list_users_endpoint_api_v1_users_get']['parameters']['query']
>

export type FacilityCreate = components['schemas']['FacilityCreate']
export type FacilityUpdate = components['schemas']['FacilityUpdate']
export type FacilityResponse = components['schemas']['FacilityResponse']
export type FacilityDetailResponse = components['schemas']['FacilityDetailResponse']
export type FacilityType = FacilityResponse['facility_type']
export type PaginatedFacilityResponse =
  components['schemas']['PaginatedResponse_FacilityResponse_']
export type FacilitiesQuery = NonNullable<
  operations['list_facilities_endpoint_api_v1_facilities_get']['parameters']['query']
>

export type BackupApproverCreate = components['schemas']['BackupApproverCreate']
export type BackupApproverUpdate = components['schemas']['BackupApproverUpdate']
export type BackupApproverResponse = components['schemas']['BackupApproverResponse']

export type AuditLogResponse = components['schemas']['AuditLogResponse']
export type PaginatedAuditLogResponse =
  components['schemas']['PaginatedResponse_AuditLogResponse_']
export type AuditLogsQuery = NonNullable<
  operations['list_audit_logs_endpoint_api_v1_audit_logs_get']['parameters']['query']
>

export interface RoleOption {
  key: string
  label: string
  isFacilityScoped: boolean
  requiresTotp: boolean
}

export const ROLE_OPTIONS: readonly RoleOption[] = [
  { key: 'lab_tech', label: 'Lab Technician', isFacilityScoped: true, requiresTotp: false },
  { key: 'lab_supervisor', label: 'Lab Supervisor', isFacilityScoped: true, requiresTotp: false },
  {
    key: 'facility_manager',
    label: 'Facility Manager',
    isFacilityScoped: true,
    requiresTotp: false,
  },
  {
    key: 'cmoh',
    label: 'City Medical Officer of Health',
    isFacilityScoped: false,
    requiresTotp: true,
  },
  {
    key: 'city_health_staff',
    label: 'City Health Staff',
    isFacilityScoped: false,
    requiresTotp: false,
  },
  { key: 'clinician', label: 'Clinician', isFacilityScoped: false, requiresTotp: false },
  {
    key: 'admin',
    label: 'System Administrator',
    isFacilityScoped: false,
    requiresTotp: true,
  },
  { key: 'evaluator', label: 'Pilot Evaluator', isFacilityScoped: false, requiresTotp: false },
] as const

export const FACILITY_TYPE_OPTIONS: readonly { key: FacilityType; label: string }[] = [
  { key: 'hospital', label: 'Hospital' },
  { key: 'health_centre', label: 'Health Centre' },
  { key: 'dispensary', label: 'Dispensary' },
] as const

export const AUDIT_ACTION_OPTIONS: readonly string[] = [
  'auth.login_success',
  'auth.login_mfa_challenge',
  'auth.login_failed',
  'auth.login_blocked_inactive',
  'auth.totp_setup',
  'auth.totp_verify_success',
  'auth.totp_verify_failed',
  'auth.logout',
  'user.created',
  'user.updated',
  'user.totp_reset',
  'facility.created',
  'facility.updated',
  'facility.backup_approver_assigned',
  'facility.backup_approver_updated',
  'facility.backup_approver_removed',
  'upload.init',
  'upload.completed',
  'upload.aborted',
] as const

export function getRoleOption(roleKey: string): RoleOption | undefined {
  return ROLE_OPTIONS.find((option) => option.key === roleKey)
}

export function getFacilityTypeLabel(facilityType: FacilityType): string {
  return FACILITY_TYPE_OPTIONS.find((option) => option.key === facilityType)?.label ?? facilityType
}

export class AdminApiError extends Error {
  readonly statusCode: number

  constructor(message: string, statusCode: number) {
    super(message)
    this.name = 'AdminApiError'
    this.statusCode = statusCode
  }
}

export async function listUsers(
  query: UsersQuery,
  signal?: AbortSignal,
): Promise<PaginatedUserResponse> {
  const { data, error, response } = await apiClient.GET('/api/v1/users', {
    params: { query },
    signal,
  })
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to load users.'),
      response.status,
    )
  }
  return data
}

export async function createUser(body: UserCreate): Promise<UserResponse> {
  const { data, error, response } = await apiClient.POST('/api/v1/users', {
    body,
  })
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to create user account.'),
      response.status,
    )
  }
  return data
}

export async function updateUser(userId: string, body: UserUpdate): Promise<UserResponse> {
  const { data, error, response } = await apiClient.PATCH('/api/v1/users/{user_id}', {
    params: { path: { user_id: userId } },
    body,
  })
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to update user account.'),
      response.status,
    )
  }
  return data
}

export async function listFacilities(
  query: FacilitiesQuery,
  signal?: AbortSignal,
): Promise<PaginatedFacilityResponse> {
  const { data, error, response } = await apiClient.GET('/api/v1/facilities', {
    params: { query },
    signal,
  })
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to load facilities.'),
      response.status,
    )
  }
  return data
}

export async function getFacilityDetail(
  facilityId: string,
  signal?: AbortSignal,
): Promise<FacilityDetailResponse> {
  const { data, error, response } = await apiClient.GET('/api/v1/facilities/{facility_id}', {
    params: { path: { facility_id: facilityId } },
    signal,
  })
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to load facility details.'),
      response.status,
    )
  }
  return data
}

export async function createFacility(body: FacilityCreate): Promise<FacilityResponse> {
  const { data, error, response } = await apiClient.POST('/api/v1/facilities', {
    body,
  })
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to create facility.'),
      response.status,
    )
  }
  return data
}

export async function updateFacility(
  facilityId: string,
  body: FacilityUpdate,
): Promise<FacilityResponse> {
  const { data, error, response } = await apiClient.PATCH('/api/v1/facilities/{facility_id}', {
    params: { path: { facility_id: facilityId } },
    body,
  })
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to update facility.'),
      response.status,
    )
  }
  return data
}

export async function createBackupApprover(
  facilityId: string,
  body: BackupApproverCreate,
): Promise<BackupApproverResponse> {
  const { data, error, response } = await apiClient.POST(
    '/api/v1/facilities/{facility_id}/backup-approvers',
    {
      params: { path: { facility_id: facilityId } },
      body,
    },
  )
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to assign backup approver.'),
      response.status,
    )
  }
  return data
}

export async function updateBackupApprover(
  facilityId: string,
  assignmentId: string,
  body: BackupApproverUpdate,
): Promise<BackupApproverResponse> {
  const { data, error, response } = await apiClient.PATCH(
    '/api/v1/facilities/{facility_id}/backup-approvers/{assignment_id}',
    {
      params: { path: { facility_id: facilityId, assignment_id: assignmentId } },
      body,
    },
  )
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to update backup approver assignment.'),
      response.status,
    )
  }
  return data
}

export async function deleteBackupApprover(
  facilityId: string,
  assignmentId: string,
): Promise<void> {
  const { error, response } = await apiClient.DELETE(
    '/api/v1/facilities/{facility_id}/backup-approvers/{assignment_id}',
    {
      params: { path: { facility_id: facilityId, assignment_id: assignmentId } },
    },
  )
  if (error || !response.ok) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to remove backup approver assignment.'),
      response.status,
    )
  }
}

export async function listAuditLogs(
  query: AuditLogsQuery,
  signal?: AbortSignal,
): Promise<PaginatedAuditLogResponse> {
  const { data, error, response } = await apiClient.GET('/api/v1/audit-logs', {
    params: { query },
    signal,
  })
  if (error || !data) {
    throw new AdminApiError(
      extractApiErrorMessage(error, response, 'Unable to load audit logs.'),
      response.status,
    )
  }
  return data
}
