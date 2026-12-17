# ProjectAI Backend Environment Fix Report

**Date:** 2026-12-17
**Project root:** repository root
**Backend:** `backend\`
**Requested environment:** Windows, Python 3.14.6, `backend\.venv\`

> Historical snapshot of the initial environment diagnosis, before the
> subsequent lazy-import startup changes. See
> `DJANGO_STARTUP_FIX_REPORT.md` and `FINAL_PROJECT_VERIFICATION_REPORT.md` for
> later startup and test results.

## Executive result

The NumPy shadowing problem is fixed with the user's confirmation: the file
`<Python 3.14 base install>\numpy.py` was renamed to
`numpy_local_test.py`. The project's virtual-environment NumPy import now
resolves correctly and the required array check passes.

The backend is **still blocked and not fully verified**. Windows Application
Control blocks loading the installed `xxhash._xxhash` extension; a direct probe
also confirms that it blocks `pybase64._pybase64`. Django reaches the
`xxhash` import during URL configuration, so its system check, migration
commands, test runner, and development server all stop before they can verify
their intended work. No policy bypass, dependency replacement, database change,
or security-setting change was attempted.

## 1. Original root causes

### A. NumPy name shadowing — fixed

- The active venv interpreter is
  `backend\.venv\Scripts\python.exe`, Python 3.14.6, 64-bit.
- Its `sys.path` includes the Python 3.14 base installation directory.
- `importlib.util.find_spec("numpy")` resolved to
  `<Python 3.14 base install>\numpy.py`, not the
  installed NumPy package. A matching
  `Python314\__pycache__\numpy.cpython-314.pyc` was present.
- The project itself has no `numpy.py` or top-level `numpy` package. The venv
  does contain NumPy 2.5.5 under
  `backend\.venv\Lib\site-packages\numpy`.
- With the user's confirmation, the conflicting file was renamed to
  `<Python 3.14 base install>\numpy_local_test.py`.
  No file was deleted. The cache file was left untouched.
- The exact venv check now prints the package path under
  `backend\.venv\Lib\site-packages\numpy` and returns `[1 2 3]`.

### B. Windows Application Control blocks compiled extensions — unresolved

- Importing `xxhash` fails while loading
  `backend\.venv\Lib\site-packages\xxhash\_xxhash.cp314-win_amd64.pyd` with:
  `ImportError: DLL load failed while importing _xxhash: An Application Control policy has blocked this file.`
- Importing `pybase64._pybase64` directly fails while loading
  `backend\.venv\Lib\site-packages\pybase64\_pybase64.cp314-win_amd64.pyd`
  with the same Application Control denial. The package-level `import pybase64`
  succeeds, but its compiled extension does not.
- The observed Django import chain is:
  `config.urls` → `apps.email_intelligence.urls` → email views →
  `ai_services.vector_store` → ChromaDB / LangChain Google integration →
  LangChain/LangSmith → `xxhash`.
- A diagnostic-only process that excluded the NumPy-shadowing base path got
  past NumPy and then failed at the blocked `_xxhash` extension. This was an
  import diagnosis, not a persistent workaround or a security-policy bypass.
- Resolution requires an administrator-approved policy decision for the
  installed, signed native dependency files or an administrator-provided
  environment/artifact set that complies with the machine's policy. Do not
  rename, replace, patch, or manually copy the blocked binaries.

### C. VS Code/Pylance interpreter mismatch — unresolved

- Explicit terminal commands using `backend\.venv\Scripts\python.exe` use the
  project venv.
- Pylance reported that its current interpreter was
  `<Python 3.14 base install>\python.exe`, not the
  project venv. An interpreter-update request was made for the venv, but
  subsequent environment and code-snippet queries still reported the global
  interpreter.
- No `.vscode\settings.json` was present and no workspace settings file was
  changed. Select `backend\.venv\Scripts\python.exe` in VS Code's Python
  interpreter selector and verify the selected path afterwards. This IDE
  mismatch is separate from the native DLL policy block.

## 2. Files and environment inspected

### Project files

- Enumerated the tracked backend tree and inspected `backend\requirements.txt`,
  `backend\.venv\pyvenv.cfg`, `backend\manage.py`, `backend\config\settings.py`,
  and `backend\config\urls.py`.
- Inspected startup imports relevant to the failure:
  `backend\apps\email_intelligence\urls.py`,
  `backend\apps\email_intelligence\views.py`,
  `backend\ai_services\vector_store.py`, and
  `backend\ai_services\embeddings.py`.
- Inspected the tracked backend app, API, agent workflow, migration, and test
  inventory to ensure no project-level NumPy-name conflict was missed.
- Searched the ProjectAI workspace for `numpy.py`, `numpy` package directories,
  and NumPy bytecode cache paths; no project-level collision was found.
- Confirmed `backend\.env` exists but did **not** read or print its contents.
- Confirmed the repository's existing untracked
  `PROJECTAI_FEATURE_GAP_REPORT.md` was left untouched.

### Runtime and installed packages

- Venv configuration: `backend\.venv\pyvenv.cfg` points to the global
  CPython 3.14 installation and has system-site-packages disabled.
- Venv pip: 26.1.2.
- Venv Python: 3.14.6, 64-bit Windows.
- Installed direct requirements match the pinned versions in
  `backend\requirements.txt`, including Django 6.1.4, DRF 3.18.3, ChromaDB
  1.5.9, LangChain 1.5.3, LangGraph 1.3.0, and LangChain Google GenAI 4.6.0.
- Inspected installed package metadata (`Requires-Python`) for the declared
  packages and the relevant native dependencies. The declared Python minimums
  range from 3.9 through 3.12; none of the inspected packages declares a
  maximum below Python 3.14. The installed native wheels are specifically
  tagged `cp314-win_amd64`.
- This metadata does not prove the full stack works on this machine: native
  loading is blocked by policy. It does mean the available evidence does not
  point to Python 3.14 being excluded by the installed package metadata.

## 3. Files modified and why

| Path | Change | Reason |
|---|---|---|
| `<Python 3.14 base install>\numpy.py` → `numpy_local_test.py` | Reversible rename; performed only after the user confirmed. | Prevents this user-level file from shadowing the actual NumPy package for Python processes whose `sys.path` includes the base installation directory. |
| `PROJECTAI\BACKEND_ENVIRONMENT_FIX_REPORT.md` | Created this report. | Records verified diagnostics, actions, command results, blockers, and run instructions. |

No application source, frontend source, Django settings, database settings,
migrations, dependency manifests, installed packages, security policies, or
private document contents were modified. The existing
`PROJECTAI_FEATURE_GAP_REPORT.md` was preserved.

## 4. Python and dependency compatibility

### Compatibility evidence

- `backend\.venv\pyvenv.cfg` uses base interpreter
  `<Python 3.14 base install>\python.exe` and reports
  Python 3.14.6.
- The installed package metadata allows Python 3.14 for the inspected direct
  requirements and for NumPy, `xxhash`, and `pybase64`; the installed native
  binaries are CPython 3.14 Windows x64 builds.
- The venv has all pinned direct requirements installed.
- `python -m pip check` reports **No broken requirements found**.

### Conclusion and recommendation

There is no evidence-based reason to upgrade or downgrade every dependency.
The NumPy issue was a file-name collision, not a missing or incorrectly
installed NumPy distribution. The remaining observed startup failure is an
Application Control denial, not a `pip check` dependency conflict.

Keep Python 3.14 if the administrator-approved policy and runtime support it.
If the administrator requires a different Python baseline, CPython 3.13 x64
is a candidate because the inspected package metadata does not exclude it, but
that environment must be provisioned and approved by the administrator and
validated with the pinned requirements. A version change must not be used to
evade Application Control.

## 5. Commands executed and actual results

All commands below used the explicit project venv interpreter unless stated
otherwise.

| Command / probe | Result |
|---|---|
| `python -c "import numpy; print(numpy.__file__); print(numpy.array([1,2,3]))"` before the rename | **FAIL** — imported the global `Python314\numpy.py`; circular-import `AttributeError`. |
| Same NumPy command after the confirmed rename | **PASS** — imported from `backend\.venv\Lib\site-packages\numpy\__init__.py`; output `[1 2 3]`. |
| Diagnostic-only NumPy import after excluding the base-prefix path from that process | **PASS** — independently confirmed the actual venv NumPy package. No persistent `sys.path` workaround was installed. |
| `.venv\Scripts\python.exe -m pip --version` | **PASS** — pip 26.1.2 in the venv, Python 3.14. |
| `.venv\Scripts\python.exe -m pip check` | **PASS** — `No broken requirements found.` |
| Direct `import xxhash` | **BLOCKED** — Windows Application Control denied `_xxhash.cp314-win_amd64.pyd`. |
| Direct `import pybase64._pybase64` | **BLOCKED** — Windows Application Control denied `_pybase64.cp314-win_amd64.pyd`. |
| `python manage.py check` before NumPy rename | **FAIL** — NumPy shadow-file error. |
| `python manage.py check` after NumPy rename | **BLOCKED** — startup import reaches `xxhash`; Application Control denies its native extension. Exit code 1. |
| `python manage.py makemigrations --check --dry-run` after NumPy rename | **BLOCKED** — same startup import error, before migration-drift analysis. Exit code 1. |
| `python manage.py migrate --check` after NumPy rename | **BLOCKED** — same startup import error, before migration-state verification. Exit code 1. No migration was applied. |
| `python manage.py test` after NumPy rename | **BLOCKED** — same startup import error, before test discovery/execution. No test pass is claimed. |
| `python manage.py runserver 127.0.0.1:8000 --noreload` after NumPy rename | **BLOCKED** — same startup import error. Exit code 1; no listener was left on port 8000. |
| User-provided `py manage.py runserver` output | **BLOCKED** — autoreloader reports “Watching for file changes” and then the `django-main-thread` raises the same `_xxhash` Application Control error. The pasted output does not show “Starting development server” or a listening URL, so it is not evidence that the server started. |
| `npm run build` (previously run during the repository audit) | **PASS** — frontend build only; it does not verify Django/API behavior. |

The backend test result, migration consistency, migration state, API behavior,
and live Gemini/Chroma behavior remain **unverified**. No API endpoint could
be queried because the Django server did not start.

## 6. Remaining errors and security restrictions

1. **Administrator action required:** Windows Application Control denies
   `xxhash._xxhash` and `pybase64._pybase64`. Ask the endpoint-security
   administrator to review the exact installed package files/signatures and
   provide an approved resolution. Do not weaken or bypass the policy.
2. **VS Code interpreter:** the effective Pylance interpreter still reported
   the global Python installation after an update request. Select the backend
   venv in VS Code and re-check the interpreter path.
3. **Database state:** `migrate --check` could not reach Django's migration
   check. No database or migration files were changed.
4. **API/server:** server startup failed before binding, so endpoint smoke
   tests were not run.
5. **NumPy cache:** the old `__pycache__\numpy.cpython-314.pyc` was not
   deleted. The venv import now resolves correctly without changing it.
6. **Secrets/private documents:** `.env` values and private documents were
   not read or included in this report.

## 7. Exact commands to run the backend

From PowerShell, after the administrator-approved native-extension resolution
and after confirming VS Code uses the venv:

```powershell
Set-Location .\backend
.\.venv\Scripts\Activate.ps1
python -c "import numpy; print(numpy.__file__); print(numpy.array([1,2,3]))"
python -m pip check
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --check
python manage.py test
python manage.py runserver 127.0.0.1:8000
```

Do not treat the backend as ready until the checks and test suite complete
successfully. `migrate --check` only checks migration status; it does not apply
migrations. Do not run a migration or change the configured database unless
the project owner has reviewed the target database and pending migrations.

After the server starts, a minimal unauthenticated API check can be made from a
second PowerShell window; the profile endpoint should return HTTP 401 without a
token:

```powershell
Invoke-WebRequest -Uri http://127.0.0.1:8000/api/accounts/profile/ -Method Get
```

The expected 401 is a successful server/API response for this unauthenticated
probe. It has **not** been run because the server is currently blocked.

## 8. Verification status

**Backend fully verified: NO.**

**Verified:** NumPy shadow-file diagnosis and reversible rename; NumPy imports
from the venv and creates the requested array; pip dependency consistency.

**Blocked/unverified:** Django system check, migration checks, backend tests,
development server, API endpoints, database state, and external AI/vector
integrations. Administrator-approved Windows Application Control resolution
is required before those checks can proceed.

