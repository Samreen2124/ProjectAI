import { useEffect, useState } from 'react'

import Icons from '../components/Icons.jsx'
import { getApiErrorMessage } from '../services/auth.js'
import {
  fetchEmail,
  fetchEmails,
  processEmail,
  submitEmail,
} from '../services/emailAgent.js'

const EXTRACTION_FIELDS = [
  ['customer_name', 'Customer name'],
  ['customer_email', 'Customer email'],
  ['order_id', 'Order ID'],
  ['transaction_id', 'Transaction ID'],
  ['payment_amount', 'Payment amount'],
  ['product_name', 'Product'],
  ['delivery_reference', 'Delivery reference'],
  ['issue_description', 'Issue'],
]

function formatStatus(status) {
  return status
    ? status.charAt(0) + status.slice(1).toLowerCase()
    : 'Unknown'
}

function formatCategory(category) {
  return category
    ? category
        .split('_')
        .map((part) => part.charAt(0) + part.slice(1).toLowerCase())
        .join(' ')
    : 'Unclassified'
}

function formatDate(value) {
  if (!value) {
    return 'Date not provided'
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? 'Date unavailable'
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: 'medium',
        timeStyle: 'short',
      timeZone: 'UTC',
      }).format(date)
}

function EmailAgentPage() {
  const [emails, setEmails] = useState([])
  const [selectedEmailId, setSelectedEmailId] = useState(null)
  const [emailDetail, setEmailDetail] = useState(null)
  const [detailReloadKey, setDetailReloadKey] = useState(0)
  const [isLoadingList, setIsLoadingList] = useState(true)
  const [isLoadingDetail, setIsLoadingDetail] = useState(false)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [processingEmailId, setProcessingEmailId] = useState(null)
  const [apiError, setApiError] = useState('')
  const [notice, setNotice] = useState('')
  const [form, setForm] = useState({
    sender_email: '',
    subject: '',
    body: '',
    received_date: '',
  })

  useEffect(() => {
    let active = true
    fetchEmails()
      .then((items) => {
        if (!active) return
        setEmails(items)
        if (items.length) setSelectedEmailId(items[0].id)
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
  }, [])

  useEffect(() => {
    if (!selectedEmailId) {
      setEmailDetail(null)
      setIsLoadingDetail(false)
      return undefined
    }

    let active = true
    setEmailDetail(null)
    setIsLoadingDetail(true)
    fetchEmail(selectedEmailId)
      .then((record) => {
        if (active) setEmailDetail(record)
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
  }, [selectedEmailId, detailReloadKey])

  const selectedEmail =
    emailDetail?.id === selectedEmailId
      ? emailDetail
      : emails.find((email) => email.id === selectedEmailId)

  function updateForm(event) {
    const { name, value } = event.target
    setForm((current) => ({ ...current, [name]: value }))
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setApiError('')
    setNotice('')
    setIsSubmitting(true)

    const payload = {
      sender_email: form.sender_email.trim(),
      subject: form.subject.trim(),
      body: form.body.trim(),
    }
    if (form.received_date) {
      payload.received_at = `${form.received_date}T00:00:00Z`
    }

    try {
      const created = await submitEmail(payload)
      setEmails((current) => [
        {
          id: created.id,
          sender_email: created.sender_email,
          subject: created.subject,
          received_at: created.received_at,
          category: created.category,
          status: created.status,
          created_at: created.created_at,
        },
        ...current.filter((email) => email.id !== created.id),
      ])
      setEmailDetail(created)
      setSelectedEmailId(created.id)
      setForm({
        sender_email: '',
        subject: '',
        body: '',
        received_date: '',
      })
      setNotice('Email submitted. Process it when you are ready.')
    } catch (error) {
      setApiError(getApiErrorMessage(error))
    } finally {
      setIsSubmitting(false)
    }
  }

  async function handleProcess() {
    if (!selectedEmail) return

    setApiError('')
    setNotice('')
    setProcessingEmailId(selectedEmail.id)

    try {
      const processed = await processEmail(selectedEmail.id)
      setEmailDetail((current) =>
        current?.id === processed.id ? processed : current,
      )
      setEmails((current) =>
        current.map((email) =>
          email.id === processed.id
            ? {
                ...email,
                category: processed.category,
                status: processed.status,
              }
            : email,
        ),
      )
      setNotice('Email processing is complete. Review the draft before using it.')
    } catch (error) {
      const requestError = getApiErrorMessage(error)
      setApiError(requestError)
      try {
        const currentRecord = await fetchEmail(selectedEmail.id)
        setEmailDetail((current) =>
          current?.id === currentRecord.id ? currentRecord : current,
        )
        setEmails((current) =>
          current.map((email) =>
            email.id === currentRecord.id
              ? { ...email, status: currentRecord.status }
              : email,
          ),
        )
      } catch (refreshError) {
        setApiError(
          `${requestError} Could not refresh the email status: ${getApiErrorMessage(refreshError)}`,
        )
      }
    } finally {
      setProcessingEmailId(null)
    }
  }

  const policyContext = Array.isArray(selectedEmail?.retrieved_policy_context)
    ? selectedEmail.retrieved_policy_context
    : []
  const confidence = Number(selectedEmail?.classification_details?.confidence_score)
  const confidencePercent = Number.isFinite(confidence)
    ? `${Math.round(confidence * 100)}%`
    : null
  const isProcessing = processingEmailId === selectedEmail?.id
  const canRetryInterrupted =
    selectedEmail?.status === 'PROCESSING' &&
    selectedEmail.processing_stale === true

  return (
    <div className="email-agent-page">
      <header className="page-heading email-agent-heading">
        <div>
          <span className="section-kicker">COMMUNICATION WORKSPACE</span>
          <h1>Email Intelligence</h1>
          <p>Submit an email, review its analysis, and prepare a response draft.</p>
        </div>
        <span className="email-agent-safety-note">
          <Icons name="shield" size={16} />
          Drafts only · Nothing is sent automatically
        </span>
      </header>

      {apiError && (
        <div className="email-agent-message is-error" role="alert">
          <strong>Request failed</strong>
          <span>{apiError}</span>
        </div>
      )}
      {notice && (
        <div className="email-agent-message is-success" role="status">
          <span>{notice}</span>
        </div>
      )}

      <div className="email-agent-layout">
        <aside className="email-agent-sidebar">
          <section className="email-panel email-compose-panel">
            <div className="email-panel-heading">
              <span className="email-panel-icon"><Icons name="mail" size={18} /></span>
              <div>
                <h2>Submit an email</h2>
                <p>Add a message for AI-assisted review.</p>
              </div>
            </div>
            <form className="email-compose-form" onSubmit={handleSubmit}>
              <div className="email-form-field">
                <label htmlFor="email-sender">Sender email</label>
                <input
                  autoComplete="email"
                  id="email-sender"
                  name="sender_email"
                  onChange={updateForm}
                  required
                  type="email"
                  value={form.sender_email}
                />
              </div>
              <div className="email-form-field">
                <label htmlFor="email-subject">Subject</label>
                <input
                  id="email-subject"
                  maxLength={255}
                  name="subject"
                  onChange={updateForm}
                  required
                  value={form.subject}
                />
              </div>
              <div className="email-form-field">
                <label htmlFor="email-received-date">Received date <span>Optional</span></label>
                <input
                  id="email-received-date"
                  name="received_date"
                  onChange={updateForm}
                  type="date"
                  value={form.received_date}
                />
              </div>
              <div className="email-form-field">
                <label htmlFor="email-body">Email body</label>
                <textarea
                  id="email-body"
                  name="body"
                  onChange={updateForm}
                  required
                  rows={6}
                  value={form.body}
                />
              </div>
              <button className="primary-button email-submit-button" disabled={isSubmitting} type="submit">
                {isSubmitting ? 'Submitting…' : 'Submit email'}
                {!isSubmitting && <Icons name="arrow" size={17} />}
              </button>
            </form>
          </section>

          <section className="email-panel email-list-panel">
            <div className="email-list-heading">
              <div>
                <span className="section-kicker">YOUR WORK QUEUE</span>
                <h2>Submitted emails</h2>
              </div>
              <span className="email-count">{emails.length}</span>
            </div>
            {isLoadingList ? (
              <div className="email-list-state" role="status">Loading emails…</div>
            ) : emails.length ? (
              <ul className="email-list">
                {emails.map((email) => (
                  <li key={email.id}>
                    <button
                      aria-current={email.id === selectedEmailId ? 'true' : undefined}
                      className={`email-list-item${email.id === selectedEmailId ? ' is-selected' : ''}`}
                      onClick={() => {
                        setApiError('')
                        setNotice('')
                        if (email.id === selectedEmailId) {
                          setDetailReloadKey((current) => current + 1)
                        }
                        setSelectedEmailId(email.id)
                      }}
                      type="button"
                    >
                      <span className="email-list-item-top">
                        <strong>{email.subject}</strong>
                        <span className={`email-status-badge status-${(email.status || 'pending').toLowerCase()}`}>
                          {formatStatus(email.status)}
                        </span>
                      </span>
                      <span className="email-list-sender">{email.sender_email}</span>
                      <span className="email-list-item-bottom">
                        <span>{formatCategory(email.category)}</span>
                        <time>{formatDate(email.received_at || email.created_at)}</time>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="email-list-state email-list-empty">
                <span className="empty-state-icon"><Icons name="mail" size={20} /></span>
                <strong>No emails yet</strong>
                <span>Submitted messages will appear here.</span>
              </div>
            )}
          </section>
        </aside>

        <main className="email-detail-column">
          {isLoadingDetail && emailDetail?.id !== selectedEmailId ? (
            <section className="email-panel email-detail-state" role="status">
              Loading email details…
            </section>
          ) : emailDetail?.id === selectedEmailId ? (
            <>
              <section className="email-panel email-detail-panel">
                <div className="email-detail-top">
                  <div>
                    <span className="section-kicker">EMAIL DETAILS</span>
                    <h2>{selectedEmail.subject}</h2>
                    <p>
                      From <strong>{selectedEmail.sender_email}</strong>
                      <span className="email-detail-separator">·</span>
                      {formatDate(selectedEmail.received_at)}
                    </p>
                  </div>
                  <span className={`email-status-badge status-${(selectedEmail.status || 'pending').toLowerCase()}`}>
                    {formatStatus(selectedEmail.status)}
                  </span>
                </div>
                <div className="email-original-body">{selectedEmail.body}</div>
                {selectedEmail.status !== 'COMPLETED' && (
                  <button
                    className="primary-button email-process-button"
                    disabled={
                      isProcessing ||
                      (selectedEmail.status === 'PROCESSING' && !canRetryInterrupted) ||
                      !selectedEmail.body
                    }
                    onClick={handleProcess}
                    type="button"
                  >
                    {isProcessing
                      ? 'Processing email…'
                      : selectedEmail.status === 'FAILED' || canRetryInterrupted
                        ? 'Retry processing'
                        : selectedEmail.status === 'PROCESSING'
                          ? 'Processing email…'
                          : 'Process email'}
                    {!isProcessing && <Icons name="sparkles" size={17} />}
                  </button>
                )}
                {selectedEmail.status === 'PROCESSING' && !canRetryInterrupted && (
                  <p className="email-policy-unavailable">
                    Processing is active. Retry will become available if no heartbeat is received for 15 minutes.
                  </p>
                )}
              </section>

              {selectedEmail.status === 'COMPLETED' && (
                <section className="email-panel email-results-panel">
                  <div className="email-results-heading">
                    <span className="email-panel-icon"><Icons name="sparkles" size={18} /></span>
                    <div>
                      <span className="section-kicker">AI ANALYSIS</span>
                      <h2>Processing results</h2>
                    </div>
                  </div>

                  <div className="email-analysis-summary">
                    <div>
                      <span>Category</span>
                      <strong>{formatCategory(selectedEmail.category)}</strong>
                    </div>
                    {selectedEmail.classification_details?.short_summary && (
                      <div>
                        <span>Summary</span>
                        <strong>{selectedEmail.classification_details.short_summary}</strong>
                      </div>
                    )}
                    {confidencePercent && (
                      <div>
                        <span>Confidence</span>
                        <strong>{confidencePercent}</strong>
                      </div>
                    )}
                  </div>

                  {selectedEmail.classification_details?.reasoning && (
                    <p className="email-reasoning">
                      <strong>Reasoning:</strong> {selectedEmail.classification_details.reasoning}
                    </p>
                  )}

                  <div className="email-result-section">
                    <h3>Extracted information</h3>
                    <dl className="email-extracted-grid">
                      {EXTRACTION_FIELDS.map(([key, label]) => (
                        <div key={key}>
                          <dt>{label}</dt>
                          <dd>{selectedEmail.extracted_information?.[key] ?? 'Not found'}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>

                  <div className="email-result-section">
                    <h3>Retrieved policy context</h3>
                    {policyContext.length ? (
                      <ul className="email-policy-list">
                        {policyContext.map((policy, index) => (
                          <li key={`${policy.metadata?.source || 'policy'}-${index}`}>
                            <span className="email-policy-source">
                              {policy.metadata?.document_name || policy.metadata?.source || 'Company reference'}
                              {policy.metadata?.page_number ? ` · Page ${policy.metadata.page_number}` : ''}
                            </span>
                            <p>{policy.text}</p>
                          </li>
                        ))}
                      </ul>
                    ) : selectedEmail ? (
                      <section className="email-panel email-detail-state">
                        <span className="empty-state-icon"><Icons name="mail" size={21} /></span>
                        <strong>Email details could not be loaded</strong>
                        <span>Retry the request to view the full message and its analysis.</span>
                        <button
                          className="text-link"
                          onClick={() => setDetailReloadKey((current) => current + 1)}
                          type="button"
                        >
                          Try again <Icons name="arrow" size={15} />
                        </button>
                      </section>
                    ) : (
                      <p className="email-policy-unavailable">
                        No relevant company policy or FAQ was retrieved. The available documents may not contain enough information.
                      </p>
                    )}
                  </div>

                  <div className="email-result-section">
                    <h3>Response draft</h3>
                    {selectedEmail.response_draft ? (
                      <div className="email-response-draft">{selectedEmail.response_draft}</div>
                    ) : (
                      <p className="email-policy-unavailable">No response draft is available.</p>
                    )}
                    <p className="email-draft-disclaimer">Review for accuracy before use. This draft has not been sent.</p>
                  </div>
                </section>
              )}
            </>
          ) : (
            <section className="email-panel email-detail-state">
              <span className="empty-state-icon"><Icons name="mail" size={21} /></span>
              <strong>Select an email to review</strong>
              <span>Choose an item from your work queue or submit a new email.</span>
            </section>
          )}
        </main>
      </div>
    </div>
  )
}

export default EmailAgentPage
