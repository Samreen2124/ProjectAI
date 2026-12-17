import { useState } from 'react'
import { Link } from 'react-router-dom'

import Icons from '../components/Icons.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { getApiErrorMessage } from '../services/auth.js'
import { uploadCompanyDocument } from '../services/emailAgent.js'
import {
  AI_AGENTS,
  getAvailableAgents,
  getRoleLabel,
} from '../services/roles.js'

const MAX_DOCUMENT_SIZE_BYTES = 10 * 1024 * 1024

const OVERVIEW_CARDS = [
  {
    id: 'total',
    label: 'Total AI agents',
    value: String(AI_AGENTS.length).padStart(2, '0'),
    note: 'Across the platform',
    icon: 'sparkles',
    tone: 'violet',
  },
  {
    id: 'available',
    label: 'Available AI agents',
    note: 'Available by role',
    icon: 'grid',
    tone: 'blue',
  },
  {
    id: 'activity',
    label: 'Recent activities',
    value: '—',
    note: 'Activity tracking not connected',
    icon: 'clock',
    tone: 'indigo',
  },
  {
    id: 'tasks',
    label: 'Pending tasks',
    value: '—',
    note: 'Task data not connected',
    icon: 'check',
    tone: 'slate',
  },
]

function DashboardWorkspaceCard({ agent }) {
  const isReady = [
    'email-intelligence',
    'hr-resume-screening',
    'finance-invoice-processing',
    'it-helpdesk',
  ].includes(agent.id)

  return (
    <article className="dashboard-agent-card">
      <div className={`agent-card-icon tone-${agent.accent}`}>
        <Icons name={agent.icon} size={22} />
      </div>
      <div className="dashboard-agent-card-copy">
        <span className="dashboard-agent-category">{agent.category}</span>
        <h3>{agent.shortName}</h3>
        <p>{agent.description}</p>
        <div className="dashboard-agent-card-bottom">
          <span className={`agent-status${isReady ? ' is-ready' : ''}`}>
            <i /> {isReady ? 'Available' : 'Coming soon'}
          </span>
          <Link
            aria-label={`Open ${agent.name}`}
            className="round-arrow-link"
            to={`/workspace/${agent.workspaceRole}/agents/${agent.id}`}
          >
            <Icons name="arrow" size={17} />
          </Link>
        </div>
      </div>
    </article>
  )
}

function WorkspacePage() {
  const { user } = useAuth()
  const [selectedFile, setSelectedFile] = useState(null)
  const [isUploading, setIsUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState(null)
  const [uploadError, setUploadError] = useState('')
  const [uploadResult, setUploadResult] = useState(null)
  const agents = getAvailableAgents(user.role).map((agent) => ({
    ...agent,
    workspaceRole: user.role.toLowerCase(),
  }))
  const firstName = user.full_name?.trim().split(/\s+/)[0] || 'there'

  async function handleDocumentUpload(event) {
    event.preventDefault()
    setUploadError('')
    setUploadResult(null)

    if (!selectedFile) {
      setUploadError('Choose a PDF or TXT file to upload.')
      return
    }

    if (!/\.(pdf|txt)$/i.test(selectedFile.name)) {
      setUploadError('Only PDF and TXT files are supported.')
      return
    }

    if (selectedFile.size === 0) {
      setUploadError('The selected file is empty.')
      return
    }

    if (selectedFile.size > MAX_DOCUMENT_SIZE_BYTES) {
      setUploadError('The file must be 10 MB or smaller.')
      return
    }

    setIsUploading(true)
    setUploadProgress(null)
    try {
      const result = await uploadCompanyDocument(selectedFile, (event) => {
        if (event.total) {
          setUploadProgress(Math.round((event.loaded / event.total) * 100))
        }
      })
      setUploadResult(result)
      setSelectedFile(null)
      event.target.reset()
    } catch (error) {
      const status = error.response?.status
      if (status === 403) {
        setUploadError('Only ADMIN users can upload company documents.')
      } else if (status === 401) {
        setUploadError('Your session has expired. Please sign in again.')
      } else if (status >= 500) {
        setUploadError('The document could not be indexed. Please try again later.')
      } else {
        setUploadError(getApiErrorMessage(error))
      }
    } finally {
      setIsUploading(false)
      setUploadProgress(null)
    }
  }

  return (
    <div className="dashboard-overview">
      <section className="dashboard-welcome">
        <div>
          <span className="welcome-date">YOUR OPERATIONS, AT A GLANCE</span>
          <h1>Good to see you, {firstName}<span className="welcome-period">.</span></h1>
          <p>
            Your {getRoleLabel(user.role).toLowerCase()} workspace is ready.
            Explore the AI tools available to your role.
          </p>
        </div>
        <div className="welcome-orbit" aria-hidden="true">
          <span className="welcome-orbit-ring welcome-orbit-ring--one" />
          <span className="welcome-orbit-ring welcome-orbit-ring--two" />
          <span className="welcome-orbit-core" />
          <span className="welcome-orbit-spark">✦</span>
        </div>
      </section>

      <section aria-label="Workspace overview" className="overview-grid">
        {OVERVIEW_CARDS.map((card) => (
          <article className="overview-card" key={card.id}>
            <div className={`overview-card-icon overview-tone-${card.tone}`}>
              <Icons name={card.icon} size={18} />
            </div>
            <div className="overview-card-copy">
              <span>{card.label}</span>
              <strong>
                {card.id === 'available' ? String(agents.length).padStart(2, '0') : card.value}
              </strong>
              <small>{card.id === 'available' ? `${agents.length} of ${AI_AGENTS.length} agents` : card.note}</small>
            </div>
          </article>
        ))}
      </section>

      <section className="dashboard-section">
        <div className="section-heading">
          <div>
            <span className="section-kicker">BUILT FOR YOUR WORKFLOW</span>
            <h2>AI agents</h2>
            <p>Purpose-built assistants, with access tailored to your role.</p>
          </div>
          <Link className="text-link" to={`/workspace/${user.role.toLowerCase()}/agents`}>
            View all agents <Icons name="arrow" size={16} />
          </Link>
        </div>

        {agents.length ? (
          <div className="dashboard-agent-grid">
            {agents.map((agent) => (
              <DashboardWorkspaceCard agent={agent} key={agent.id} />
            ))}
          </div>
        ) : (
          <div className="dashboard-empty-state">
            <span className="empty-state-icon"><Icons name="sparkles" size={21} /></span>
            <strong>No agents are assigned to this workspace yet</strong>
            <span>Contact your administrator if you think you need access.</span>
          </div>
        )}
      </section>

      {user.role === 'ADMIN' && (
        <section aria-labelledby="document-management-title" className="dashboard-section">
          <div className="section-heading">
            <div>
              <span className="section-kicker">KNOWLEDGE BASE</span>
              <h2 id="document-management-title">Document Management</h2>
              <p>Upload company policies and FAQs for Email Intelligence.</p>
            </div>
          </div>
          <form className="document-upload-panel" onSubmit={handleDocumentUpload}>
            <div className="email-form-field">
              <label htmlFor="company-document">
                Upload Company Policy
                <span>PDF or TXT · Up to 10 MB</span>
              </label>
              <input
                accept=".pdf,.txt,application/pdf,text/plain"
                disabled={isUploading}
                id="company-document"
                onChange={(event) => {
                  setSelectedFile(event.target.files?.[0] || null)
                  setUploadError('')
                  setUploadResult(null)
                }}
                type="file"
              />
            </div>
            <button
              className="primary-button document-upload-button"
              disabled={isUploading}
              type="submit"
            >
              {isUploading ? 'Uploading and indexing…' : 'Upload and Index'}
            </button>
            {isUploading && (
              <div aria-live="polite" className="document-upload-progress" role="status">
                <span>
                  {uploadProgress === null
                    ? 'Uploading document…'
                    : uploadProgress === 100
                      ? 'Finishing upload…'
                      : `Uploading document… ${uploadProgress}%`}
                </span>
                {uploadProgress !== null && (
                  <progress max="100" value={uploadProgress}>
                    {uploadProgress}%
                  </progress>
                )}
              </div>
            )}
            {uploadError && (
              <p className="form-message form-message--error document-upload-message" role="alert">
                {uploadError}
              </p>
            )}
            {uploadResult && (
              <p className="form-message form-message--success document-upload-message" role="status">
                {uploadResult.document_name} uploaded and indexed into{' '}
                {uploadResult.indexed_chunks}{' '}
                {uploadResult.indexed_chunks === 1 ? 'chunk' : 'chunks'}.
              </p>
            )}
          </form>
        </section>
      )}

      <section className="dashboard-bottom-note">
        <span className="bottom-note-icon"><Icons name="shield" size={17} /></span>
        <div>
          <strong>Your access is role-based</strong>
          <p>Only tools approved for your role appear in this workspace.</p>
        </div>
      </section>
    </div>
  )
}

export default WorkspacePage
