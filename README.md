# CareerPilot

AI-powered job discovery, resume intelligence, and career management platform.

> **Status: Phase 2 (authentication) complete.** Users can register, sign in, view a
> protected dashboard, edit their profile, and sign out. Resume upload, job ingestion,
> matching, ATS analysis, tailoring, and the application tracker are planned for later
> phases.

## Repository layout

```
CareerPilot-POC/
├── frontend/              Next.js 16 (App Router) + TypeScript + Tailwind 4
│   ├── app/(auth)/        /login, /register
│   ├── app/(app)/         /dashboard, /profile (signed-in area)
│   ├── components/        UI primitives, auth forms, app shell
│   ├── lib/               API client, auth API, validation
│   ├── types/             Shared TypeScript types
│   └── proxy.ts           Redirects signed-out visitors away from private pages
├── backend/               FastAPI API, Celery worker, Alembic migrations
│   ├── app/
│   │   ├── main.py        Application factory and ASGI entry point
│   │   ├── api/           Versioned routers (/api/v1), dependencies, cookies
│   │   ├── core/          Settings, database session, logging, security
│   │   ├── models/        SQLAlchemy ORM models
│   │   ├── schemas/       Pydantic request/response schemas
│   │   ├── services/      Business logic
│   │   ├── repositories/  Database access
│   │   ├── agents/        LangGraph workflows (later phases)
│   │   ├── rag/           Embeddings, vector search, ranking (later phases)
│   │   ├── parsers/       PDF/DOCX extraction (later phases)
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
3. Use **Profile** to change your name or email. Changing your email asks for your current password.
4. **Sign out** ends the session on the server. Sign in again at `/login`.

## Run the Celery worker locally

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
celery -A app.workers.celery_app worker --loglevel=info
```

## Database migrations

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head                      # apply all migrations
alembic current                           # show the applied revision
alembic downgrade 0001_enable_pgvector    # undo Phase 2 (drops users and auth_sessions)
alembic revision -m "describe change"     # create a new migration
```

| Revision | Change |
|---|---|
| `0001_enable_pgvector` | Enables the `vector` extension. Needs the `pgvector/pgvector` image, which the Compose file uses. |
| `0002_users_auth_sessions` | Creates `users` (unique lower-case email, Argon2id hash, `is_active`, timestamps) and `auth_sessions` (one row per login; cascades when a user is deleted). Fully reversible. |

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
| Unit | `test_config.py`, `test_security.py`, `test_workers.py`, `test_health.py` | Nothing |
| API | `test_auth_api.py`, `test_users_api.py`, `test_migrations.py` (SQLite part) | Nothing by default. They run against **in-memory SQLite**. |
| PostgreSQL integration (`-m integration`) | `test_health.py`, `test_migrations.py` | A live PostgreSQL with pgvector |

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
- **Frontend guard.** `proxy.ts` redirects visitors without a session cookie from `/dashboard` and `/profile` to `/login?next=…`. That is a quick check only: the signed-in layout also calls `/api/v1/auth/me` and redirects on 401. Post-login redirects accept same-site paths only.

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

Request bodies:

```jsonc
// POST /auth/register
{ "full_name": "Ada Lovelace", "email": "ada@example.com", "password": "Correct-horse-42" }
// POST /auth/login
{ "email": "ada@example.com", "password": "Correct-horse-42" }
// PATCH /users/me  (send at least one of full_name, email; email changes need current_password)
{ "full_name": "Ada King", "email": "ada.king@example.com", "current_password": "Correct-horse-42" }
```

User responses contain `id`, `full_name`, `email`, `is_active`, `created_at`, and `updated_at`. They never contain the password hash.

When testing state-changing endpoints in Swagger UI, sign in first, then copy the `cp_csrf` cookie value into an `X-CSRF-Token` header.

## Known limitations (Phase 2)

- No login rate limiting or account lockout yet. It is planned with Redis-backed throttling.
- No password reset, password change, or email verification flows yet.
- Sessions are not refreshed: users sign in again when `ACCESS_TOKEN_EXPIRE_MINUTES` runs out. Expired or revoked session rows are kept and not pruned yet.
- Registration reports "email already exists", which reveals that an account exists for that address.
- The frontend is not in `docker-compose.yml` yet. Run it with `npm run dev`.

## Roadmap

- [x] **Phase 1:** Backend skeleton, typed config, SQLAlchemy/Alembic wiring, Celery worker, Docker Compose, test harness
- [x] **Phase 2:** Authentication (registration, login, logout, JWT in HttpOnly cookies, server-side sessions, CSRF protection, profile editing, protected routes, user isolation)
- [ ] **Phase 3:** Resume upload (PDF/DOCX validation and extraction) and structured profile extraction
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
