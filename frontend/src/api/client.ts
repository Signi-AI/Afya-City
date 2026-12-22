import createClient, { type Middleware } from 'openapi-fetch'

import type { paths } from './schema'

export const ACCESS_TOKEN_KEY = 'access_token'
const NON_LOGOUT_401_PATHS = new Set(['/api/v1/auth/login', '/api/v1/auth/totp/verify'])
const TOTP_SETUP_PATH = '/api/v1/auth/totp/setup'

export function getStoredAccessToken(): string | null {
  return localStorage.getItem(ACCESS_TOKEN_KEY)
}

export function setStoredAccessToken(token: string): void {
  localStorage.setItem(ACCESS_TOKEN_KEY, token)
}

export function clearStoredAccessToken(): void {
  localStorage.removeItem(ACCESS_TOKEN_KEY)
}

function getRequestPathname(requestUrl: string): string {
  try {
    return new URL(requestUrl, window.location.origin).pathname
  } catch {
    return requestUrl
  }
}

export const authMiddleware: Middleware = {
  onRequest({ request }) {
    if (!request.headers.has('Authorization')) {
      const token = getStoredAccessToken()
      if (token) {
        request.headers.set('Authorization', `Bearer ${token}`)
      }
    }
    return request
  },
  onResponse({ request, response }) {
    if (response.status !== 401) {
      return response
    }

    const pathname = getRequestPathname(request.url)
    if (NON_LOGOUT_401_PATHS.has(pathname)) {
      return response
    }

    const storedToken = getStoredAccessToken()
    if (pathname === TOTP_SETUP_PATH) {
      const requestAuth = request.headers.get('Authorization')
      const expectedSessionAuth = storedToken ? `Bearer ${storedToken}` : null
      if (!expectedSessionAuth || requestAuth !== expectedSessionAuth) {
        return response
      }
    }

    clearStoredAccessToken()
    window.dispatchEvent(new Event('auth:unauthorized'))
    return response
  },
}

export const apiClient = createClient<paths>({
  baseUrl: '',
})

apiClient.use(authMiddleware)
