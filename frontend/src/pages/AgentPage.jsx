import { Link, Navigate, useParams } from 'react-router-dom'

import Icons from '../components/Icons.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { getAgentById, getRoleHomePath } from '../services/roles.js'

function AgentPage() {
  const { user } = useAuth()
  const { agentId } = useParams()
  const agent = getAgentById(agentId)

  if (!agent) {
    return <Navigate to={getRoleHomePath(user.role)} replace />
  }

  return (
    <div className="agent-detail-page">
      <Link
        className="back-link"
        to={`${getRoleHomePath(user.role)}/agents`}
      >
        <Icons name="chevron" size={16} className="back-link-icon" />
        Back to AI agents
      </Link>

      <section className="agent-detail-hero">
        <div className={`agent-detail-icon tone-${agent.accent}`}>
          <Icons name={agent.icon} size={27} />
        </div>
        <span className="agent-status"><i /> Planned</span>
        <span className="section-kicker">{agent.category}</span>
        <h1>{agent.name}</h1>
        <p>{agent.description}</p>
      </section>

      <div className="agent-detail-grid">
        <section className="detail-panel">
          <span className="section-kicker">CAPABILITIES</span>
          <h2>Designed to help with</h2>
          <ul className="detail-feature-list">
            {agent.features.map((feature, index) => (
              <li key={feature}>
                <span className="detail-feature-number">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <span>{feature}</span>
                <Icons name="check" size={16} />
              </li>
            ))}
          </ul>
        </section>

        <aside className="agent-preview-panel">
          <span className="preview-icon"><Icons name="sparkles" size={21} /></span>
          <span className="section-kicker">COMING IN A FUTURE PHASE</span>
          <h2>This agent is not connected yet</h2>
          <p>
            This page previews the agent&apos;s intended capabilities. AI
            processing and integrations will be added in a later phase.
          </p>
        </aside>
      </div>
    </div>
  )
}

export default AgentPage
