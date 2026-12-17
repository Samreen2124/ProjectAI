# Agent Dashboard Investigation Report

## Finding

The dashboard's agent registry was not missing HR Screening or Finance. All four agents were already registered in `frontend/src/services/roles.js`, and `App.jsx` already routed them to their respective agent pages. The dashboard filters that registry by the authenticated profile's role.

The displayed pair **Email Intelligence + IT Helpdesk** is exactly the configured set for `EMPLOYEE`. Public registration makes `role` read-only and the user model defaults new accounts to `EMPLOYEE`, so a newly registered account is expected to see those two agents. The authenticated profile supplies the role used by the dashboard. The account role itself was not inspected as part of this investigation.

If the account is meant to be HR or Finance, an administrator must assign the correct role. The UI should not show those agents to employees just to make the dashboard display four cards.

## Existing role-to-agent access

| Agent | Frontend role access | Page and API service | Backend API permission |
|---|---|---|---|
| Email Intelligence | `ADMIN`, `EMPLOYEE` | `EmailAgentPage`; `emailAgent.js` → `/api/email-agent/` | Authenticated users; records are owner-scoped except for admins. |
| HR Screening | `HR` | `ResumeScreeningPage`; `hrScreening.js` → `/api/hr-screening/` | `IsAuthenticated` and `IsHRRole`; jobs/candidates are scoped to the owning HR user. |
| Finance Invoice Processing | `ADMIN`, `FINANCE` | `FinanceInvoicePage`; `financeInvoices.js` → `/api/finance/` | `IsAuthenticated` and `IsAdminOrFinanceRole`. |
| IT Helpdesk | All five roles | `ITHelpdeskPage`; `itHelpdesk.js` → `/api/it-helpdesk/` | Authenticated-role rules and ticket visibility are enforced by the helpdesk permissions/querysets. |

There is no centralized backend agent-registration/listing endpoint. The frontend registry is the listing source; individual backend APIs implement each agent's data and permissions.

## Counts and routing

Counts were already dynamic:

- The dashboard overview and sidebar derive the available count from `getAvailableAgents(user.role)`.
- The agents page displays the same filtered-list length.
- The platform-wide total comes from the four entries in `AI_AGENTS`.
- `AgentAccessRoute` checks `canAccessAgent` before rendering an agent page.
- `App.jsx` maps each of the four agent IDs to its implemented page.

No production dashboard cards, role grants, or API permissions needed changing. The safe fix was to add regression tests for the existing behavior.

## Changes made

- Added `frontend/src/services/roles.test.js` to assert the four registered IDs, role-specific lists, and route-access decisions for all five roles.
- Added the `npm test` script in `frontend/package.json`, using Node's built-in test runner; no packages were added.
- Added backend API permission tests to `backend/config/tests.py`:
  - HR Screening is available only to HR.
  - Finance is available to Finance and Admin.
  - Email and Helpdesk list endpoints respond for authenticated roles.

## Verification

- `npm test` — passed: 2 tests.
- `npm run build` — passed; all agent pages compile into the production bundle.
- `backend\.venv\Scripts\python.exe manage.py test config.tests` — passed: 9 tests, including the role-specific backend API checks and the four lazy-import/service-unavailable checks.

The broader AI workflow suites were not rerun here. The existing environment report records that Windows Application Control blocks the `xxhash` native extension; therefore these results verify registry, routing, and authorization behavior, not successful Gemini/LangChain AI execution.

## Conclusion

The two-agent dashboard is correct for an `EMPLOYEE` account and is not caused by missing frontend or backend agent implementations. HR and Finance remain hidden unless the authenticated profile has the corresponding authorized role. No access control was bypassed or broadened.
