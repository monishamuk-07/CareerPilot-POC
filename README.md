# CareerPilot

AI-powered job discovery, resume intelligence, and career management platform.

> **Status: Phase 6 (ATS resume analyzer) implemented.** Users can register, sign in,
> upload a PDF or DOCX resume and review the structured candidate profile extracted from it,
> browse and filter jobs ingested from official job APIs (Greenhouse, Lever, Adzuna, Jooble),
> add job descriptions they found elsewhere, see jobs ranked against their profile with
> an explained relevance score, and check a resume against a saved job or a pasted job
> description with an explained ATS compatibility estimate and a PDF report. Tailoring and
> the application tracker are planned for later phases.

## Repository layout

```
CareerPilot-POC/
├── frontend/              Next.js 16 (App Router) + TypeScript + Tailwind 4
│   ├── app/(auth)/        /login, /register
│   ├── app/(app)/         /dashboard, /resumes, /candidate-profile, /jobs, /matches, /profile (signed-in area)
│   ├── components/        UI primitives, auth forms, app shell, resumes, candidate profile, jobs, matches
│   ├── lib/               API client, auth/resume/profile/job/match APIs, validation, formatting
│   ├── tests/             Vitest component and unit tests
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
│   │   ├── rag/           Embedding providers, document chunking and hashing, pgvector search
│   │   ├── matching/      Skill evidence, experience, and match scoring
│   │   ├── parsers/       File validation, PDF (PyMuPDF) and DOCX (python-docx) text extraction
│   │   ├── llm/           LLM provider adapters (OpenAI-compatible, Ollama)
│   │   ├── storage/       Private file storage (local filesystem backend)
│   │   ├── job_sources/   Job provider adapters (Greenhouse, Lever, Adzuna, Jooble) and a safe HTTP client
│   │   ├── job_discovery/ HTML cleaning, URL safety, normalization, attribute/skill extraction, dedup rules
│   │   ├── workers/       Celery app, background tasks, and the beat schedule
│   │   ├── cli.py         Operator commands (ingest-jobs, list-sources, set-admin, embed-jobs, match-user)
│   │   └── tests/         Pytest suite
│   ├── alembic/           Database migrations
│   ├── requirements.txt
│   ├── requirements-ml.txt  Optional: PyTorch and Sentence Transformers for matching
│   └── requirements-dev.txt
├── infrastructure/docker/ Dockerfiles
├── docker-compose.yml     db (pgvector), redis, backend, worker, beat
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
| `EMBEDDING_PROVIDER` | `sentence_transformers` (default; needs `requirements-ml.txt`) or `disabled`. |
| `EMBEDDING_MODEL`, `EMBEDDING_DEVICE`, `EMBEDDING_BATCH_SIZE` | Local model (default `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions), `cpu`/`cuda`/`mps`, and batch size (32). |
| `EMBEDDING_CACHE_DIR`, `EMBEDDING_ALLOW_DOWNLOAD` | Model cache folder (default: Hugging Face's) and whether the model may be downloaded (`true`). |
| `MATCH_PROCESSING_MODE` | `celery` (default) or `inline` (local development without Redis). |
| `MATCH_WEIGHT_SEMANTIC`, `MATCH_WEIGHT_SKILLS`, `MATCH_WEIGHT_EXPERIENCE` | Score weights, 0.6/0.3/0.1 by default. Must add up to 1. |
| `MATCH_UNKNOWN_COMPONENT_SCORE`, `MATCH_SEMANTIC_FLOOR`, `MATCH_SEMANTIC_CEILING` | Value for a component that cannot be assessed (50, capped at the semantic score), and the similarity range mapped to 0–100 (0.25–0.90). |
| `MATCH_CANDIDATE_POOL`, `MATCH_TASK_TIME_LIMIT_SECONDS`, `MATCH_TASK_MAX_RETRIES`, `MATCH_AUTO_REFRESH_INTERVAL_MINUTES` | Jobs scored per refresh (300), task limits (900 s, 2 retries), and the beat interval for refreshing out-of-date matches (0 = off). |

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

Job matching also needs the optional ML packages (see [Job matching](#job-matching-architecture)).
Without them, set `EMBEDDING_PROVIDER=disabled`; everything else works and refreshes report
that matching is unavailable.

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

The same worker runs job ingestion. Scheduled ingestion also needs **one** beat process:

```powershell
celery -A app.workers.celery_app beat --loglevel=info
```

The worker also runs match refreshes and job embedding, and needs the ML packages and the
same `EMBEDDING_*` settings. Without Redis, set `MATCH_PROCESSING_MODE=inline`.

`JOB_INGEST_INTERVAL_MINUTES` sets the schedule (default 360; `0` turns it off). Without
Redis, set `JOB_INGESTION_MODE=inline` and run ingestion from the CLI (see
[Job discovery](#job-discovery-architecture)).

## Database migrations

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head                      # apply all migrations
alembic current                           # show the applied revision
alembic downgrade 0004_job_discovery      # undo Phase 5 (drops the embedding and match tables)
alembic downgrade 0003_resume_intelligence # undo Phase 4 (drops the job tables and users.is_admin)
alembic downgrade 0002_users_auth_sessions # undo Phase 3 (drops the three resume tables)
alembic downgrade 0001_enable_pgvector    # undo Phase 2 (drops users and auth_sessions)
alembic revision -m "describe change"     # create a new migration
```

| Revision | Change |
|---|---|
| `0001_enable_pgvector` | Enables the `vector` extension. Needs the `pgvector/pgvector` image, which the Compose file uses. |
| `0002_users_auth_sessions` | Creates `users` (unique lower-case email, Argon2id hash, `is_active`, timestamps) and `auth_sessions` (one row per login; cascades when a user is deleted). Fully reversible. |
| `0003_resume_intelligence` | Creates `resumes` (file metadata, private storage key, status, error code, extracted text), `resume_extractions` (one validated extraction per resume, JSON/JSONB, schema version, model, warnings) and `candidate_profiles` (one per user: AI data plus `user_overrides`). Rows cascade from `users`; an extraction can only reference a resume of the same user (composite foreign key). Fully reversible. Downgrading deletes the rows but not the stored files. |
| `0004_job_discovery` | Adds `users.is_admin` (default false) and creates `jobs` (canonical job record; unique `(source, source_job_id)`; check constraints on enums, ranges and ownership; indexes for active/newest, owner, dedup key, canonical URL hash, content hash, country, expiry), `job_source_listings` (one row per provider listing, linked to a canonical job, unique `(source, source_job_id)`) and `job_ingestion_runs` (per-source run history and statistics; a partial unique index allows only one running run per source). Fully reversible. |
| `0005_job_matching` | Creates `job_embeddings` and `candidate_embeddings` (one `vector(384)` per job or user, with model name and content hash; cascade on delete), `match_runs` (status, trigger, attempts, statistics, error code; a partial unique index allows one queued or running run per user) and `job_matches` (unique `(user_id, job_id)`; overall and component scores with range checks, skills, JSON details, profile/job/scoring fingerprints, model; indexed by user and score). No approximate vector index. Fully reversible. |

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

The `beat` service sends the periodic job-ingestion task. Run exactly one beat instance.

The backend image installs the CPU build of PyTorch and `requirements-ml.txt` (set the build
argument `INSTALL_ML=false` to skip them). The model is cached in the `model_cache` volume.

> The Compose and Dockerfile changes for Phases 3, 4 and 5 have not been run yet (Docker was
> not available when they were written). Treat them as untested.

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
| Unit | `test_config.py`, `test_security.py`, `test_workers.py`, `test_health.py`, `test_resume_parsing.py`, `test_llm_providers.py`, `test_ai_extraction.py`, `test_storage.py`, `test_job_sources.py`, `test_job_normalization.py`, `test_matching_scoring.py`, `test_embeddings.py`, `test_ats_scoring.py`, `test_ats_jd_analysis.py`, `test_ats_structure_and_suggestions.py`, `test_ats_scenarios.py` (realistic AI/ML, backend, data, frontend and unrelated examples) | Nothing |
| API and pipeline | `test_auth_api.py`, `test_users_api.py`, `test_resume_api.py`, `test_profiles_api.py`, `test_resume_processing.py`, `test_job_ingestion.py`, `test_jobs_api.py`, `test_matching_pipeline.py`, `test_matches_api.py`, `test_ats_api.py`, `test_ats_ai_privacy.py`, `test_ats_redaction.py`, `test_migrations.py` (SQLite part) | Nothing by default. They run against **in-memory SQLite**. |
| PostgreSQL integration (`-m integration`) | `test_health.py`, `test_migrations.py`, `test_matching_pipeline.py` (pgvector search), `test_ats_postgres.py` (ATS constraints, JSONB, cascades, rollback, 0005 ↔ 0006) | A live PostgreSQL with pgvector |

No test calls a real LLM or needs Redis. LLM answers come from a fake provider
(`app/tests/fakes.py`); HTTP adapters are tested against a mocked transport; resumes are
processed inline; uploaded files go to a temporary folder. Test PDFs and DOCX files are
generated in code (`app/tests/resume_factories.py`).

No test calls a job provider. Provider adapters are tested against an `httpx.MockTransport`
with payloads shaped like each provider's documented response; the ingestion pipeline and
API use a fake provider (`app/tests/job_factories.py`). Celery retry behaviour is tested
with eager tasks.

No test downloads or runs the embedding model. Tests use a deterministic fake provider
(`app/tests/match_factories.py`) that can also simulate failures.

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
npm test          # Vitest + Testing Library (jsdom): match and ATS formatting, components, page states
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

## Job discovery architecture

CareerPilot collects jobs only through official APIs and public job-board feeds. It does not
scrape LinkedIn, Indeed, Naukri, or any other site, and it never bypasses authentication,
CAPTCHAs, or access restrictions. No jobs are bundled with the app: until a source is
configured, the Jobs page is empty apart from jobs you add yourself.

```
celery beat / CLI / "Sync now" ──► ingestion task (one run per source at a time)
   │
   ▼ for each configured feed
provider adapter ── ProviderHttpClient (timeouts, retries + backoff, Retry-After,
   │                 throttle, size cap, no redirects, keys never logged)
   ▼
validate items ──► normalize (clean HTML, title/company keys, country, type,
   │                 workplace, salary, experience, skills, sections)
   ▼
dedupe ──► upsert jobs + job_source_listings ──► mark removed/stale/expired listings
   │
   ▼
job_ingestion_runs (status, counters, per-feed errors, last successful sync)
```

### Providers

| Source | Kind | Access | What CareerPilot reads | Notes |
|---|---|---|---|---|
| Greenhouse | Employer job board | Public Job Board API, no key | `boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true` | Full descriptions. Each board is a complete snapshot. |
| Lever | Employer job board | Public Postings API, no key | `api.lever.co/v0/postings/{site}?mode=json` (or `api.eu.lever.co`) | Full descriptions; paginated with `skip`/`limit`. The response has no company name, so the configured display name (or the site name) is used. |
| Adzuna | Job search API | `app_id` + `app_key` | `api.adzuna.com/v1/api/jobs/{country}/search/{page}` | Description snippets only. Listings must credit Adzuna (the UI shows "Jobs by Adzuna" with a link). Commercial use needs a licence from Adzuna. The pay period is not returned, so it is shown as not stated. |
| Jooble | Job search API | API key (one per country domain) | `POST https://jooble.org/api/{key}` | Snippets only, small daily quota. The `updated` field is not a posting date, so posting dates are left empty. Listings credit Jooble. |

Provider keys are read from the environment on the server only. They are never returned by
the API or sent to the browser, and HTTP client logging is lowered to `WARNING` because
Adzuna and Jooble put keys in request URLs. If a provider has no credentials, it is shown as
"not configured" and skipped.

**Live integration status:** the adapters have been tested only against mocked responses
built from each provider's documentation. None has been run against the live service yet.

### Configuring sources

In `.env` (see `.env.example` for every option):

```dotenv
GREENHOUSE_BOARDS=exampleco=Example Co,otherco     # board tokens from boards.greenhouse.io/<token>
LEVER_SITES=examplesite=Example Inc                # site names from jobs.lever.co/<site>
ADZUNA_APP_ID=<your app id>
ADZUNA_APP_KEY=<your app key>
ADZUNA_COUNTRY=gb
ADZUNA_KEYWORDS=python developer,data engineer      # one feed per keyword
JOOBLE_API_KEY=<your key>
JOOBLE_KEYWORDS=python developer
```

Only add Greenhouse boards and Lever sites whose public job boards you are allowed to use.

### Running ingestion

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m app.cli list-sources                  # which sources are configured
python -m app.cli ingest-jobs                   # run all configured sources now
python -m app.cli ingest-jobs --source lever    # one source
python -m app.cli set-admin you@example.com     # let this user use "Sync now" in the UI
python -m app.cli set-admin you@example.com --revoke
```

Operator access (`users.is_admin`) can only be granted from the CLI. Operators see a
**Sync now** button on `/jobs/sources`, which calls `POST /api/v1/jobs/ingest`.

### Reliability rules

- A provider failure never deletes or deactivates existing jobs. The run is recorded as
  `failed` or `partial` with per-feed error codes, and retryable failures (timeouts, 429,
  5xx) are retried by Celery with exponential backoff.
- Greenhouse and Lever boards are complete snapshots: a listing missing from a successful,
  complete fetch is marked **no longer listed**. An empty response for a board that had three
  or more active jobs is treated as suspicious and ignored.
- Search APIs (Adzuna, Jooble) are not snapshots: their listings are marked no longer listed
  only after `JOB_STALE_AFTER_DAYS` without being seen again.
- Jobs past their stated closing date are never shown as active.
- Nothing is deleted by ingestion. Inactive jobs stay reachable by link and are labelled.
- Only one run per source can be in progress; stale runs are marked abandoned.

### Deduplication

Each provider listing is stored in `job_source_listings` and linked to one canonical row in
`jobs`, so attribution to every source is kept. Matching runs in this order and stops at the
first hit:

1. **Same source and source job id**: the same listing; it is updated.
2. **Same canonical application URL** (tracking parameters, `www.`, fragments and a trailing
   `/apply` removed), unless the two records conflict.
3. **Same normalized company and title** (legal suffixes, gender markers, seniority
   abbreviations and location suffixes normalized) **and matching description** (identical
   content fingerprint, or one description at least 80% contained in the other, with at
   least 25 words).

Two records are never merged when a known value conflicts on both sides: company,
employment type, workplace type, country, minimum experience, or non-overlapping salary
ranges in the same currency and period. A title and company match alone is not enough. The
tests cover both duplicate detection and these false-positive guards.

### Normalization and field provenance

Extraction is deterministic (no LLM in this phase). Each job stores `field_sources`, which
records whether a value came from the provider (`source`), was extracted from the
description text (`extracted`), came from configuration (`config`), or was entered by the
user (`user`). The UI shows extracted values with a note. Values that are not present are
stored as empty and shown as **Not stated**, never guessed. Description HTML is converted to
plain text on the server (scripts, styles and iframes are dropped with their content), and
the frontend renders text only.

### Manual jobs

`POST /api/v1/jobs/manual` (the **Add a job** page) stores a pasted job description owned by
the signed-in user. Only that user can see or delete it. Its application link is validated
(http/https, public host, ports 80/443) but never fetched by the server, and it is shown as
not verified.

## Job matching architecture

Matching ranks the active jobs you can see against your candidate profile and explains each
score. The score is a **job relevance estimate**, not a probability of being hired.

```
POST /matches/refresh ──► match_runs row (queued; one active run per user)
   │  Celery task (or inline in development)
   ▼
embed jobs that are new or changed (batched; vector stored per job with a content hash)
   │
embed the candidate profile (contact details excluded; reused while the profile is unchanged)
   │
pgvector exact cosine search ──► the MATCH_CANDIDATE_POOL most similar visible jobs
   │
score each job: semantic + skills + experience ──► upsert job_matches, remove matches
   │                                                  that left the pool
   ▼
match_runs (succeeded / failed with an error code and safe message)
```

Code: `app/rag/` (embedding providers, document chunking and hashing, vector search),
`app/matching/` (skill evidence, experience, scoring), `app/services/matching_service.py`
(runs), `app/services/match_query_service.py` (API reads), `app/api/routes/matches.py`.

### Embedding model

| | |
|---|---|
| Model | `sentence-transformers/all-MiniLM-L6-v2` (Apache 2.0), run locally through Sentence Transformers. No paid or remote API is used. |
| Dimensions | 384, L2-normalised. The columns are `vector(384)` on PostgreSQL (JSON on SQLite, used by tests). |
| Input limit | 256 word pieces per chunk. Texts are split into chunks of about 150 words (at most 8 per job, 10 per profile); chunk vectors are averaged and normalised. |
| Language | English. Other languages give weaker similarity. |
| Loading | Loaded once per process on first use, then reused. Inference is batched (`EMBEDDING_BATCH_SIZE`). |

**Installing.** The ML packages are optional and kept out of `requirements.txt`:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-ml.txt
```

**Model download and cache.** On first use the model (about 90 MB) is downloaded from
Hugging Face. The cache folder is chosen in this order:

1. `EMBEDDING_CACHE_DIR`, if set. The model is stored directly in it.
2. Otherwise Hugging Face's own settings: `HF_HUB_CACHE`, else `HF_HOME\hub`, else
   `~/.cache/huggingface/hub` (`C:\Users\<you>\.cache\huggingface\hub` on Windows).

Large model files are downloaded through Hugging Face's Xet cache, `HF_XET_CACHE` (default
`HF_HOME\xet`). The downloader reads that from the process environment, so
`EMBEDDING_CACHE_DIR` does **not** move it. The simplest setup is therefore a valid
`HF_HOME`, set as a user environment variable before starting the API and worker:

```powershell
[Environment]::SetEnvironmentVariable("HF_HOME", "$env:USERPROFILE\.cache\huggingface", "User")
# open a new terminal (or restart VS Code) so the new value is picked up
```

`EMBEDDING_CACHE_DIR` (in `.env`, an absolute path) is useful to keep the model somewhere
else, as long as `HF_HOME` or `HF_XET_CACHE` is also writable.

Folders are created if needed. Before loading, the server checks that the model cache and
the Xet cache can be created and written. If not, for example because `HF_HOME` points to a
drive that does not exist, the run fails at once with `embedding_cache_unavailable` and is
not retried. Fix the path and refresh again. With `EMBEDDING_ALLOW_DOWNLOAD=false` nothing
is downloaded: the model cache must already hold the model, which suits offline servers.

In Docker Compose the API and worker always use the `model_cache` volume
(`EMBEDDING_CACHE_DIR=/app/.cache/huggingface/hub` is set in `docker-compose.yml` and
overrides `.env`). The model is therefore downloaded once and kept across container
rebuilds. `docker compose down -v` deletes the volume.

Failures are recorded on the run with an error code and never crash the worker:

| Code | Meaning | Retried |
|---|---|---|
| `embeddings_disabled` | `EMBEDDING_PROVIDER=disabled` | No |
| `embeddings_not_installed` | `requirements-ml.txt` is not installed | No |
| `embedding_cache_unavailable` | The model or Xet cache folder is missing or not writable | No |
| `embedding_model_unavailable` | Download or loading failed | Only when downloads are allowed |
| `embedding_inference_failed` | The model failed on the text | Yes |
| `embedding_dimension_mismatch` | The model does not produce 384 dimensions | No |

**What is embedded.** For jobs: title, required, preferred and other skills,
responsibilities, and the description (first 8,000 characters). For you: headline, summary,
skills, job titles with their technologies, responsibilities and achievements, projects,
degrees and certifications. Name, email, phone, links, location, company names and
institutions are never embedded, and email addresses, phone numbers and URLs are removed from
free text. Vectors are never returned by the API.

**pgvector.** Migration `0001` enables the `vector` extension; `0005` adds the vector
columns. Retrieval uses exact cosine distance (`<=>`) with no approximate index, so results
are deterministic. That is fine for thousands of jobs; an HNSW index is a later optimisation.
The similarity used for the score is recomputed in Python from the stored vectors, so it does
not depend on the database.

### Scoring

```
overall = 0.6 × semantic + 0.3 × skills + 0.1 × experience      (each 0–100; weights configurable)
```

| Component | How it is calculated |
|---|---|
| Semantic | Cosine similarity between your profile and the job, mapped linearly from `MATCH_SEMANTIC_FLOOR` (0.25 → 0) to `MATCH_SEMANTIC_CEILING` (0.90 → 100) and clamped. |
| Skills | Share of the job's skills that your profile shows. Required skills count 80% and preferred 20% when both exist; otherwise whichever list the job has, or the skills mentioned in the description. Skills found only in your summary count half ("weak evidence"). Skills are matched on the Phase 4 vocabulary (aliases such as "Postgres" → PostgreSQL). |
| Experience | Your total dated work experience (overlapping roles merged) against the job's stated years: meets the minimum → 100; above the stated maximum → 85; below → proportional. If your dates only give a range that straddles the requirement, it is reported as ambiguous. |

**Missing data is never a perfect match.** When a component cannot be assessed (the job
states no skills or years, or your profile has no dated experience), it is marked
"not assessed" and counts as `min(MATCH_UNKNOWN_COMPONENT_SCORE, semantic)`, 50 by default.
The cap means missing information can never lift an unrelated job. A profile with no skills
and no work experience cannot be matched at all (409).

Labels: strong ≥ 75, good ≥ 60, fair ≥ 40, low < 40. Every match stores its component scores,
matched, weak and missing skills, relevant roles, data completeness and plain-language
explanation lines. No skills or years are inferred that are not in the profile or the job.

The same inputs always produce the same score. Each match records the profile, job and
scoring fingerprints (`scoring_version` covers the weights, unknown score, floor and
ceiling), so a match is shown as **out of date** when your profile, the job, the scoring
settings or the model change, until you refresh.

### Background processing

| Task | Purpose |
|---|---|
| `careerpilot.matches.refresh` | Processes one match run. Idempotent: a run is claimed atomically, so a duplicate delivery does nothing; matches are upserted on `(user_id, job_id)`. Retryable failures (model download, inference) are retried with exponential backoff; the run returns to `queued` between attempts and is marked `failed` after the last one. |
| `careerpilot.matches.embed_jobs` | Embeds new or changed jobs. Queued automatically after an ingestion run that created or updated jobs. |
| `careerpilot.matches.refresh_stale` | Beat task (off by default; `MATCH_AUTO_REFRESH_INTERVAL_MINUTES`) that queues refreshes for users whose matches are out of date. |

Runs use the existing worker and queue. A run stuck in `queued` or `running` for longer than
the task time limit is marked failed (`abandoned`) so a new one can start. With
`MATCH_PROCESSING_MODE=inline` the API runs the refresh itself after responding.

CLI:

```powershell
python -m app.cli embed-jobs                  # embed all new or changed active jobs now
python -m app.cli match-user you@example.com  # run matching for one user now
```

## ATS analyzer architecture

The ATS analyzer compares one of your resumes with a job description and explains how well the
resume's **text** covers it. The result is an **ATS compatibility estimate**: CareerPilot's own,
transparent assessment. It is not the score of any employer's applicant tracking system, and a
high estimate does not guarantee an interview or a job.

```
POST /ats/analyze (resume + saved job, or resume + pasted description)
   │  ownership and visibility checks, description length and sanity checks,
   │  resume must be processed (or text-only, see below); one active analysis
   │  per resume + description (a duplicate request returns the same one)
   ▼
ats_analyses row (queued) ──► Celery task careerpilot.ats.analyze (or inline in development)
   │
   ├─ job description analysis: rules first (Phase 4 section splitter and skill vocabulary)
   │     └─ optional AI enrichment: every added term must be quoted from the description
   ├─ resume facts: extracted text + the Phase 3 structured extraction (contact details, name
   │     and handles redacted before anything is sent to an LLM)
   ├─ structure checks (text-level only)
   ├─ deterministic score (no LLM involved)
   ├─ rule-based suggestions
   └─ optional AI suggestions, each checked against the resume text
   ▼
ats_score_components, ats_keyword_results, ats_structure_checks, ats_recommendations
```

Code: `app/ats/` (description analysis, resume facts, structure checks, scoring, suggestions,
AI step, identity redaction, PDF report), `app/services/ats_runner.py` (background processing),
`app/services/ats_service.py` (requests, history, staleness, retry), `app/api/routes/ats.py`.
Frontend: `/ats` (new analysis and history) and `/ats/[analysisId]` (report).

Nothing new was added for parsing or AI: resumes are parsed by Phase 3, skills come from the
Phase 4 vocabulary, experience from the Phase 5 matcher, and the LLM from the existing provider
setting (`LLM_PROVIDER`). With `LLM_PROVIDER=disabled` (the default), everything except the two
optional AI steps still works.

**Text-only resumes.** A resume whose AI extraction did not run (for example
`llm_not_configured`) but whose text was extracted can still be analysed. Parts that need
structured data, such as dated experience, are then marked *not assessed*. Scanned or
image-only resumes cannot be analysed (no OCR).

### ATS scoring

```
estimate = 0.30 × keywords + 0.25 × skills + 0.20 × experience + 0.15 × relevance + 0.10 × structure
           (each component 0–100; weights set with ATS_WEIGHT_*, must add up to 1)
```

| Component | How it is calculated |
|---|---|
| Keywords | Share of the job's **required** keywords (recognised skills and domain terms such as HIPAA) found in the resume. If the job has no required section, its preferred keywords, otherwise every skill it mentions. Exact and synonym matches (Postgres → PostgreSQL) get full credit; a keyword that only appears inside a related phrase gets half. Each keyword counts once, so repeating it does not raise the score. Skills offered as alternatives on one requirement line ("Snowflake or BigQuery", "AWS, GCP, or Azure") are one requirement, met by whichever the resume shows best; "and" lists and "/" are not treated as alternatives, and a skill also asked for on its own elsewhere is never excused. |
| Skills | Strength of evidence for each technical skill: shown in experience or projects 100%, only listed in a skills section 75%, only in the summary 50%. Required skills weigh 80% and preferred 20% when the job has both. |
| Experience | Dated experience against the job's stated years (Phase 5 rules), 75%, and the stated education level, 25%. Years count only when at least one of your roles relates to the job (shares a skill or a title word); otherwise they are reported as not counted toward this job and treated as not assessable, so a long career in another field cannot lift the estimate. |
| Relevance | For each stated responsibility, the share of its words and skills found in one experience or project entry: ≥ 50% covered, ≥ 25% partly covered (half credit). |
| Structure | Weighted text checks: contact details, standard section headings, summary, skills, experience, education, dates, empty or very long sections, measurable results, extraction quality and keyword repetition. |

**Missing information never raises the estimate.** A component the job description gives no
basis for (for example, no years or education stated) is shown as *not assessed* and counts as
`min(ATS_UNKNOWN_COMPONENT_SCORE, keyword score)`. A stated requirement that cannot be checked
(for example, years of experience on a text-only resume) counts the same way. Within a
component each requirement is counted once (keywords are deduplicated by normalised spelling,
so a skill listed under both required and preferred is counted as required only). Labels:
strong ≥ 75, good ≥ 60, fair ≥ 40, low below 40.

The score is computed without any LLM and is reproducible. Each analysis stores the resume,
job description and scoring fingerprints (`scoring_version` covers the weights and the unknown
score), so a result is shown as **outdated** when the resume, the job, or the scoring settings
change, or the job is deleted. Outdated results can be run again as a new history entry.

### Suggestions and AI

Rule-based suggestions cover missing keywords, skills that are only listed, uncovered
responsibilities and structure problems. Their wording is conditional ("if you have genuinely
used X…; if you have not, do not add it").

When an LLM is configured, two optional steps run, each validated with Pydantic:

1. **Description enrichment** adds requirements the rules missed. Each term must appear
   verbatim in the description with a quoted line; importance comes from the section the
   quote is in.
2. **Suggestions** for rewriting existing content. A suggestion is dropped when it quotes text
   that is not in the resume, introduces numbers that are not in the resume, or refers to a
   requirement not in the description. Suggestions that would add a skill, a job domain term
   or another named term (an acronym or product name such as JAX or SageMaker) that your resume
   does not contain are marked *only if true for you*, whatever the model claims.

The AI never sees your contact details: they are redacted, and your name is replaced with
`[NAME]` in any capitalisation, including each part of it on its own ("Priya", "RAMAN"). Name
parts on their own are not replaced in lower case, so a name that is also a word ("Will") does
not erase text. Usernames and handles are replaced with `[HANDLE]` (`app/ats/redaction.py`):
parts of your name joined in any case by `.`, `_`, `-` or nothing (`priya.raman`, `PRIYA_RAMAN`,
`priyaraman`, `p.raman`, `priya97`), `@handles` (common code annotations such as `@Override` and
package scopes such as `@angular/core` are kept), and a single handle after a profile label
(`GitHub: priyaraman`). Skills, project names and other technical identifiers are kept. The
job description is sent to the enrichment step on its own, without the resume. The AI
never changes the score. If the LLM fails or times out, the analysis still succeeds with
rule-based suggestions, and the failure is recorded (`ai.status`).

### ATS data and privacy

- Analyses belong to their user; other users' analyses, resumes and private (manual) jobs
  are reported as 404.
- A pasted job description is stored with its analysis so the report can be shown again; it is
  deleted with the analysis. For saved jobs only a reference and the title are kept.
- The resume text is not copied into ATS tables. What is stored: the requirement lists
  extracted from the job, keyword and skill results with the resume section names they were
  found in, the titles, companies and dates of relevant roles, short quoted bullets in
  suggestions, and only booleans for the contact-details check (never the email or phone).
- Logs contain IDs and error codes only, never prompts, resume text or contact details. Unexpected
  errors are logged by type and code location only: the Celery task does not re-raise them,
  because Celery would log the exception message, which can contain resume or job text.
- Deleting a resume deletes its analyses; deleting a job keeps the analyses and marks them
  outdated.

### ATS background processing

`careerpilot.ats.analyze` runs on the existing Celery worker (no new queue). It claims the
analysis atomically, so a duplicate delivery does nothing; results are replaced, never
duplicated. A temporary database error puts the analysis back in the queue with exponential
backoff (`ATS_TASK_MAX_RETRIES`); permanent problems fail with an error code. An analysis stuck
in `queued` or `running` for longer than the task time limit is reported as stalled and can be
retried. With `ATS_PROCESSING_MODE=inline` the API runs it after responding (no Redis needed).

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
| GET | `/jobs` | Yes | No | 200 `{items, page, page_size, total, total_pages, sort}` | 401, 422 invalid filter, 429 |
| GET | `/jobs/filters` | Yes | No | 200 available countries, sources, job types, workplaces and salary currencies with counts | 401 |
| GET | `/jobs/sources` | Yes | No | 200 each source's configuration, active listings, last run and last successful sync | 401 |
| GET | `/jobs/ingestion-status` | Yes | No | 200 recent ingestion runs with statistics | 401 |
| POST | `/jobs/ingest` | Operator | Yes | 202 `{queued, skipped, mode}` | 400 unknown or unconfigured source, 401, 403 not an operator or bad CSRF, 429, 503 queue unavailable |
| POST | `/jobs/manual` | Yes | Yes | 201 job (owned by you) | 401, 403, 409 limit reached, 413 too large, 422, 429 |
| GET | `/jobs/{id}` | Yes | No | 200 job details with all sources | 401, 404 (including other users' manual jobs) |
| DELETE | `/jobs/{id}` | Yes | Yes | 204 (your manual jobs only) | 401, 403 shared job or bad CSRF, 404 |
| GET | `/matches` | Yes | No | 200 `{items, page, page_size, total, total_pages, sort}` ranked matches | 401, 422 invalid filter, 429 |
| GET | `/matches/summary` | Yes | No | 200 counts by label, staleness, profile gaps, last and active run, top matched and missing skills, model and formula | 401, 429 |
| POST | `/matches/refresh` | Yes | Yes | 202 `{run, created, mode}`; an existing active run is returned with `created: false` | 401, 403, 409 profile has no skills or experience, 429, 503 queue unavailable |
| GET | `/matches/runs/{id}` | Yes | No | 200 run status and statistics | 401, 404 |
| GET | `/matches/{id}` | Yes | No | 200 full breakdown: skill rows with evidence, experience, relevant roles, formula | 401, 404 (including other users' matches) |
| POST | `/ats/analyze` | Yes | Yes | 202 `{analysis, created, mode}`; an identical active analysis is returned with `created: false` | 401, 403, 404 resume or job not found, 409 resume still processing / scanned / unreadable, 413 too large, 422 invalid input or description, 429 rate limit or too many active analyses, 503 queue unavailable |
| GET | `/ats/analyses` | Yes | No | 200 `{items, page, page_size, total, total_pages}`, newest first | 401, 422, 429 |
| GET | `/ats/analyses/{id}` | Yes | No | 200 full result: components, keywords, skills, experience, responsibilities, checks, suggestions, requirements, formula, limitations | 401, 404 |
| GET | `/ats/analyses/{id}/report` | Yes | No | 200 PDF attachment | 401, 404, 409 not finished, 429 |
| POST | `/ats/analyses/{id}/retry` | Yes | Yes | 202 the same analysis queued again (failed or stalled only) | 401, 403, 404, 409 not retryable, 429, 503 |
| POST | `/ats/analyses/{id}/rerun` | Yes | Yes | 202 a new analysis with the same resume and job | 401, 403, 404, 409, 429, 503 |
| DELETE | `/ats/analyses/{id}` | Yes | Yes | 204, deletes the analysis and its results | 401, 403, 404, 409 still running |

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

User responses contain `id`, `full_name`, `email`, `is_active`, `is_admin` (operator access, set only from the CLI), `created_at`, and `updated_at`. They never contain the password hash.

`GET /jobs` query parameters: `q` (every word must appear in the title, company, or
description), `location`, `country` (ISO code), `employment_type` and `workplace_type`
(repeatable), `experience_min`, `experience_max`, `salary_min` with `salary_currency` and
optional `salary_interval`, `posted_within_days`, `source` (repeatable), `scope`
(`all` | `shared` | `mine`), `sort` (`newest` | `relevance`), `page` (from 1), and
`page_size` (1–50). Unknown parameters are rejected. Only active, unexpired jobs are listed.

Rate limits per user: 120 searches a minute, 30 manual jobs an hour, 10 ingestion requests
an hour.

`GET /matches` query parameters: `min_score` (0–100), `label` (repeatable: `strong`, `good`,
`fair`, `low`), `employment_type` and `workplace_type` (repeatable), `country` (ISO code),
`sort` (`score` | `newest`), `page` (from 1) and `page_size` (1–50). Unknown parameters are
rejected. Only matches for jobs that are still active and visible to you are listed. Match
reads are limited to 120 a minute and refreshes to 10 an hour.

```jsonc
// POST /ats/analyze: a saved job you can see...
{ "resume_id": "<uuid>", "job_id": "<uuid>" }
// ...or a pasted description (150–30,000 characters; title and company optional)
{ "resume_id": "<uuid>", "job_description": "…", "job_title": "Backend Engineer", "company_name": "Acme" }
```

`GET /ats/analyses` query parameters: `resume_id`, `status` (repeatable: `queued`, `running`,
`succeeded`, `failed`), `page` (from 1) and `page_size` (1–50). Rate limits per user: 20 new
analyses an hour (including re-runs), 10 retries an hour, 120 reads a minute, 30 report
downloads a minute, and at most `ATS_MAX_ACTIVE_PER_USER` (3) queued or running at once.

When testing state-changing endpoints in Swagger UI, sign in first, then copy the `cp_csrf` cookie value into an `X-CSRF-Token` header.

## Known limitations (Phase 6)

- Validated on PostgreSQL 16.2 with pgvector 0.6.2 (native Windows build): the full suite with
  `TEST_DATABASE_URL` set and no skipped tests, migration from an empty database to `0006`,
  `0006` → `0005` → `0006` with Phase 5 data kept, JSONB queries, the partial unique index, the
  composite resume/user foreign key, raw-SQL cascades and rollback of a failed save.
- Validated with a real Celery worker and Redis 5.0.14 (Windows build) against PostgreSQL, over
  HTTP: asynchronous analysis, duplicate requests, redelivered tasks (no effect), a transient
  database error retried after 30 s, failure recording, retry, re-run, PDF report, job removal
  and resume deletion. The production frontend build was checked over HTTP (route protection,
  ATS pages, API and PDF through the Next.js proxy, 413 for oversized input).
- Not validated: Docker Compose (Docker is not installed), the pages' rendered UI in a real
  browser (they render after a client-side sign-in check; components are covered by Vitest), and
  a real LLM (the AI steps were tested with a fake provider only).
- Years of experience are total dated experience once any role relates to the job, not experience
  in that field. Alternatives are recognised only for vocabulary skills joined by "or".
- Identity redaction is pattern-based. It does not cover nicknames or handles unrelated to the
  extracted name unless they are written with `@` or after a profile label, a lone lower-case
  name part ("priya led the demo"), or handles when the extraction has no name (only `@` and
  labelled handles are then removed). An `@` word that matches a listed code annotation (for
  example `@Service`) is kept even if it is a personal handle.
- The estimate is CareerPilot's own model of text coverage. Employers' systems are configured
  differently, and many rank or filter in ways that cannot be observed.
- Only extracted text is analysed. Visual layout (columns, tables, text boxes, images, headers
  and footers) is not assessed, and scanned resumes cannot be analysed (no OCR).
- Keywords outside the Phase 4 skill vocabulary are recognised only as literal terms
  (acronyms and similar) taken from the description's requirement lines; other wording is missed.
- Responsibility relevance compares shared words and skills, not meaning, so paraphrased
  experience can be reported as not covered.
- Experience is total dated experience, not experience per skill.
- The PDF report uses PyMuPDF's built-in fonts, so characters outside Latin scripts may not
  render.

## Known limitations (Phase 5)

- Verified on PostgreSQL 16.2 with pgvector 0.6.2 (native Windows build): the full suite with
  `TEST_DATABASE_URL` set, Alembic upgrade from empty to `0005` and back, and the real model with
  pgvector search. Docker Compose, Redis and a browser UI test have not been run yet. Celery was
  checked with a real worker process, but over a SQLite-backed broker instead of Redis.
- Vector search is exact (linear in the number of jobs). Add an HNSW index for large job sets.
- The model is English-only, sees at most 256 word pieces per chunk and 8–10 chunks per
  document, and the semantic calibration (floor 0.25, ceiling 0.90) was set from a small probe.
- Experience is total dated experience, not experience per skill or seniority level.
- Skill matching is limited to the Phase 4 vocabulary; skills outside it are listed as
  unrecognised and do not count.
- Scores are recalculated only when you refresh (or by the optional beat task); out-of-date
  matches are labelled, not recomputed automatically.
- The first run downloads about 90 MB and loading PyTorch adds roughly 1 GB of memory per
  worker process. The Docker image installs the CPU build; this has not been built yet.

## Known limitations (Phase 4)

- No provider has been tested against its live API yet; only mocked responses were used.
- Rate limits are kept in memory, so each API process counts separately and they reset on
  restart. A Redis-backed limiter is needed for multiple instances.
- Search uses `LIKE` matching with simple relevance scoring, not a full-text index.
- Two different providers ingesting the same new job at exactly the same moment can create
  two records; the next run does not merge existing records retroactively.
- Adzuna does not say whether a salary is yearly, monthly or hourly, so the period is shown as
  not stated. Jooble provides no posting date. Lever provides no company name.
- Search-API listings are marked no longer listed by a heuristic (not seen for
  `JOB_STALE_AFTER_DAYS`), because those APIs do not report removals.
- Adzuna's terms require attribution, and commercial use needs a licence.
- Skill, experience and section extraction is lexical (a curated vocabulary and explicit
  phrases). It misses skills outside the vocabulary and unusual wording.
- Manual job descriptions are stored and shown as plain text; formatting is not kept.
- PostgreSQL, Docker Compose (including the new `beat` service), a real Redis/Celery worker,
  and the browser interface were not exercised by the automated tests in this phase.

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
- [x] **Phase 4:** Job ingestion from permitted sources (Adzuna, Jooble, Greenhouse, Lever) with deduplication, a searchable jobs page, job details, and manual job input
- [x] **Phase 5:** Local embeddings, pgvector retrieval, and explainable job match scoring with a matches dashboard
- [x] **Phase 6:** ATS resume analyzer with explained compatibility estimates, suggestions, history and PDF reports
- [ ] **Phase 7:** LangGraph resume optimizer with factual validation and PDF/DOCX export
- [ ] **Phase 8:** Application email drafting (user-initiated only) and application tracker
- [ ] **Phase 9:** Frontend application (landing, auth, dashboard, and all product pages)
- [ ] **Phase 10:** Evaluation (Precision@5), deployment guides, and production hardening

## Responsible-use notes

- Match scores are relevance estimates, not a probability of being hired.
- ATS scores are independent compatibility estimates. They do not represent any company's internal ATS scoring and do not guarantee an interview.
- Suggestions never ask you to add skills, results or dates you do not have; anything that would add new claims is marked for your verification.
- Job data comes only from permitted APIs or public job boards. No unauthorized scraping.
- Emails are never sent automatically. Users review and send them.
