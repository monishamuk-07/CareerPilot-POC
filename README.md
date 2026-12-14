# CareerPilot

AI-powered job discovery, resume intelligence, and career management platform.

> **Status: Phase 1 (foundation) in progress.** The backend skeleton, configuration,
> database wiring, Docker stack, and test harness are in place. Resume upload, job
> ingestion, matching, ATS analysis, tailoring, and the application tracker are
> planned for later phases. The frontend is still the default Next.js template.

## Repository layout

```
CareerPilot-POC/
├── frontend/              Next.js (App Router) + TypeScript + Tailwind (phase 9+)
├── backend/               FastAPI API, Celery worker, Alembic migrations
│   ├── app/
│   │   ├── main.py        Application factory and ASGI entry point
│   │   ├── api/           Versioned routers (/api/v1)
│   │   ├── core/          Settings, database session, logging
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
| `JWT_SECRET_KEY` | Signing key for JWT tokens. **Must be at least 32 characters.** Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `CORS_ORIGINS` | Comma-separated frontend origins allowed to call the API. |

`.env` is git-ignored. Never commit real keys.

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
alembic upgrade head        # apply migrations
alembic revision -m "describe change"   # create a new migration
```

Migration `0001_enable_pgvector` enables the `vector` extension. It needs the `pgvector/pgvector` image, which the Compose file uses.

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

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m pytest
```

Database integration tests are skipped unless `TEST_DATABASE_URL` is set, for example:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://careerpilot:<password>@localhost:5432/careerpilot"
python -m pytest -m integration
```

## API endpoints (Phase 1)

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/health` | API liveness. No database needed. |
| GET | `/api/v1/health/db` | Runs `SELECT 1`. Returns 503 when the database is unreachable. |

## Roadmap

- [x] **Phase 1:** Backend skeleton, typed config, SQLAlchemy/Alembic wiring, Celery worker, Docker Compose, test harness
- [ ] **Phase 2:** Authentication (registration, login, JWT, protected routes, user isolation)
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
