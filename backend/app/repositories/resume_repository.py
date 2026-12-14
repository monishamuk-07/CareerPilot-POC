"""Database access for resumes and their extractions.

Every user-facing lookup takes the owner's id, so a resume id alone can never
load someone else's data.
"""

import uuid
from datetime import datetime

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.resume import Resume, ResumeStatus
from app.models.resume_extraction import ResumeExtraction


class ResumeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ---------------------------------------------------------------- owner-scoped reads
    def get_for_user(self, resume_id: uuid.UUID, user_id: uuid.UUID) -> Resume | None:
        return self._session.scalar(
            select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
        )

    def list_for_user(self, user_id: uuid.UUID, limit: int = 100) -> list[Resume]:
        return list(
            self._session.scalars(
                select(Resume)
                .where(Resume.user_id == user_id)
                .order_by(Resume.created_at.desc(), Resume.id.desc())
                .limit(limit)
            )
        )

    def count_for_user(self, user_id: uuid.UUID) -> int:
        return self._session.scalar(select(func.count()).where(Resume.user_id == user_id)) or 0

    def count_pending_for_user(self, user_id: uuid.UUID) -> int:
        return (
            self._session.scalar(
                select(func.count()).where(
                    Resume.user_id == user_id,
                    Resume.processing_status.in_(
                        [ResumeStatus.UPLOADED.value, ResumeStatus.PROCESSING.value]
                    ),
                )
            )
            or 0
        )

    def extraction_resume_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        return set(
            self._session.scalars(
                select(ResumeExtraction.resume_id).where(ResumeExtraction.user_id == user_id)
            )
        )

    def get_extraction_for_user(
        self, resume_id: uuid.UUID, user_id: uuid.UUID
    ) -> ResumeExtraction | None:
        return self._session.scalar(
            select(ResumeExtraction).where(
                ResumeExtraction.resume_id == resume_id, ResumeExtraction.user_id == user_id
            )
        )

    def latest_extracted_resume(
        self, user_id: uuid.UUID, exclude: uuid.UUID | None = None
    ) -> Resume | None:
        query = (
            select(Resume)
            .join(ResumeExtraction, ResumeExtraction.resume_id == Resume.id)
            .where(Resume.user_id == user_id)
            .order_by(Resume.created_at.desc(), Resume.id.desc())
            .limit(1)
        )
        if exclude is not None:
            query = query.where(Resume.id != exclude)
        return self._session.scalar(query)

    # ---------------------------------------------------------------- writes
    def add(self, resume: Resume) -> Resume:
        self._session.add(resume)
        self._session.flush()
        return resume

    def delete(self, resume: Resume) -> None:
        self._session.delete(resume)
        self._session.flush()

    # ---------------------------------------------------------------- worker-side (no user context)
    def get(self, resume_id: uuid.UUID) -> Resume | None:
        return self._session.get(Resume, resume_id)

    def claim_for_processing(self, resume_id: uuid.UUID, now: datetime, stale_before: datetime) -> bool:
        """Atomically move a resume to ``processing``.

        Succeeds only for ``uploaded`` resumes, or ``processing`` ones whose
        worker has been silent since ``stale_before`` (crashed or killed). A
        duplicate or redelivered task therefore finds nothing to claim.
        """
        result = self._session.execute(
            update(Resume)
            .where(
                Resume.id == resume_id,
                or_(
                    Resume.processing_status == ResumeStatus.UPLOADED.value,
                    and_(
                        Resume.processing_status == ResumeStatus.PROCESSING.value,
                        Resume.processing_started_at < stale_before,
                    ),
                ),
            )
            .values(
                processing_status=ResumeStatus.PROCESSING.value,
                processing_started_at=now,
                attempt_count=Resume.attempt_count + 1,
                error_code=None,
                extraction_error=None,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    def get_extraction(self, resume_id: uuid.UUID) -> ResumeExtraction | None:
        return self._session.scalar(
            select(ResumeExtraction).where(ResumeExtraction.resume_id == resume_id)
        )
