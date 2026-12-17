import { API_BASE_URL, api } from './api.js'

const FINANCE_API_URL =
  `${API_BASE_URL.replace(/\/accounts\/?$/, '')}/finance`

function parseInvoiceList(data) {
  if (Array.isArray(data)) {
    return data
  }
  if (Array.isArray(data?.results)) {
    return data.results
  }
  throw new Error('The server returned an unexpected invoice list.')
}

export async function fetchInvoices() {
  const { data } = await api.get(`${FINANCE_API_URL}/invoices/`)
  return parseInvoiceList(data)
}

export async function fetchInvoice(invoiceId) {
  const { data } = await api.get(`${FINANCE_API_URL}/invoices/${invoiceId}/`)
  return data
}

export async function uploadInvoice(file) {
  const formData = new FormData()
  formData.append('file', file)

  const { data } = await api.post(
    `${FINANCE_API_URL}/invoices/upload/`,
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    },
  )
  return data
}

export async function extractInvoice(invoiceId) {
  const { data } = await api.post(
    `${FINANCE_API_URL}/invoices/${invoiceId}/extract/`,
    {},
    { timeout: 120000 },
  )
  return data
}

export async function reviewInvoice(invoiceId, reviewStatus, reviewNotes) {
  const payload = { review_status: reviewStatus }
  if (reviewNotes !== undefined) {
    payload.review_notes = reviewNotes
  }

  const { data } = await api.patch(
    `${FINANCE_API_URL}/invoices/${invoiceId}/review/`,
    payload,
  )
  return data
}
