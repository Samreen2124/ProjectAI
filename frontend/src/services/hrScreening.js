import { API_BASE_URL, api } from './api.js'

const HR_SCREENING_API_URL =
  `${API_BASE_URL.replace(/\/accounts\/?$/, '')}/hr-screening`

function parseList(data, resourceName) {
  if (Array.isArray(data)) {
    return data
  }
  if (Array.isArray(data?.results)) {
    return data.results
  }
  throw new Error(`The server returned an unexpected ${resourceName} list.`)
}

export async function fetchJobs() {
  const { data } = await api.get(`${HR_SCREENING_API_URL}/jobs/`)
  return parseList(data, 'job')
}

export async function fetchJob(jobId) {
  const { data } = await api.get(`${HR_SCREENING_API_URL}/jobs/${jobId}/`)
  return data
}

export async function createJob(job) {
  const { data } = await api.post(`${HR_SCREENING_API_URL}/jobs/`, job)
  return data
}

export async function updateJob(jobId, job) {
  const { data } = await api.patch(
    `${HR_SCREENING_API_URL}/jobs/${jobId}/`,
    job,
  )
  return data
}

export async function fetchCandidates(jobId) {
  const { data } = await api.get(
    `${HR_SCREENING_API_URL}/jobs/${jobId}/candidates/`,
  )
  return parseList(data, 'candidate')
}

export async function fetchCandidate(candidateId) {
  const { data } = await api.get(
    `${HR_SCREENING_API_URL}/candidates/${candidateId}/`,
  )
  return data
}

export async function uploadResume(jobId, { fullName, email, file }) {
  const formData = new FormData()
  formData.append('full_name', fullName)
  formData.append('email', email)
  formData.append('file', file)

  const { data } = await api.post(
    `${HR_SCREENING_API_URL}/jobs/${jobId}/candidates/upload/`,
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    },
  )
  return data
}

export async function analyzeCandidate(candidateId) {
  const { data } = await api.post(
    `${HR_SCREENING_API_URL}/candidates/${candidateId}/analyze/`,
    {},
    { timeout: 120000 },
  )
  return data
}

export async function updateCandidateReview(candidateId, reviewStatus, hrNotes) {
  const payload = { review_status: reviewStatus }
  if (hrNotes !== undefined) payload.hr_notes = hrNotes

  const { data } = await api.patch(
    `${HR_SCREENING_API_URL}/candidates/${candidateId}/review/`,
    payload,
  )
  return data
}
