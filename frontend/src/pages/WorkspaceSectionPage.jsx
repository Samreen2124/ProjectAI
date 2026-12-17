import { useAuth } from '../context/AuthContext.jsx'
import { getRoleLabel } from '../services/roles.js'

const SECTIONS = {
  activity: {
    eyebrow: 'WORKSPACE HISTORY',
    title: 'Activity history',
    description: 'Activity events will appear here when activity tracking is connected.',
    emptyTitle: 'No activity data available',
    emptyDescription: 'Nothing is recorded in this workspace yet.',
  },
  profile: {
    eyebrow: 'YOUR ACCOUNT',
    title: 'My profile',
    description: 'Your account details and access level.',
  },
  settings: {
    eyebrow: 'PREFERENCES',
    title: 'Settings',
    description: 'Workspace preferences will be available here in a future phase.',
    emptyTitle: 'No settings to configure yet',
    emptyDescription: 'Your current workspace is using its default settings.',
  },
}

function WorkspaceSectionPage({ section }) {
  const { user } = useAuth()
  const content = SECTIONS[section]

  if (section === 'profile') {
    return (
      <div className="dashboard-page">
        <div className="page-heading">
          <div>
            <span className="section-kicker">{content.eyebrow}</span>
            <h1>{content.title}</h1>
            <p>{content.description}</p>
          </div>
        </div>
        <section className="profile-details-card">
          <div className="profile-details-avatar">
            {(user.full_name || user.email)
              .split(/\s+/)
              .slice(0, 2)
              .map((part) => part[0]?.toUpperCase())
              .join('')}
          </div>
          <div className="profile-detail-list">
            <div><span>Full name</span><strong>{user.full_name}</strong></div>
            <div><span>Email address</span><strong>{user.email}</strong></div>
            <div><span>Role</span><strong>{getRoleLabel(user.role)}</strong></div>
            <div>
              <span>Account status</span>
              <strong>{user.is_active ? 'Active' : 'Inactive'}</strong>
            </div>
          </div>
        </section>
      </div>
    )
  }

  return (
    <div className="dashboard-page">
      <div className="page-heading">
        <div>
          <span className="section-kicker">{content.eyebrow}</span>
          <h1>{content.title}</h1>
          <p>{content.description}</p>
        </div>
      </div>
      <section className="section-empty-state">
        <span className="section-empty-icon">{section === 'activity' ? '◷' : '✦'}</span>
        <h2>{content.emptyTitle}</h2>
        <p>{content.emptyDescription}</p>
      </section>
    </div>
  )
}

export default WorkspaceSectionPage
