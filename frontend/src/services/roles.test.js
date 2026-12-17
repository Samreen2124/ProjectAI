import assert from 'node:assert/strict'
import test from 'node:test'

import {
  AI_AGENTS,
  canAccessAgent,
  getAvailableAgents,
} from './roles.js'

const expectedAgentsByRole = {
  ADMIN: [
    'email-intelligence',
    'finance-invoice-processing',
    'it-helpdesk',
  ],
  HR: ['hr-resume-screening', 'it-helpdesk'],
  FINANCE: ['finance-invoice-processing', 'it-helpdesk'],
  IT: ['it-helpdesk'],
  EMPLOYEE: ['email-intelligence', 'it-helpdesk'],
}

test('all four implemented agents are registered once', () => {
  const agentIds = AI_AGENTS.map((agent) => agent.id)

  assert.deepEqual(
    agentIds,
    [
      'email-intelligence',
      'hr-resume-screening',
      'finance-invoice-processing',
      'it-helpdesk',
    ],
  )
  assert.equal(new Set(agentIds).size, agentIds.length)
})

test('dashboard agent availability follows each role authorization', () => {
  for (const [role, expectedAgentIds] of Object.entries(expectedAgentsByRole)) {
    const availableAgents = getAvailableAgents(role)
    const availableAgentIds = availableAgents.map((agent) => agent.id)

    assert.deepEqual(availableAgentIds, expectedAgentIds, role)
    assert.equal(availableAgents.length, expectedAgentIds.length, role)

    for (const agent of AI_AGENTS) {
      assert.equal(
        canAccessAgent(role, agent.id),
        expectedAgentIds.includes(agent.id),
        `${role} access to ${agent.id}`,
      )
    }
  }
})
