import { useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import {
  apiClient,
  clearStoredAccessToken,
  getStoredAccessToken,
  setStoredAccessToken,
} from '../api/client'
import {
  AuthContext,
  type CurrentUser,
  type LoginResult,
  type MfaChallengeState,
} from './authState'

function extractApiErrorMessage(error: unknown, response: Response, fallback: string): string {
  if (response.status === 429) {
    const retryAfter = response.headers.get('Retry-After')
    if (retryAfter) {
      return `Too many attempts. Please wait ${retryAfter} seconds and try again.`
    }
    return 'Too many failed attempts. Please wait and try again.'
  }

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

  return fallback
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()
  const [user, setUser] = useState<CurrentUser | null>(null)
  const [isLoading, setIsLoading] = useState<boolean>(() => Boolean(getStoredAccessToken()))
  const [mfaChallenge, setMfaChallenge] = useState<MfaChallengeState | null>(null)

  const fetchCurrentUser = useCallback(async (): Promise<CurrentUser> => {
    const { data, error, response } = await apiClient.GET('/api/v1/auth/me')
    if (error || !data) {
      clearStoredAccessToken()
      setUser(null)
      throw new Error(extractApiErrorMessage(error, response, 'Unable to load current session.'))
    }
    setUser(data)
    return data
  }, [])

  useEffect(() => {
    let active = true
    const token = getStoredAccessToken()
    if (!token) {
      return
    }

    apiClient
      .GET('/api/v1/auth/me')
      .then(({ data, error }) => {
        if (!active) {
          return
        }
        if (error || !data) {
          clearStoredAccessToken()
          setUser(null)
          return
        }
        setUser(data)
      })
      .catch(() => {
        if (active) {
          clearStoredAccessToken()
          setUser(null)
        }
      })
      .finally(() => {
        if (active) {
          setIsLoading(false)
        }
      })

    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    const handleUnauthorized = () => {
      clearStoredAccessToken()
      queryClient.clear()
      setUser(null)
      setMfaChallenge(null)
      if (location.pathname !== '/login') {
        navigate('/login', { replace: true })
      }
    }

    window.addEventListener('auth:unauthorized', handleUnauthorized)
    return () => {
      window.removeEventListener('auth:unauthorized', handleUnauthorized)
    }
  }, [location.pathname, navigate, queryClient])

  const login = useCallback(
    async (identifier: string, password: string): Promise<LoginResult> => {
      const { data, error, response } = await apiClient.POST('/api/v1/auth/login', {
        body: { identifier, password },
      })
      if (error || !data) {
        throw new Error(
          extractApiErrorMessage(error, response, 'Invalid username/email or password.'),
        )
      }

      if (data.mfa_required) {
        let setupData = null
        if (!data.totp_enrolled) {
          const setupResult = await apiClient.POST('/api/v1/auth/totp/setup', {
            headers: { Authorization: `Bearer ${data.mfa_token}` },
          })
          if (!setupResult.data) {
            throw new Error(
              extractApiErrorMessage(
                'error' in setupResult ? setupResult.error : undefined,
                setupResult.response,
                'Unable to initialize two-factor authentication setup.',
              ),
            )
          }
          setupData = setupResult.data
        }

        setMfaChallenge({
          mfaToken: data.mfa_token,
          totpEnrolled: data.totp_enrolled,
          expiresIn: data.expires_in,
          setupData,
        })
        return { status: 'mfa_required', totpEnrolled: data.totp_enrolled }
      }

      queryClient.clear()
      setStoredAccessToken(data.access_token)
      const currentUser = await fetchCurrentUser()
      setMfaChallenge(null)
      return { status: 'authenticated', user: currentUser }
    },
    [fetchCurrentUser, queryClient],
  )

  const verifyTotp = useCallback(
    async (code: string): Promise<{ status: 'authenticated'; user: CurrentUser }> => {
      const token = mfaChallenge?.mfaToken ?? getStoredAccessToken()
      if (!token) {
        throw new Error('Authentication challenge expired. Please sign in again.')
      }

      const { data, error, response } = await apiClient.POST('/api/v1/auth/totp/verify', {
        body: { code },
        headers: { Authorization: `Bearer ${token}` },
      })
      if (error || !data) {
        throw new Error(extractApiErrorMessage(error, response, 'Invalid authenticator code.'))
      }

      queryClient.clear()
      setStoredAccessToken(data.access_token)
      try {
        const currentUser = await fetchCurrentUser()
        setMfaChallenge(null)
        return { status: 'authenticated', user: currentUser }
      } catch (meError) {
        setMfaChallenge(null)
        throw meError
      }
    },
    [fetchCurrentUser, mfaChallenge, queryClient],
  )

  const cancelMfa = useCallback(() => {
    setMfaChallenge(null)
  }, [])

  const logout = useCallback(async () => {
    const token = getStoredAccessToken()
    if (token) {
      try {
        await apiClient.POST('/api/v1/auth/logout')
      } catch {
        // Clear local session even if the backend cannot be reached.
      }
    }
    clearStoredAccessToken()
    queryClient.clear()
    setUser(null)
    setMfaChallenge(null)
    navigate('/login', { replace: true })
  }, [navigate, queryClient])

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoading,
        mfaChallenge,
        login,
        verifyTotp,
        cancelMfa,
        logout,
        fetchCurrentUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
