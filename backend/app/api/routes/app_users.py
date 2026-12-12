import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from sqlmodel import select

from app import crud
from app.api.deps import CurrentAppUser, SessionDep
from app.models import (
    AppAccountDeletionConfirmation,
    AppAccountDeletionPolicyPublic,
    AppAccountDeletionRequestPublic,
    AppUserIdentity,
    AppUserProfileUpdate,
    AppUserWithIdentityPublic,
)
from app.services.account_deletion import (
    create_deletion_request,
    deletion_policy,
    get_deletion_request,
    lock_user_without_pending_deletion,
)
from app.services.app_identity import serialize_app_user

router = APIRouter(prefix="/app/users", tags=["app users"])


def _identity_for_user(
    *, session: SessionDep, app_user_id: uuid.UUID
) -> AppUserIdentity | None:
    return session.exec(
        select(AppUserIdentity).where(AppUserIdentity.app_user_id == app_user_id)
    ).first()


@router.get("/me", response_model=AppUserWithIdentityPublic)
def read_app_user_me(
    session: SessionDep,
    current_app_user: CurrentAppUser,
) -> Any:
    """
    Get the current App user profile.
    """
    return serialize_app_user(
        current_app_user,
        _identity_for_user(session=session, app_user_id=current_app_user.id),
    )


@router.patch("/me", response_model=AppUserWithIdentityPublic)
def update_app_user_me(
    *,
    session: SessionDep,
    current_app_user: CurrentAppUser,
    user_in: AppUserProfileUpdate,
) -> Any:
    """
    Update the current App user's nickname and avatar.
    """
    if user_in.nickname is not None and not user_in.nickname.strip():
        raise HTTPException(status_code=400, detail="Nickname cannot be empty")
    if user_in.avatar_url is not None and not user_in.avatar_url.strip():
        raise HTTPException(status_code=400, detail="Avatar URL cannot be empty")
    current_app_user = lock_user_without_pending_deletion(session, current_app_user)
    updated_user = crud.update_app_user_profile(
        session=session, app_user=current_app_user, user_in=user_in
    )
    return serialize_app_user(
        updated_user,
        _identity_for_user(session=session, app_user_id=updated_user.id),
    )


@router.get("/me/deletion-request", response_model=AppAccountDeletionRequestPublic)
def read_my_deletion_request(
    session: SessionDep,
    current_app_user: CurrentAppUser,
    response: Response,
) -> AppAccountDeletionRequestPublic:
    response.headers["Cache-Control"] = "private, no-store"
    request = get_deletion_request(session, current_app_user.id)
    if request is None:
        raise HTTPException(404, "Account deletion request not found")
    return AppAccountDeletionRequestPublic.model_validate(request)


@router.get("/me/deletion-policy", response_model=AppAccountDeletionPolicyPublic)
def read_account_deletion_policy(
    _current_app_user: CurrentAppUser,
    response: Response,
) -> AppAccountDeletionPolicyPublic:
    response.headers["Cache-Control"] = "private, no-store"
    return deletion_policy()


@router.post("/me/deletion-request", response_model=AppAccountDeletionRequestPublic)
def request_my_account_deletion(
    *,
    session: SessionDep,
    current_app_user: CurrentAppUser,
    response: Response,
    confirmation: AppAccountDeletionConfirmation,
) -> AppAccountDeletionRequestPublic:
    """Record an explicit request; never report cleanup as already complete."""
    if confirmation.confirm is not True:
        raise HTTPException(400, "Explicit confirmation is required")
    response.headers["Cache-Control"] = "private, no-store"
    request = create_deletion_request(session, current_app_user)
    return AppAccountDeletionRequestPublic.model_validate(request)
