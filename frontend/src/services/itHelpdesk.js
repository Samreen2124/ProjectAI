import { API_BASE_URL, api } from './api.js'

const IT_HELPDESK_API_URL =
  `${API_BASE_URL.replace(/\/accounts\/?$/, '')}/it-helpdesk`

function parseTicketList(data) {
  if (Array.isArray(data)) {
    return data
  }
  if (Array.isArray(data?.results)) {
    return data.results
  }
  throw new Error('The server returned an unexpected ticket list.')
}

function parseKnowledgeDocumentList(data) {
  if (Array.isArray(data?.documents)) {
    return data.documents
  }
  throw new Error('The server returned an unexpected knowledge document list.')
}

export async function getTickets() {
  const { data } = await api.get(`${IT_HELPDESK_API_URL}/tickets/`)
  return parseTicketList(data)
}

export async function createTicket(data) {
  const response = await api.post(`${IT_HELPDESK_API_URL}/tickets/`, data)
  return response.data
}

export async function getTicket(id) {
  const { data } = await api.get(`${IT_HELPDESK_API_URL}/tickets/${id}/`)
  return data
}

export async function analyzeTicket(id) {
  const { data } = await api.post(
    `${IT_HELPDESK_API_URL}/tickets/${id}/analyze/`,
    {},
    { timeout: 120000 },
  )
  return data
}

export async function updateTicketStatus(id, data) {
  const response = await api.patch(
    `${IT_HELPDESK_API_URL}/tickets/${id}/status/`,
    data,
  )
  return response.data
}

export async function assignTicket(id, data) {
  const response = await api.patch(
    `${IT_HELPDESK_API_URL}/tickets/${id}/assignment/`,
    data,
  )
  return response.data
}

export async function resolveTicket(id, data) {
  const response = await api.patch(
    `${IT_HELPDESK_API_URL}/tickets/${id}/resolution/`,
    data,
  )
  return response.data
}

export async function uploadKnowledgeDocument(file) {
  const formData = new FormData()
  formData.append('file', file)

  const { data } = await api.post(
    `${IT_HELPDESK_API_URL}/documents/upload/`,
    formData,
    {
      headers: { 'Content-Type': null },
      timeout: 120000,
    },
  )
  return data
}

export async function getKnowledgeDocuments() {
  const { data } = await api.get(`${IT_HELPDESK_API_URL}/documents/`)
  return parseKnowledgeDocumentList(data)
}
