"""The signed-in user's candidate profile. There is no route that takes a user id."""

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUser, DbSession, no_store, require_csrf
from app.schemas.profile import ProfileRead, ProfileUpdate
from app.services.profile_service import ProfileService

router = APIRouter(prefix="/profiles", tags=["profiles"], dependencies=[Depends(no_store)])


@router.get("/me", response_model=ProfileRead, summary="Your candidate profile with field provenance")
def read_my_profile(current_user: CurrentUser, db: DbSession) -> ProfileRead:
    return ProfileService(db).get_profile(current_user)


@router.patch(
    "/me",
    response_model=ProfileRead,
    summary="Correct or confirm profile fields, or reset them to the AI value",
    dependencies=[Depends(require_csrf)],
    responses={401: {"description": "Not authenticated"}, 403: {"description": "Bad CSRF token"}},
)
def update_my_profile(changes: ProfileUpdate, current_user: CurrentUser, db: DbSession) -> ProfileRead:
    return ProfileService(db).update_profile(current_user, changes)
