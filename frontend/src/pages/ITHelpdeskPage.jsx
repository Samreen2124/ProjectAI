import { useEffect, useRef, useState } from 'react'

import Icons from '../components/Icons.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { getApiErrorMessage } from '../services/auth.js'
import {
  analyzeTicket,
  createTicket,
  getTicket,
  getTickets,
  getKnowledgeDocuments,
  resolveTicket,
  uploadKnowledgeDocument,
  updateTicketStatus,
} from '../services/itHelpdesk.js'

const CATEGORIES = [
  'HARDWARE',
  'SOFTWARE',
  'NETWORK',
  'ACCESS',
  'EMAIL',
  'OTHER',
]
const PRIORITIES = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL']
const STATUSES = [
  'OPEN',
  'IN_PROGRESS',
  'WAITING_FOR_USER',
  'RESOLVED',
  'CLOSED',
]
const TICKET_CREATOR_ROLES = new Set(['EMPLOYEE', 'HR', 'FINANCE'])
const MAX_KNOWLEDGE_DOCUMENT_SIZE_BYTES = 10 * 1024 * 1024
const EMPTY_FORM = {
  subject: '',
  description: '',
  category: 'OTHER',
  priority: 'MEDIUM',
}

function formatLabel(value, fallback = 'Not provided') {
  if (!value) return fallback
  return value
    .split('_')
    .map((part) => part.charAt(0) + part.slice(1).toLowerCase())
    .join(' ')
}

function formatDate(value) {
  if (!value) return 'Date unavailable'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? 'Date unavailable'
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)
}

function TicketStatus({ value }) {
  const statusClass = (value || 'unknown').toLowerCase()
  return (
    <span className={`email-status-badge status-${statusClass}`}>
      {formatLabel(value, 'Unknown')}
    </span>
  )
}

function ITHelpdeskPage() {
  const { user } = useAuth()
  const canCreateTickets = TICKET_CREATOR_ROLES.has(user?.role)
  const isITStaff = user?.role === 'IT'
  const isAdmin = user?.role === 'ADMIN'
  const [tickets, setTickets] = useState([])
  const [selectedTicketId, setSelectedTicketId] = useState(null)
  const [ticketDetail, setTicketDetail] = useState(null)
  const [analysis, setAnalysis] = useState(null)
  const [statusFilter, setStatusFilter] = useState('ALL')
  const [priorityFilter, setPriorityFilter] = useState('ALL')
  const [categoryFilter, setCategoryFilter] = useState('ALL')
  const [statusDraft, setStatusDraft] = useState('')
  const [resolutionDraft, setResolutionDraft] = useState('')
  const [form, setForm] = useState(EMPTY_FORM)
  const [listReloadKey, setListReloadKey] = useState(0)
  const [detailReloadKey, setDetailReloadKey] = useState(0)
  const [isLoadingList, setIsLoadingList] = useState(true)
  const [isLoadingDetail, setIsLoadingDetail] = useState(false)
  const [isCreating, setIsCreating] = useState(false)
  const [isAnalyzing, setIsAnalyzing] = useState(false)
  const [isUpdatingTicket, setIsUpdatingTicket] = useState(false)
  const [knowledgeDocuments, setKnowledgeDocuments] = useState([])
  const [knowledgeFile, setKnowledgeFile] = useState(null)
  const [knowledgeUploadResult, setKnowledgeUploadResult] = useState(null)
  const [knowledgeUploadError, setKnowledgeUploadError] = useState('')
  const [knowledgeListError, setKnowledgeListError] = useState('')
  const [knowledgeReloadKey, setKnowledgeReloadKey] = useState(0)
  const [isLoadingKnowledge, setIsLoadingKnowledge] = useState(true)
  const [isUploadingKnowledge, setIsUploadingKnowledge] = useState(false)
  const knowledgeFileInputRef = useRef(null)
  const [apiError, setApiError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    let active = true
    setIsLoadingList(true)

    getTickets()
      .then((items) => {
        if (!active) return
        setTickets(items)
        setSelectedTicketId((current) =>
          current && items.some((ticket) => ticket.id === current)
            ? current
            : items[0]?.id ?? null,
        )
      })
      .catch((error) => {
        if (active) setApiError(getApiErrorMessage(error))
      })
      .finally(() => {
        if (active) setIsLoadingList(false)
      })

    return () => {
      active = false
    }
  }, [listReloadKey])

  useEffect(() => {
    if (selectedTicketId === null) {
      setTicketDetail(null)
      setStatusDraft('')
      setResolutionDraft('')
      setIsLoadingDetail(false)
      return undefined
    }

    let active = true
    setTicketDetail(null)
    setIsLoadingDetail(true)
    getTicket(selectedTicketId)
      .then((ticket) => {
        if (!active) return
        setTicketDetail(ticket)
        setStatusDraft(ticket.status)
        setResolutionDraft(ticket.resolution || '')
      })
      .catch((error) => {
        if (active) setApiError(getApiErrorMessage(error))
      })
      .finally(() => {
        if (active) setIsLoadingDetail(false)
      })

    return () => {
      active = false
    }
  }, [selectedTicketId, detailReloadKey])

  useEffect(() => {
    if (!isAdmin) return undefined

    let active = true
    setIsLoadingKnowledge(true)
    setKnowledgeListError('')
    getKnowledgeDocuments()
      .then((response) => {
        const documents = Array.isArray(response)
          ? response
          : Array.isArray(response?.documents)
            ? response.documents
            : null
        if (!documents) {
          throw new Error('The server returned an unexpected knowledge document list.')
        }
        if (active) setKnowledgeDocuments(documents)
      })
      .catch((error) => {
        if (active) setKnowledgeListError(getApiErrorMessage(error))
      })
      .finally(() => {
        if (active) setIsLoadingKnowledge(false)
      })

    return () => {
      active = false
    }
  }, [isAdmin, knowledgeReloadKey])

  const selectedTicket =
    ticketDetail?.id === selectedTicketId
      ? ticketDetail
      : tickets.find((ticket) => ticket.id === selectedTicketId)
  const selectedAnalysis =
    analysis?.ticketId === selectedTicketId ? analysis.result : null
  const filteredTickets = tickets.filter(
    (ticket) => (
      (statusFilter === 'ALL' || ticket.status === statusFilter)
      && (priorityFilter === 'ALL' || ticket.priority === priorityFilter)
      && (categoryFilter === 'ALL' || ticket.category === categoryFilter)
    ),
  )

  function updateForm(event) {
    const { name, value } = event.target
    setForm((current) => ({ ...current, [name]: value }))
  }

  function openTicket(ticketId) {
    setApiError('')
    setNotice('')
    setAnalysis(null)
    if (ticketId === selectedTicketId) {
      setDetailReloadKey((current) => current + 1)
    } else {
      setSelectedTicketId(ticketId)
    }
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setApiError('')
    setNotice('')
    setIsCreating(true)

    try {
      const created = await createTicket({
        subject: form.subject.trim(),
        description: form.description.trim(),
        category: form.category,
        priority: form.priority,
      })
      setForm(EMPTY_FORM)
      setAnalysis(null)
      setSelectedTicketId(created.id)
      setListReloadKey((current) => current + 1)
      setNotice('Your support ticket was submitted.')
    } catch (error) {
      setApiError(getApiErrorMessage(error))
    } finally {
      setIsCreating(false)
    }
  }

  async function handleAnalyze() {
    if (!selectedTicket || isAnalyzing) return

    setApiError('')
    setNotice('')
    setIsAnalyzing(true)
    try {
      const result = await analyzeTicket(selectedTicket.id)
      if (!result?.analysis) {
        throw new Error('The server returned an unexpected ticket analysis.')
      }
      setAnalysis({
        ticketId: selectedTicket.id,
        result: result.analysis,
      })
      setListReloadKey((current) => current + 1)
      setDetailReloadKey((current) => current + 1)
      setNotice('AI analysis is ready. Treat the results as suggestions for review.')
    } catch (error) {
      setApiError(getApiErrorMessage(error))
    } finally {
      setIsAnalyzing(false)
    }
  }

  async function handleStatusUpdate(event) {
    event.preventDefault()
    if (!isITStaff || !selectedTicket || isUpdatingTicket) return
    if (statusDraft === 'RESOLVED' && !resolutionDraft.trim()) {
      setApiError('Add resolution information before resolving this ticket.')
      return
    }

    setApiError('')
    setNotice('')
    setIsUpdatingTicket(true)
    try {
      if (statusDraft === 'RESOLVED') {
        await resolveTicket(selectedTicket.id, {
          resolution: resolutionDraft.trim(),
        })
      } else {
        await updateTicketStatus(selectedTicket.id, { status: statusDraft })
      }
      setListReloadKey((current) => current + 1)
      setDetailReloadKey((current) => current + 1)
      setNotice(`Ticket status updated to ${formatLabel(statusDraft)}.`)
    } catch (error) {
      setApiError(getApiErrorMessage(error))
    } finally {
      setIsUpdatingTicket(false)
    }
  }

  async function handleResolveTicket(event) {
    event.preventDefault()
    if (!isITStaff || !selectedTicket || isUpdatingTicket) return
    if (!resolutionDraft.trim()) {
      setApiError('Add resolution information before resolving this ticket.')
      return
    }

    setApiError('')
    setNotice('')
    setIsUpdatingTicket(true)
    try {
      await resolveTicket(selectedTicket.id, {
        resolution: resolutionDraft.trim(),
      })
      setListReloadKey((current) => current + 1)
      setDetailReloadKey((current) => current + 1)
      setNotice('Resolution saved and ticket marked resolved.')
    } catch (error) {
      setApiError(getApiErrorMessage(error))
    } finally {
      setIsUpdatingTicket(false)
    }
  }

  async function handleKnowledgeUpload(event) {
    event.preventDefault()
    setKnowledgeUploadError('')
    setKnowledgeUploadResult(null)

    if (!isAdmin) return
    if (!knowledgeFile) {
      setKnowledgeUploadError('Choose a PDF or TXT knowledge document to upload.')
      return
    }
    if (!/\.(pdf|txt)$/i.test(knowledgeFile.name)) {
      setKnowledgeUploadError('Only PDF and TXT knowledge documents are supported.')
      return
    }
    if (knowledgeFile.size === 0) {
      setKnowledgeUploadError('The selected knowledge document is empty.')
      return
    }
    if (knowledgeFile.size > MAX_KNOWLEDGE_DOCUMENT_SIZE_BYTES) {
      setKnowledgeUploadError('The knowledge document must be 10 MB or smaller.')
      return
    }

    setIsUploadingKnowledge(true)
    try {
      const result = await uploadKnowledgeDocument(knowledgeFile)
      setKnowledgeUploadResult(result)
      setKnowledgeFile(null)
      if (knowledgeFileInputRef.current) {
        knowledgeFileInputRef.current.value = ''
      }
      setKnowledgeReloadKey((current) => current + 1)
    } catch (error) {
      setKnowledgeUploadError(getApiErrorMessage(error))
    } finally {
      setIsUploadingKnowledge(false)
    }
  }

  return (
    <div className="dashboard-page email-agent-page">
      <header className="page-heading email-agent-heading">
        <div>
          <span className="section-kicker">IT OPERATIONS</span>
          <h1>IT Helpdesk</h1>
          <p>Submit a support request and review verified troubleshooting guidance.</p>
        </div>
        <span className="email-agent-safety-note">
          <Icons name="shield" size={16} />
          AI guidance is a suggestion · Human IT review remains available
        </span>
      </header>

      {apiError && (
        <div className="form-message form-message--error" role="alert">
          {apiError}
        </div>
      )}
      {notice && (
        <div className="form-message form-message--success" role="status">
          {notice}
        </div>
      )}

      {isAdmin && (
        <section
          aria-labelledby="helpdesk-knowledge-title"
          className="dashboard-section"
        >
          <div className="section-heading">
            <div>
              <span className="section-kicker">IT KNOWLEDGE BASE</span>
              <h2 id="helpdesk-knowledge-title">Knowledge documents</h2>
              <p>Upload verified IT troubleshooting references for ticket analysis.</p>
            </div>
          </div>

          <form
            className="document-upload-panel"
            onSubmit={handleKnowledgeUpload}
          >
            <div className="email-form-field">
              <label htmlFor="helpdesk-knowledge-file">
                Upload IT knowledge
                <span>PDF or TXT · Up to 10 MB</span>
              </label>
              <input
                accept=".pdf,.txt,application/pdf,text/plain"
                disabled={isUploadingKnowledge}
                id="helpdesk-knowledge-file"
                onChange={(event) => {
                  setKnowledgeFile(event.target.files?.[0] || null)
                  setKnowledgeUploadError('')
                  setKnowledgeUploadResult(null)
                }}
                ref={knowledgeFileInputRef}
                type="file"
              />
              <span className="finance-file-hint">
                {knowledgeFile
                  ? knowledgeFile.name
                  : 'Only Admins can add Helpdesk knowledge documents.'}
              </span>
            </div>
            <button
              className="primary-button document-upload-button"
              disabled={isUploadingKnowledge}
              type="submit"
            >
              {isUploadingKnowledge ? 'Uploading and indexing…' : 'Upload and index'}
            </button>
            {isUploadingKnowledge && (
              <div
                aria-live="polite"
                className="document-upload-progress"
                role="status"
              >
                Uploading and indexing knowledge document…
              </div>
            )}
            {knowledgeUploadError && (
              <p
                className="form-message form-message--error document-upload-message"
                role="alert"
              >
                {knowledgeUploadError}
              </p>
            )}
            {knowledgeUploadResult && (
              <p
                className="form-message form-message--success document-upload-message"
                role="status"
              >
                {knowledgeUploadResult.document_name} uploaded and indexed into{' '}
                {knowledgeUploadResult.indexed_chunks}{' '}
                {knowledgeUploadResult.indexed_chunks === 1 ? 'chunk' : 'chunks'}.
              </p>
            )}
          </form>

          <section
            aria-labelledby="helpdesk-knowledge-list-title"
            className="email-panel email-list-panel"
          >
            <div className="email-list-heading">
              <div>
                <span className="section-kicker">INDEXED IT REFERENCES</span>
                <h3 id="helpdesk-knowledge-list-title">Uploaded documents</h3>
              </div>
              <span className="email-count">{knowledgeDocuments.length}</span>
            </div>
            {isLoadingKnowledge ? (
              <div className="email-list-state" role="status">
                Loading knowledge documents…
              </div>
            ) : knowledgeListError ? (
              <div className="email-list-state" role="alert">
                <strong>Knowledge documents could not be loaded</strong>
                <span>{knowledgeListError}</span>
                <button
                  className="text-link"
                  onClick={() => setKnowledgeReloadKey((current) => current + 1)}
                  type="button"
                >
                  Try again <Icons name="arrow" size={15} />
                </button>
              </div>
            ) : knowledgeDocuments.length ? (
              <ul className="email-list">
                {knowledgeDocuments.map((document) => (
                  <li className="email-list-item" key={document.source}>
                    <span className="email-list-item-top">
                      <strong>{document.document_name}</strong>
                    </span>
                    <span className="email-list-sender">{document.source}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="email-list-state email-list-empty">
                <span className="empty-state-icon">
                  <Icons name="settings" size={20} />
                </span>
                <strong>No IT knowledge documents yet</strong>
                <span>Uploaded PDF and TXT references will appear here.</span>
              </div>
            )}
          </section>
        </section>
      )}

      <div className="email-agent-layout">
        <aside className="email-agent-sidebar">
          {canCreateTickets && (
            <section className="email-panel">
              <div className="email-panel-heading">
                <span className="email-panel-icon">
                  <Icons name="headset" size={18} />
                </span>
                <div>
                  <h2>Submit a support ticket</h2>
                  <p>Describe the issue so the IT team can review it.</p>
                </div>
              </div>
              <form className="email-compose-form" onSubmit={handleSubmit}>
                <div className="email-form-field">
                  <label htmlFor="helpdesk-subject">Subject</label>
                  <input
                    autoComplete="off"
                    id="helpdesk-subject"
                    maxLength={255}
                    name="subject"
                    onChange={updateForm}
                    required
                    value={form.subject}
                  />
                </div>
                <div className="email-form-field">
                  <label htmlFor="helpdesk-description">Description</label>
                  <textarea
                    id="helpdesk-description"
                    name="description"
                    onChange={updateForm}
                    required
                    rows={5}
                    value={form.description}
                  />
                </div>
                <div className="email-form-field">
                  <label htmlFor="helpdesk-category">Category</label>
                  <select
                    id="helpdesk-category"
                    name="category"
                    onChange={updateForm}
                    required
                    value={form.category}
                  >
                    {CATEGORIES.map((category) => (
                      <option key={category} value={category}>
                        {formatLabel(category)}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="email-form-field">
                  <label htmlFor="helpdesk-priority">Priority</label>
                  <select
                    id="helpdesk-priority"
                    name="priority"
                    onChange={updateForm}
                    required
                    value={form.priority}
                  >
                    {PRIORITIES.map((priority) => (
                      <option key={priority} value={priority}>
                        {formatLabel(priority)}
                      </option>
                    ))}
                  </select>
                </div>
                <button
                  className="primary-button email-submit-button"
                  disabled={isCreating}
                  type="submit"
                >
                  {isCreating ? 'Submitting…' : 'Submit ticket'}
                  {!isCreating && <Icons name="arrow" size={17} />}
                </button>
              </form>
            </section>
          )}

          <section className="email-panel email-list-panel">
            <div className="email-list-heading">
              <div>
                <span className="section-kicker">
                  {user?.role === 'IT' || user?.role === 'ADMIN'
                    ? 'SUPPORT QUEUE'
                    : 'YOUR REQUESTS'}
                </span>
                <h2>Support tickets</h2>
              </div>
              <span className="email-count">{tickets.length}</span>
            </div>
            <div className="email-compose-form">
              <div className="email-form-field">
                <label htmlFor="helpdesk-status-filter">Filter by status</label>
                <select
                  id="helpdesk-status-filter"
                  onChange={(event) => setStatusFilter(event.target.value)}
                  value={statusFilter}
                >
                  <option value="ALL">All statuses</option>
                  {STATUSES.map((statusValue) => (
                    <option key={statusValue} value={statusValue}>
                      {formatLabel(statusValue)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="email-form-field">
                <label htmlFor="helpdesk-priority-filter">Filter by priority</label>
                <select
                  id="helpdesk-priority-filter"
                  onChange={(event) => setPriorityFilter(event.target.value)}
                  value={priorityFilter}
                >
                  <option value="ALL">All priorities</option>
                  {PRIORITIES.map((priority) => (
                    <option key={priority} value={priority}>
                      {formatLabel(priority)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="email-form-field">
                <label htmlFor="helpdesk-category-filter">Filter by category</label>
                <select
                  id="helpdesk-category-filter"
                  onChange={(event) => setCategoryFilter(event.target.value)}
                  value={categoryFilter}
                >
                  <option value="ALL">All categories</option>
                  {CATEGORIES.map((category) => (
                    <option key={category} value={category}>
                      {formatLabel(category)}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            {isLoadingList ? (
              <div className="email-list-state" role="status">
                Loading tickets…
              </div>
            ) : filteredTickets.length ? (
              <ul className="email-list">
                {filteredTickets.map((ticket) => (
                  <li key={ticket.id}>
                    <button
                      aria-current={
                        ticket.id === selectedTicketId ? 'true' : undefined
                      }
                      className={`email-list-item${ticket.id === selectedTicketId ? ' is-selected' : ''}`}
                      onClick={() => openTicket(ticket.id)}
                      type="button"
                    >
                      <span className="email-list-item-top">
                        <strong>{ticket.subject}</strong>
                        <TicketStatus value={ticket.status} />
                      </span>
                      <span className="email-list-sender">
                        Requester #{ticket.requester} · {formatLabel(ticket.category)}
                        {' · '}{formatLabel(ticket.priority)}
                      </span>
                      {(isITStaff || isAdmin) && (
                        <span className="email-list-sender">
                          Assigned IT user:{' '}
                          {ticket.assigned_to
                            ? `#${ticket.assigned_to}`
                            : 'Unassigned'}
                        </span>
                      )}
                      <span className="email-list-item-bottom">
                        <span>Ticket #{ticket.id}</span>
                        <time>{formatDate(ticket.created_at)}</time>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="email-list-state email-list-empty">
                <span className="empty-state-icon">
                  <Icons name="headset" size={20} />
                </span>
                <strong>No support tickets yet</strong>
                <span>
                  {tickets.length && !filteredTickets.length
                    ? 'No tickets match the selected filters.'
                    : canCreateTickets
                    ? 'Submit a ticket and it will appear here.'
                    : 'Tickets available to your role will appear here.'}
                </span>
              </div>
            )}
          </section>
        </aside>

        <main className="email-detail-column">
          {isLoadingDetail ? (
            <section className="email-panel email-detail-state" role="status">
              Loading ticket details…
            </section>
          ) : selectedTicket ? (
            <>
              <section className="email-panel email-detail-panel">
                <div className="email-detail-top">
                  <div>
                    <span className="section-kicker">
                      TICKET #{selectedTicket.id}
                    </span>
                    <h2>{selectedTicket.subject}</h2>
                    <p>
                      {formatLabel(selectedTicket.category)} ·{' '}
                      {formatLabel(selectedTicket.priority)} ·{' '}
                      {formatDate(selectedTicket.created_at)}
                    </p>
                  </div>
                  <TicketStatus value={selectedTicket.status} />
                </div>
                <div className="email-original-body">
                  {selectedTicket.description || 'No description was provided.'}
                </div>
                <div className="email-analysis-summary">
                  <div>
                    <span>Requester ID</span>
                    <strong>#{selectedTicket.requester}</strong>
                  </div>
                  <div>
                    <span>Category</span>
                    <strong>{formatLabel(selectedTicket.category)}</strong>
                  </div>
                  <div>
                    <span>Priority</span>
                    <strong>{formatLabel(selectedTicket.priority)}</strong>
                  </div>
                  <div>
                    <span>Status</span>
                    <strong>{formatLabel(selectedTicket.status)}</strong>
                  </div>
                  <div>
                    <span>Assigned IT user</span>
                    <strong>
                      {selectedTicket.assigned_to
                        ? `#${selectedTicket.assigned_to}`
                        : 'Unassigned'}
                    </strong>
                  </div>
                  <div>
                    <span>Created</span>
                    <strong>{formatDate(selectedTicket.created_at)}</strong>
                  </div>
                </div>
                {selectedTicket.ai_suggested_solution ? (
                  <div className="email-result-section">
                    <h3>AI suggested solution</h3>
                    <div className="email-response-draft">
                      {selectedTicket.ai_suggested_solution}
                    </div>
                  </div>
                ) : null}
                <button
                  className="primary-button email-process-button"
                  disabled={isAnalyzing}
                  onClick={handleAnalyze}
                  type="button"
                >
                  {isAnalyzing ? 'Analyzing ticket…' : 'Analyze with AI'}
                  {!isAnalyzing && <Icons name="sparkles" size={17} />}
                </button>
              </section>

              {isITStaff && (
                <section className="email-panel">
                  <div className="email-panel-heading">
                    <span className="email-panel-icon">
                      <Icons name="settings" size={18} />
                    </span>
                    <div>
                      <span className="section-kicker">IT STAFF</span>
                      <h2>Manage ticket</h2>
                      <p>
                        Status updates and resolutions are recorded for the
                        support queue.
                      </p>
                    </div>
                  </div>
                  <form
                    className="email-compose-form"
                    onSubmit={handleStatusUpdate}
                  >
                    <div className="email-form-field">
                      <label htmlFor="helpdesk-ticket-status">Ticket status</label>
                      <select
                        id="helpdesk-ticket-status"
                        onChange={(event) => setStatusDraft(event.target.value)}
                        value={statusDraft || selectedTicket.status}
                      >
                        {STATUSES.map((statusValue) => (
                          <option key={statusValue} value={statusValue}>
                            {formatLabel(statusValue)}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="email-form-field">
                      <label htmlFor="helpdesk-ticket-resolution">
                        Resolution information
                        <span>Required to resolve a ticket</span>
                      </label>
                      <textarea
                        id="helpdesk-ticket-resolution"
                        onChange={(event) => setResolutionDraft(event.target.value)}
                        rows={4}
                        value={resolutionDraft}
                      />
                    </div>
                    <div className="email-review-actions">
                      <button
                        className="primary-button"
                        disabled={isUpdatingTicket || isAnalyzing}
                        type="submit"
                      >
                        {isUpdatingTicket ? 'Saving…' : 'Update status'}
                      </button>
                      <button
                        className="finance-secondary-button"
                        disabled={
                          isUpdatingTicket
                          || isAnalyzing
                          || !resolutionDraft.trim()
                        }
                        onClick={handleResolveTicket}
                        type="button"
                      >
                        Save resolution & resolve
                      </button>
                    </div>
                    <p className="email-draft-disclaimer">
                      Assignment is read-only here because no IT-accessible
                      endpoint provides the active IT user list.
                    </p>
                  </form>
                </section>
              )}

              {selectedAnalysis && (
                <section className="email-panel email-results-panel">
                  <div className="email-results-heading">
                    <span className="email-panel-icon">
                      <Icons name="sparkles" size={18} />
                    </span>
                    <div>
                      <span className="section-kicker">AI ANALYSIS</span>
                      <h2>Suggested next steps</h2>
                    </div>
                  </div>

                  <div className="email-analysis-summary">
                    <div>
                      <span>Category</span>
                      <strong>{formatLabel(selectedAnalysis.category)}</strong>
                    </div>
                    <div>
                      <span>Priority</span>
                      <strong>{formatLabel(selectedAnalysis.priority)}</strong>
                    </div>
                    <div>
                      <span>Confidence</span>
                      <strong>{formatLabel(selectedAnalysis.confidence_level)}</strong>
                    </div>
                    <div>
                      <span>IT knowledge document retrieved</span>
                      <strong>{selectedAnalysis.knowledge_found ? 'Yes' : 'No'}</strong>
                    </div>
                    <div>
                      <span>Human IT intervention required</span>
                      <strong>
                        {selectedAnalysis.human_intervention_required ? 'Yes' : 'No'}
                      </strong>
                    </div>
                  </div>

                  <div className="email-result-section">
                    <h3>Issue summary</h3>
                    <p>{selectedAnalysis.summary}</p>
                  </div>

                  {selectedAnalysis.no_verified_internal_solution && (
                    <p className="email-policy-unavailable" role="note">
                      No verified internal solution was found. Please have IT
                      review this ticket.
                    </p>
                  )}

                  <div className="email-result-section">
                    <h3>Suggested troubleshooting steps</h3>
                    {selectedAnalysis.suggested_troubleshooting_steps?.length ? (
                      <ol>
                        {selectedAnalysis.suggested_troubleshooting_steps.map(
                          (step, index) => <li key={`${index}-${step}`}>{step}</li>,
                        )}
                      </ol>
                    ) : (
                      <p className="email-policy-unavailable">
                        No verified troubleshooting steps are available.
                      </p>
                    )}
                  </div>
                  <p className="email-draft-disclaimer">
                    AI output is a suggestion, not a resolution. Ticket status
                    and assignment are unchanged.
                  </p>
                </section>
              )}
            </>
          ) : apiError && !tickets.length && !isLoadingList ? (
            <section className="email-panel email-detail-state">
              <strong>Tickets could not be loaded</strong>
              <span>Retry to load your Helpdesk tickets.</span>
              <button
                className="text-link"
                onClick={() => {
                  setApiError('')
                  setListReloadKey((current) => current + 1)
                }}
                type="button"
              >
                Try again <Icons name="arrow" size={15} />
              </button>
            </section>
          ) : (
            <section className="email-panel email-detail-state">
              <span className="empty-state-icon">
                <Icons name="headset" size={21} />
              </span>
              <strong>Select a ticket to review</strong>
              <span>
                Choose a ticket from the queue
                {canCreateTickets ? ' or submit a new request' : ''}.
              </span>
            </section>
          )}
        </main>
      </div>
    </div>
  )
}

export default ITHelpdeskPage
