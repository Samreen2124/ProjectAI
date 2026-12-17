import { api, AUTH_API_ROUTES } from './api.js'

export async function registerAccount(details) {
  const { data } = await api.post(AUTH_API_ROUTES.register, details)
  return data
}

export async function loginWithEmail(credentials) {
  const { data } = await api.post(AUTH_API_ROUTES.login, credentials)
  if (!data.access || !data.refresh) {
    throw new Error('The server did not return both authentication tokens.')
  }
  return data
}

export async function fetchProfile() {
  const { data } = await api.get(AUTH_API_ROUTES.profile)
  return data
}

export async function revokeRefreshToken(refresh) {
  await api.post(AUTH_API_ROUTES.logout, { refresh })
}

export function getApiErrorMessage(error) {
  if (!error?.response) {
    return error?.isAxiosError
      ? 'Unable to reach the server. Check your connection and try again.'
      : error?.message || 'Something went wrong. Please try again.'
  }

  const { data } = error.response
  if (typeof data?.detail === 'string') {
    return data.detail
  }

  if (data && typeof data === 'object') {
    const messages = Object.entries(data).flatMap(([field, value]) => {
      const values = Array.isArray(value) ? value : [value]
      const label =
        field === 'non_field_errors' ? '' : `${field.replaceAll('_', ' ')}: `
      return values
        .filter((message) => typeof message === 'string')
        .map((message) => `${label}${message}`)
    })
    if (messages.length) {
      return messages.join(' ')
    }
  }

  return 'The request could not be completed. Please try again.'
}
