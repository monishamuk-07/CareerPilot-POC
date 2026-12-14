# Backend image used by both the API server and the Celery worker.
# Build context is the project root (see docker-compose.yml).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first so this layer is cached when only code changes.
COPY backend/requirements.txt ./requirements.txt
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy the application source (secrets and local env files are excluded by .dockerignore).
COPY backend/ ./

# Run as a non-root user in production images. The private resume storage directory is
# created here so a fresh named volume mounted on it inherits appuser ownership.
RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p /app/storage/resumes \
    && chmod 700 /app/storage /app/storage/resumes \
    && chown -R appuser /app
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
