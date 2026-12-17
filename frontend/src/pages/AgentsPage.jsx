import { Link } from 'react-router-dom'

import Icons from '../components/Icons.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { getAvailableAgents } from '../services/roles.js'

function AgentCard({ agent, role }) {
  const isReady = [
    'email-intelligence',
    'hr-resume-screening',
    'finance-invoice-processing',
    'it-helpdesk',
  ].includes(agent.id)

  return (
    <article className="agent-card">
      <div className={`agent-card-icon tone-${agent.accent}`}>
        <Icons name={agent.icon} size={22} />
      </div>
      <div className="agent-card-content">
        <div className="agent-card-meta">
          <span>{agent.category}</span>
          <span className={`agent-status${isReady ? ' is-ready' : ''}`}>
            <i /> {isReady ? 'Available' : 'Coming soon'}
          </span>
        </div>
        <h3>{agent.name}</h3>
        <p>{agent.description}</p>
        <ul className="agent-feature-list">
          {agent.features.map((feature) => (
            <li key={feature}>
              <span className="feature-check"><Icons name="check" size={12} /></span>
              {feature}
            </li>
          ))}
        </ul>
        <Link
          className="agent-open-link"
          to={`/workspace/${role.toLowerCase()}/agents/${agent.id}`}
        >
          Open agent <Icons name="arrow" size={16} />
        </Link>
      </div>
    </article>
  )
}

function AgentsPage() {
  const { user } = useAuth()
  const agents = getAvailableAgents(user.role)

  return (
    <div className="dashboard-page">
      <div className="page-heading">
        <div>
          <span className="section-kicker">YOUR TOOLKIT</span>
          <h1>AI agents</h1>
          <p>Explore the capabilities available to your role.</p>
        </div>
        <span className="page-count">
          {agents.length} {agents.length === 1 ? 'agent' : 'agents'}
        </span>
      </div>

      <div className="agent-directory-grid">
        {agents.map((agent) => (
          <AgentCard agent={agent} key={agent.id} role={user.role} />
        ))}
      </div>
    </div>
  )
}

export default AgentsPage
