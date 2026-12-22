import { createContext, useContext } from 'react'

import type { components } from '../api/schema'

export type CurrentUser = components['schemas']['CurrentUserResponse']
export type TotpSetupData = components['schemas']['TotpSetupResponse']

export interface MfaChallengeState {
  mfaToken: string
  totpEnrolled: boolean
  expiresIn: number
  setupData: TotpSetupData | null
}

export type LoginResult =
  | { status: 'authenticated'; user: CurrentUser }
  | { status: 'mfa_required'; totpEnrolled: boolean }

export const ROLE_DEFAULT_ROUTES: Record<string, string> = {
  lab_tech: '/upload',
  lab_supervisor: '/review',
  facility_manager: '/dashboard',
  cmoh: '/alerts',
  city_health_staff: '/dashboard',
  clinician: '/alerts',
  admin: '/admin',
  evaluator: '/metrics',
}

export const ROUTE_ALLOWED_ROLES: Record<string, readonly string[]> = {
  '/upload': ['lab_tech', 'lab_supervisor'],
  '/review': ['lab_tech', 'lab_supervisor'],
  '/dashboard': ['facility_manager', 'cmoh', 'city_health_staff', 'evaluator'],
  '/alerts': ['cmoh', 'clinician', 'city_health_staff', 'evaluator'],
  '/metrics': ['cmoh', 'city_health_staff', 'admin', 'evaluator'],
  '/admin': ['admin', 'evaluator'],
}

export function getDefaultRouteForRole(roleKey: string): string {
  return ROLE_DEFAULT_ROUTES[roleKey] ?? '/'
}

export function canAccessRoute(roleKey: string, path: string): boolean {
  const allowedRoles = ROUTE_ALLOWED_ROLES[path]
  if (!allowedRoles) {
    return true
  }
  return allowedRoles.includes(roleKey)
}

export interface AuthContextValue {
  user: CurrentUser | null
  isLoading: boolean
  mfaChallenge: MfaChallengeState | null
  login: (identifier: string, password: string) => Promise<LoginResult>
  verifyTotp: (code: string) => Promise<{ status: 'authenticated'; user: CurrentUser }>
  cancelMfa: () => void
  logout: () => Promise<void>
  fetchCurrentUser: () => Promise<CurrentUser>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
