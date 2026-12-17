# Django Startup Fix Report

## Summary

Django now loads its URL configuration and starts without importing the AI workflows or vector store during view-module import. Django startup and ordinary route/authentication behavior were verified. AI execution was **not** verified: Windows Application Control still blocks the `xxhash` native extension, and the full test suite cannot collect five AI-related test modules while that restriction remains.

## Root cause and import chain

The reported startup failure was caused by eager imports from Django view modules. Loading `config/urls.py` included the four agent URL modules, which imported their views; those views imported workflows and/or the shared vector store before any AI request was made.

The reported dependency chain was:

`config/urls.py` → `apps.email_intelligence.urls` → `apps.email_intelligence.views` → `ai_services.vector_store` → `ai_services.embeddings` → `langchain_google_genai` → `langchain_core` → `langsmith` → `xxhash`

Windows Application Control blocked `xxhash._xxhash`. The prior environment investigation also found `pybase64._pybase64` blocked. Neither policy was bypassed, and no dependency or security setting was changed.

## Changes made

- `backend/apps/email_intelligence/views.py` — defer email workflow and vector-store imports until their relevant API operations; return a structured 503 when an AI dependency cannot be imported.
- `backend/apps/hr_screening/views.py` — defer resume workflow import until candidate analysis is requested; return the structured 503 on import failure.
- `backend/apps/finance/views.py` — defer invoice workflow import until extraction is requested; mark a claimed extraction failed and release its processing token if the workflow cannot be imported.
- `backend/apps/it_helpdesk/views.py` — defer helpdesk workflow and vector-store imports until the relevant analysis or knowledge-base request.
- `backend/agents/it_helpdesk_agent/workflow.py` — defer vector-store import until retrieval is requested.
- `backend/agents/it_helpdesk_agent/constants.py` — hold the lightweight agent-type constant so views do not import the workflow merely to access it.
- `backend/ai_services/api_errors.py` — provide a shared safe error response and log only the service name and exception type.
- `backend/config/tests.py` — cover fresh-process route loading, authenticated non-AI requests, and dependency-import failures for all four agents.

The service-unavailable response is HTTP 503:

```json
{
  "code": "AI_DEPENDENCY_UNAVAILABLE",
  "detail": "AI processing is unavailable in this environment. Contact an administrator."
}
```

Internal exception text and tracebacks are not returned to clients. No migrations, frontend files, dependency versions, database configuration, or security settings were changed.

## Commands executed and results

| Command/check | Result |
|---|---|
| `.venv\Scripts\python.exe manage.py check` | Passed; no system-check issues. |
| `.venv\Scripts\python.exe manage.py test config.tests` | Passed: 6 tests, including route import checks, ordinary authenticated requests, and simulated AI dependency failures. |
| `.venv\Scripts\python.exe manage.py test apps.accounts.tests` | Passed: 14 tests, including login/token, profile, and role-permission tests. |
| `.venv\Scripts\python.exe manage.py test` | **Blocked:** 25 tests discovered; 5 test modules failed to import because the `xxhash` native extension was blocked by Application Control. Affected modules: `ai_services.tests`, `apps.email_intelligence.tests`, `apps.finance.tests`, `apps.hr_screening.tests`, and `apps.it_helpdesk.tests`. |
| `.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --noreload` | Started successfully and listened on port 8000. Stopped after the live checks. |
| Live unauthenticated GETs to `/api/accounts/profile/`, `/api/email-agent/emails/`, `/api/hr-screening/jobs/`, `/api/finance/invoices/`, `/api/it-helpdesk/tickets/` | All returned HTTP 401, confirming the routes responded and enforced authentication. |
| Fresh-process resolution of eight agent list/process/analysis routes | Passed without loading `chromadb`, `google.genai`, `langchain_google_genai`, `langgraph`, `langsmith`, or `xxhash`. |
| Simulated `ImportError` tests on email processing, HR analysis, invoice extraction, and helpdesk analysis | All returned the expected safe HTTP 503 response. These simulate the dependency failure; they are not successful AI execution tests. |
| `.venv\Scripts\python.exe -m py_compile` on changed Python files | Passed. |
| `git diff --check` | Passed. |
| `pip show django-extensions` | Package not installed; `show_urls` was skipped. |
| Interpreter check | Python 3.14.6; `sys.executable` and `sys.prefix` point to `backend\.venv`; NumPy imports from `backend\.venv\Lib\site-packages\numpy`. |

## Verification boundaries

- **Verified:** Django system checks, URL configuration loading, development-server startup, protected route responses, focused account tests, non-AI profile/email-list requests in tests, and the API response shape when workflow imports raise `ImportError`.
- **Not verified:** Successful Gemini/LangChain/ChromaDB/embedding execution, authenticated live AI requests under the actual blocked environment, or the complete test suite.
- An HTTP 401 from live agent list endpoints is expected without credentials; it confirms routing and authentication behavior, not successful agent processing.

## Administrator-approved steps required

Ask the Windows/Application Control administrator to review the specific blocked dependency artifacts in the approved backend environment and decide whether to authorize a trusted, compatible `xxhash` (and, where required, `pybase64`) build under the organization's policy. Alternatively, use an administrator-approved Python/runtime and dependency environment compatible with the project's pinned requirements. Re-run the complete test suite and exercise each AI workflow only after that approval and environment setup.

Do not disable Application Control, rename or copy blocked binaries, substitute a fake implementation, or weaken security settings.

## Run command

From the repository's `backend\` directory:

```powershell
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

The server can start in the verified environment, but AI operations remain unavailable until the administrator-approved dependency issue is resolved.
