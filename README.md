# Multi-Agent AI Business Automation Platform

## Project outline

This repository contains a business automation platform with a Django
backend and a React frontend. Each business agent has its own directory so its
workflows and domain-specific behavior can evolve independently. Shared AI
capabilities belong in `backend/ai_services/` and can be reused by any agent
without coupling the agents to one another.

The Django project is in `backend/`, with email-based JWT authentication and
four agent APIs/workflows: Email Intelligence, HR Screening, Finance Invoice
Processing, and IT Helpdesk. The React application has pages and API clients
for all four. This describes implemented code, not a claim that live Gemini or
document-processing integrations have been verified in every environment.
SQLite is the default database; settings also include optional MySQL
configuration.

## Backend setup

Use Python 3.12 or newer supported by the pinned packages and Node.js compatible
with Vite 8; this audit used Python 3.14.6 and Node.js 24.18.0. From the
repository root, create a fresh virtual environment and install the pinned
direct dependencies. Use the environment's Python executable explicitly so
another globally installed Python cannot be selected accidentally:

```powershell
py -m venv .\backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
Copy-Item .\backend\.env.example .\backend\.env
```

Set a private random `DJANGO_SECRET_KEY` in `backend/.env`. Set
`GEMINI_API_KEY` to enable live AI requests; it is not needed for Django
startup. Never commit the local `.env`, private resumes/invoices, database, or
generated vector-store files. Apply migrations and check the backend:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

The development server serves HTTP, not HTTPS. If Windows Application Control
blocks a native dependency, ask the administrator for an approved runtime;
do not disable or work around the organization's security policy. MySQL
settings are optional and are not exercised by the default SQLite setup.

## Gemini integration

The reusable Gemini text client is in `backend/ai_services/gemini_client.py`.
Configure `GEMINI_API_KEY` and optionally `GEMINI_MODEL` in the local
`backend/.env`; the default model is `gemini-3.8-flash` and must be available to
the configured Google API account. The key must remain server-side and must
never be included in logs, API responses, or frontend configuration.

Use `python manage.py test_gemini` from `backend/` to verify the configured
connection with a minimal prompt. This command makes a live request only when
`GEMINI_API_KEY` is configured.

## Shared RAG infrastructure

Retrieval-Augmented Generation (RAG) first searches trusted, ingested documents
for passages relevant to a question, then provides those passages as context to
the language model. This grounds answers in the available documents rather than
asking the model to rely only on its general knowledge.

Document text is extracted from plain UTF-8 text files or PDFs, then split into
overlapping chunks while retaining document name, source, page number (for
PDFs), and supplied metadata. OCR is not currently supported. The shared
document utilities enforce a 10 MiB size limit and accept only `.txt` and `.pdf`
uploads.

Gemini embeddings convert each chunk and query into vectors that capture
semantic meaning. ChromaDB stores the vectors, text, and metadata persistently
under `backend/vector_store/` by default; similarity search returns the closest
chunks and supports metadata filters such as `agent_type` and `source`.
Re-ingesting a document with the same source and name updates its chunks rather
than creating another copy. Data is kept outside the frontend and the local
vector-store directory is ignored by Git.

Retrieved passages are filtered using Chroma's cosine distance: smaller
distances mean closer matches. `RAG_MAX_COSINE_DISTANCE` sets the largest
accepted distance (0 to 2) and defaults to `0.35`. Treat this as a starting
value, not a deployment guarantee; corpus-specific scores are not part of this
repository. Tune the value in `backend/.env` against your own
representative documents and queries. If no passages meet the cutoff, the
agent receives no policy context and is expected to state that the available
documents did not contain relevant information.

Set `GEMINI_API_KEY` and, if needed, `GEMINI_EMBEDDING_MODEL` in
`backend/.env`. The embedding model defaults to Google's
`gemini-embedding-001`; this setting is separate from `GEMINI_MODEL` and does
not alter the existing Gemini chat model. `CHROMA_PERSIST_DIRECTORY` can
override the local database location. RAG uses the shared LangChain Gemini chat
model and instructs it to use retrieved passages only and report when they do
not contain enough information.

Run checks, migrations, tests, and dependency consistency checks from
`backend/` using the project environment:

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test
.\.venv\Scripts\python.exe -m pip check
```

Automated AI workflow tests use mocked provider responses and do not establish
that a live Gemini integration works. Environment policy or native dependency
load failures must be resolved by an administrator-approved runtime before the
full suite can be considered verified.

## Authentication API

The backend uses a custom email-based user model with role assignments and
JWT authentication. New registrations are assigned the `EMPLOYEE` role;
privileged roles must be assigned through a trusted administrative process.
Authentication endpoints are mounted under `/api/accounts/`:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/register/` | Register an employee account. |
| POST | `/login/` | Obtain access and refresh tokens using email and password. |
| POST | `/token/refresh/` | Rotate a refresh token and issue a new access token. |
| POST | `/logout/` | Blacklist the authenticated user's refresh token. |
| GET, PATCH | `/profile/` | Read or update the authenticated user's profile. |

The custom user model is covered by the committed initial migrations. A fresh
clone must apply migrations with `manage.py migrate`; local database contents
are not part of the repository. For future model changes, create and apply
migrations with `manage.py makemigrations` and `manage.py migrate`.

## Email Intelligence API foundation

The backend email-record API is mounted at `/api/email-agent/`. Authenticated
users can submit email content; non-admin users can only list and retrieve
records they submitted, while users with the `ADMIN` role can access all
records. The list response omits message bodies; the detail response includes
the body and action history. Submission requires `sender_email`, `subject`, and
`body`; `received_at` defaults to the current time. Category and processing
status are initialized to `GENERAL` and `PENDING` and are not client-editable.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/emails/` | Submit an email record. |
| GET | `/emails/` | List accessible email records. |
| GET | `/emails/<id>/` | Retrieve an accessible record and its action history. |
| POST | `/emails/<id>/process/` | Classify, extract information, retrieve email-scoped policy context, and save a response draft. |

Email agent API and data models live in `backend/apps/email_intelligence/`.
LangGraph logic is separate under `backend/agents/email_agent/`. Processing
validates and stores structured classification details and extracted values,
uses the shared RAG service with `agent_type=email` metadata filtering, and
saves a draft plus a `DRAFT_CREATED` action. Missing policy context is called
out in the draft; failed processing sets the email status to `FAILED`. The
workflow does not connect to Gmail or send email automatically. Automated tests
mock model and policy retrieval responses and make no live AI calls.

## Frontend setup

The React application uses Vite and JavaScript. From the repository root, install the exact versions recorded in the lockfile:

```powershell
Set-Location .\frontend
npm ci
npm test
npm run build
npm run dev
```

Vite runs on port `5173`. Set `VITE_API_BASE_URL` in a local `.env.local` file
to configure the Django accounts API endpoint; `src/services/api.js` provides
the default `http://127.0.0.1:8000/api/accounts` base URL.

The login and registration pages use Axios and the backend authentication
routes. Access and refresh tokens are kept in `sessionStorage` and are cleared
when the browser session ends; passwords are never persisted.
Expired access tokens are refreshed automatically, and failed refreshes clear
the local session. Production deployments should prefer secure, HttpOnly cookies for token
storage. After login, users reach a role-aware dashboard. Agent visibility and
protected agent routes follow the role matrix in
`frontend/src/services/roles.js`; the backend independently enforces
authorization.

The dashboard derives its agent list and available-agent count from the
authenticated role. Current visibility is: Employee = Email Intelligence and
IT Helpdesk; HR = HR Screening and IT Helpdesk; Finance = Finance Invoice
Processing and IT Helpdesk; Admin = Email Intelligence, Finance Invoice
Processing, and IT Helpdesk; IT = IT Helpdesk. HR Screening is restricted to
the HR role; permissions are not expanded merely to display an agent.

## Folder purposes

### Backend

| Folder | Purpose |
| --- | --- |
| `backend/config/` | Django project configuration, including settings, root URL configuration, and ASGI/WSGI entry points. |
| `backend/apps/` | Shared Django application modules and common domain functionality. |
| `backend/agents/email_agent/` | Independent email automation agent. |
| `backend/agents/hr_agent/` | Independent human-resources agent. |
| `backend/agents/finance_agent/` | Independent finance agent. |
| `backend/agents/it_helpdesk_agent/` | Independent IT helpdesk agent. |
| `backend/ai_services/` | Reusable AI integrations and capabilities shared by agents. |
| `backend/document_processing/` | Document ingestion, extraction, and processing components. |
| `backend/utils/` | Backend-wide utilities that are not specific to one agent or service. |

### Frontend

| Folder | Purpose |
| --- | --- |
| `frontend/src/components/` | Reusable UI components. |
| `frontend/src/pages/` | Page-level views and route screens. |
| `frontend/src/layouts/` | Shared page and application layouts. |
| `frontend/src/services/` | Frontend API clients and other external-service integrations. |
| `frontend/src/context/` | Shared frontend state and context providers. |
| `frontend/src/assets/` | Images, icons, and other static assets. |
| `frontend/src/styles/` | Global styles, theme definitions, and shared styling resources. |

### Root

| Folder or file | Purpose |
| --- | --- |
| `docs/` | Project documentation, architecture notes, and operational guidance. |
| `.gitignore` | Excludes generated files, local environments, and machine-specific settings from Git. |

## Current structure

```text
MultiAgentAI/
├── backend/
│   ├── config/
│   ├── apps/
│   ├── agents/
│   │   ├── email_agent/
│   │   ├── hr_agent/
│   │   ├── finance_agent/
│   │   └── it_helpdesk_agent/
│   ├── ai_services/
│   ├── document_processing/
│   └── utils/
├── frontend/
│   └── src/
│       ├── components/
│       ├── pages/
│       ├── layouts/
│       ├── services/
│       ├── context/
│       ├── assets/
│       └── styles/
├── docs/
├── .gitignore
└── README.md
```
