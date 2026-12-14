"""Database access for candidate profiles."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.candidate_profile import CandidateProfile


class CandidateProfileRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_for_user(self, user_id: uuid.UUID) -> CandidateProfile | None:
        return self._session.scalar(select(CandidateProfile).where(CandidateProfile.user_id == user_id))

    def add(self, profile: CandidateProfile) -> CandidateProfile:
        self._session.add(profile)
        self._session.flush()
        return profile
