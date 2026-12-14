"""Read a user's matches: list, detail, summary, and refresh runs.

Every query is filtered by the signed-in user. Matches for jobs that are no
longer listed (inactive or expired) are not listed. Staleness is computed on
read by comparing the fingerprints stored with each match to the current
profile, job, scoring settings, and embedding model.
"""

import math
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from app.matching.candidate import CandidateFacts
from app.matching.scoring import label_for
from app.models.job import Job
from app.models.job_match import ACTIVE_RUN_STATUSES, JobMatch, MatchRun, MatchRunStatus
from app.models.types import EMBEDDING_DIMENSIONS
from app.models.user import User
from app.rag.documents import job_fingerprint
from app.schemas.match import (
    ComponentRead,
    ComponentsRead,
    EmbeddingInfo,
    ExperienceBreakdown,
    FormulaRead,
    MatchDetail,
    MatchItem,
    MatchListParams,
    MatchListResponse,
    MatchRunRead,
    MatchSummaryRead,
    RelevantRole,
    SkillBreakdown,
    SkillCount,
    SkillRow,
)
from app.services.job_service import JobService
from app.services.match_runtime import MatchRuntime
from app.services.matching_service import load_candidate

TOP_SKILLS = 8
TOP_MATCHES_FOR_SKILLS = 50
LABEL_RANGES: dict[str, tuple[float, float]] = {
    "strong": (75.0, 100.1),
    "good": (60.0, 75.0),
    "fair": (40.0, 60.0),
    "low": (0.0, 40.0),
}


class MatchNotFoundError(Exception):
    pass


class RunNotFoundError(Exception):
    pass


def _component(raw: dict[str, Any] | None, fallback_weight: float) -> ComponentRead:
    raw = raw or {}
    score = raw.get("score")
    return ComponentRead(
        score=score,
        status="known" if raw.get("status") == "known" and score is not None else "unknown",
        weight=float(raw.get("weight", fallback_weight)),
        contribution=float(raw.get("contribution", 0.0)),
    )


def run_read(run: MatchRun) -> MatchRunRead:
    return MatchRunRead.model_validate(run, from_attributes=True)


class MatchQueryService:
    def __init__(self, db: Session, runtime: MatchRuntime) -> None:
        self._db = db
        self._runtime = runtime
        self._config = runtime.config
        self._now = runtime.now()
        self._jobs = JobService(db, now=self._now)
        self._model = runtime.provider().model_name

    # ------------------------------------------------------------------ helpers
    def _candidate(self, user: User) -> tuple[CandidateFacts, str]:
        facts = load_candidate(self._db, user, self._now)
        return facts, facts.fingerprint(self._model)

    def _base_conditions(self, user: User) -> list[ColumnElement[bool]]:
        return [JobMatch.user_id == user.id, self._jobs.visible_condition(user), self._jobs.listed_condition()]

    def _stale_reasons(self, match: JobMatch, job: Job, profile_hash: str) -> list[str]:
        reasons: list[str] = []
        if match.embedding_model != self._model:
            reasons.append("model_changed")
        else:
            if match.profile_hash != profile_hash:
                reasons.append("profile_changed")
            if match.job_hash != job_fingerprint(job, self._model):
                reasons.append("job_changed")
        if match.scoring_version != self._config.version:
            reasons.append("scoring_changed")
        return reasons

    def _formula(self) -> FormulaRead:
        return FormulaRead(
            weights=self._config.weights(),
            unknown_component_score=self._config.unknown_score,
            semantic_floor=self._config.semantic_floor,
            semantic_ceiling=self._config.semantic_ceiling,
            scoring_version=self._config.version,
        )

    def _item_fields(self, match: JobMatch, job: Job, source_count: int, profile_hash: str) -> dict[str, Any]:
        details = match.details or {}
        components = details.get("components") or {}
        weights = self._config.weights()
        skills = details.get("skills") or {}
        reasons = self._stale_reasons(match, job, profile_hash)
        return {
            "id": match.id,
            "job": self._jobs.to_summary(job, source_count),
            "overall_score": match.overall_score,
            "label": label_for(match.overall_score),
            "components": ComponentsRead(
                semantic=_component(components.get("semantic"), weights["semantic"]),
                skills=_component(components.get("skills"), weights["skills"]),
                experience=_component(components.get("experience"), weights["experience"]),
            ),
            "matched_skills": list(match.matched_skills or []),
            "missing_skills": list(match.missing_skills or []),
            "weak_skills": list(skills.get("weak") or []),
            "explanation": list(details.get("explanation") or []),
            "unknown_components": list(details.get("unknown_components") or []),
            "data_completeness": float(details.get("data_completeness", 0.0)),
            "is_stale": bool(reasons),
            "stale_reasons": reasons,
            "computed_at": match.computed_at,
        }

    # ------------------------------------------------------------------ list
    def list(self, user: User, params: MatchListParams) -> MatchListResponse:
        conditions = self._base_conditions(user)
        if params.min_score is not None:
            conditions.append(JobMatch.overall_score >= params.min_score)
        if params.label:
            conditions.append(
                or_(
                    *(
                        and_(JobMatch.overall_score >= LABEL_RANGES[label][0], JobMatch.overall_score < LABEL_RANGES[label][1])
                        for label in params.label
                    )
                )
            )
        if params.employment_type:
            conditions.append(Job.employment_type.in_(params.employment_type))
        if params.workplace_type:
            conditions.append(Job.workplace_type.in_(params.workplace_type))
        if params.country:
            conditions.append(Job.country == params.country)

        newest = func.coalesce(Job.posted_at, Job.created_at)
        query = select(JobMatch, Job).join(Job, Job.id == JobMatch.job_id).where(*conditions)
        if params.sort == "newest":
            query = query.order_by(newest.desc(), JobMatch.overall_score.desc(), JobMatch.id)
        else:
            query = query.order_by(JobMatch.overall_score.desc(), newest.desc(), JobMatch.id)

        total = self._db.scalar(
            select(func.count()).select_from(
                select(JobMatch.id).join(Job, Job.id == JobMatch.job_id).where(*conditions).subquery()
            )
        ) or 0
        rows = self._db.execute(query.offset((params.page - 1) * params.page_size).limit(params.page_size)).all()
        counts = self._jobs.listing_counts([job.id for _, job in rows])
        _, profile_hash = self._candidate(user) if rows else (None, "")
        return MatchListResponse(
            items=[MatchItem(**self._item_fields(match, job, counts.get(job.id, 0), profile_hash)) for match, job in rows],
            page=params.page,
            page_size=params.page_size,
            total=total,
            total_pages=max(1, math.ceil(total / params.page_size)),
            sort=params.sort,
        )

    # ------------------------------------------------------------------ detail
    def get(self, user: User, match_id: uuid.UUID) -> MatchDetail:
        row = self._db.execute(
            select(JobMatch, Job)
            .join(Job, Job.id == JobMatch.job_id)
            .where(JobMatch.id == match_id, JobMatch.user_id == user.id, self._jobs.visible_condition(user))
        ).first()
        if row is None:
            raise MatchNotFoundError
        match, job = row
        _, profile_hash = self._candidate(user)
        details = match.details or {}
        skills = details.get("skills") or {}
        experience = details.get("experience") or {}
        fields = self._item_fields(match, job, self._jobs.listing_counts([job.id]).get(job.id, 0), profile_hash)
        return MatchDetail(
            **fields,
            similarity=float(details.get("similarity", 0.0)),
            skills=SkillBreakdown(
                status="known" if skills.get("status") == "known" else "unknown",
                basis=skills.get("basis", "none"),
                score=skills.get("score"),
                required=[SkillRow.model_validate(row) for row in skills.get("required") or []],
                preferred=[SkillRow.model_validate(row) for row in skills.get("preferred") or []],
                note=skills.get("note"),
            ),
            experience=ExperienceBreakdown(
                status="known" if experience.get("status") == "known" else "unknown",
                fit=experience.get("fit", "job_unspecified"),
                score=experience.get("score"),
                required_min_years=experience.get("required_min_years"),
                required_max_years=experience.get("required_max_years"),
                candidate_min_years=float(experience.get("candidate_min_years", 0.0)),
                candidate_max_years=experience.get("candidate_max_years"),
                candidate_exact=bool(experience.get("candidate_exact", False)),
                undated_entries=int(experience.get("undated_entries", 0)),
                relevant_roles=[RelevantRole.model_validate(role) for role in experience.get("relevant_roles") or []],
                note=experience.get("note"),
            ),
            candidate_unrecognised_skills=list(details.get("candidate_unrecognised_skills") or []),
            formula=self._formula(),
        )

    # ------------------------------------------------------------------ runs
    def get_run(self, user: User, run_id: uuid.UUID) -> MatchRunRead:
        run = self._db.scalar(select(MatchRun).where(MatchRun.id == run_id, MatchRun.user_id == user.id))
        if run is None:
            raise RunNotFoundError
        return run_read(run)

    # ------------------------------------------------------------------ summary
    def summary(self, user: User) -> MatchSummaryRead:
        facts, profile_hash = self._candidate(user)
        rows = self._db.execute(
            select(JobMatch, Job)
            .join(Job, Job.id == JobMatch.job_id)
            .where(*self._base_conditions(user))
            .order_by(JobMatch.overall_score.desc(), JobMatch.id)
        ).all()

        by_label = {"strong": 0, "good": 0, "fair": 0, "low": 0}
        reasons: set[str] = set()
        stale = 0
        matched: Counter[str] = Counter()
        missing: Counter[str] = Counter()
        for index, (match, job) in enumerate(rows):
            by_label[label_for(match.overall_score)] += 1
            match_reasons = self._stale_reasons(match, job, profile_hash)
            if match_reasons:
                stale += 1
                reasons.update(match_reasons)
            if index < TOP_MATCHES_FOR_SKILLS:
                matched.update(match.matched_skills or [])
                missing.update(match.missing_skills or [])

        runs = list(
            self._db.scalars(
                select(MatchRun).where(MatchRun.user_id == user.id).order_by(MatchRun.created_at.desc()).limit(20)
            )
        )
        active = next((run for run in runs if run.status in ACTIVE_RUN_STATUSES), None)
        last = next((run for run in runs if run.status not in ACTIVE_RUN_STATUSES), None)
        last_success = next((run for run in runs if run.status == MatchRunStatus.SUCCEEDED.value), None)
        active_jobs = self._db.scalar(
            select(func.count()).select_from(Job).where(self._jobs.visible_condition(user), self._jobs.listed_condition())
        ) or 0

        def top(counter: Counter[str]) -> list[SkillCount]:
            ordered = sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:TOP_SKILLS]
            return [SkillCount(name=name, count=count) for name, count in ordered]

        order = ["profile_changed", "job_changed", "scoring_changed", "model_changed"]
        return MatchSummaryRead(
            has_profile=facts.has_profile,
            profile_ready=facts.ready,
            profile_gaps=facts.missing,  # type: ignore[arg-type]
            total_matches=len(rows),
            by_label=by_label,  # type: ignore[arg-type]
            stale_matches=stale,
            stale_reasons=[reason for reason in order if reason in reasons],  # type: ignore[misc]
            last_run=run_read(last) if last else None,
            active_run=run_read(active) if active else None,
            last_success_at=last_success.finished_at if last_success else None,
            top_matched_skills=top(matched),
            top_missing_skills=top(missing),
            active_jobs=active_jobs,
            embedding=EmbeddingInfo(
                provider=self._runtime.settings.embedding_provider,
                model=self._model,
                dimensions=EMBEDDING_DIMENSIONS,
            ),
            formula=self._formula(),
        )
