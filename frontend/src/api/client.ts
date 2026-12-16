import createClient, { type Middleware } from 'openapi-fetch'

import type { paths } from './schema'

export const apiClient = createClient<paths>({
  baseUrl: '',
})

const authMiddleware: Middleware = {
  onRequest({ request }) {
    const token = localStorage.getItem('access_token')
    if (token) {
      request.headers.set('Authorization', `Bearer ${token}`)
    }
    return request
  },
  onResponse({ response }) {
    if (response.status === 401) {
      localStorage.removeItem('access_token')
      window.dispatchEvent(new Event('auth:unauthorized'))
    }
    return response
  },
}

apiClient.use(authMiddleware)
