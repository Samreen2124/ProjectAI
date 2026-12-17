import { API_BASE_URL, api } from './api.js'

const EMAIL_AGENT_API_URL = `${API_BASE_URL.replace(/\/accounts\/?$/, '')}/email-agent`

function parseEmailList(data) {
  if (Array.isArray(data)) {
    return data
  }
  if (Array.isArray(data?.results)) {
    return data.results
  }
  throw new Error('The server returned an unexpected email list response.')
}

export async function fetchEmails() {
  const { data } = await api.get(`${EMAIL_AGENT_API_URL}/emails/`)
  return parseEmailList(data)
}

export async function fetchEmail(emailId) {
  const { data } = await api.get(`${EMAIL_AGENT_API_URL}/emails/${emailId}/`)
  return data
}

export async function submitEmail(email) {
  const { data } = await api.post(`${EMAIL_AGENT_API_URL}/emails/`, email)
  return data
}

export async function uploadCompanyDocument(file, onUploadProgress) {
  const formData = new FormData()
  formData.append('file', file)

  const { data } = await api.post(
    `${EMAIL_AGENT_API_URL}/documents/upload/`,
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
      onUploadProgress,
    },
  )
  return data
}

export async function processEmail(emailId) {
  const { data } = await api.post(
    `${EMAIL_AGENT_API_URL}/emails/${emailId}/process/`,
    {},
    { timeout: 120000 },
  )
  return data
}
