import axios from 'axios'

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/accounts'
).replace(/\/+$/, '')

export const AUTH_API_ROUTES = Object.freeze({
  register: 'register/',
  login: 'login/',
  refresh: 'token/refresh/',
  logout: 'logout/',
  profile: 'profile/',
})

export const AUTH_EXPIRED_EVENT = 'multiagentai:auth-expired'

const ACCESS_TOKEN_KEY = 'multiagentai.access-token'
const REFRESH_TOKEN_KEY = 'multiagentai.refresh-token'

export function getAuthTokens() {
  if (typeof window === 'undefined') {
    return { access: null, refresh: null }
  }

  return {
    access: window.sessionStorage.getItem(ACCESS_TOKEN_KEY),
    refresh: window.sessionStorage.getItem(REFRESH_TOKEN_KEY),
  }
}

export function storeAuthTokens({ access, refresh }) {
  if (!access || !refresh) {
    throw new Error('The server did not return both authentication tokens.')
  }

  if (typeof window !== 'undefined') {
    window.sessionStorage.setItem(ACCESS_TOKEN_KEY, access)
    window.sessionStorage.setItem(REFRESH_TOKEN_KEY, refresh)
  }
}

export function clearAuthTokens() {
  if (typeof window !== 'undefined') {
    window.sessionStorage.removeItem(ACCESS_TOKEN_KEY)
    window.sessionStorage.removeItem(REFRESH_TOKEN_KEY)
  }
}

export const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 15000,
  headers: {
    'Content-Type': 'application/json',
  },
})

api.interceptors.request.use((config) => {
  const { access } = getAuthTokens()
  if (access) {
    config.headers.Authorization = `Bearer ${access}`
  }
  return config
})

let refreshPromise

function isRequestTo(config, endpoint) {
  const requestUrl = (config.url || '').replace(/^\/+/, '')
  return requestUrl === endpoint
}

function expireAuthentication() {
  clearAuthTokens()
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
  }
}

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const request = error.config
    const isPublicAuthRequest =
      request &&
      [
        AUTH_API_ROUTES.login,
        AUTH_API_ROUTES.register,
        AUTH_API_ROUTES.refresh,
      ].some((route) => isRequestTo(request, route))

    if (
      error.response?.status !== 401 ||
      !request ||
      request._authRetry ||
      isPublicAuthRequest
    ) {
      return Promise.reject(error)
    }

    const { refresh } = getAuthTokens()
    if (!refresh) {
      expireAuthentication()
      return Promise.reject(error)
    }

    request._authRetry = true
    if (!refreshPromise) {
      refreshPromise = axios
        .post(
          `${API_BASE_URL}/${AUTH_API_ROUTES.refresh}`,
          { refresh },
          { timeout: 15000 },
        )
        .then(({ data }) => {
          const currentTokens = getAuthTokens()
          const tokens = {
            access: data.access,
            refresh: data.refresh || currentTokens.refresh || refresh,
          }
          storeAuthTokens(tokens)
          return tokens
        })
        .catch((refreshError) => {
          expireAuthentication()
          throw refreshError
        })
        .finally(() => {
          refreshPromise = undefined
        })
    }

    try {
      const tokens = await refreshPromise
      request.headers = request.headers || {}
      request.headers.Authorization = `Bearer ${tokens.access}`
      if (isRequestTo(request, AUTH_API_ROUTES.logout)) {
        request.data = { refresh: tokens.refresh }
      }
      return api.request(request)
    } catch (refreshError) {
      return Promise.reject(refreshError)
    }
  },
)
