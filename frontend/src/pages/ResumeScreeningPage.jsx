import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import Icons from '../components/Icons.jsx'
import { getApiErrorMessage } from '../services/auth.js'
import {
  analyzeCandidate,
  createJob,
  fetchCandidate,
  fetchCandidates,
  fetchJob,
  fetchJobs,
  updateCandidateReview,
  updateJob,
  uploadResume,
} from '../services/hrScreening.js'

const MAX_RESUME_SIZE_BYTES = 10 * 1024 * 1024
const MAX_BULK_RESUME_COUNT = 100
const EMPTY_JOB_FORM = {
  title: '',
  department: '',
  description: '',
  requiredSkills: '',
  minimumExperience: '',
}
const CANDIDATE_STATUS_FILTERS = [
  { value: 'ALL', label: 'All' },
  { value: 'PENDING', label: 'Pending' },
  { value: 'SHORTLISTED', label: 'Shortlisted' },
  { value: 'ON_HOLD', label: 'On Hold' },
  { value: 'REJECTED', label: 'Rejected' },
]
const CANDIDATE_SUMMARY_ITEMS = [
  { key: 'total', label: 'Total candidates', tone: 'total' },
  { key: 'PENDING', label: 'Pending', tone: 'pending' },
  { key: 'SHORTLISTED', label: 'Shortlisted', tone: 'shortlisted' },
  { key: 'ON_HOLD', label: 'On Hold', tone: 'on-hold' },
  { key: 'REJECTED', label: 'Rejected', tone: 'rejected' },
]

function formatDate(value) {
  if (!value) return 'Date unavailable'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? 'Date unavailable'
    : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(date)
}

function formatJobApiError(error) {
  const data = error?.response?.data
  if (!data || typeof data !== 'object') {
    return getApiErrorMessage(error)
  }

  const messages = []
  function collect(value, field) {
    if (typeof value === 'string') {
      messages.push(`${field ? `${field}: ` : ''}${value}`)
    } else if (Array.isArray(value)) {
      value.forEach((item, index) => {
        collect(
          item,
          typeof item === 'string' ? field : `${field}[${index}]`,
        )
      })
    } else if (value && typeof value === 'object') {
      Object.entries(value).forEach(([key, item]) => {
        collect(item, field ? `${field}.${key}` : key)
      })
    } else if (value !== undefined) {
      messages.push(`${field ? `${field}: ` : ''}${String(value)}`)
    }
  }

  collect(data, '')
  return messages.length ? messages.join('\n') : getApiErrorMessage(error)
}

function formatReviewStatus(status) {
  return status
    ? status
        .split('_')
        .map((part) => part.charAt(0) + part.slice(1).toLowerCase())
        .join(' ')
    : 'Pending'
}

function getMatchScore(candidate) {
  const score = candidate.ai_analysis?.match_score
  return Number.isInteger(score) && score >= 0 && score <= 100 ? score : null
}

function parseCsvRows(text) {
  const rows = []
  let row = []
  let field = ''
  let insideQuotes = false
  let afterQuote = false

  function finishField() {
    row.push(field)
    field = ''
    afterQuote = false
  }

  function finishRow() {
    finishField()
    if (row.some((value) => value.trim())) rows.push(row)
    row = []
  }

  const csvText = text.replace(/^\uFEFF/, '')
  for (let index = 0; index < csvText.length; index += 1) {
    const character = csvText[index]
    if (insideQuotes) {
      if (character === '"') {
        if (csvText[index + 1] === '"') {
          field += '"'
          index += 1
        } else {
          insideQuotes = false
          afterQuote = true
        }
      } else {
        field += character
      }
      continue
    }

    if (afterQuote) {
      if (character === ',') {
        finishField()
      } else if (character === '\r' || character === '\n') {
        finishRow()
        if (character === '\r' && csvText[index + 1] === '\n') index += 1
      } else if (character !== ' ' && character !== '\t') {
        throw new Error('CSV has unexpected text after a quoted value.')
      }
      continue
    }

    if (character === '"') {
      if (field) throw new Error('CSV has a quote inside an unquoted value.')
      insideQuotes = true
    } else if (character === ',') {
      finishField()
    } else if (character === '\r' || character === '\n') {
      finishRow()
      if (character === '\r' && csvText[index + 1] === '\n') index += 1
    } else {
      field += character
    }
  }

  if (insideQuotes) throw new Error('CSV has an unclosed quoted value.')
  if (field || row.length || afterQuote) finishRow()
  return rows
}

function validateBulkResumeManifest(files, manifestText) {
  const errors = []
  if (files.length === 0) errors.push('Select at least one resume.')
  if (files.length > MAX_BULK_RESUME_COUNT) {
    errors.push(`Select no more than ${MAX_BULK_RESUME_COUNT} resumes.`)
  }

  const filesByName = new Map()
  files.forEach((file) => {
    const normalizedName = file.name.trim().toLocaleLowerCase()
    if (filesByName.has(normalizedName)) {
      errors.push(`Duplicate selected filename: ${file.name}`)
    } else {
      filesByName.set(normalizedName, file)
    }
    if (!/\.(pdf|docx)$/i.test(file.name)) {
      errors.push(`${file.name}: only PDF and DOCX resumes are supported.`)
    }
    if (file.size === 0) errors.push(`${file.name}: the file is empty.`)
    if (file.size > MAX_RESUME_SIZE_BYTES) {
      errors.push(`${file.name}: the file exceeds the 10 MB limit.`)
    }
  })

  let csvRows
  try {
    csvRows = parseCsvRows(manifestText)
  } catch (error) {
    return {
      rows: [],
      errors: [...errors, error.message],
    }
  }
  if (csvRows.length === 0) {
    return { rows: [], errors: [...errors, 'The CSV manifest is empty.'] }
  }

  const headers = csvRows[0].map((header) => header.trim().toLocaleLowerCase())
  const requiredHeaders = ['resume_filename', 'full_name', 'email']
  if (
    headers.length !== requiredHeaders.length
    || new Set(headers).size !== requiredHeaders.length
    || requiredHeaders.some((header) => !headers.includes(header))
  ) {
    return {
      rows: [],
      errors: [
        ...errors,
        'The CSV must contain exactly these columns: resume_filename, full_name, email.',
      ],
    }
  }

  const columnIndex = Object.fromEntries(
    requiredHeaders.map((header) => [header, headers.indexOf(header)]),
  )
  const mappedFiles = new Set()
  const seenEmails = new Set()
  const previewRows = []

  csvRows.slice(1).forEach((values, index) => {
    const rowNumber = index + 2
    if (values.length !== headers.length) {
      errors.push(`CSV row ${rowNumber} must have exactly three values.`)
      return
    }

    const filename = values[columnIndex.resume_filename].trim()
    const fullName = values[columnIndex.full_name].trim()
    const email = values[columnIndex.email].trim()
    const normalizedFilename = filename.toLocaleLowerCase()
    const normalizedEmail = email.toLocaleLowerCase()
    const file = filesByName.get(normalizedFilename)
    let rowIsValid = true

    if (!filename) {
      errors.push(`CSV row ${rowNumber} is missing a resume_filename.`)
      rowIsValid = false
    } else if (!file) {
      errors.push(`CSV row ${rowNumber} does not match a selected resume.`)
      rowIsValid = false
    } else if (mappedFiles.has(normalizedFilename)) {
      errors.push(`CSV row ${rowNumber} duplicates a resume mapping.`)
      rowIsValid = false
    } else {
      mappedFiles.add(normalizedFilename)
    }

    if (!fullName) {
      errors.push(`CSV row ${rowNumber} is missing a candidate name.`)
      rowIsValid = false
    } else if (fullName.length > 150) {
      errors.push(`CSV row ${rowNumber} candidate name exceeds 150 characters.`)
      rowIsValid = false
    }

    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      errors.push(`CSV row ${rowNumber} must contain a valid email address.`)
      rowIsValid = false
    } else if (email.length > 254) {
      errors.push(`CSV row ${rowNumber} email exceeds 254 characters.`)
      rowIsValid = false
    } else if (seenEmails.has(normalizedEmail)) {
      errors.push(`CSV row ${rowNumber} duplicates a candidate email.`)
      rowIsValid = false
    } else {
      seenEmails.add(normalizedEmail)
    }

    if (rowIsValid) {
      previewRows.push({
        id: `${file.name}-${rowNumber}`,
        file,
        fullName,
        email,
        status: 'queued',
        error: '',
      })
    }
  })

  filesByName.forEach((file, filename) => {
    if (!mappedFiles.has(filename)) {
      errors.push(`${file.name}: no CSV row maps to this resume.`)
    }
  })

  return {
    rows: errors.length === 0 ? previewRows : [],
    errors,
  }
}

function formatBulkUploadStatus(status) {
  const labels = {
    queued: 'Queued',
    uploading: 'Uploading',
    uploaded: 'Uploaded',
    failed: 'Failed',
    outcome_unknown: 'Outcome unknown',
  }
  return labels[status] || 'Unknown'
}

function ResultList({ title, items, emptyText, tone = '' }) {
  return (
    <section className="hr-analysis-section">
      <h3>{title}</h3>
      {items?.length ? (
        <ul className={`hr-analysis-list${tone ? ` ${tone}` : ''}`}>
          {items.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}
        </ul>
      ) : (
        <p className="hr-muted-copy">{emptyText}</p>
      )}
    </section>
  )
}

function ResumeScreeningPage() {
  const [jobs, setJobs] = useState([])
  const [activeJob, setActiveJob] = useState(null)
  const [candidates, setCandidates] = useState([])
  const [selectedCandidateId, setSelectedCandidateId] = useState(null)
  const [candidateStatusFilter, setCandidateStatusFilter] = useState('ALL')
  const [candidateSearch, setCandidateSearch] = useState('')
  const [candidateScoreOrder, setCandidateScoreOrder] = useState('DESC')
  const [isLoadingJobs, setIsLoadingJobs] = useState(true)
  const [isLoadingJob, setIsLoadingJob] = useState(false)
  const [isSavingJob, setIsSavingJob] = useState(false)
  const [isUploadingResume, setIsUploadingResume] = useState(false)
  const [analyzingCandidateId, setAnalyzingCandidateId] = useState(null)
  const [reviewingCandidateId, setReviewingCandidateId] = useState(null)
  const [reviewingStatus, setReviewingStatus] = useState(null)
  const [isLoadingReviewDetails, setIsLoadingReviewDetails] = useState(false)
  const [reviewDetailsForCandidateId, setReviewDetailsForCandidateId] = useState(null)
  const [reviewDetailsRetry, setReviewDetailsRetry] = useState(0)
  const [reviewNotes, setReviewNotes] = useState('')
  const [jobFormMode, setJobFormMode] = useState('')
  const [jobForm, setJobForm] = useState(EMPTY_JOB_FORM)
  const [candidateForm, setCandidateForm] = useState({
    fullName: '',
    email: '',
    file: null,
  })
  const [bulkResumeFiles, setBulkResumeFiles] = useState([])
  const [bulkManifestFile, setBulkManifestFile] = useState(null)
  const [bulkBatch, setBulkBatch] = useState([])
  const [bulkValidationErrors, setBulkValidationErrors] = useState([])
  const [bulkProgress, setBulkProgress] = useState({ completed: 0, total: 0 })
  const [isPreparingBulk, setIsPreparingBulk] = useState(false)
  const [isBulkUploading, setIsBulkUploading] = useState(false)
  const [pageError, setPageError] = useState('')
  const [formError, setFormError] = useState('')
  const [notice, setNotice] = useState('')
  const bulkResumeInputRef = useRef(null)
  const bulkManifestInputRef = useRef(null)
  const bulkUploadLockRef = useRef(false)
  const bulkPrepareLockRef = useRef(false)

  const candidateCounts = useMemo(() => {
    const counts = {
      total: candidates.length,
      PENDING: 0,
      SHORTLISTED: 0,
      ON_HOLD: 0,
      REJECTED: 0,
    }
    candidates.forEach((candidate) => {
      const reviewStatus = candidate.review_status || 'PENDING'
      if (reviewStatus in counts && reviewStatus !== 'total') {
        counts[reviewStatus] += 1
      }
    })
    return counts
  }, [candidates])

  const visibleCandidates = useMemo(() => {
    const search = candidateSearch.trim().toLocaleLowerCase()
    return candidates
      .filter((candidate) => (
        candidateStatusFilter === 'ALL'
        || (candidate.review_status || 'PENDING') === candidateStatusFilter
      ))
      .filter((candidate) => (
        !search
        || `${candidate.full_name || ''} ${candidate.email || ''}`
          .toLocaleLowerCase()
          .includes(search)
      ))
      .sort((left, right) => {
        const leftScore = getMatchScore(left)
        const rightScore = getMatchScore(right)
        if (leftScore === null) return rightScore === null ? 0 : 1
        if (rightScore === null) return -1
        return candidateScoreOrder === 'DESC'
          ? rightScore - leftScore
          : leftScore - rightScore
      })
  }, [candidates, candidateScoreOrder, candidateSearch, candidateStatusFilter])

  const bulkBatchSummary = useMemo(
    () => bulkBatch.reduce(
      (summary, item) => {
        summary[item.status] = (summary[item.status] || 0) + 1
        return summary
      },
      { uploaded: 0, failed: 0, outcome_unknown: 0 },
    ),
    [bulkBatch],
  )
  const bulkBatchFinished = (
    bulkBatch.length > 0
    && !isBulkUploading
    && bulkBatch.every((item) => (
      item.status === 'uploaded'
      || item.status === 'failed'
      || item.status === 'outcome_unknown'
    ))
  )

  useEffect(() => {
    let active = true
    fetchJobs()
      .then((items) => {
        if (active) setJobs(items)
      })
      .catch((error) => {
        if (active) setPageError(getApiErrorMessage(error))
      })
      .finally(() => {
        if (active) setIsLoadingJobs(false)
      })

    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    let active = true
    if (selectedCandidateId === null) {
      setReviewNotes('')
      setReviewDetailsForCandidateId(null)
      setIsLoadingReviewDetails(false)
      return () => {
        active = false
      }
    }

    setPageError('')
    setReviewNotes('')
    setReviewDetailsForCandidateId(null)
    setIsLoadingReviewDetails(true)
    fetchCandidate(selectedCandidateId)
      .then((candidate) => {
        if (active) {
          setReviewNotes(candidate.hr_notes || '')
          setReviewDetailsForCandidateId(selectedCandidateId)
        }
      })
      .catch((error) => {
        if (active) setPageError(getApiErrorMessage(error))
      })
      .finally(() => {
        if (active) setIsLoadingReviewDetails(false)
      })

    return () => {
      active = false
    }
  }, [selectedCandidateId, reviewDetailsRetry])

  const openJob = useCallback(async (jobId) => {
    if (bulkUploadLockRef.current || bulkPrepareLockRef.current) return
    setPageError('')
    setNotice('')
    setActiveJob(null)
    setCandidates([])
    setSelectedCandidateId(null)
    setCandidateStatusFilter('ALL')
    setCandidateSearch('')
    setBulkResumeFiles([])
    setBulkManifestFile(null)
    setBulkBatch([])
    setBulkValidationErrors([])
    setBulkProgress({ completed: 0, total: 0 })
    if (bulkResumeInputRef.current) bulkResumeInputRef.current.value = ''
    if (bulkManifestInputRef.current) bulkManifestInputRef.current.value = ''
    setIsLoadingJob(true)

    try {
      const [job, items] = await Promise.all([
        fetchJob(jobId),
        fetchCandidates(jobId),
      ])
      setActiveJob(job)
      setCandidates(items)
      setSelectedCandidateId(items[0]?.id ?? null)
    } catch (error) {
      setPageError(getApiErrorMessage(error))
    } finally {
      setIsLoadingJob(false)
    }
  }, [])

  function startCreateJob() {
    setPageError('')
    setFormError('')
    setJobForm(EMPTY_JOB_FORM)
    setJobFormMode('create')
  }

  function startEditJob() {
    if (!activeJob) return
    setPageError('')
    setFormError('')
    setJobForm({
      title: activeJob.title,
      department: activeJob.department,
      description: activeJob.description,
      requiredSkills: activeJob.required_skills.join(', '),
      minimumExperience: activeJob.minimum_experience ?? '',
    })
    setJobFormMode('edit')
  }

  function updateJobForm(event) {
    const { name, value } = event.target
    setJobForm((current) => ({ ...current, [name]: value }))
  }

  async function handleSaveJob(event) {
    event.preventDefault()
    setPageError('')
    setFormError('')
    setNotice('')

    const requiredSkills = jobForm.requiredSkills
      .split(',')
      .map((skill) => skill.trim())
      .filter(Boolean)
    if (!requiredSkills.length) {
      setFormError('Add at least one required skill, separated by commas.')
      return
    }

    const payload = {
      title: jobForm.title.trim(),
      department: jobForm.department.trim(),
      description: jobForm.description.trim(),
      required_skills: requiredSkills,
      minimum_experience: jobForm.minimumExperience === ''
        ? null
        : Number(jobForm.minimumExperience),
    }
    setIsSavingJob(true)
    try {
      let successMessage
      if (jobFormMode === 'edit' && activeJob) {
        const updated = await updateJob(activeJob.id, payload)
        setJobs((current) =>
          current.map((job) => job.id === updated.id ? updated : job),
        )
        setActiveJob(updated)
        successMessage = 'Job description updated.'
      } else {
        const created = await createJob(payload)
        setJobs((current) => [created, ...current])
        await openJob(created.id)
        successMessage = 'Job description created.'
      }
      setJobFormMode('')
      setNotice(successMessage)
    } catch (error) {
      setPageError(formatJobApiError(error))
    } finally {
      setIsSavingJob(false)
    }
  }

  function updateCandidateForm(event) {
    const { name, value, files } = event.target
    setCandidateForm((current) => ({
      ...current,
      [name]: name === 'file' ? files?.[0] || null : value,
    }))
    setPageError('')
    setNotice('')
  }

  function invalidateBulkPreview() {
    setBulkBatch([])
    setBulkValidationErrors([])
    setBulkProgress({ completed: 0, total: 0 })
  }

  function handleBulkResumeFilesChange(event) {
    if (bulkUploadLockRef.current) return
    setBulkResumeFiles(Array.from(event.target.files || []))
    invalidateBulkPreview()
  }

  function handleBulkManifestChange(event) {
    if (bulkUploadLockRef.current) return
    setBulkManifestFile(event.target.files?.[0] || null)
    invalidateBulkPreview()
  }

  async function handlePrepareBulkUpload() {
    if (
      isPreparingBulk
      || isBulkUploading
      || bulkUploadLockRef.current
      || bulkPrepareLockRef.current
    ) return
    setPageError('')
    setNotice('')

    if (!activeJob) {
      setBulkValidationErrors(['Select an active job before preparing uploads.'])
      return
    }
    if (!bulkManifestFile) {
      setBulkValidationErrors(['Select a CSV manifest.'])
      return
    }
    if (!/\.csv$/i.test(bulkManifestFile.name)) {
      setBulkValidationErrors(['The manifest must be a CSV file.'])
      return
    }

    bulkPrepareLockRef.current = true
    setIsPreparingBulk(true)
    try {
      const validation = validateBulkResumeManifest(
        bulkResumeFiles,
        await bulkManifestFile.text(),
      )
      setBulkValidationErrors(validation.errors)
      setBulkBatch(validation.rows)
      setBulkProgress({ completed: 0, total: validation.rows.length })
    } catch {
      setBulkValidationErrors(['The CSV manifest could not be read.'])
      setBulkBatch([])
    } finally {
      bulkPrepareLockRef.current = false
      setIsPreparingBulk(false)
    }
  }

  function clearBulkUpload() {
    if (bulkUploadLockRef.current || bulkPrepareLockRef.current) return
    setBulkResumeFiles([])
    setBulkManifestFile(null)
    setBulkBatch([])
    setBulkValidationErrors([])
    setBulkProgress({ completed: 0, total: 0 })
    if (bulkResumeInputRef.current) bulkResumeInputRef.current.value = ''
    if (bulkManifestInputRef.current) bulkManifestInputRef.current.value = ''
  }

  async function handleStartBulkUpload() {
    if (
      bulkUploadLockRef.current
      || isBulkUploading
      || isUploadingResume
      || jobFormMode
      || !activeJob
      || bulkBatch.length === 0
      || bulkBatch.some((item) => item.status !== 'queued')
    ) {
      return
    }

    bulkUploadLockRef.current = true
    setIsBulkUploading(true)
    setPageError('')
    setNotice('')
    setCandidateStatusFilter('ALL')
    setCandidateSearch('')
    setBulkProgress({ completed: 0, total: bulkBatch.length })
    const jobId = activeJob.id
    const queuedCandidates = [...bulkBatch]
    let uploaded = 0
    let failed = 0
    let outcomeUnknown = 0

    try {
      for (const item of queuedCandidates) {
        setBulkBatch((current) =>
          current.map((candidate) =>
            candidate.id === item.id
              ? { ...candidate, status: 'uploading', error: '' }
              : candidate,
          ),
        )
        try {
          const created = await uploadResume(jobId, {
            fullName: item.fullName,
            email: item.email,
            file: item.file,
          })
          setCandidates((current) => [created, ...current])
          setBulkBatch((current) =>
            current.map((candidate) =>
              candidate.id === item.id
                ? { ...candidate, status: 'uploaded' }
                : candidate,
            ),
          )
          uploaded += 1
        } catch (error) {
          const isOutcomeUnknown = !error?.response
          const status = isOutcomeUnknown ? 'outcome_unknown' : 'failed'
          const message = isOutcomeUnknown
            ? 'The server did not confirm the result. Check the candidate list before taking further action.'
            : getApiErrorMessage(error)
          setBulkBatch((current) =>
            current.map((candidate) =>
              candidate.id === item.id
                ? { ...candidate, status, error: message }
                : candidate,
            ),
          )
          if (isOutcomeUnknown) {
            outcomeUnknown += 1
          } else {
            failed += 1
          }
        } finally {
          setBulkProgress((current) => ({
            ...current,
            completed: current.completed + 1,
          }))
        }
      }

      setNotice(
        `Bulk upload complete: ${uploaded} uploaded, ${failed} failed, ${outcomeUnknown} outcome unknown.`,
      )
    } finally {
      bulkUploadLockRef.current = false
      setIsBulkUploading(false)
    }
  }

  async function handleResumeUpload(event) {
    event.preventDefault()
    if (isUploadingResume || isBulkUploading || bulkUploadLockRef.current) return
    const formElement = event.currentTarget
    if (!activeJob || !candidateForm.file) {
      setPageError('Choose a PDF or DOCX resume to upload.')
      return
    }
    if (!/\.(pdf|docx)$/i.test(candidateForm.file.name)) {
      setPageError('Only PDF and DOCX resumes are supported.')
      return
    }
    if (candidateForm.file.size === 0) {
      setPageError('The selected resume is empty.')
      return
    }
    if (candidateForm.file.size > MAX_RESUME_SIZE_BYTES) {
      setPageError('The resume must be 10 MB or smaller.')
      return
    }

    setPageError('')
    setNotice('')
    setIsUploadingResume(true)
    try {
      const created = await uploadResume(activeJob.id, candidateForm)
      setCandidates((current) => [created, ...current])
      setCandidateStatusFilter('ALL')
      setCandidateSearch('')
      setSelectedCandidateId(created.id)
      setCandidateForm({ fullName: '', email: '', file: null })
      formElement.reset()
      setNotice('Resume uploaded and text extracted.')
    } catch (error) {
      setPageError(getApiErrorMessage(error))
    } finally {
      setIsUploadingResume(false)
    }
  }

  async function handleAnalyze(candidateId) {
    setPageError('')
    setNotice('')
    setAnalyzingCandidateId(candidateId)
    try {
      const result = await analyzeCandidate(candidateId)
      setCandidates((current) =>
        current.map((candidate) =>
          candidate.id === candidateId
            ? {
                ...candidate,
                ai_analysis: result.ai_analysis,
              }
            : candidate,
        ),
      )
      setSelectedCandidateId(candidateId)
      setNotice('Resume analysis is ready for HR review.')
    } catch (error) {
      setPageError(getApiErrorMessage(error))
    } finally {
      setAnalyzingCandidateId(null)
    }
  }

  async function handleReviewDecision(reviewStatus) {
    if (!selectedCandidate || reviewingCandidateId !== null || !reviewDetailsLoaded) {
      return
    }

    const candidateId = selectedCandidate.id
    const candidateName = selectedCandidate.full_name
    setPageError('')
    setNotice('')
    setReviewingCandidateId(candidateId)
    setReviewingStatus(reviewStatus)
    try {
      const updated = await updateCandidateReview(
        candidateId,
        reviewStatus,
        reviewNotes,
      )
      setCandidates((current) =>
        current.map((candidate) =>
          candidate.id === candidateId
            ? {
                ...candidate,
                review_status: updated.review_status,
                hr_notes: updated.hr_notes,
                reviewed_by: updated.reviewed_by,
                reviewed_at: updated.reviewed_at,
              }
            : candidate,
        ),
      )
      if (selectedCandidateId === candidateId) {
        setReviewNotes(updated.hr_notes || '')
      }
      setNotice(
        `${candidateName} marked ${formatReviewStatus(updated.review_status).toLowerCase()}.`,
      )
    } catch (error) {
      setPageError(getApiErrorMessage(error))
    } finally {
      setReviewingCandidateId(null)
      setReviewingStatus(null)
    }
  }

  const selectedCandidate = candidates.find(
    (candidate) => candidate.id === selectedCandidateId,
  )
  const reviewDetailsLoaded = (
    selectedCandidateId !== null
    && reviewDetailsForCandidateId === selectedCandidateId
  )
  const isEditing = jobFormMode === 'edit'

  return (
    <div className="dashboard-page hr-screening-page">
      <div className="page-heading hr-screening-heading">
        <div>
          <span className="section-kicker">PEOPLE OPERATIONS</span>
          <h1>Resume screening</h1>
          <p>Manage job requirements and review candidate experience.</p>
        </div>
        <button
          className="primary-button hr-create-job-button"
          disabled={isBulkUploading || isPreparingBulk}
          onClick={startCreateJob}
          type="button"
        >
          <span aria-hidden="true">+</span> Create job description
        </button>
      </div>

      {pageError && (
        <p
          className="form-message form-message--error"
          role="alert"
          style={{ whiteSpace: 'pre-line' }}
        >
          {pageError}
        </p>
      )}
      {notice && <p className="form-message form-message--success" role="status">{notice}</p>}

      {jobFormMode && (
        <section aria-labelledby="hr-job-form-title" className="email-panel hr-job-form-panel">
          <div className="hr-section-heading">
            <div>
              <span className="section-kicker">{isEditing ? 'JOB DETAILS' : 'NEW ROLE'}</span>
              <h2 id="hr-job-form-title">
                {isEditing ? 'Edit job description' : 'Create a job description'}
              </h2>
            </div>
            <button
              className="hr-text-button"
              onClick={() => setJobFormMode('')}
              type="button"
            >
              Cancel
            </button>
          </div>
          {formError && <p className="form-message form-message--error" role="alert">{formError}</p>}
          <form className="hr-form-grid" onSubmit={handleSaveJob}>
            <div className="email-form-field">
              <label htmlFor="hr-job-title">Job title</label>
              <input
                autoComplete="off"
                id="hr-job-title"
                maxLength={200}
                name="title"
                onChange={updateJobForm}
                required
                value={jobForm.title}
              />
            </div>
            <div className="email-form-field">
              <label htmlFor="hr-job-department">Department</label>
              <input
                id="hr-job-department"
                maxLength={100}
                name="department"
                onChange={updateJobForm}
                required
                value={jobForm.department}
              />
            </div>
            <div className="email-form-field hr-form-span">
              <label htmlFor="hr-job-description">Description</label>
              <textarea
                id="hr-job-description"
                name="description"
                onChange={updateJobForm}
                required
                rows="4"
                value={jobForm.description}
              />
            </div>
            <div className="email-form-field hr-form-span">
              <label htmlFor="hr-required-skills">
                Required skills
                <span>Separate skills with commas</span>
              </label>
              <input
                id="hr-required-skills"
                name="requiredSkills"
                onChange={updateJobForm}
                placeholder="Python, Django, SQL"
                required
                value={jobForm.requiredSkills}
              />
            </div>
            <div className="email-form-field">
              <label htmlFor="hr-minimum-experience">
                Minimum experience
                <span>Years · optional</span>
              </label>
              <input
                id="hr-minimum-experience"
                min="0"
                name="minimumExperience"
                onChange={updateJobForm}
                placeholder="e.g. 2"
                step="0.1"
                type="number"
                value={jobForm.minimumExperience}
              />
            </div>
            <div className="hr-form-actions hr-form-span">
              <button className="primary-button" disabled={isSavingJob} type="submit">
                {isSavingJob ? 'Saving…' : isEditing ? 'Save changes' : 'Create job'}
              </button>
            </div>
          </form>
        </section>
      )}

      <div className="hr-screening-layout">
        <aside aria-labelledby="hr-jobs-title" className="email-panel hr-jobs-panel">
          <div className="hr-section-heading">
            <div>
              <span className="section-kicker">YOUR OPENINGS</span>
              <h2 id="hr-jobs-title">Job descriptions</h2>
            </div>
            <span className="email-count">{jobs.length}</span>
          </div>
          {isLoadingJobs ? (
            <p className="hr-muted-copy" role="status">Loading your jobs…</p>
          ) : jobs.length ? (
            <div className="hr-job-list">
              {jobs.map((job) => (
                <button
                  aria-pressed={activeJob?.id === job.id}
                  className={`hr-job-card${activeJob?.id === job.id ? ' is-selected' : ''}`}
                  disabled={isBulkUploading || isPreparingBulk}
                  key={job.id}
                  onClick={() => openJob(job.id)}
                  type="button"
                >
                  <span className="hr-job-card-top">
                    <strong>{job.title}</strong>
                    <Icons name="chevron" size={16} />
                  </span>
                  <span>{job.department}</span>
                  <small>{job.required_skills.length} required skills</small>
                </button>
              ))}
            </div>
          ) : (
            <div className="hr-empty-state">
              <span className="hr-empty-icon"><Icons name="users" size={20} /></span>
              <strong>No job descriptions yet</strong>
              <p>Create a job description to start adding candidates.</p>
              <button className="hr-text-button" onClick={startCreateJob} type="button">
                Create your first job
              </button>
            </div>
          )}
        </aside>

        <main className="hr-screening-main">
          {isLoadingJob ? (
            <section className="email-panel hr-empty-state" role="status">
              <strong>Loading job and candidates…</strong>
            </section>
          ) : activeJob ? (
            <>
              <section className="email-panel hr-job-detail-panel">
                <div className="hr-job-detail-header">
                  <div>
                    <span className="section-kicker">{activeJob.department}</span>
                    <h2>{activeJob.title}</h2>
                    <p>{activeJob.description}</p>
                  </div>
                  <button
                    className="hr-secondary-button"
                    disabled={isBulkUploading || isPreparingBulk}
                    onClick={startEditJob}
                    type="button"
                  >
                    Edit job
                  </button>
                </div>
                <div className="hr-job-meta">
                  <span><strong>{candidates.length}</strong> {candidates.length === 1 ? 'candidate' : 'candidates'}</span>
                  {activeJob.minimum_experience !== null && activeJob.minimum_experience !== ''
                    ? <span><strong>{activeJob.minimum_experience} years</strong> minimum experience</span>
                    : <span>No minimum experience set</span>}
                </div>
                <div className="hr-chip-list" aria-label="Required skills">
                  {activeJob.required_skills.map((skill) => (
                    <span className="hr-chip" key={skill}>{skill}</span>
                  ))}
                </div>
              </section>

              <section aria-labelledby="hr-upload-title" className="email-panel">
                <div className="hr-section-heading">
                  <div>
                    <span className="section-kicker">ADD A CANDIDATE</span>
                    <h2 id="hr-upload-title">Upload a resume</h2>
                    <p>PDF or DOCX · 10 MB maximum</p>
                  </div>
                </div>
                <form className="hr-upload-form" onSubmit={handleResumeUpload}>
                  <div className="email-form-field">
                    <label htmlFor="hr-candidate-name">Candidate name</label>
                    <input
                      autoComplete="name"
                      disabled={isBulkUploading}
                      id="hr-candidate-name"
                      name="fullName"
                      onChange={updateCandidateForm}
                      required
                      value={candidateForm.fullName}
                    />
                  </div>
                  <div className="email-form-field">
                    <label htmlFor="hr-candidate-email">Candidate email</label>
                    <input
                      autoComplete="email"
                      disabled={isBulkUploading}
                      id="hr-candidate-email"
                      name="email"
                      onChange={updateCandidateForm}
                      required
                      type="email"
                      value={candidateForm.email}
                    />
                  </div>
                  <div className="email-form-field hr-form-span">
                    <label htmlFor="hr-candidate-resume">
                      Resume file
                      <span>PDF or DOCX · Up to 10 MB</span>
                    </label>
                    <input
                      accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                      disabled={isUploadingResume || isBulkUploading}
                      id="hr-candidate-resume"
                      name="file"
                      onChange={updateCandidateForm}
                      required
                      type="file"
                    />
                  </div>
                  <div className="hr-form-actions hr-form-span">
                    <button
                      className="primary-button"
                      disabled={isUploadingResume || isBulkUploading}
                      type="submit"
                    >
                      {isUploadingResume ? 'Extracting resume text…' : 'Upload resume'}
                    </button>
                  </div>
                </form>
              </section>

              <section
                aria-labelledby="hr-bulk-upload-title"
                className="email-panel hr-bulk-upload-panel"
              >
                <div className="hr-section-heading">
                  <div>
                    <span className="section-kicker">BATCH INTAKE</span>
                    <h2 id="hr-bulk-upload-title">Bulk resume upload</h2>
                    <p>Select up to 100 resumes and map each one with a CSV manifest.</p>
                  </div>
                </div>
                <div className="hr-bulk-upload-fields">
                  <div className="email-form-field">
                    <label htmlFor="hr-bulk-resumes">Resume files</label>
                    <input
                      accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                      disabled={isBulkUploading || isPreparingBulk}
                      id="hr-bulk-resumes"
                      multiple
                      onChange={handleBulkResumeFilesChange}
                      ref={bulkResumeInputRef}
                      type="file"
                    />
                    <span className="hr-bulk-field-hint">
                      PDF or DOCX, up to 10 MB each. {bulkResumeFiles.length} selected.
                    </span>
                  </div>
                  <div className="email-form-field">
                    <label htmlFor="hr-bulk-manifest">CSV manifest</label>
                    <input
                      accept=".csv,text/csv"
                      disabled={isBulkUploading || isPreparingBulk}
                      id="hr-bulk-manifest"
                      onChange={handleBulkManifestChange}
                      ref={bulkManifestInputRef}
                      type="file"
                    />
                    <span className="hr-bulk-field-hint">
                      Required columns: resume_filename, full_name, email.
                    </span>
                  </div>
                </div>
                {bulkValidationErrors.length > 0 && (
                  <div className="hr-bulk-validation-errors" role="alert">
                    <strong>Review these issues before uploading:</strong>
                    <ul>
                      {bulkValidationErrors.map((error, index) => (
                        <li key={`${error}-${index}`}>{error}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="hr-bulk-upload-actions">
                  <button
                    className="hr-secondary-button"
                    disabled={
                      isBulkUploading
                      || isPreparingBulk
                      || isUploadingResume
                      || bulkPrepareLockRef.current
                      || Boolean(jobFormMode)
                      || bulkBatch.length > 0
                    }
                    onClick={handlePrepareBulkUpload}
                    type="button"
                  >
                    {isPreparingBulk ? 'Preparing preview…' : 'Validate and preview'}
                  </button>
                  <button
                    className="primary-button"
                    disabled={
                      isBulkUploading
                      || isPreparingBulk
                      || isUploadingResume
                      || bulkBatch.length === 0
                      || bulkBatch.some((item) => item.status !== 'queued')
                    }
                    onClick={handleStartBulkUpload}
                    type="button"
                  >
                    {isBulkUploading
                      ? 'Uploading resumes…'
                      : `Upload ${bulkBatch.length || ''} resumes`}
                  </button>
                  <button
                    className="hr-text-button"
                    disabled={
                      isBulkUploading
                      || isPreparingBulk
                      || (
                        bulkResumeFiles.length === 0
                        && !bulkManifestFile
                        && bulkBatch.length === 0
                        && bulkValidationErrors.length === 0
                      )
                    }
                    onClick={clearBulkUpload}
                    type="button"
                  >
                    Clear batch
                  </button>
                </div>
                {isBulkUploading && (
                  <div className="hr-bulk-progress" role="status">
                    <label htmlFor="hr-bulk-progress">
                      Processed {bulkProgress.completed} of {bulkProgress.total} resumes
                    </label>
                    <progress
                      id="hr-bulk-progress"
                      max={bulkProgress.total}
                      value={bulkProgress.completed}
                    />
                    <span>Uploads are sequential. Uncertain uploads are not retried.</span>
                  </div>
                )}
                {bulkBatchFinished && (
                  <div className="hr-bulk-summary" role="status">
                    <strong>Batch complete</strong>
                    <span>{bulkBatchSummary.uploaded} uploaded</span>
                    <span>{bulkBatchSummary.failed} failed</span>
                    <span>{bulkBatchSummary.outcome_unknown} outcome unknown</span>
                  </div>
                )}
                {bulkBatch.length > 0 && (
                  <div className="hr-candidate-table-wrap">
                    <table className="hr-bulk-preview-table">
                      <thead>
                        <tr>
                          <th scope="col">Resume</th>
                          <th scope="col">Candidate</th>
                          <th scope="col">Email</th>
                          <th scope="col">Upload state</th>
                        </tr>
                      </thead>
                      <tbody>
                        {bulkBatch.map((item) => (
                          <tr key={item.id}>
                            <td>{item.file.name}</td>
                            <td>{item.fullName}</td>
                            <td>{item.email}</td>
                            <td>
                              <span className={`hr-bulk-status hr-bulk-status--${item.status}`}>
                                {formatBulkUploadStatus(item.status)}
                              </span>
                              {item.error && <small className="hr-bulk-row-error">{item.error}</small>}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {bulkBatchSummary.outcome_unknown > 0 && bulkBatchFinished && (
                      <p className="hr-bulk-unknown-note">
                        Check the candidate list before manually resubmitting any file with an
                        unknown outcome.
                      </p>
                    )}
                  </div>
                )}
              </section>

              <section aria-labelledby="hr-candidates-title" className="email-panel">
                <div className="hr-section-heading">
                  <div>
                    <span className="section-kicker">CANDIDATE PIPELINE</span>
                    <h2 id="hr-candidates-title">Candidate management</h2>
                  </div>
                  <span className="email-count">{candidateCounts.total}</span>
                </div>
                <div aria-label="Candidate totals" className="hr-candidate-summary">
                  {CANDIDATE_SUMMARY_ITEMS.map((item) => (
                    <div
                      className={`hr-candidate-summary-card hr-candidate-summary-card--${item.tone}`}
                      key={item.key}
                    >
                      <span>{item.label}</span>
                      <strong>{candidateCounts[item.key]}</strong>
                    </div>
                  ))}
                </div>
                <div
                  aria-label="Filter candidates by review status"
                  className="hr-candidate-filters"
                  role="group"
                >
                  {CANDIDATE_STATUS_FILTERS.map((filter) => {
                    const count = filter.value === 'ALL'
                      ? candidateCounts.total
                      : candidateCounts[filter.value]
                    return (
                      <button
                        aria-pressed={candidateStatusFilter === filter.value}
                        className={candidateStatusFilter === filter.value ? 'is-active' : ''}
                        key={filter.value}
                        onClick={() => setCandidateStatusFilter(filter.value)}
                        type="button"
                      >
                        {filter.label}
                        <span>{count}</span>
                      </button>
                    )
                  })}
                </div>
                <div className="hr-candidate-toolbar">
                  <div className="email-form-field">
                    <label htmlFor="hr-candidate-search">Search candidates</label>
                    <input
                      autoComplete="off"
                      id="hr-candidate-search"
                      onChange={(event) => setCandidateSearch(event.target.value)}
                      placeholder="Name or email"
                      type="search"
                      value={candidateSearch}
                    />
                  </div>
                  <div className="email-form-field">
                    <label htmlFor="hr-candidate-score-order">Sort by AI match score</label>
                    <select
                      id="hr-candidate-score-order"
                      onChange={(event) => setCandidateScoreOrder(event.target.value)}
                      value={candidateScoreOrder}
                    >
                      <option value="DESC">Highest first</option>
                      <option value="ASC">Lowest first</option>
                    </select>
                  </div>
                  <span className="hr-candidate-result-count" role="status">
                    Showing {visibleCandidates.length} of {candidates.length}
                  </span>
                </div>
                {candidates.length === 0 ? (
                  <div className="hr-empty-state">
                    <strong>No candidates for this job yet</strong>
                    <p>Upload a PDF or DOCX resume to get started.</p>
                  </div>
                ) : visibleCandidates.length ? (
                  <div className="hr-candidate-table-wrap">
                    <table className="hr-candidate-table">
                      <thead>
                        <tr>
                          <th scope="col">Candidate</th>
                          <th scope="col">AI match score</th>
                          <th scope="col">Review status</th>
                          <th scope="col">Uploaded</th>
                          <th scope="col">Actions</th>
                        </tr>
                      </thead>
                      <tbody>
                        {visibleCandidates.map((candidate) => {
                          const score = getMatchScore(candidate)
                          return (
                            <tr
                              className={selectedCandidateId === candidate.id ? 'is-selected' : ''}
                              key={candidate.id}
                            >
                              <td>
                                <button
                                  className="hr-candidate-select"
                                  onClick={() => setSelectedCandidateId(candidate.id)}
                                  type="button"
                                >
                                  <strong>{candidate.full_name}</strong>
                                  <span>{candidate.email}</span>
                                </button>
                              </td>
                              <td>
                                {score === null
                                  ? <span className="hr-candidate-score--empty">Not analyzed</span>
                                  : <strong className="hr-candidate-score">{score}<small>/100</small></strong>}
                              </td>
                              <td>
                                <span className={`hr-status hr-status--${(candidate.review_status || 'PENDING').toLowerCase()}`}>
                                  {formatReviewStatus(candidate.review_status)}
                                </span>
                              </td>
                              <td>{formatDate(candidate.created_at)}</td>
                              <td>
                                <div className="hr-candidate-row-actions">
                                  <button
                                    aria-label={`View ${candidate.full_name} details`}
                                    className="hr-secondary-button"
                                    onClick={() => setSelectedCandidateId(candidate.id)}
                                    type="button"
                                  >
                                    View details
                                  </button>
                                  <button
                                    className="hr-analyze-button"
                                    disabled={analyzingCandidateId !== null}
                                    onClick={() => handleAnalyze(candidate.id)}
                                    type="button"
                                  >
                                    {analyzingCandidateId === candidate.id
                                      ? 'Analyzing…'
                                      : candidate.ai_analysis?.match_score !== undefined
                                        ? 'Re-analyze'
                                        : 'Analyze resume'}
                                  </button>
                                </div>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="hr-empty-state">
                    <strong>No candidates match these filters</strong>
                    <p>Try a different search or review status.</p>
                    <button
                      className="hr-text-button"
                      onClick={() => {
                        setCandidateSearch('')
                        setCandidateStatusFilter('ALL')
                      }}
                      type="button"
                    >
                      Clear search and filters
                    </button>
                  </div>
                )}
              </section>

              {selectedCandidate && (
                <section aria-labelledby="hr-analysis-title" className="email-panel hr-analysis-panel">
                  <div className="hr-section-heading hr-analysis-heading">
                    <div>
                      <span className="section-kicker">CANDIDATE REVIEW</span>
                      <h2 id="hr-analysis-title">{selectedCandidate.full_name}</h2>
                      <p>{selectedCandidate.email}</p>
                    </div>
                    <span className={`hr-status hr-status--${selectedCandidate.review_status?.toLowerCase() || 'pending'}`}>
                      {formatReviewStatus(selectedCandidate.review_status)}
                    </span>
                  </div>
                  {selectedCandidate.ai_analysis?.match_score !== undefined ? (
                    <div className="hr-analysis-content">
                      <div className="hr-score-card">
                        <div className="hr-score-heading">
                          <div>
                            <span className="section-kicker">SKILLS MATCH</span>
                            <strong>{selectedCandidate.ai_analysis.match_score}<small>/100</small></strong>
                          </div>
                          <span className="hr-score-advisory">Advisory only</span>
                        </div>
                        <div
                          aria-label={`Match score ${selectedCandidate.ai_analysis.match_score} out of 100`}
                          className="hr-score-track"
                          role="img"
                        >
                          <span style={{ width: `${selectedCandidate.ai_analysis.match_score}%` }} />
                        </div>
                        <p>{selectedCandidate.ai_analysis.match_score_explanation}</p>
                      </div>
                      <div className="hr-analysis-summary">
                        <ResultList
                          title="Candidate summary"
                          items={[selectedCandidate.ai_analysis.candidate_summary]}
                          emptyText="No summary was provided."
                        />
                        <ResultList
                          title="Extracted skills"
                          items={selectedCandidate.ai_analysis.extracted_skills}
                          emptyText="No skills were extracted."
                          tone="hr-skill-list"
                        />
                        <ResultList
                          title="Matching skills"
                          items={selectedCandidate.ai_analysis.matching_skills}
                          emptyText="No required skills were marked as matching."
                          tone="hr-skill-list"
                        />
                        <ResultList
                          title="Missing required skills"
                          items={selectedCandidate.ai_analysis.missing_required_skills}
                          emptyText="No missing skills were reported."
                          tone="hr-missing-list"
                        />
                        <ResultList
                          title="Relevant experience"
                          items={selectedCandidate.ai_analysis.relevant_experience}
                          emptyText="No relevant experience was identified."
                        />
                        <ResultList
                          title="Education"
                          items={selectedCandidate.ai_analysis.education}
                          emptyText="No education details were identified."
                        />
                        <ResultList
                          title="Strengths"
                          items={selectedCandidate.ai_analysis.strengths}
                          emptyText="No strengths were listed."
                        />
                        <ResultList
                          title="Areas needing HR review"
                          items={selectedCandidate.ai_analysis.areas_needing_hr_review}
                          emptyText="No review areas were listed; verify the resume manually."
                          tone="hr-review-list"
                        />
                      </div>
                    </div>
                  ) : (
                    <div className="hr-empty-state">
                      <strong>Analysis has not been run</strong>
                      <p>Analyze this resume to compare its evidence with the job requirements.</p>
                      <button
                        className="primary-button"
                        disabled={analyzingCandidateId !== null}
                        onClick={() => handleAnalyze(selectedCandidate.id)}
                        type="button"
                      >
                        {analyzingCandidateId === selectedCandidate.id
                          ? 'Analyzing resume…'
                          : 'Analyze resume'}
                      </button>
                    </div>
                  )}
                  <div className="hr-decision-note">
                    <strong>HR decision</strong>
                    <p>
                      AI analysis is advisory. Your decision is recorded separately
                      and does not change the analysis.
                    </p>
                    <div className="email-form-field">
                      <label htmlFor="hr-candidate-notes">HR notes <span>Optional</span></label>
                      <textarea
                        disabled={!reviewDetailsLoaded || reviewingCandidateId !== null}
                        id="hr-candidate-notes"
                        onChange={(event) => setReviewNotes(event.target.value)}
                        placeholder={
                          isLoadingReviewDetails
                            ? 'Loading existing notes…'
                            : 'Add context for this decision (optional)'
                        }
                        rows="3"
                        value={reviewNotes}
                      />
                      {isLoadingReviewDetails && (
                        <span role="status">Loading existing review notes…</span>
                      )}
                      {!isLoadingReviewDetails && !reviewDetailsLoaded && (
                        <button
                          className="hr-text-button"
                          onClick={() => setReviewDetailsRetry((retry) => retry + 1)}
                          type="button"
                        >
                          Retry loading review details
                        </button>
                      )}
                    </div>
                    <div className="hr-decision-actions">
                      {[
                        ['SHORTLISTED', 'Shortlist'],
                        ['REJECTED', 'Reject'],
                        ['ON_HOLD', 'On Hold'],
                      ].map(([reviewStatus, label]) => (
                        <button
                          aria-busy={
                            reviewingCandidateId === selectedCandidate.id
                            && reviewingStatus === reviewStatus
                          }
                          className="hr-secondary-button"
                          disabled={!reviewDetailsLoaded || reviewingCandidateId !== null}
                          key={reviewStatus}
                          onClick={() => handleReviewDecision(reviewStatus)}
                          type="button"
                        >
                          {reviewingCandidateId === selectedCandidate.id
                            && reviewingStatus === reviewStatus
                            ? 'Saving…'
                            : label}
                        </button>
                      ))}
                    </div>
                  </div>
                </section>
              )}
            </>
          ) : (
            <section className="email-panel hr-empty-state">
              <span className="hr-empty-icon"><Icons name="grid" size={20} /></span>
              <strong>{jobs.length ? 'Select a job description' : 'Create your first job description'}</strong>
              <p>
                {jobs.length
                  ? 'Choose a job to view its requirements and candidates.'
                  : 'Add role requirements before uploading candidate resumes.'}
              </p>
              {!jobs.length && (
                <button className="primary-button" onClick={startCreateJob} type="button">
                  Create job description
                </button>
              )}
            </section>
          )}
        </main>
      </div>
    </div>
  )
}

export default ResumeScreeningPage
