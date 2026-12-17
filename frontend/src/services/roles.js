export const USER_ROLES = Object.freeze([
  'ADMIN',
  'HR',
  'FINANCE',
  'IT',
  'EMPLOYEE',
])

export const AI_AGENTS = Object.freeze([
  Object.freeze({
    id: 'email-intelligence',
    name: 'Email Intelligence Agent',
    shortName: 'Email Intelligence',
    category: 'COMMUNICATION',
    description:
      'Turn busy inboxes into clear, actionable communication with AI assistance.',
    features: [
      'Email classification',
      'Information extraction',
      'Reply generation',
    ],
    roles: Object.freeze(['ADMIN', 'EMPLOYEE']),
    icon: 'mail',
    accent: 'violet',
  }),
  Object.freeze({
    id: 'hr-resume-screening',
    name: 'HR Resume Screening Agent',
    shortName: 'Resume Screening',
    category: 'PEOPLE OPERATIONS',
    description:
      'Review candidate materials consistently and bring relevant experience into focus.',
    features: [
      'Resume parsing',
      'Job requirement matching',
      'Human-led candidate review',
    ],
    roles: Object.freeze(['HR']),
    icon: 'users',
    accent: 'blue',
  }),
  Object.freeze({
    id: 'finance-invoice-processing',
    name: 'Finance Invoice Processing Agent',
    shortName: 'Invoice Processing',
    category: 'FINANCE OPERATIONS',
    description:
      'Support invoice review with structured extraction and document comparisons.',
    features: [
      'Invoice extraction',
      'GST validation',
      'Purchase order comparison',
    ],
    roles: Object.freeze(['ADMIN', 'FINANCE']),
    icon: 'receipt',
    accent: 'indigo',
  }),
  Object.freeze({
    id: 'it-helpdesk',
    name: 'IT Helpdesk Agent',
    shortName: 'IT Helpdesk',
    category: 'IT OPERATIONS',
    description:
      'Help teams route support requests and find the right troubleshooting steps.',
    features: [
      'Issue classification',
      'Troubleshooting',
      'Automatic ticket creation',
    ],
    roles: Object.freeze(['ADMIN', 'HR', 'FINANCE', 'IT', 'EMPLOYEE']),
    icon: 'headset',
    accent: 'sky',
  }),
])

const ROLE_HOME_PATHS = Object.freeze({
  ADMIN: '/workspace/admin',
  HR: '/workspace/hr',
  FINANCE: '/workspace/finance',
  IT: '/workspace/it',
  EMPLOYEE: '/workspace/employee',
})

export function getRoleHomePath(role) {
  return ROLE_HOME_PATHS[role] || '/login'
}

export function getRoleLabel(role) {
  const labels = {
    ADMIN: 'Administrator',
    HR: 'Human Resources',
    FINANCE: 'Finance',
    IT: 'IT Helpdesk',
    EMPLOYEE: 'Employee',
  }
  return labels[role] || 'User'
}

export function getAvailableAgents(role) {
  return AI_AGENTS.filter((agent) => agent.roles.includes(role))
}

export function getAgentById(agentId) {
  return AI_AGENTS.find((agent) => agent.id === agentId)
}

export function canAccessAgent(role, agentId) {
  return Boolean(getAgentById(agentId)?.roles.includes(role))
}

export const DASHBOARD_NAVIGATION = Object.freeze([
  Object.freeze({ id: 'dashboard', label: 'Dashboard', path: '', icon: 'grid' }),
  Object.freeze({
    id: 'agents',
    label: 'AI Agents',
    path: '/agents',
    icon: 'sparkles',
  }),
  Object.freeze({
    id: 'activity',
    label: 'Activity History',
    path: '/activity',
    icon: 'clock',
  }),
  Object.freeze({
    id: 'profile',
    label: 'My Profile',
    path: '/profile',
    icon: 'user',
  }),
  Object.freeze({
    id: 'settings',
    label: 'Settings',
    path: '/settings',
    icon: 'settings',
  }),
])
