# ProjectAI Feature Gap Report

**Repository:** `Samreen2124/ProjectAI` (`main`, local checkout tracking `origin/main`)  
**Assessment date:** 2026-12-17  
**Scope:** Repository source, tracked files, documented setup, APIs, models, serializers, permissions, React pages/services, and test evidence. This report does not implement application features.

## Executive summary

This repository is a useful Django/React prototype with four domain-specific business workflows: Email Intelligence, Resume Screening, Invoice Processing, and IT Helpdesk. Those workflows have API endpoints and connected React pages. The project is **not yet a complete AgentFlow-style automation platform and is not production-ready**: it has no organization/tenant model, configurable agent or workflow builders, general workflow runtime, scheduled runs, unified approval center, platform analytics, or complete audit trail.

### Overall assessment

| Area | Status | Summary |
|---|---|---|
| Existing four agents | **PARTIAL** | APIs, workflows, persistence, role checks, and screens exist. Automated tests are substantial, but could not be run in this Windows environment. External Gemini behavior and production integrations are not verified. |
| Identity and roles | **PARTIAL** | Email/password JWT auth and five role labels are implemented. No organization membership or tenant boundary exists; browser tokens are stored in `sessionStorage`. |
| AgentFlow platform features | **MISSING / PARTIAL** | Several individual operations exist, but no reusable builder/runtime/scheduler/analytics layer or unified operations console exists. |
| Repository hygiene | **CRITICAL** | Seven private invoice PDFs and seven private resume PDFs are tracked by Git. The ignore file does not exclude the private upload tree. |
| Runtime verification | **BLOCKED** | `npm run build` passed. Django test execution was blocked when Windows Application Control denied a native `_xxhash` DLL load. No security setting or dependency was changed to work around it. |
| Requirement sources | **NOT VERIFIED** | The checkout contains neither an AgentFlow Project Presentation nor a Multi-Agent AI Team Development Guide. This assessment uses the requirements in the request and repository README; presentation/guide-only requirements could not be compared. |

### Status definitions

- **COMPLETE** — implemented to the stated scope with direct verification evidence.
- **PARTIAL** — some required behavior exists, with material gaps remaining.
- **MISSING** — no implementation found.
- **BLOCKED** — evidence or validation cannot be established because of a concrete external/environmental blocker.
- **NOT VERIFIED** — source evidence alone is insufficient to establish the behavior.

Source presence is not treated as proof of runtime functionality. The test files below show intended/tested behavior, but the backend suite did not execute successfully in this environment.

## Scope and evidence

### Requirement-source limitation

The request names **“AgentFlow Project Presentation”** and **“Multi-Agent AI Team Development Guide”** as comparison sources. Neither is present in the tracked checkout: `docs/README.md` only describes what belongs in the documentation folder, and the repository has no presentation or development-guide file. Therefore:

1. The feature checklist in the request is treated as the authoritative feature requirement.
2. The repository README is used as implementation/setup context, not as a substitute for the missing presentation or guide.
3. Any additional requirements in those absent artifacts remain **NOT VERIFIED** and should be supplied before sign-off.

### Verification performed

- Inspected tracked repository files, application code, URL configurations, models, serializers, permission classes, frontend pages and API clients, and test modules.
- `npm run build` in `frontend/`: **passed** (Vite production build).
- `python manage.py test` in `backend/`: **blocked**. The first attempt resolved `numpy` to a user-level module and failed during imports. After excluding that module path for the process only, the import chain reached `xxhash`, where Windows Application Control blocked loading its native `_xxhash` DLL. No dependency, execution policy, or security setting was changed; no bypass was attempted.
- Six backend test modules contain **247 test methods** by source inspection: accounts (14), Email Intelligence (67), HR screening (32), Finance (65), IT Helpdesk (29), and AI services (40). Their pass/fail status is **not known** because the suite could not run.
- No frontend test script or frontend test/spec files were found in the tracked checkout.
- Gemini calls were not made, and no configured production provider/database/service was independently verified.

## 1. Repository security and Git hygiene

### Findings

| Finding | Evidence | Risk | Recommended action |
|---|---|---|---|
| Tracked private invoice documents | Seven files under `backend/private_uploads/finance/invoices/`: `108ff22c36b44c598a6c15cba3488c75.pdf`, `16a9df5a75ac40a19da4f97ffc43f3f0.pdf`, `1bc21a4b60bc43e48bfd473ede923f5a.pdf`, `6de34f7dcd7545e483b305da931f86f7.pdf`, `8c09f38c1bc647fbb430fbf9fe704a1b.pdf`, `a19e1805a8374b0ca724fe078bf74c4b.pdf`, and `e943aa5e5da44a359b71db8cdd44c0c7.pdf`. | **Critical** — invoices may contain supplier, payment, tax, and bank/business information. Contents were not opened for this report. | Treat these as potentially exposed. Remove them from the current tracked tree in a reviewed change, retain any required originals only in approved private storage, and add `backend/private_uploads/` to `.gitignore`. Since they are already committed, removal in a new commit does not erase prior Git history; coordinate any history rewrite separately and only with explicit approval. Follow the organization’s incident/data-retention process. |
| Tracked private resumes | Seven files under `backend/private_uploads/hr_screening/resumes/`: `35208f7a39fc465e899abdd94fc243a6.pdf`, `5076f597e8d2442d9725ab4fa6326db9.pdf`, `53d61e28634c4516b70e133237f94055.pdf`, `5d7cbe8cbd5c45509efc51cdc33e62d7.pdf`, `647dc026da744ee290ae68cd84f77085.pdf`, `6c6b0cbda9f94ba5a618d203221c915a.pdf`, and `e5bb52ae200c446b8fd39008e9e8e09c.pdf`. | **Critical** — resumes contain personal data. Contents were not opened for this report. | Treat as potentially exposed; remove from the tracked tree in a reviewed change, retain only if authorized in private storage, add the upload directory to ignore rules, and assess notification/retention obligations. Git history removal requires separate approval. |
| Private upload path is not ignored | Root `.gitignore` excludes `media/`, databases, Chroma data, `.env`, virtual environments, and generated frontend output, but has no rule for `backend/private_uploads/`. The private PDFs above are tracked. | **Critical** — new uploaded records can be staged/committed accidentally. | Add a repository-root ignore rule for the private upload directory, then verify future test/upload files are ignored. |
| No tracked database or common generated data file found | Tracked-file inventory contained no SQLite/DB file, CSV, JSONL, or spreadsheet artifact. | Low (current checkout) | Keep database and generated-data ignore rules and ensure deployment backups/data remain outside Git. |
| Tracked environment examples only | `backend/.env.example` and `frontend/.env.example` are tracked. They contain configuration placeholders, not actual configured keys. `.gitignore` has `.env` and `!.env.example` rules. | Low | Keep real environment files untracked. Do not replace example placeholders with real secrets. |
| Tracked-text credential scan | No high-confidence private key, Google API key, AWS key, or non-example credential was identified in tracked text. The broad credential-pattern hits were password-like test fixtures in the test modules. No values are reproduced here. Binary documents were not inspected for embedded secrets or personal data. | Not a clean bill of health for document content | Continue secret scanning in CI and inspect document exposure through an authorized data-handling process, not by printing their contents into reports/logs. |
| Local development artifacts | The working checkout contains ignored local `.venv`, `node_modules`, and build output. They are not tracked. | Low for Git; environment validation remains affected by local policy | Keep these local artifacts out of commits. Do not change Windows Application Control policy to run tests. |

### Relevant source

- `.gitignore`
- `backend/.env.example`
- `frontend/.env.example`
- Private upload files listed above
- `backend/apps/hr_screening/storage.py` and `backend/apps/finance/storage.py` define private filesystem storage and intentionally refuse public file URLs. This is a useful application safeguard, but it does not make committing the stored files safe.

## 2. Existing platform and agent functionality

| Feature | Requirement source | Existing implementation / paths | API endpoints | Frontend | Test evidence | Status | Remaining tasks | Dependencies | Priority |
|---|---|---|---|---|---|---|---|---|---|
| Authentication and five roles | Multi-Agent AI Business Automation Platform; request role audit | Custom `User` roles `ADMIN`, `HR`, `FINANCE`, `IT`, `EMPLOYEE`; registration defaults to employee; admin can create/update roles. JWT access/refresh rotation and blacklist logout. `backend/apps/accounts/models.py`, `serializers.py`, `permissions.py`, `views.py`, `urls.py`; `backend/config/settings.py`. | `/api/accounts/register/`, `/login/`, `/token/refresh/`, `/logout/`, `/profile/`, `/users/`, `/users/<id>/` | Login, register, protected routes, role-aware navigation and admin user management in `frontend/src/pages/LoginPage.jsx`, `RegisterPage.jsx`, `UserManagementPage.jsx`, `frontend/src/components/ProtectedRoute.jsx`, `frontend/src/services/roles.js`, and `frontend/src/services/api.js`. | `backend/apps/accounts/tests.py` (14 methods: role permission, registration, token lifecycle, profile, admin management). Not run. | **PARTIAL** | Complete runtime verification; production cookie/session strategy; add rate limits/abuse controls and deployment-specific hardening; test every role on every endpoint. | Backend integration gate; security baseline. | HIGH |
| Organization and data isolation | Multi-Agent AI Business Automation Platform; request organization/data isolation audit | No organization/tenant model, membership relation, or tenant middleware. Some records are scoped to their creator/requester (email, HR jobs/candidates, IT tickets), but this is user-level scoping, not organization isolation. Finance/admin endpoints list all invoices. Chroma uses one configured local persistent store with `agent_type` filters, not organization ACLs. | Existing per-agent APIs; no organization API. | Role-based workspace selection only; no organization switcher or membership UI. | Per-agent access tests exist, but no organization-boundary tests or org model. | **MISSING** | Define organization lifecycle and membership, assign every business record/vector document to an organization, scope all querysets/commands, and add cross-tenant denial tests. Decide migration/backfill behavior for existing data before schema work. | Product decision on tenant ownership and existing records; auth model and migrations. | **CRITICAL** |
| Email Intelligence | Multi-Agent AI Business Automation Platform; request email agent | `EmailRecord`/`EmailAction`; LangGraph classify → extract → retrieve policy → draft → save; processing ownership/heartbeat and stale-processing recovery. No Gmail/IMAP ingestion and no outbound email send. `backend/apps/email_intelligence/`, `backend/agents/email_agent/workflow.py`. | `/api/email-agent/emails/` (GET/POST), `/emails/<id>/` (GET), `/emails/<id>/process/` (POST), `/documents/upload/` (admin upload). | Connected email submission, processing, detail, policy passages, draft review in `frontend/src/pages/EmailAgentPage.jsx`; client `frontend/src/services/emailAgent.js`. | 67 methods in `backend/apps/email_intelligence/tests.py` cover API, workflow, provider failure, and processing concurrency paths. Not run; Gemini calls are generally mocked. | **PARTIAL** | Validate the endpoint end-to-end with a supported test DB and mocked/approved provider; add organization scope; implement decision/approval endpoints if required; only add mailbox/send integration with explicit consent and authorization. | Backend test gate; tenant/approval model; optional provider integration. | HIGH |
| HR Resume Screening | Multi-Agent AI Business Automation Platform; request HR agent | Job descriptions, private resume upload and extraction, Gemini/LangGraph analysis, candidate review status/notes. HR jobs/candidates are scoped to their creator; AI score is advisory and prompt forbids sensitive-attribute assessment. No ATS integration. `backend/apps/hr_screening/`, `backend/agents/hr_agent/workflow.py`, `backend/document_processing/processor.py`. | `/api/hr-screening/jobs/`, `/jobs/<id>/`, `/jobs/<job_id>/candidates/`, `/jobs/<job_id>/candidates/upload/`, `/candidates/<id>/`, `/candidates/<id>/analyze/`, `/candidates/<id>/review/`. | Connected job/candidate management, review, single and sequential bulk-upload UI, and filtering in `frontend/src/pages/ResumeScreeningPage.jsx`; `frontend/src/services/hrScreening.js`. | 32 methods in `backend/apps/hr_screening/tests.py` cover models, API, PDF/DOCX input, access controls, and AI analysis validation. Not run; provider is mocked. | **PARTIAL** | Run real API integration tests; ensure candidate data is tenant-scoped; add retention/deletion policy and audit events; make bulk upload durable/restartable if it is a supported requirement; validate fairness/legal controls with stakeholders. | Backend test gate; tenant/security decisions; approved HR policy. | HIGH |
| Finance Invoice Processing | Multi-Agent AI Business Automation Platform; request Finance agent | Private PDF/DOCX upload, text extraction, structured AI extraction/validation, stale extraction recovery, review statuses and reviewer fields. No ERP/AP system integration or payment execution. `backend/apps/finance/`, `backend/agents/finance_agent/workflow.py`, `backend/document_processing/processor.py`. | `/api/finance/invoices/upload/`, `/invoices/`, `/invoices/<id>/`, `/invoices/<id>/extract/`, `/invoices/<id>/review/`. | Connected upload, extraction, review, filters/details in `frontend/src/pages/FinanceInvoicePage.jsx`; `frontend/src/services/financeInvoices.js`. | 65 methods in `backend/apps/finance/tests.py` cover extraction, access, review constraints, upload, retry and failure cases. Not run; provider calls are mocked. | **PARTIAL** | Run API integration suite; scope invoices by organization; persist append-only review history; validate duplicate invoice detection and accounting/ERP reconciliation before any live posting. | Backend test gate; tenant and audit foundations; external accounting contract. | HIGH |
| IT Helpdesk | Multi-Agent AI Business Automation Platform; request IT agent | Ticket create/list/detail, role-based assignment/status/resolution, Gemini/LangGraph classification and suggested solution, Chroma retrieval restricted by `agent_type=it_helpdesk`. No ITSM/identity/device-management integration. `backend/apps/it_helpdesk/`, `backend/agents/it_helpdesk_agent/`. | `/api/it-helpdesk/tickets/`, `/tickets/<id>/`, `/tickets/<id>/status/`, `/tickets/<id>/assignment/`, `/tickets/<id>/resolution/`, `/tickets/<id>/analyze/`, `/documents/`, `/documents/upload/` (knowledge documents admin-only). | Connected tickets and knowledge upload/list UI in `frontend/src/pages/ITHelpdeskPage.jsx`; `frontend/src/services/itHelpdesk.js`. | 29 methods in `backend/apps/it_helpdesk/tests.py` cover role policy, ticket API, model validation, provider retry/response validation and knowledge behavior. Not run; provider is mocked. | **PARTIAL** | Run API tests; add tenant scoping and ticket event history; validate integration permissions/webhooks before connecting ITSM or administrative tools. | Backend test gate; tenant/audit foundation; external ITSM contract. | HIGH |
| Gemini integration | Multi-Agent AI Business Automation Platform; request Gemini audit | Google GenAI client, shared LangChain Gemini chat/embedding clients, configuration through backend environment settings, validation/error handling in the standalone client. `backend/ai_services/gemini_client.py`, `langchain_client.py`, `embeddings.py`, `backend/config/settings.py`; agent-specific provider clients in `backend/agents/`. | Consumed by agent APIs; `python manage.py test_gemini` is a management command, not a business endpoint. | No direct browser Gemini calls; frontend uses Django APIs. | `backend/ai_services/tests.py` (40 methods) includes mocked client/error tests; optional live command exists. No live key/provider run. | **NOT VERIFIED** | Verify supported model names, quota, timeout/retry behavior, data handling, and cost controls in an approved non-production environment without exposing keys; record provider verification separately from mocked test results. | Backend test gate; secure provider credentials; approved provider environment. | HIGH |
| LangGraph agent workflows | Multi-Agent AI Business Automation Platform; request LangGraph audit | `StateGraph` workflows exist for all four agents: email multi-step pipeline; resume analysis; invoice extraction; ticket knowledge retrieval → analysis → save. Generic text workflow also exists. `backend/agents/{email_agent,hr_agent,finance_agent,it_helpdesk_agent}/workflow.py`, `backend/ai_services/langgraph_workflow.py`. | Invoked inside agent process/analyze/extract endpoints; no generic workflow-run API. | Existing agent pages invoke these domain endpoints; no workflow graph editor. | Workflow tests are included in app test modules and AI services tests; not run in this environment. | **PARTIAL** | Establish per-agent real API integration tests and execution persistence/trace/error contracts; do not equate hard-coded graphs with a user-configurable workflow engine. | Backend test gate; durable execution design; tenant/security foundation. | HIGH |
| LangChain integration | Multi-Agent AI Business Automation Platform; request LangChain audit | `ChatGoogleGenerativeAI`, `GoogleGenerativeAIEmbeddings`, and shared helpers; most pipelines use LangChain chat models. `backend/ai_services/langchain_client.py`, `embeddings.py`, plus workflow/provider clients. | Internal service only. | None directly; used behind API requests. | Mocked model/provider tests exist; import and test initialization were blocked by Windows Application Control. | **PARTIAL** | Verify installed integration compatibility/runtime behavior in compliant Windows and deployment environments; bound provider calls and add operational telemetry. | Backend test gate; approved environment. | MEDIUM |
| ChromaDB and RAG | Multi-Agent AI Business Automation Platform; request ChromaDB/RAG audit | Persistent Chroma collection, deterministic document/chunk identifiers, embedding/search/delete helper, cosine-distance cutoff, metadata filtering. Email and IT workflows retrieve context with separate agent-type filters. No general knowledge-base lifecycle or organization ACL. `backend/ai_services/vector_store.py`, `rag_service.py`, `embeddings.py`. | Email `/api/email-agent/documents/upload/`; IT `/api/it-helpdesk/documents/` and `/documents/upload/`. No general search/delete endpoint. | Admin email knowledge upload via workspace; admin IT knowledge document list/upload in helpdesk page. | Mocked RAG and vector tests are in `backend/ai_services/tests.py` and agent tests; not run. | **PARTIAL** | Add org/document permissions and lifecycle (replace, delete, re-index, status, provenance); test persistence, metadata isolation and retrieval relevance with representative safe data; define backup/retention. | Tenant foundation; backend test gate; knowledge lifecycle design. | HIGH |
| Document processing | Multi-Agent AI Business Automation Platform; request document-processing audit | PDF and UTF-8 TXT chunking for knowledge; PDF/DOCX extraction for resumes/invoices; 10 MiB size limits; password-protected PDFs rejected. OCR is absent. `backend/document_processing/processor.py`; upload serializers in HR/Finance; knowledge upload views in Email/IT. | Agent document-upload endpoints listed above. | Upload validation is present in HR/Finance/Email/IT pages. | App tests cover PDF/DOCX and invalid uploads; no runtime pass due blocked suite. | **PARTIAL** | Decide OCR needs; add malware/content scanning, quotas, retention/deletion, and resource limits appropriate to deployment; add tests for malformed/oversized/password-protected files across all upload APIs. | Security/storage baseline; backend test gate. | HIGH |
| Django APIs and authorization | Multi-Agent AI Business Automation Platform; request all Django APIs | Account, Email, HR, Finance, and IT route modules are registered in `backend/config/urls.py`. Role permissions and object/queryset scoping exist, but authorization policies differ by domain and there is no org scope. | Full endpoint inventory appears above for accounts and each agent. | Services map to the agent/account routes in `frontend/src/services/`. | `APITestCase` coverage exists across each app; suite blocked at startup. | **PARTIAL** | Create an endpoint-by-role contract matrix, test object ownership and cross-org denial, apply consistent pagination/throttling/error formats, and verify request-size/timeout controls. | Tenant design; test gate. | HIGH |
| React workspaces and agent pages | Multi-Agent AI Business Automation Platform; request all React workspaces/pages | Login/register, dashboard, agent directory, user admin, email, HR, finance and IT pages. Four agent cards are displayed as available; unknown/future agents render a planned placeholder. Activity/settings pages explicitly show unconnected/empty states. `frontend/src/App.jsx`, `frontend/src/pages/`, `frontend/src/layouts/`, `frontend/src/services/roles.js`. | Uses corresponding Django APIs via `frontend/src/services/`. | React/Vite production build succeeded. | No frontend test/spec suite or `test` script in `frontend/package.json`. | **PARTIAL** | Add frontend tests for role navigation, workflow states, upload errors and API failures; distinguish real capability from planned cards; ensure workspace pages reflect server authorization and tenant selection. | Backend API contracts; tenant UI; frontend test harness. | MEDIUM |
| Frontend-to-backend integration | Multi-Agent AI Business Automation Platform; request API integration audit | Axios API client derives sibling API roots from accounts URL, attaches JWT, refreshes access token, and clears expired sessions. Four domain pages call matching APIs. Tokens are held in browser `sessionStorage`. | All account and agent routes listed above. | `frontend/src/services/api.js`, `auth.js`, `emailAgent.js`, `hrScreening.js`, `financeInvoices.js`, `itHelpdesk.js`, `userManagement.js`; pages listed above. | `npm run build` passes. No browser-to-live-backend test was run; no frontend test suite found. | **PARTIAL** | Add integration smoke tests against a local test server; check refresh/role-denied/timeout behavior; use a production-appropriate HttpOnly/Secure/SameSite session strategy before deployment; configure production CORS/hosts. | Backend API test gate; deployment/security design. | HIGH |
| Automated tests | Multi-Agent AI Business Automation Platform; request tests audit | Six Django test modules, 247 test methods by source count, including model, serializer, workflow, and API test cases. | Exercises all listed backend endpoints in source. | No tracked frontend tests/test script. | Django suite **BLOCKED** by local import shadowing followed by Windows Application Control blocking native `_xxhash`; Vite build **PASS**. No mocked test is represented as a live-provider test. | **BLOCKED** | Run suite on a compliant supported environment without changing local Windows Application Control settings; capture full test result; add missing org-isolation and browser/API integration tests; add frontend tests. | Compliant test runner; agent integration acceptance gate. | **CRITICAL** |
| Production readiness | Multi-Agent AI Business Automation Platform; final requirement | Environment-based secret/debug/host config, password validation, JWT rotation, CORS allow-list, private file storage; no deployment/runbook or production observability layer found. `backend/config/settings.py`, `.gitignore`, README. | N/A | README calls the frontend a demo and mentions sessionStorage as demo storage. | No successful backend runtime verification, deployment tests, or production service integration evidence. | **NOT VERIFIED** | Define target deployment/database/object store, secrets management, migrations/backups, monitoring/alerts, retention, recovery, load/security testing, and production token/session strategy. Resolve the critical tracked-PDF finding first. | Security review and deployment decisions; backend tests. | **CRITICAL** |

## 3. AgentFlow feature audit

| Feature | Requirement source | Existing implementation / file paths | API endpoints | Frontend | Test evidence | Status | Remaining tasks | Dependencies | Priority |
|---|---|---|---|---|---|---|---|---|---|
| AI Agent Builder | AgentFlow Project Presentation requirement named in request | No agent definition/configuration model or builder found. Four agents are hard-coded in Python packages and `frontend/src/services/roles.js`. | None. | Agent directory is a hard-coded listing; no builder UI. | No builder tests. | **MISSING** | Define versioned agent schema, configuration validation, permissions, draft/publish lifecycle, and APIs/UI. Do not duplicate or replace existing agent implementations; make existing workflows eligible for registration only after the backend integration gate. | Integration gate; tenant model; common workflow runtime and audit. | HIGH |
| Visual Workflow Builder | AgentFlow Project Presentation requirement named in request | No graph editing, workflow definition model, visual canvas, or save/publish API found. Agent LangGraph definitions are Python code. | None. | No workflow builder page/component. | No builder tests. | **MISSING** | Design a constrained node/edge schema and visual editor; validate graph integrity, ownership, versioning, and execution permissions. | Integration gate; workflow execution engine; agent builder; audit. | HIGH |
| Workflow execution engine | AgentFlow Project Presentation requirement named in request | Four fixed LangGraph workflows execute synchronously within Django requests. No generic workflow registry, durable run queue/state, pause/resume, retries, or idempotent action framework found. | Only domain-specific `/process/`, `/analyze/`, and `/extract/` endpoints. | Domain pages invoke synchronous APIs; no run console. | Agent workflow tests exist but are not runtime-verified. | **PARTIAL** | Build durable run records, queue/worker, typed inputs/outputs, retries/timeouts/cancellation, idempotency, version pinning, permission checks, and failure recovery. Preserve current domain endpoints as adapters where possible. | Integration gate; tenant model; event/audit schema; runtime choice. | **CRITICAL** |
| Tool integrations | AgentFlow Project Presentation requirement named in request | Gemini/Chroma are service integrations, not a general tool registry or safely permissioned action connector. No Gmail/ERP/ITSM connector implementation found. | No general tool/connector CRUD or execution endpoints. | No tool management UI. | No connector tests. | **MISSING** | Define connector credentials/secret references, scopes, allowlists, tenant ownership, approval-before-write, retries, revocation and test doubles; implement specific connectors only after their business contracts are selected. | Integration gate; execution engine; tenant/security; approval and audit. | HIGH |
| Knowledge Base Management | AgentFlow Project Presentation requirement named in request | Email admin upload and IT admin upload/list exist; Chroma has `delete_source` helper but no corresponding general API/UI. No explicit knowledge document records, ownership, status, replacement/deletion UI or tenant filters. `backend/ai_services/vector_store.py`; Email/IT views. | `/api/email-agent/documents/upload/`; `/api/it-helpdesk/documents/`, `/documents/upload/`. | Email upload from dashboard; IT upload/list in helpdesk page. | Upload/RAG-related test methods exist but not runtime-verified. | **PARTIAL** | Add document metadata/status model, scoped CRUD, delete/re-index, ingestion failures, source provenance and organization filters; unify the two current pathways without removing agent filters. | Tenant model; storage lifecycle; audit; integration gate. | HIGH |
| Human Approval Center | AgentFlow Project Presentation requirement named in request | Human decisions exist inline: HR candidate review, Finance invoice review, IT ticket status/resolution. Email `EmailAction` has `APPROVED`/`REJECTED`/`SENT` choices, but no approval endpoints or workflow transitions were found. No unified pending-approval queue. | Finance review and HR review endpoints; IT status/resolution endpoints. No unified approval API. | Inline review controls in HR/Finance/IT pages; email draft review only. | Agent API tests cover existing review operations; no approval-center tests. | **PARTIAL** | Create approval request/decision records, inbox/queue APIs, requester/approver policies, mandatory comments and expiration/escalation rules; wire all agent actions through explicit approval gates where required. | Tenant/RBAC model; execution engine; append-only audit events. | HIGH |
| Execution monitoring | AgentFlow Project Presentation requirement named in request | Per-record processing/extraction status, email heartbeat/stale indicator, and finance stale-claim recovery exist. No unified execution record, event stream, retry history, global health view, or alerting found. | Status is available only through individual agent detail/process APIs. | Per-agent status displays; no operations/monitoring console. | Per-agent processing tests exist; no platform monitoring tests. | **PARTIAL** | Add durable run/event records, redacted structured logs, metrics/traces, operational filters and alert hooks; expose them through role/tenant-scoped monitoring APIs and UI. | Execution engine; tenant and audit model; integration gate. | HIGH |
| Scheduler | AgentFlow Project Presentation requirement named in request | No scheduler, periodic task, scheduled-run model or scheduler dependency found. | None. | None. | None. | **MISSING** | Select deployment-compatible scheduling/queue strategy; define recurrence, timezone, missed-run, overlap, pause, ownership, idempotency and audit behavior; build APIs/UI and worker tests. | Execution engine; tenant model; RBAC/audit; business scheduling decisions. | MEDIUM |
| Analytics | AgentFlow Project Presentation requirement named in request | No analytics/aggregation API or persisted platform metrics found. `WorkspacePage` shows “—” for activity/tasks and labels them unconnected. | None. | Dashboard overview cards have explicit placeholders; activity history is an empty state. `frontend/src/pages/WorkspacePage.jsx`, `WorkspaceSectionPage.jsx`. | No analytics tests. | **MISSING** | Define metrics, time windows, role/tenant access and retention; add aggregate APIs and dashboard visualizations based on event/run data, not hard-coded counters. | Event/run data model; tenant model; metric definitions. | MEDIUM |
| Audit and security | AgentFlow Project Presentation requirement named in request; final production-ready requirement | Role permission classes, some queryset ownership scoping, private file storage, email action records, finance reviewer fields, and IT resolution fields exist. There is no organization boundary or complete append-only cross-agent audit log. Private PDFs are tracked. | No general audit/security API; domain records expose only partial review/action history. | Role-aware routes, auth expiry handling, review screens; access enforcement is also server-side for many APIs. | Permission and review tests exist but cannot be run; no cross-tenant tests. | **PARTIAL** | Resolve sensitive Git artifacts; implement tenant isolation and append-only auditable events; define secret/data retention, least-privilege tool execution, abuse controls, secure token handling, backup/recovery, and security tests. | Security baseline; integration gate; tenant and execution schemas. | **CRITICAL** |
| Project presentation and team development guide | Named sources in the request | Neither named artifact is present in tracked files. `README.md` covers setup, selected APIs, and current limitations; `docs/README.md` is a documentation-folder note only. | N/A | N/A | N/A | **NOT VERIFIED** | Add/obtain the authoritative presentation and guide before claiming full comparison. Update architecture/API/security/runbook docs after requirements are agreed. | User supplies authoritative artifacts or confirms the prompt list is complete. | MEDIUM |

## 4. API and frontend integration inventory

### Backend route groups

| URL root | Current endpoints (methods are defined by the respective views) | Access summary |
|---|---|---|
| `/api/accounts/` | `register/`, `login/`, `token/refresh/`, `logout/`, `profile/`, `users/`, `users/<id>/` | Registration/login/refresh are public; profile requires auth; user management is ADMIN-only. |
| `/api/email-agent/` | `documents/upload/`, `emails/`, `emails/<id>/`, `emails/<id>/process/` | Authenticated records are owner-scoped except ADMIN; company document upload is ADMIN-only. |
| `/api/hr-screening/` | `jobs/`, `jobs/<id>/`, `jobs/<job_id>/candidates/`, `jobs/<job_id>/candidates/upload/`, `candidates/<id>/`, `candidates/<id>/analyze/`, `candidates/<id>/review/` | HR role only; job/candidate access scoped to the job creator. |
| `/api/finance/` | `invoices/upload/`, `invoices/`, `invoices/<id>/`, `invoices/<id>/extract/`, `invoices/<id>/review/` | ADMIN or FINANCE; no tenant boundary. |
| `/api/it-helpdesk/` | `documents/`, `documents/upload/`, `tickets/`, `tickets/<id>/`, `tickets/<id>/status/`, `tickets/<id>/assignment/`, `tickets/<id>/resolution/`, `tickets/<id>/analyze/` | Knowledge document management is ADMIN-only; tickets are visible to requester, IT and ADMIN per implementation; writes have role-specific policies. |

### Frontend pages and services

- Account/workspace shell: `frontend/src/App.jsx`, `frontend/src/context/AuthContext.jsx`, `frontend/src/components/ProtectedRoute.jsx`, `frontend/src/layouts/DashboardLayout.jsx`.
- Role matrix and hard-coded agent catalogue: `frontend/src/services/roles.js`.
- Pages: `LoginPage.jsx`, `RegisterPage.jsx`, `WorkspacePage.jsx`, `AgentsPage.jsx`, `UserManagementPage.jsx`, `EmailAgentPage.jsx`, `ResumeScreeningPage.jsx`, `FinanceInvoicePage.jsx`, `ITHelpdeskPage.jsx`, and `WorkspaceSectionPage.jsx` under `frontend/src/pages/`.
- API clients: `frontend/src/services/api.js`, `auth.js`, `userManagement.js`, `emailAgent.js`, `hrScreening.js`, `financeInvoices.js`, and `itHelpdesk.js`.
- The four domain pages have real API client calls in source. A successful frontend build verifies bundling, **not** API reachability, authentication behavior, or end-to-end user flows.
- `Activity history` and dashboard activity/task counts are explicitly unconnected. Some agent names/features are descriptive UI metadata and should not be read as evidence of implemented platform integrations.

### Role and isolation observations

- All five role codes exist in both backend and frontend role maps.
- Self-registration sets `EMPLOYEE`; an ADMIN can assign the other roles through user-management APIs.
- HR job/candidate rows and email/ticket records have owner/requester checks. Finance records are visible to ADMIN/FINANCE rather than scoped to the uploader.
- The frontend agent catalogue says Email Intelligence is available to `ADMIN` and `EMPLOYEE`, while the README’s summary says Email Intelligence is Admin-only. Confirm the intended policy and align documentation/UI/backend tests. Server APIs currently allow authenticated users to access their own email records; upload of company policy documents is ADMIN-only.
- None of these per-user/role rules constitutes organization-level isolation.

## 5. Phased implementation backlog

This backlog is a proposal, not implementation authorization. **Do not begin AgentFlow/advanced features until all four existing agents (Email, HR, Finance, IT Helpdesk) have passed backend API integration tests.** The current test suite has not passed in this environment. Work on a compliant test runner; do not bypass Windows Application Control.

### Phase 0 — Contain repository data exposure and establish a runnable baseline

**Goal:** Stop adding private records to Git and obtain trusted validation evidence before feature work.

**Backend/repository tasks**

- In a reviewed change, remove the 14 committed PDF artifacts from the tracked tree and preserve source records only in authorized private storage. Do not rewrite history without explicit approval.
- Modify `.gitignore` to exclude `backend/private_uploads/` and verify a local sample path is ignored.
- Check all tracked files with a repository secret scanner and inspect sensitive-document exposure through an approved process.
- Resolve the test environment issue with an administrator-approved/compliant test environment or approved allowlisting process. Do not change Application Control settings as part of this backlog.

**Tests and acceptance criteria**

- `git ls-files` contains no resumes, invoices, database files, local data or real secret files.
- A newly created local upload is ignored by Git.
- Approved secret scanning has no untriaged finding.
- Backend suite starts and completes on the compliant runner; retain full output including test count and failures.
- Existing frontend production build remains successful.

**Dependencies:** Data owner/security review for the PDFs; approved compliant test runner.

### Phase 1 — Four-agent backend integration gate (required before advanced features)

**Goal:** Verify and close gaps in the current four-agent APIs without replacing existing functionality.

**Likely files to modify**

- `backend/apps/accounts/tests.py`
- `backend/apps/email_intelligence/tests.py`
- `backend/apps/hr_screening/tests.py`
- `backend/apps/finance/tests.py`
- `backend/apps/it_helpdesk/tests.py`
- `backend/ai_services/tests.py`
- Corresponding existing `views.py`, `serializers.py`, `permissions.py`, `models.py`, and `urls.py` only when a failing acceptance test identifies a defect.

**Backend tasks**

- Exercise request → validation → permission check → database/file write → AI mock/provider boundary → serialized response for each agent.
- Verify failure and retry paths, concurrent/double submissions, stale run handling, and error responses.
- Use deterministic fixtures and mocked external Gemini/Chroma boundaries for CI. Keep separately labeled live-provider tests opt-in and credential-safe.
- Add explicit role/object-access test matrices for all five roles.

**Tests**

- Email: authenticated submit/list/detail ownership; AI processing success/failure/duplicate run; policy retrieval filters; no email is sent.
- HR: HR-only job/candidate CRUD; cross-owner denial; valid/invalid PDF and DOCX uploads; analysis schema and advisory status; review state persistence.
- Finance: ADMIN/FINANCE access; upload/extract/retry/stale claim; field validation and source grounding; approval/rejection/hold audit fields.
- IT: requester/IT/ADMIN ticket visibility; assignment and state transition constraints; knowledge filter isolation; provider errors and analysis persistence.
- Contract/smoke tests for the five URL roots and frontend payload/response shapes.

**Acceptance criteria**

- All four existing agent API integration suites pass in a compliant environment.
- No test requires real external credentials by default; live calls are explicitly opted into.
- Each API’s permission, ownership, persisted state and error contract is tested.
- **No Phase 3 or Phase 4 task starts before this gate passes.**

**Dependencies:** Phase 0.

### Phase 2 — Organization boundaries and production security baseline

**Goal:** Implement organization-level isolation before adding tenant-owned automation.

**Proposed files to create**

- `backend/apps/organizations/__init__.py`
- `backend/apps/organizations/apps.py`
- `backend/apps/organizations/models.py`
- `backend/apps/organizations/serializers.py`
- `backend/apps/organizations/permissions.py`
- `backend/apps/organizations/views.py`
- `backend/apps/organizations/urls.py`
- `backend/apps/organizations/tests.py`
- Migration generated for `backend/apps/organizations/migrations/`
- `backend/apps/audit/__init__.py`, `apps.py`, `models.py`, `services.py`, and `tests.py` (or an agreed existing-app location for shared events)
- Frontend organization service/context/pages as defined after organization and membership policy is agreed.

**Proposed files to modify**

- `backend/config/settings.py`, `backend/config/urls.py`
- `backend/apps/accounts/models.py`, `serializers.py`, `views.py`, and migrations
- `models.py`, `views.py`, `serializers.py`, and migrations in `email_intelligence`, `hr_screening`, `finance`, and `it_helpdesk`
- `backend/ai_services/vector_store.py` and RAG call sites to include organization metadata and enforce filters
- `frontend/src/App.jsx`, `frontend/src/context/AuthContext.jsx`, `frontend/src/layouts/DashboardLayout.jsx`, `frontend/src/services/api.js`, and agent API services/pages

**Backend/database tasks**

- Decide organization creation, membership, invitations, role scope (global vs organization-scoped), and admin support.
- Add organization relations to each tenant-owned model and Chroma metadata.
- Write an explicit migration/backfill or quarantine plan for existing rows; do not assign old data to an arbitrary tenant.
- Scope every detail/list/action query at the database layer and use consistent organization-aware permission helpers.
- Add append-only audit events for auth/admin changes, document lifecycle, AI executions, approvals, and external actions.
- Define private object storage, retention/deletion, malware scanning, rate limits, secure production token/session handling, and backup/recovery.

**Tests and acceptance criteria**

- Two-organization fixtures prove list, retrieve, update, upload, RAG search, and admin actions cannot cross boundaries.
- Role matrix proves an ADMIN is not implicitly a global cross-tenant administrator unless explicitly specified.
- Migration tests show no loss or silent reassignment of existing records.
- Audit events capture actor, organization, action, target, time, outcome and safe metadata without storing secrets or full sensitive prompts.
- Production settings fail closed for missing secrets/hosts and use the approved session/token security posture.

**Dependencies:** Phase 1 passed; product decision on organization membership and legacy-data mapping.

### Phase 3 — Durable execution and scoped knowledge lifecycle

**Goal:** Create the foundation for safe, observable automation while retaining the four current agent workflows.

**Proposed files to create**

- `backend/apps/workflows/__init__.py`, `apps.py`, `models.py`, `serializers.py`, `permissions.py`, `services.py`, `views.py`, `urls.py`, and `tests.py`
- Workflow migrations under `backend/apps/workflows/migrations/`
- `backend/apps/knowledge_base/__init__.py`, `apps.py`, `models.py`, `serializers.py`, `permissions.py`, `services.py`, `views.py`, `urls.py`, and `tests.py`
- Frontend `frontend/src/pages/WorkflowRunsPage.jsx`, `KnowledgeBasePage.jsx`, and corresponding service modules/components.

**Proposed files to modify**

- `backend/config/settings.py`, `backend/config/urls.py`
- Existing `backend/agents/*/workflow.py` and agent API views to adapt current invocations to shared execution records
- `backend/ai_services/vector_store.py`, `rag_service.py`, and document-processing upload call sites
- `frontend/src/App.jsx`, `frontend/src/services/roles.js`, and dashboard navigation/pages.

**Backend/database tasks**

- Persist workflow definition version, run status, owner/organization, input reference, output reference, timestamps, retry count, and safe failure details.
- Implement durable queue execution, idempotency keys, timeout/retry/cancel behavior and explicit run state transitions.
- Keep current business model as authoritative; execution records must reference domain records rather than duplicating agent feature implementations.
- Add knowledge document registry, source/version/status, scoped ingestion, replace/delete/re-index, and indexing error states. Keep tenant and agent filters mandatory.

**Tests and acceptance criteria**

- API-created run can be queried after worker restart and cannot execute twice for the same idempotency key.
- Run errors are observable and redacted; retry/cancel and ownership transitions are tested.
- Knowledge documents can be listed, replaced, deleted, re-indexed and retrieved only by permitted organization/agent.
- Existing four agent acceptance suites still pass without regression.

**Dependencies:** Phase 1 passed; Phase 2 organization/audit baseline.

### Phase 4 — Agent Builder, Visual Workflow Builder, Tool Integrations and Approvals

**Goal:** Deliver user-configurable automation only on top of the tested execution and security foundations.

**Proposed files to create**

- Backend: `backend/apps/agents/` (app config, versioned models, serializers, permissions, services, views, URLs, tests, and migrations).
- Backend: `backend/apps/integrations/` (connector definitions, credential references, scopes, execution adapters, views, tests, and migrations).
- Backend: `backend/apps/approvals/` (approval models, policy/service layer, serializers, permissions, endpoints, tests, and migrations).
- Frontend: `frontend/src/pages/AgentBuilderPage.jsx`, `WorkflowBuilderPage.jsx`, `ApprovalCenterPage.jsx`; corresponding service modules and reusable graph/editor components.

**Proposed files to modify**

- `backend/config/settings.py`, `backend/config/urls.py`
- `backend/apps/workflows/` runtime/definition service and permission policy
- `backend/apps/audit/` event creation hooks
- `frontend/src/App.jsx`, `frontend/src/services/roles.js`, `frontend/src/layouts/DashboardLayout.jsx`, `frontend/src/pages/AgentsPage.jsx`, and workspace navigation.

**Backend/database tasks**

- Add versioned/publishable agent and workflow definitions; validate schema, nodes, edges, allowed operations, cycles and secret references server-side.
- Provide sandboxed, allowlisted tool execution with tenant-scoped credentials, least privilege, timeouts, audit events and safe retries.
- Add approval requests, approver policy, decision history, comments, escalation/expiry, and execution pause/resume at approval boundaries.
- Keep all external write actions disabled unless an authorized user explicitly enables the connector and required approval policy.

**Tests and acceptance criteria**

- Invalid definitions cannot be published or executed; edits create a new version and do not mutate a running version.
- Unauthorized tool scopes, cross-tenant credentials, prompt-injected content and disallowed actions are denied.
- External write operations are not invoked before required human approval; approval/rejection and resumed execution are auditable.
- Frontend builder, validation errors, draft/publish lifecycle, permission denial and approval queue pass UI/API integration tests.

**Dependencies:** Phase 1 passed; Phases 2 and 3; connector-specific business approvals.

### Phase 5 — Scheduler, Monitoring and Analytics

**Goal:** Complete operational visibility and scheduled execution.

**Proposed files to create**

- Backend scheduler app/services and migration under `backend/apps/scheduler/`
- Backend monitoring/analytics APIs and tests under agreed `backend/apps/monitoring/` or workflow service modules
- Frontend `SchedulerPage.jsx`, `ExecutionMonitoringPage.jsx`, `AnalyticsPage.jsx` and associated API services/components.

**Proposed files to modify**

- `backend/config/settings.py`, `backend/config/urls.py`
- `backend/apps/workflows/`, `backend/apps/audit/`, and worker configuration
- `frontend/src/App.jsx`, `frontend/src/services/roles.js`, `frontend/src/layouts/DashboardLayout.jsx`, `frontend/src/pages/WorkspacePage.jsx`, and `WorkspaceSectionPage.jsx`.

**Backend/database tasks**

- Persist schedule definitions, timezone, due/last/next run, overlap policy, pause state, actor and tenant.
- Emit metrics from durable run and audit events. Enforce access control for filters and aggregates.
- Add monitoring for queue health, failed/stale runs, provider errors, retries, and connector health.

**Tests and acceptance criteria**

- Schedules handle daylight/time-zone changes, missed runs, overlaps, pauses and duplicate delivery deterministically.
- Dashboards aggregate persisted events and match API responses for defined date ranges and tenant/role scope.
- Alerts and monitoring do not disclose secrets or sensitive document/prompt content.

**Dependencies:** Phases 2–4; operational metric and scheduling decisions.

### Cross-phase release criteria

Do not call the platform production-ready until:

1. The tracked private-file issue is resolved and prevention is verified.
2. All four existing agents pass the backend integration gate.
3. Organization isolation is tested for database, APIs, files and RAG.
4. Workflow execution, tools, approvals and audit events have documented security boundaries.
5. Backend and frontend automated tests pass in supported environments, with external-provider tests clearly separated.
6. Deployment, secret rotation, data retention, backup/recovery, monitoring and incident procedures are documented and exercised.

## 6. Open decisions needed before implementation

1. Supply or confirm the authoritative AgentFlow presentation and team development guide; otherwise confirm that the checklist in the request is the complete requirement.
2. Define organization creation, membership/invitation, admin scope, and how existing records map to organizations.
3. Confirm intended Email Intelligence access: frontend currently exposes it to `ADMIN` and `EMPLOYEE`; README describes it as Admin-only.
4. Select production database, private object storage, execution queue/worker and scheduler deployment model.
5. Define approved external systems and actions for email, HR/ATS, finance/ERP and ITSM; no external write action should be inferred from the current prototype.
6. Define document retention, deletion, audit retention, and regulated-data requirements.
7. Arrange compliant Windows test execution or another approved test environment; do not weaken Windows Application Control.

