# CareerPilot

AI-powered job discovery, resume intelligence, and career management platform.

> **Status: Phase 3 (resume intelligence) implemented.** Users can register, sign in,
> upload a PDF or DOCX resume, have it parsed and turned into a structured candidate
> profile by a configurable LLM, and review and correct that profile. Job ingestion,
> matching, ATS analysis, tailoring, and the application tracker are planned for later
> phases.

## Repository layout

```
CareerPilot-POC/
├── frontend/              Next.js 16 (App Router) + TypeScript + Tailwind 4
│   ├── app/(auth)/        /login, /register
│   ├── app/(app)/         /dashboard, /resumes, /candidate-profile, /profile (signed-in area)
│   ├── components/        UI primitives, auth forms, app shell, resumes, candidate profile
│   ├── lib/               API client, auth/resume/profile APIs, validation
│   ├── types/             Shared TypeScript types
│   └── proxy.ts           Redirects signed-out visitors away from private pages
├── backend/               FastAPI API, Celery worker, Alembic migrations
│   ├── app/
│   │   ├── main.py        Application factory and ASGI entry point
│   │   ├── api/           Versioned routers (/api/v1), dependencies, cookies, upload-size middleware
│   │   ├── core/          Settings, database session, logging, security
│   │   ├── models/        SQLAlchemy ORM models
│   │   ├── schemas/       Pydantic request/response schemas
│   │   ├── services/      Business logic
│   │   ├── repositories/  Database access
│   │   ├── agents/        LangGraph workflows (later phases)
│   │   ├── rag/           Embeddings, vector search, ranking (later phases)
│   │   ├── parsers/       File validation, PDF (PyMuPDF) and DOCX (python-docx) text extraction
│   │   ├── llm/           LLM provider adapters (OpenAI-compatible, Ollama)
│   │   ├── storage/       Private file storage (local filesystem backend)
│   │   ├── workers/       Celery app and background tasks
│   │   └── tests/         Pytest suite
│   ├── alembic/           Database migrations
│   ├── requirements.txt
│   └── requirements-dev.txt
├── infrastructure/docker/ Dockerfiles
├── docker-compose.yml     db (pgvector), redis, backend, worker
├── .env.example           Configuration template (placeholders only)
└── README.md
```

## Prerequisites

- Python 3.12 (the Docker image also uses 3.12)
- Node.js 20+ (for the frontend)
- Docker Desktop (for PostgreSQL with pgvector and Redis)

## Configuration

```powershell
Copy-Item .env.example .env
```

Edit `.env`:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | SQLAlchemy URL. Local runs use `localhost:5432`. |
| `POSTGRES_*` | Credentials used to create the Docker PostgreSQL container. |
| `REDIS_URL` | Celery broker and result backend. |
| `JWT_SECRET_KEY` | Signs access tokens and CSRF tokens. **Must be at least 32 characters.** Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Changing it signs everyone out. |
| `JWT_ALGORITHM` | `HS256` (default), `HS384`, or `HS512`. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Session lifetime, 5 to 10080 minutes. Default 60. |
| `COOKIE_SECURE` | `true` sends auth cookies over HTTPS only. Use `false` only for local plain-HTTP development. **Must be `true` when deployed.** |
| `COOKIE_SAMESITE` | `lax` (default) or `strict`. |
| `CORS_ORIGINS` | Comma-separated origins allowed to call the API directly. |
| `RESUME_STORAGE_DIR` | Private folder for uploaded resumes. Default `backend/storage/resumes` (git-ignored). Never point it inside `frontend/` or any publicly served folder. |
| `RESUME_MAX_UPLOAD_BYTES` | Largest accepted file. Default 5242880 (5 MiB). |
| `RESUME_MAX_PAGES` | Largest accepted PDF page count. Default 20. |
| `RESUME_MAX_PENDING_PER_USER` | Uploads one user may have waiting or processing at once. Default 3. |
| `RESUME_MAX_PER_USER` | Resumes one user may keep. Default 50. |
| `RESUME_PROCESSING_MODE` | `celery` (default; needs Redis and a worker) or `inline` (runs in the API process after the response; for local development without Redis). |
| `RESUME_TASK_TIME_LIMIT_SECONDS` | Hard time limit for processing one resume. Default 300. |
| `LLM_PROVIDER` | `disabled` (default), `openai_compatible`, or `ollama`. |
| `LLM_BASE_URL` | Provider base URL, e.g. `https://api.openai.com/v1` or `http://localhost:11434`. Required unless disabled (Ollama defaults to localhost). |
| `LLM_MODEL` | Model name. Required unless disabled. |
| `LLM_API_KEY` | Provider key. Server-side only; never sent to the browser or logged. Ollama needs none. |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_ATTEMPTS`, `LLM_MAX_INPUT_CHARS` | Per-call timeout (60), attempts including retries (3), and resume text sent to the model (24000 characters). |
| `LLM_JSON_MODE` | OpenAI-compatible only: `json_object` (default), `json_schema`, or `none` if the server supports neither. |

The frontend reads one optional variable, `BACKEND_URL` (default `http://localhost:8000`), from `frontend/.env.local`.

`.env` and `.env.local` are git-ignored. Never commit real keys.

## Run the backend locally (without Docker)

Start the database and Redis first (see [Run the full stack](#run-the-full-stack-with-docker-compose)), or skip them and use the `/api/v1/health` endpoint, which does not need a database.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Open <http://localhost:8000/docs> for the interactive API documentation.

## Run the frontend locally

The backend must be running on port 8000 with its migrations applied.

```powershell
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. To register and sign in:

1. Choose **Create an account** and enter your name, email, and a password (10 to 128 characters, with at least one letter and one number).
2. You are signed in and taken to `/dashboard`.
3. Use **Resumes** to upload a PDF or DOCX resume (drag and drop or browse). The page shows upload progress and processing status, and lets you retry, download, or delete a resume.
4. Use **Career profile** to review the extracted profile. Each field is labelled **AI-extracted**, **Edited by you**, or **Not found**. Your edits are kept when a resume is processed again; **Use AI value** brings back the extracted value.
5. Use **Account** to change your name or email. Changing your email asks for your current password.
6. **Sign out** ends the session on the server. Sign in again at `/login`.

## Run the Celery worker locally

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
celery -A app.workers.celery_app worker --loglevel=info --pool=solo
```

`--pool=solo` is needed on Windows; on Linux and macOS the default pool works. The worker
must use the same `.env` (database, `RESUME_STORAGE_DIR`, and `LLM_*` settings) as the API,
because it reads the uploaded file and calls the LLM.

Without Redis, set `RESUME_PROCESSING_MODE=inline` instead. The API then processes each
upload itself after sending the response. This is meant for local development only: work
in progress is lost if the API restarts, and long LLM calls share the API's thread pool.

If Celery mode is set but Redis is unreachable, the upload is still stored and the resume
is marked `failed` with `queue_unavailable`. Use **Retry** once the worker is running.

## Database migrations

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head                      # apply all migrations
alembic current                           # show the applied revision
alembic downgrade 0002_users_auth_sessions # undo Phase 3 (drops the three resume tables)
alembic downgrade 0001_enable_pgvector    # undo Phase 2 (drops users and auth_sessions)
alembic revision -m "describe change"     # create a new migration
```

| Revision | Change |
|---|---|
| `0001_enable_pgvector` | Enables the `vector` extension. Needs the `pgvector/pgvector` image, which the Compose file uses. |
| `0002_users_auth_sessions` | Creates `users` (unique lower-case email, Argon2id hash, `is_active`, timestamps) and `auth_sessions` (one row per login; cascades when a user is deleted). Fully reversible. |
| `0003_resume_intelligence` | Creates `resumes` (file metadata, private storage key, status, error code, extracted text), `resume_extractions` (one validated extraction per resume, JSON/JSONB, schema version, model, warnings) and `candidate_profiles` (one per user: AI data plus `user_overrides`). Rows cascade from `users`; an extraction can only reference a resume of the same user (composite foreign key). Fully reversible. Downgrading deletes the rows but not the stored files. |

## Run the full stack with Docker Compose

```powershell
docker compose up --build
```

| Service | URL / port |
|---|---|
| API | <http://localhost:8000/docs> |
| PostgreSQL + pgvector | `localhost:5432` |
| Redis | `localhost:6379` |

Apply migrations inside the backend container:

```powershell
docker compose exec backend alembic upgrade head
```

The API and worker share the named volume `resume_storage` at `/app/storage/resumes`, so the
worker can read files the API stored. To reach an Ollama server on the host from Compose,
set `LLM_BASE_URL=http://host.docker.internal:11434`.

> The Compose and Dockerfile changes for Phase 3 have not been run yet (Docker was not
> available when they were written). Treat them as untested.

## Tests

### Backend

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m pytest
```

The suite has three kinds of tests:

| Kind | Files | Needs |
|---|---|---|
| Unit | `test_config.py`, `test_security.py`, `test_workers.py`, `test_health.py`, `test_resume_parsing.py`, `test_llm_providers.py`, `test_ai_extraction.py`, `test_storage.py` | Nothing |
| API and pipeline | `test_auth_api.py`, `test_users_api.py`, `test_resume_api.py`, `test_profiles_api.py`, `test_resume_processing.py`, `test_migrations.py` (SQLite part) | Nothing by default. They run against **in-memory SQLite**. |
| PostgreSQL integration (`-m integration`) | `test_health.py`, `test_migrations.py` | A live PostgreSQL with pgvector |

No test calls a real LLM or needs Redis. LLM answers come from a fake provider
(`app/tests/fakes.py`); HTTP adapters are tested against a mocked transport; resumes are
processed inline; uploaded files go to a temporary folder. Test PDFs and DOCX files are
generated in code (`app/tests/resume_factories.py`).

When `TEST_DATABASE_URL` is set, the API tests also switch to PostgreSQL, with the schema built by the real Alembic migrations, and the integration tests run. **Use a dedicated, disposable database:** rows are deleted after each test, and the migration test drops and recreates tables.

```powershell
docker compose up -d db
docker compose exec db createdb -U careerpilot careerpilot_test
$env:TEST_DATABASE_URL = "postgresql+psycopg://careerpilot:<password>@localhost:5432/careerpilot_test"
python -m pytest
Remove-Item Env:TEST_DATABASE_URL
```

### Frontend

```powershell
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

## Authentication architecture

```
Browser ──► Next.js (localhost:3000) ── rewrite /api/v1/* ──► FastAPI (localhost:8000) ──► PostgreSQL
            proxy.ts: cookie present?                          verifies JWT + session row
```

- **Same-origin API.** The browser only calls `/api/v1/*` on the frontend's origin, and `next.config.ts` forwards those requests to FastAPI. Auth cookies are therefore first-party in development and production.
- **Passwords** are hashed with **Argon2id** (`argon2-cffi`) and never stored or returned in plaintext. Login runs a dummy hash for unknown emails, so response timing does not reveal whether an account exists.
- **Access token.** A JWT (`PyJWT`, HS256) holds `sub` (user id), `sid` (session id), `iss`, `aud`, `typ`, `iat`, and `exp`. The algorithm is pinned, so `alg=none` and algorithm-swap tokens are rejected.
- **Cookies.** `cp_access` holds the JWT: `HttpOnly`, `SameSite=Lax`, and `Secure` when `COOKIE_SECURE=true`. Page scripts cannot read it.
- **Server-side sessions.** Every token points at a row in `auth_sessions`. A request is accepted only if the JWT is valid, the session row exists, belongs to the same user, is not revoked or expired, and the user is active. **Logout revokes the row**, so a copied token stops working immediately.
- **CSRF protection** uses the signed double-submit pattern. `cp_csrf` is a readable cookie containing `HMAC(JWT_SECRET_KEY, session_id)`. The frontend echoes it in the `X-CSRF-Token` header on every POST, PATCH, and DELETE. The server recomputes the value, so a token from another session or a forged cookie is rejected. `SameSite=Lax` adds a second layer.
- **Authorization.** The current user always comes from the verified session (`app/api/deps.py`). There are no `/users/{id}` routes. Request bodies reject unknown fields, so a client cannot set `id`, `is_active`, or the password hash.
- **Safe errors.** Validation errors return the field location and message but never the submitted value. Login failures do not say whether the email exists. Logs record user ids only, never emails, passwords, or tokens.
- **Frontend guard.** `proxy.ts` redirects visitors without a session cookie from `/dashboard`, `/resumes`, `/candidate-profile`, and `/profile` to `/login?next=…`. That is a quick check only: the signed-in layout also calls `/api/v1/auth/me` and redirects on 401. Post-login redirects accept same-site paths only.

## Resume intelligence architecture

```
Browser ─ upload ─► FastAPI /resumes/upload ──► validate ──► private storage ──► resumes row (uploaded)
                         │ 202                                                       │
                         ▼                                                           ▼
                    poll /status ◄──────────── Celery worker (or inline task) ── claim (processing)
                                                 │
                                                 ├─ extract text: PyMuPDF (PDF) / python-docx (DOCX)
                                                 ├─ clean text, find contact details by pattern
                                                 ├─ redact contact details, send text to the LLM
                                                 ├─ validate JSON against the versioned schema (retry with feedback)
                                                 ├─ ground every value in the resume text
                                                 └─ save extraction ──► merge into candidate profile
                                                     status: completed | needs_review | failed
```

**Supported files.** PDF and DOCX only, up to `RESUME_MAX_UPLOAD_BYTES` (5 MiB) and
`RESUME_MAX_PAGES` (20 pages). A file is accepted only if its extension, declared MIME type,
and file signature agree, and it opens cleanly. Rejected: empty files, other types (including
legacy `.doc`, `.docm` and macro-enabled documents), encrypted or password-protected files,
truncated or damaged PDFs, zip bombs, and DOCX archives that are missing required parts.

**Scanned resumes.** PDFs whose pages are images, and DOCX files that contain only images,
are marked `failed` with `scanned_document`. OCR is not implemented; the user is asked to
upload a text-based file.

**Statuses.** `uploaded` → `processing` → `completed`, `needs_review` (extraction succeeded
but some values were removed or need checking; warnings explain what kind, never the value),
or `failed` (with an error code such as `scanned_document`, `no_text`, `llm_not_configured`,
`llm_timeout`, `llm_unavailable`, `llm_invalid_output`, `queue_unavailable`, or
`processing_timeout`). Retryable failures, and resumes stuck in `uploaded` or `processing`,
can be retried.

**Idempotency.** A worker claims a resume with a single conditional `UPDATE`, so a duplicate
or redelivered task does nothing. A `processing` resume is reclaimed only after the task time
limit has passed. Each resume has at most one extraction row, which is replaced on retry.

**AI extraction.** The LLM returns JSON for a versioned schema (`EXTRACTION_SCHEMA_VERSION`
`1.0` in `app/schemas/resume_extraction.py`): headline, summary, seven skill categories,
work experience, education, projects, certifications, and achievements. Contact details
(email, phone, LinkedIn, GitHub, portfolio) are never asked of the model: they are found by
pattern in the text and redacted before it is sent. Responses that are not valid JSON or do
not match the schema are retried, with the validation errors fed back, up to
`LLM_MAX_ATTEMPTS`. Provider timeouts, 429 and 5xx responses are retried with back-off;
other errors, such as authentication failures, are not.

**No fabrication.** The prompt tells the model to leave anything absent empty or `null`.
After validation, every value is checked against the resume text: employers, titles,
schools, skills, dates, and numbers that do not appear in the resume are removed, and the
resume is marked `needs_review`. Skills are only those written in the resume; nothing is
inferred. Total experience is computed in code, and only when every role has month-level
start and end dates; overlapping roles are counted once.

**Candidate profile.** Each user has one profile, built from their most recently uploaded
resume that finished processing. User edits are stored separately (`user_overrides`, by field
path) and always win over AI values, including after a new resume is processed. The API
returns each field with `value`, `source` (`ai`, `user`, or `missing`), and the `ai_value`,
so the interface can show what was extracted and what the user changed.

### LLM providers

The application talks to a provider only through `app/llm/base.py` (`LLMProvider`). Two
adapters are included; the provider, URL, model, and key all come from settings.

| Provider | `LLM_PROVIDER` | Endpoint | JSON enforcement |
|---|---|---|---|
| Any OpenAI-compatible API (OpenAI, Azure OpenAI-compatible gateways, vLLM, LM Studio, LiteLLM …) | `openai_compatible` | `POST {LLM_BASE_URL}/chat/completions` | `response_format` per `LLM_JSON_MODE` |
| Ollama | `ollama` | `POST {LLM_BASE_URL}/api/chat` | `format` set to the JSON schema |

With `LLM_PROVIDER=disabled`, uploads still work and text is extracted, but the resume ends
as `failed` / `llm_not_configured`; it can be retried after a provider is configured.

**Ollama setup.**

```powershell
# install Ollama from https://ollama.com, then:
ollama pull llama3.1:8b          # or another model that follows JSON schemas well
# .env
#   LLM_PROVIDER=ollama
#   LLM_BASE_URL=http://localhost:11434
#   LLM_MODEL=llama3.1:8b
#   LLM_TIMEOUT_SECONDS=180       # local models can be slow
```

Small local models may need several attempts or produce `needs_review` results more often.
Real Ollama and OpenAI calls were not part of the automated tests.

### Privacy and storage

- Files are stored under `RESUME_STORAGE_DIR` with server-generated names
  (`<user id>/<random>.pdf|docx`), created with owner-only permissions. The user's filename
  is kept only as a sanitised display name. Storage paths never appear in API responses.
- Storage is behind the `FileStorage` interface (`app/storage/base.py`); only a local
  filesystem backend exists today. Keys are validated and resolved paths must stay inside the
  storage folder.
- Every resume and profile query is filtered by the signed-in user. Another user's resume
  returns 404, exactly like a missing one.
- Downloads are served as attachments with `X-Content-Type-Options: nosniff`, a sandboxing
  `Content-Security-Policy`, and `Cache-Control: no-store`. Uploaded files are never executed.
- Logs contain resume ids, statuses, error codes, and sizes, never resume text, contact
  details, file contents, or provider response bodies. Provider errors never include the key.
- Only the cleaned, contact-redacted resume text (truncated to `LLM_MAX_INPUT_CHARS`) is sent
  to the LLM. If you use a hosted provider, that text leaves your infrastructure under that
  provider's terms.
- Deleting a resume removes its file, text, and extraction. If it was the profile's source,
  the profile keeps the user's own edits and falls back to the newest remaining resume that has an extraction.

## API endpoints

All endpoints are under `/api/v1`. Interactive docs are at <http://localhost:8000/docs>.

| Method | Path | Auth | CSRF | Success | Errors |
|---|---|---|---|---|---|
| GET | `/health` | No | No | 200 | |
| GET | `/health/db` | No | No | 200 | 503 database unavailable |
| POST | `/auth/register` | No | No | 201 user, sets cookies | 409 email taken, 422 invalid input |
| POST | `/auth/login` | No | No | 200 user, sets cookies | 401 wrong credentials, 403 account disabled, 422 |
| POST | `/auth/logout` | Yes | Yes | 204, revokes session, clears cookies | 401, 403 bad CSRF token |
| GET | `/auth/me` | Yes | No | 200 user | 401 |
| PATCH | `/users/me` | Yes | Yes | 200 user | 400 current password missing, 401, 403 bad CSRF or wrong password, 409 email taken, 422 |
| GET | `/resumes/upload-policy` | Yes | No | 200 limits, accepted types, whether AI extraction is enabled | 401 |
| POST | `/resumes/upload` | Yes | Yes | 202 resume (multipart field `file`) | 401, 403, 409 resume limit reached, 413 too large, 415 unsupported type, 422 empty/damaged/encrypted, 429 too many processing, 503 storage failure |
| GET | `/resumes` | Yes | No | 200 your resumes, newest first | 401 |
| GET | `/resumes/{id}` | Yes | No | 200 resume | 401, 404 |
| GET | `/resumes/{id}/status` | Yes | No | 200 status, error, `can_retry`, `is_stalled` | 401, 404 |
| GET | `/resumes/{id}/profile` | Yes | No | 200 AI extraction for that resume (before your edits) | 401, 404 not found or not processed |
| GET | `/resumes/{id}/download` | Yes | No | 200 original file as an attachment | 401, 404 |
| POST | `/resumes/{id}/retry` | Yes | Yes | 202 resume queued again | 401, 403, 404, 409 not retryable |
| DELETE | `/resumes/{id}` | Yes | Yes | 204, deletes file, text and extraction | 401, 403, 404, 409 still processing |
| GET | `/profiles/me` | Yes | No | 200 candidate profile with per-field `source` | 401 |
| PATCH | `/profiles/me` | Yes | Yes | 200 candidate profile | 401, 403, 422 |

Request bodies:

```jsonc
// POST /auth/register
{ "full_name": "Ada Lovelace", "email": "ada@example.com", "password": "Correct-horse-42" }
// POST /auth/login
{ "email": "ada@example.com", "password": "Correct-horse-42" }
// PATCH /users/me  (send at least one of full_name, email; email changes need current_password)
{ "full_name": "Ada King", "email": "ada.king@example.com", "current_password": "Correct-horse-42" }
```

```jsonc
// PATCH /profiles/me  (only the fields sent change; null or [] confirms "none")
{
  "personal": { "location": "Berlin, Germany" },
  "skills": { "programming_languages": ["Python", "TypeScript"] },
  "reset": ["summary.headline"]          // drop your edit and show the AI value again
}
```

Resume responses contain `id`, `original_filename` (sanitised), `file_type`, `file_size`,
`page_count`, `processing_status`, `error_code`, `extraction_error` (a safe message),
`can_retry`, timestamps, and whether the resume has an extraction or is the profile's source. They never contain the storage path or
the extracted text.

User responses contain `id`, `full_name`, `email`, `is_active`, `created_at`, and `updated_at`. They never contain the password hash.

When testing state-changing endpoints in Swagger UI, sign in first, then copy the `cp_csrf` cookie value into an `X-CSRF-Token` header.

## Known limitations (Phase 3)

- No OCR: scanned or image-only resumes are rejected with a clear message.
- Only a local filesystem storage backend. In Celery mode, the API and worker must share the
  storage folder (Compose uses a shared volume). No object storage or encryption at rest yet.
- Through the Next.js rewrite, uploads far over the limit (above about 21 MB, four times the
  default limit) can surface as a 500 instead of 413, because the dev proxy reports the
  connection reset. Direct calls to the API always get 413. Production should also cap body
  size at the reverse proxy.
- Grounding is lexical. It removes values whose words do not appear in the resume, but it
  cannot tell whether a value was assigned to the wrong job, and paraphrased bullets that
  share most words with the original are kept.
- Total experience is shown only when every role has month-level dates.
- Uploads are not virus-scanned; files are validated structurally and never executed or
  rendered by the server.
- PostgreSQL, Docker Compose, a real Redis/Celery worker, real LLM providers (OpenAI, Ollama),
  and the browser interface were not exercised by the automated tests in this phase.
- Inline processing mode loses queued work if the API restarts.

### Carried over from Phase 2


- No login rate limiting or account lockout yet. It is planned with Redis-backed throttling.
- No password reset, password change, or email verification flows yet.
- Sessions are not refreshed: users sign in again when `ACCESS_TOKEN_EXPIRE_MINUTES` runs out. Expired or revoked session rows are kept and not pruned yet.
- Registration reports "email already exists", which reveals that an account exists for that address.
- The frontend is not in `docker-compose.yml` yet. Run it with `npm run dev`.

## Roadmap

- [x] **Phase 1:** Backend skeleton, typed config, SQLAlchemy/Alembic wiring, Celery worker, Docker Compose, test harness
- [x] **Phase 2:** Authentication (registration, login, logout, JWT in HttpOnly cookies, server-side sessions, CSRF protection, profile editing, protected routes, user isolation)
- [x] **Phase 3:** Resume upload (PDF/DOCX validation and extraction), LLM-based structured profile extraction with grounding, background processing, and an editable candidate profile
- [ ] **Phase 4:** Job ingestion from permitted sources (Adzuna, Jooble, Greenhouse, Lever) with deduplication
- [ ] **Phase 5:** Embeddings, pgvector retrieval, and hybrid match scoring with explanations
- [ ] **Phase 6:** ATS analyzer
- [ ] **Phase 7:** LangGraph resume optimizer with factual validation and PDF/DOCX export
- [ ] **Phase 8:** Application email drafting (user-initiated only) and application tracker
- [ ] **Phase 9:** Frontend application (landing, auth, dashboard, and all product pages)
- [ ] **Phase 10:** Evaluation (Precision@5), deployment guides, and production hardening

## Responsible-use notes

- Match scores are relevance estimates, not a probability of being hired.
- ATS scores are readiness estimates. They do not represent any company's internal ATS scoring.
- Job data comes only from permitted APIs or public job boards. No unauthorized scraping.
- Emails are never sent automatically. Users review and send them.
