import { useEffect, useRef, useState } from 'react'
import { Navigate } from 'react-router-dom'

import Icons from '../components/Icons.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { getApiErrorMessage } from '../services/auth.js'
import {
  extractInvoice,
  fetchInvoice,
  fetchInvoices,
  reviewInvoice,
  uploadInvoice,
} from '../services/financeInvoices.js'
import { getRoleHomePath } from '../services/roles.js'

const MAX_INVOICE_SIZE_BYTES = 10 * 1024 * 1024
const ALLOWED_INVOICE_EXTENSION = /\.(pdf|docx)$/i

function formatStatus(status) {
  return status
    ? status
        .split('_')
        .map((part) => part.charAt(0) + part.slice(1).toLowerCase())
        .join(' ')
    : 'Unknown'
}

function formatDate(value, withTime = false) {
  if (!value) return 'Not provided'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Date unavailable'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    ...(withTime ? { timeStyle: 'short' } : {}),
  }).format(date)
}

function formatAmount(value, currency) {
  if (value === null || value === undefined || value === '') {
    return 'Not provided'
  }
  return `${currency ? `${currency} ` : ''}${value}`
}

function formatWarningCode(code = '') {
  return code
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

function InvoiceStatus({ value, kind }) {
  const normalized = value?.toLowerCase() || 'unknown'
  return (
    <span className={`finance-status finance-status--${kind}-${normalized}`}>
      {formatStatus(value)}
    </span>
  )
}

function FinanceInvoicePage() {
  const { user } = useAuth()
  const [invoices, setInvoices] = useState([])
  const [selectedInvoiceId, setSelectedInvoiceId] = useState(null)
  const [invoiceDetail, setInvoiceDetail] = useState(null)
  const [selectedFile, setSelectedFile] = useState(null)
  const [reviewNotes, setReviewNotes] = useState('')
  const [isLoadingList, setIsLoadingList] = useState(true)
  const [isLoadingDetail, setIsLoadingDetail] = useState(false)
  const [busyAction, setBusyAction] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [apiError, setApiError] = useState('')
  const [notice, setNotice] = useState('')
  const fileInputRef = useRef(null)
  const actionLockRef = useRef(false)

  useEffect(() => {
    let active = true
    setIsLoadingList(true)
    fetchInvoices()
      .then((items) => {
        if (!active) return
        setInvoices(items)
        setSelectedInvoiceId((current) =>
          current && items.some((invoice) => invoice.id === current)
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
  }, [refreshKey])

  useEffect(() => {
    if (selectedInvoiceId === null) {
      setInvoiceDetail(null)
      setReviewNotes('')
      setIsLoadingDetail(false)
      return undefined
    }

    let active = true
    setInvoiceDetail(null)
    setIsLoadingDetail(true)
    fetchInvoice(selectedInvoiceId)
      .then((invoice) => {
        if (!active) return
        setInvoiceDetail(invoice)
        setReviewNotes(invoice.review_notes || '')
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
  }, [selectedInvoiceId, refreshKey])

  function beginAction(action) {
    if (actionLockRef.current) return false
    actionLockRef.current = true
    setBusyAction(action)
    setApiError('')
    setNotice('')
    return true
  }

  function endAction() {
    actionLockRef.current = false
    setBusyAction('')
  }

  async function handleUpload(event) {
    event.preventDefault()
    if (!selectedFile) {
      setApiError('Choose a PDF or DOCX invoice to upload.')
      return
    }
    if (!ALLOWED_INVOICE_EXTENSION.test(selectedFile.name)) {
      setApiError('Only PDF and DOCX invoice files are supported.')
      return
    }
    if (selectedFile.size === 0) {
      setApiError('The selected invoice file is empty.')
      return
    }
    if (selectedFile.size > MAX_INVOICE_SIZE_BYTES) {
      setApiError('The invoice file must be 10 MB or smaller.')
      return
    }
    if (!beginAction('upload')) return

    try {
      const invoice = await uploadInvoice(selectedFile)
      setSelectedFile(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
      setSelectedInvoiceId(invoice.id)
      setInvoiceDetail(invoice)
      setReviewNotes(invoice.review_notes || '')
      setNotice('Invoice uploaded. Review the extracted text or run AI extraction when ready.')
      setRefreshKey((current) => current + 1)
    } catch (error) {
      setApiError(getApiErrorMessage(error))
    } finally {
      endAction()
    }
  }

  async function handleExtract() {
    if (!invoiceDetail || !beginAction('extract')) return
    const invoiceId = invoiceDetail.id
    try {
      const updated = await extractInvoice(invoiceId)
      setInvoiceDetail(updated)
      setInvoices((current) =>
        current.map((invoice) =>
          invoice.id === updated.id ? { ...invoice, ...updated } : invoice,
        ),
      )
      setNotice('AI extraction is complete. Review the extracted values and validation warnings.')
      setRefreshKey((current) => current + 1)
    } catch (error) {
      setApiError(getApiErrorMessage(error))
      setRefreshKey((current) => current + 1)
    } finally {
      endAction()
    }
  }

  async function handleReview(reviewStatus) {
    if (!invoiceDetail || !beginAction('review')) return
    const notes = reviewNotes.trim()
    const requiresNote =
      reviewStatus === 'REJECTED'
      || (
        invoiceDetail.extraction_status !== 'COMPLETED'
        && reviewStatus === 'ON_HOLD'
      )
    if (requiresNote && !notes) {
      setApiError('Add a meaningful review note for this decision.')
      endAction()
      return
    }
    if (
      reviewStatus === 'APPROVED'
      && invoiceDetail.extraction_status !== 'COMPLETED'
    ) {
      setApiError('Complete AI extraction before approving this invoice.')
      endAction()
      return
    }

    try {
      const updated = await reviewInvoice(
        invoiceDetail.id,
        reviewStatus,
        notes,
      )
      setInvoiceDetail(updated)
      setInvoices((current) =>
        current.map((invoice) =>
          invoice.id === updated.id ? { ...invoice, ...updated } : invoice,
        ),
      )
      setReviewNotes(updated.review_notes || '')
      setNotice(`Invoice marked ${formatStatus(updated.review_status).toLowerCase()}.`)
      setRefreshKey((current) => current + 1)
    } catch (error) {
      setApiError(getApiErrorMessage(error))
    } finally {
      endAction()
    }
  }

  const isBusy = Boolean(busyAction)
  const validation = invoiceDetail?.extracted_data?.financial_validation
  const lineItems = Array.isArray(invoiceDetail?.line_items)
    ? invoiceDetail.line_items
    : []
  const isExtractionProcessing =
    invoiceDetail?.extraction_status === 'PROCESSING'
  const notesRequiredForHold =
    invoiceDetail?.extraction_status !== 'COMPLETED'
    && !reviewNotes.trim()
  const rejectionNoteMissing = !reviewNotes.trim()

  if (!['ADMIN', 'FINANCE'].includes(user?.role)) {
    return <Navigate to={getRoleHomePath(user?.role)} replace />
  }

  return (
    <div className="dashboard-page finance-invoice-page">
      <header className="page-heading finance-invoice-heading">
        <div>
          <span className="section-kicker">FINANCE OPERATIONS</span>
          <h1>Invoice processing</h1>
          <p>Extract invoice details, check totals, and record a human review decision.</p>
        </div>
        <span className="finance-safety-note">
          <Icons name="shield" size={16} />
          Human review required · No payments are made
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

      <section aria-labelledby="finance-upload-title" className="email-panel finance-upload-panel">
        <div className="finance-panel-heading">
          <span className="email-panel-icon"><Icons name="receipt" size={18} /></span>
          <div>
            <span className="section-kicker">INVOICE INTAKE</span>
            <h2 id="finance-upload-title">Upload an invoice</h2>
            <p>PDF or DOCX · 10 MB maximum. AI extraction is a separate action.</p>
          </div>
        </div>
        <form className="finance-upload-form" onSubmit={handleUpload}>
          <div className="email-form-field">
            <label htmlFor="finance-invoice-file">Invoice file</label>
            <input
              accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              disabled={isBusy}
              id="finance-invoice-file"
              onChange={(event) => {
                setSelectedFile(event.target.files?.[0] || null)
                setApiError('')
                setNotice('')
              }}
              ref={fileInputRef}
              type="file"
            />
            <span className="finance-file-hint">
              {selectedFile ? selectedFile.name : 'The file is kept in private storage.'}
            </span>
          </div>
          <button className="primary-button finance-upload-button" disabled={isBusy} type="submit">
            {busyAction === 'upload' ? 'Uploading and reading…' : 'Upload invoice'}
          </button>
        </form>
      </section>

      <div className="finance-workspace-grid">
        <section aria-labelledby="finance-invoices-title" className="email-panel finance-invoice-list-panel">
          <div className="finance-panel-title">
            <div>
              <span className="section-kicker">SHARED FINANCE QUEUE</span>
              <h2 id="finance-invoices-title">Invoices</h2>
            </div>
            <span className="email-count">{invoices.length}</span>
          </div>
          {isLoadingList ? (
            <p className="finance-muted-copy" role="status">Loading invoices…</p>
          ) : invoices.length ? (
            <div className="finance-invoice-list">
              {invoices.map((invoice) => (
                <button
                  aria-pressed={selectedInvoiceId === invoice.id}
                  className={`finance-invoice-card${selectedInvoiceId === invoice.id ? ' is-selected' : ''}`}
                  disabled={isBusy}
                  key={invoice.id}
                  onClick={() => setSelectedInvoiceId(invoice.id)}
                  type="button"
                >
                  <span className="finance-invoice-card-heading">
                    <strong>{invoice.invoice_number || `Invoice #${invoice.id}`}</strong>
                    <Icons name="chevron" size={15} />
                  </span>
                  <span className="finance-invoice-card-vendor">
                    {invoice.vendor_name || invoice.original_filename}
                  </span>
                  <span className="finance-invoice-card-meta">
                    {formatAmount(invoice.total_amount, invoice.currency)}
                    <small>{formatDate(invoice.created_at)}</small>
                  </span>
                  <span className="finance-status-row">
                    <InvoiceStatus kind="extraction" value={invoice.extraction_status} />
                    <InvoiceStatus kind="review" value={invoice.review_status} />
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <div className="finance-empty-state">
              <span className="finance-empty-icon"><Icons name="receipt" size={21} /></span>
              <strong>No invoices yet</strong>
              <p>Upload a PDF or DOCX invoice to begin.</p>
            </div>
          )}
        </section>

        <section aria-labelledby="finance-detail-title" className="email-panel finance-invoice-detail-panel">
          {isLoadingDetail ? (
            <p className="finance-muted-copy" role="status">Loading invoice details…</p>
          ) : invoiceDetail ? (
            <>
              <div className="finance-detail-heading">
                <div>
                  <span className="section-kicker">INVOICE DETAILS</span>
                  <h2 id="finance-detail-title">
                    {invoiceDetail.invoice_number || `Invoice #${invoiceDetail.id}`}
                  </h2>
                  <p>{invoiceDetail.original_filename}</p>
                </div>
                <button
                  className="finance-secondary-button"
                  disabled={isBusy || isExtractionProcessing}
                  onClick={handleExtract}
                  type="button"
                >
                  {busyAction === 'extract' ? 'Extracting…' : 'Extract with AI'}
                </button>
              </div>

              <div className="finance-detail-statuses">
                <InvoiceStatus kind="extraction" value={invoiceDetail.extraction_status} />
                <InvoiceStatus kind="review" value={invoiceDetail.review_status} />
              </div>

              <div className="finance-field-grid">
                {[
                  ['Vendor', invoiceDetail.vendor_name],
                  ['Vendor GSTIN', invoiceDetail.vendor_gstin],
                  ['Invoice number', invoiceDetail.invoice_number],
                  ['Purchase order', invoiceDetail.purchase_order_number],
                  ['Invoice date', formatDate(invoiceDetail.invoice_date)],
                  ['Due date', formatDate(invoiceDetail.due_date)],
                  ['Currency', invoiceDetail.currency],
                  ['Subtotal', formatAmount(invoiceDetail.subtotal, invoiceDetail.currency)],
                  ['Tax amount', formatAmount(invoiceDetail.tax_amount, invoiceDetail.currency)],
                  ['Total amount', formatAmount(invoiceDetail.total_amount, invoiceDetail.currency)],
                ].map(([label, value]) => (
                  <div className="finance-field" key={label}>
                    <span>{label}</span>
                    <strong>{value || 'Not provided'}</strong>
                  </div>
                ))}
              </div>

              {lineItems.length > 0 && (
                <section aria-labelledby="finance-line-items-title" className="finance-detail-section">
                  <h3 id="finance-line-items-title">Line items</h3>
                  <div className="finance-table-wrap">
                    <table className="finance-line-items-table">
                      <thead>
                        <tr>
                          <th>Description</th>
                          <th>Qty</th>
                          <th>Unit price</th>
                          <th>Tax rate</th>
                          <th>Tax</th>
                          <th>Line total</th>
                        </tr>
                      </thead>
                      <tbody>
                        {lineItems.map((item, index) => (
                          <tr key={`${item.description}-${index}`}>
                            <td>{item.description || 'Not provided'}</td>
                            <td>{item.quantity ?? '—'}</td>
                            <td>{item.unit_price ?? '—'}</td>
                            <td>{item.tax_rate === null ? '—' : `${item.tax_rate}%`}</td>
                            <td>{item.tax_amount ?? '—'}</td>
                            <td>{item.line_total ?? '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              {validation && (
                <section
                  aria-labelledby="finance-validation-title"
                  className={`finance-validation${validation.requires_human_review ? ' has-warnings' : ''}`}
                >
                  <h3 id="finance-validation-title">Financial validation</h3>
                  {validation.requires_human_review ? (
                    <>
                      <strong>Check these totals before making a decision.</strong>
                      <ul>
                        {(validation.warnings || []).map((warning, index) => (
                          <li key={`${warning.code}-${index}`}>
                            {formatWarningCode(warning.code)}
                            {warning.line_item_index !== undefined
                              ? ` · Line ${warning.line_item_index + 1}`
                              : ''}
                            {warning.expected !== undefined
                              ? ` · Expected ${warning.expected}, found ${warning.reported}`
                              : ''}
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : (
                    <p>No deterministic amount mismatches were found.</p>
                  )}
                </section>
              )}

              {invoiceDetail.extracted_data?.extraction_notes?.length > 0 && (
                <section className="finance-detail-section">
                  <h3>Extraction notes</h3>
                  <ul className="finance-notes-list">
                    {invoiceDetail.extracted_data.extraction_notes.map((item, index) => (
                      <li key={`${item}-${index}`}>{item}</li>
                    ))}
                  </ul>
                </section>
              )}

              <section aria-labelledby="finance-review-title" className="finance-review-panel">
                <div className="finance-panel-title">
                  <div>
                    <span className="section-kicker">HUMAN REVIEW</span>
                    <h3 id="finance-review-title">Review decision</h3>
                  </div>
                </div>
                <div className="finance-review-meta">
                  {invoiceDetail.reviewed_by ? (
                    <span>Reviewed by user #{invoiceDetail.reviewed_by}</span>
                  ) : (
                    <span>Not yet reviewed</span>
                  )}
                  {invoiceDetail.reviewed_at && (
                    <span>{formatDate(invoiceDetail.reviewed_at, true)}</span>
                  )}
                </div>
                <div className="email-form-field finance-review-notes">
                  <label htmlFor="finance-review-notes">
                    Review note
                    <span>
                      Required for rejection and for decisions made before extraction completes.
                    </span>
                  </label>
                  <textarea
                    disabled={isBusy || isExtractionProcessing}
                    id="finance-review-notes"
                    onChange={(event) => setReviewNotes(event.target.value)}
                    rows="3"
                    value={reviewNotes}
                  />
                </div>
                {invoiceDetail.review_notes && (
                  <p className="finance-saved-note">
                    Current note: {invoiceDetail.review_notes}
                  </p>
                )}
                {invoiceDetail.extraction_status !== 'COMPLETED' && (
                  <p className="finance-review-hint">
                    Approval is available after extraction. Reject or On Hold requires an explanation for now.
                  </p>
                )}
                <div className="finance-review-actions">
                  <button
                    className="primary-button"
                    disabled={
                      isBusy
                      || isExtractionProcessing
                      || invoiceDetail.extraction_status !== 'COMPLETED'
                      || invoiceDetail.review_status === 'APPROVED'
                    }
                    onClick={() => handleReview('APPROVED')}
                    type="button"
                  >
                    {busyAction === 'review' ? 'Saving…' : 'Approve'}
                  </button>
                  <button
                    className="finance-danger-button"
                    disabled={
                      isBusy
                      || isExtractionProcessing
                      || rejectionNoteMissing
                      || invoiceDetail.review_status === 'REJECTED'
                    }
                    onClick={() => handleReview('REJECTED')}
                    type="button"
                  >
                    Reject
                  </button>
                  <button
                    className="finance-secondary-button"
                    disabled={
                      isBusy
                      || isExtractionProcessing
                      || notesRequiredForHold
                      || invoiceDetail.review_status === 'ON_HOLD'
                    }
                    onClick={() => handleReview('ON_HOLD')}
                    type="button"
                  >
                    On Hold
                  </button>
                </div>
              </section>
            </>
          ) : (
            <div className="finance-empty-state">
              <strong>Select an invoice to review</strong>
              <p>Invoice details and available actions will appear here.</p>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}

export default FinanceInvoicePage
