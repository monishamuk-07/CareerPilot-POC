"""Compute and store a user's job matches (the background part of matching).

A refresh is a ``MatchRun`` row. Processing it:

1. claims the run atomically (queued -> running), so a duplicate or redelivered
   task does nothing;
2. reads the user's effective candidate profile;
3. brings job embeddings up to date (only changed jobs are re-embedded);
4. reuses or recomputes the profile embedding;
5. finds the most similar visible, active jobs with pgvector (exact search);
6. scores each one and upserts one ``JobMatch`` per (user, job);
7. removes the user's matches for jobs that are no longer candidates.

Embedding failures that can pass (a model download, an inference error) put the
run back in the queue for a Celery retry; on the last attempt, or for permanent
problems, the run is marked failed with a code and a safe message. Existing
matches are left untouched by a failed run.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.matching.candidate import CandidateFacts, candidate_facts
from app.matching.scoring import JobRequirements, score_match
from app.models.candidate_profile import CandidateProfile
from app.models.embedding import JobEmbedding
from app.models.job import Job
from app.models.job_match import ACTIVE_RUN_STATUSES, JobMatch, MatchRun, MatchRunStatus, MatchRunTrigger
from app.models.resume_extraction import ResumeExtraction
from app.models.user import User
from app.rag.embeddings import EmbeddingError
from app.rag.vector_search import nearest_jobs
from app.services.embedding_service import EmbeddingService
from app.services.job_service import JobService
from app.services.match_runtime import MatchRuntime
from app.services.profile_service import ProfileService

logger = logging.getLogger(__name__)


class ProfileNotReadyError(Exception):
    """The user has no profile content to match against yet."""


@dataclass(frozen=True)
class RunOutcome:
    run_id: uuid.UUID
    status: str  # succeeded | failed | requeued | skipped
    retryable: bool = False
    error_code: str | None = None


def job_requirements(job: Job) -> JobRequirements:
    return JobRequirements(
        title=job.title,
        required_skills=list(job.required_skills or []),
        preferred_skills=list(job.preferred_skills or []),
        mentioned_skills=list(job.skills or []),
        experience_min=job.experience_min,
        experience_max=job.experience_max,
    )


def load_candidate(session: Session, user: User, today: datetime) -> CandidateFacts:
    profile = ProfileService(session).get_profile(user)
    return candidate_facts(profile, today.date())


# --------------------------------------------------------------------------- requesting a refresh
def stale_after(runtime: MatchRuntime) -> timedelta:
    """How long a queued or running refresh may last before it is considered abandoned."""
    settings = runtime.settings
    per_attempt = settings.match_task_time_limit_seconds + 120
    return timedelta(seconds=per_attempt * (settings.match_task_max_retries + 1) + 600)


def active_run(session: Session, user_id: uuid.UUID) -> MatchRun | None:
    return session.scalar(
        select(MatchRun).where(MatchRun.user_id == user_id, MatchRun.status.in_(ACTIVE_RUN_STATUSES))
    )


def request_refresh(
    session: Session, runtime: MatchRuntime, user: User, trigger: MatchRunTrigger
) -> tuple[MatchRun, bool]:
    """Return ``(run, created)``. An existing queued or running refresh is reused (idempotent)."""
    now = runtime.now()
    current = active_run(session, user.id)
    if current is not None:
        since = current.started_at or current.created_at
        if since is not None and now - since <= stale_after(runtime):
            return current, False
        current.status = MatchRunStatus.FAILED.value
        current.finished_at = now
        current.error_code = "abandoned"
        current.error_message = "The refresh did not finish in time and was abandoned."
        session.commit()

    facts = load_candidate(session, user, now)
    if not facts.ready:
        raise ProfileNotReadyError

    run = MatchRun(user_id=user.id, status=MatchRunStatus.QUEUED.value, trigger=trigger.value)
    session.add(run)
    try:
        session.commit()
    except IntegrityError:  # another request created one at the same moment
        session.rollback()
        existing = active_run(session, user.id)
        if existing is None:
            raise
        return existing, False
    session.refresh(run)
    return run, True


# --------------------------------------------------------------------------- processing a refresh
class MatchRunner:
    def __init__(self, runtime: MatchRuntime) -> None:
        self._runtime = runtime
        self._config = runtime.config

    def process(self, run_id: uuid.UUID, *, final_attempt: bool = True) -> RunOutcome:
        session_factory = self._runtime.session_factory
        with session_factory() as session:
            claimed = session.execute(
                update(MatchRun)
                .where(MatchRun.id == run_id, MatchRun.status == MatchRunStatus.QUEUED.value)
                .values(
                    status=MatchRunStatus.RUNNING.value,
                    started_at=self._runtime.now(),
                    attempts=MatchRun.attempts + 1,
                )
            )
            session.commit()
            if claimed.rowcount != 1:
                logger.info("Match run not claimable (already processed or running): run_id=%s", run_id)
                return RunOutcome(run_id, "skipped")

            run = session.get(MatchRun, run_id)
            user = session.get(User, run.user_id) if run else None
            if run is None or user is None:
                return RunOutcome(run_id, "skipped")
            try:
                self._compute(session, run, user)
            except EmbeddingError as exc:
                session.rollback()
                requeue = exc.retryable and not final_attempt
                logger.warning(
                    "Match run embedding error: run_id=%s code=%s retry=%s", run_id, exc.code, requeue
                )
                return self._finish_failed(session, run_id, exc.code, exc.message, requeue=requeue)
            except ProfileNotReadyError:
                session.rollback()
                return self._finish_failed(
                    session, run_id, "profile_incomplete",
                    "Your profile has no skills, experience, or summary to match yet.", requeue=False,
                )
            except Exception as exc:
                session.rollback()
                # Type and id only: the message could contain profile or job text.
                logger.error("Match run failed unexpectedly: run_id=%s error=%s", run_id, type(exc).__name__)
                self._finish_failed(
                    session, run_id, "internal_error", "Matching failed because of a server error.", requeue=False
                )
                raise
            return RunOutcome(run_id, "succeeded")

    def _finish_failed(
        self, session: Session, run_id: uuid.UUID, code: str, message: str, *, requeue: bool
    ) -> RunOutcome:
        run = session.get(MatchRun, run_id)
        if run is not None:
            run.status = MatchRunStatus.QUEUED.value if requeue else MatchRunStatus.FAILED.value
            run.finished_at = None if requeue else self._runtime.now()
            run.error_code = code
            run.error_message = message[:500]
            session.commit()
        return RunOutcome(run_id, "requeued" if requeue else "failed", retryable=requeue, error_code=code)

    def _compute(self, session: Session, run: MatchRun, user: User) -> None:
        now = self._runtime.now()
        provider = self._runtime.provider()
        model = provider.model_name
        facts = load_candidate(session, user, now)
        if not facts.ready:
            raise ProfileNotReadyError

        jobs_service = JobService(session, now=now)
        visible = [jobs_service.visible_condition(user), jobs_service.listed_condition()]
        embeddings = EmbeddingService(session, provider)
        job_stats = embeddings.ensure_job_embeddings(visible)

        profile_hash = facts.fingerprint(model)
        vector = embeddings.candidate_embedding(user.id, facts.chunks, profile_hash)
        neighbours = nearest_jobs(
            session, vector, conditions=visible, model_name=model, limit=self._runtime.settings.match_candidate_pool
        )

        jobs = {
            job.id: job
            for job in session.scalars(select(Job).where(Job.id.in_([item.job_id for item in neighbours])))
        } if neighbours else {}
        existing = {match.job_id: match for match in session.scalars(select(JobMatch).where(JobMatch.user_id == user.id))}

        saved = 0
        keep: set[uuid.UUID] = set()
        for neighbour in neighbours:
            job = jobs.get(neighbour.job_id)
            if job is None:
                continue
            result = score_match(
                similarity=neighbour.similarity,
                candidate_skills=facts.skills,
                candidate_experience=facts.experience,
                work_entries=facts.work_entries,
                job=job_requirements(job),
                config=self._config,
            )
            values = {
                "run_id": run.id,
                "overall_score": result.overall,
                "semantic_score": result.semantic,
                "skill_score": result.skills,
                "experience_score": result.experience,
                "matched_skills": result.matched_skills,
                "missing_skills": result.missing_skills,
                "details": result.details,
                "profile_hash": profile_hash,
                "job_hash": neighbour.input_hash,
                "scoring_version": self._config.version,
                "embedding_model": model,
                "computed_at": now,
            }
            match = existing.get(job.id)
            if match is None:
                session.add(JobMatch(user_id=user.id, job_id=job.id, **values))
            else:
                for name, value in values.items():
                    setattr(match, name, value)
            keep.add(job.id)
            saved += 1

        removed_ids = [job_id for job_id in existing if job_id not in keep]
        if removed_ids:
            session.execute(
                delete(JobMatch).where(JobMatch.user_id == user.id, JobMatch.job_id.in_(removed_ids))
            )

        run.status = MatchRunStatus.SUCCEEDED.value
        run.finished_at = self._runtime.now()
        run.jobs_considered = len(neighbours)
        run.jobs_embedded = job_stats.embedded
        run.matches_saved = saved
        run.matches_removed = len(removed_ids)
        run.error_code = None
        run.error_message = None
        session.commit()
        logger.info(
            "Match run finished: run_id=%s considered=%s saved=%s removed=%s embedded=%s",
            run.id, len(neighbours), saved, len(removed_ids), job_stats.embedded,
        )


def users_needing_refresh(session: Session, limit: int) -> list[uuid.UUID]:
    """Users whose last successful refresh is older than a job or profile change.

    Used by the optional scheduled refresh. Only users who have refreshed at least
    once are considered (matching is never started for someone who did not ask).
    """
    latest_job_change = session.scalar(select(func.max(JobEmbedding.updated_at)))
    last_success = (
        select(MatchRun.user_id, func.max(MatchRun.finished_at).label("finished_at"))
        .where(MatchRun.status == MatchRunStatus.SUCCEEDED.value)
        .group_by(MatchRun.user_id)
        .subquery()
    )
    busy = select(MatchRun.user_id).where(MatchRun.status.in_(ACTIVE_RUN_STATUSES))
    profile_changed = (
        select(CandidateProfile.user_id)
        .where(CandidateProfile.user_id == last_success.c.user_id, CandidateProfile.updated_at > last_success.c.finished_at)
        .exists()
    )
    extraction_changed = (
        select(ResumeExtraction.user_id)
        .where(ResumeExtraction.user_id == last_success.c.user_id, ResumeExtraction.updated_at > last_success.c.finished_at)
        .exists()
    )
    conditions = [profile_changed, extraction_changed]
    if latest_job_change is not None:
        conditions.append(last_success.c.finished_at < latest_job_change)
    rows = session.execute(
        select(last_success.c.user_id)
        .where(last_success.c.user_id.not_in(busy), or_(*conditions))
        .order_by(last_success.c.finished_at)
        .limit(limit)
    )
    return [row[0] for row in rows]
