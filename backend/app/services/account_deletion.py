import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlmodel import Session, select

from app.core.config import settings
from app.models import (
    AppAccountDeletionPolicyPublic,
    AppAccountDeletionRequest,
    AppUser,
)


def deletion_policy() -> AppAccountDeletionPolicyPublic:
    days = settings.APP_ACCOUNT_DELETION_DAYS
    notice = (settings.APP_ACCOUNT_DELETION_RETENTION_NOTICE or "").strip()
    if days is None or not notice:
        raise HTTPException(
            503,
            "Account deletion processing policy is not configured",
        )
    return AppAccountDeletionPolicyPublic(processing_days=days, retention_notice=notice)


def get_deletion_request(
    session: Session, app_user_id: uuid.UUID
) -> AppAccountDeletionRequest | None:
    return session.exec(
        select(AppAccountDeletionRequest).where(
            AppAccountDeletionRequest.app_user_id == app_user_id
        )
    ).first()


def lock_user_without_pending_deletion(session: Session, app_user: AppUser) -> AppUser:
    """Serialize a new write with deletion intake on the shared user row."""
    locked = session.exec(
        select(AppUser)
        .where(AppUser.id == app_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if get_deletion_request(session, locked.id) is not None:
        raise HTTPException(409, "Account deletion is pending")
    return locked


def create_deletion_request(
    session: Session, app_user: AppUser
) -> AppAccountDeletionRequest:
    # The same user row lock serializes this request with new payments,
    # uploads and generation. Existing order settlement remains possible.
    locked = session.exec(
        select(AppUser)
        .where(AppUser.id == app_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    existing = get_deletion_request(session, locked.id)
    if existing is not None:
        if not locked.payment_hold:
            locked.payment_hold = True
            locked.updated_at = datetime.now(UTC)
            session.add(locked)
            session.commit()
        return existing

    policy = deletion_policy()

    now = datetime.now(UTC)
    request = AppAccountDeletionRequest(
        app_user_id=locked.id,
        status="requested",
        retention_notice=policy.retention_notice,
        requested_at=now,
        due_at=now + timedelta(days=policy.processing_days),
    )
    # This existing guard prevents new money and generation activity while a
    # request is pending. The cleanup process must preserve required history.
    locked.payment_hold = True
    locked.updated_at = now
    session.add(locked)
    session.add(request)
    session.commit()
    session.refresh(request)
    return request
