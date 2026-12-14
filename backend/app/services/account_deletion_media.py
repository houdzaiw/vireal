"""Manual, retryable purge of account-owned hosted media.

This is one step of deletion fulfillment. It does not erase financial records,
external identity, legacy URL media, or complete the deletion request.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func
from sqlmodel import Session, col, select

from app.models import (
    AppAccountDeletionRequest,
    AppOrder,
    AppPaymentCase,
    AppUpload,
    AppUser,
    AppVideoTask,
)
from app.services.storage import ImageStorage

INFLIGHT_TASK_STATUSES = (
    "submitting",
    "submission_unknown",
    "pending",
    "running",
    "rendering_demo",
    "saving",
    "processing",  # Historical status.
)
TERMINAL_TASK_STATUSES = ("succeeded", "failed", "canceled", "expired")


def _require_owned_key(key: str, kind: str, app_user_id: uuid.UUID) -> None:
    # Local storage uses images/... or videos/...; R2 can prepend a fixed
    # namespace. Only the final path components identify account ownership.
    parts = key.split("/")
    if (
        len(parts) < 3
        or any(part in ("", ".", "..") or "\\" in part for part in parts)
        or parts[-3] != kind
        or parts[-2] != str(app_user_id)
    ):
        raise HTTPException(409, "Stored media ownership needs manual review")


@dataclass(frozen=True)
class HostedMediaPurgeResult:
    uploads_deleted: int
    video_outputs_deleted: int
    remaining_uploads: int
    remaining_video_outputs: int


def purge_account_hosted_media(
    session: Session,
    request_id: uuid.UUID,
    storage: ImageStorage,
    *,
    batch_size: int = 50,
    on_deleted: Callable[[Session, str, uuid.UUID], None] | None = None,
) -> HostedMediaPurgeResult:
    """Delete a bounded batch after intake; call again until both remain zero.

    The caller supplies a trusted storage implementation. Each successful
    object deletion is committed separately so a later storage failure leaves
    its database pointer intact for a retry. A database failure after object
    deletion is also safe to retry because delete_object is idempotent.
    """
    if not 1 <= batch_size <= 100:
        raise ValueError("batch_size must be between 1 and 100")
    request = session.get(AppAccountDeletionRequest, request_id)
    if request is None or request.app_user_id is None or request.status == "completed":
        raise HTTPException(409, "Open account deletion request required")
    app_user_id = request.app_user_id
    user = session.exec(
        select(AppUser).where(AppUser.id == app_user_id).with_for_update()
    ).first()
    if user is None or not user.payment_hold:
        raise HTTPException(409, "Account deletion intake has not frozen writes")
    active = session.exec(
        select(func.count())
        .select_from(AppVideoTask)
        .where(
            AppVideoTask.app_user_id == app_user_id,
            col(AppVideoTask.status).in_(INFLIGHT_TASK_STATUSES),
        )
    ).one()
    pending_review = session.exec(
        select(func.count())
        .select_from(AppVideoTask)
        .where(
            AppVideoTask.app_user_id == app_user_id,
            AppVideoTask.delivery_review_status == "pending",
            col(AppVideoTask.output_object_key).is_not(None),
        )
    ).one()
    unknown_output_status = session.exec(
        select(func.count())
        .select_from(AppVideoTask)
        .where(
            AppVideoTask.app_user_id == app_user_id,
            col(AppVideoTask.output_object_key).is_not(None),
            ~col(AppVideoTask.status).in_(TERMINAL_TASK_STATUSES),
        )
    ).one()
    open_payment_cases = session.exec(
        select(func.count())
        .select_from(AppPaymentCase)
        .where(
            AppPaymentCase.app_user_id == app_user_id,
            AppPaymentCase.status != "resolved",
        )
    ).one()
    reconciling_orders = session.exec(
        select(func.count())
        .select_from(AppOrder)
        .where(
            AppOrder.app_user_id == app_user_id,
            col(AppOrder.next_reconcile_at).is_not(None),
        )
    ).one()
    if (
        active
        or pending_review
        or unknown_output_status
        or open_payment_cases
        or reconciling_orders
    ):
        raise HTTPException(409, "Settle tasks, reviews and payments first")

    uploads_deleted = 0
    video_outputs_deleted = 0
    uploads = session.exec(
        select(AppUpload)
        .where(AppUpload.app_user_id == app_user_id, AppUpload.status != "deleted")
        .order_by(col(AppUpload.id))
        .with_for_update()
        .limit(batch_size)
    ).all()
    for upload in uploads:
        _require_owned_key(upload.object_key, "images", app_user_id)
        storage.delete_object(upload.object_key)
        upload.status = "deleted"
        upload.deleted_at = datetime.now(UTC)
        if upload.review_status == "pending":
            upload.review_status = "expired"
        session.add(upload)
        if on_deleted is not None:
            on_deleted(session, "upload", upload.id)
        session.commit()
        uploads_deleted += 1

    remaining_capacity = batch_size - uploads_deleted
    if remaining_capacity:
        tasks = session.exec(
            select(AppVideoTask)
            .where(
                AppVideoTask.app_user_id == app_user_id,
                col(AppVideoTask.output_object_key).is_not(None),
            )
            .order_by(col(AppVideoTask.id))
            .with_for_update()
            .limit(remaining_capacity)
        ).all()
        for task in tasks:
            assert task.output_object_key is not None
            _require_owned_key(task.output_object_key, "videos", app_user_id)
            storage.delete_object(task.output_object_key)
            task.output_object_key = None
            task.provider_output_url = None
            task.deleted_at = datetime.now(UTC)
            task.updated_at = task.deleted_at
            session.add(task)
            if on_deleted is not None:
                on_deleted(session, "video_output", task.id)
            session.commit()
            video_outputs_deleted += 1

    remaining_uploads = session.exec(
        select(func.count())
        .select_from(AppUpload)
        .where(AppUpload.app_user_id == app_user_id, AppUpload.status != "deleted")
    ).one()
    remaining_video_outputs = session.exec(
        select(func.count())
        .select_from(AppVideoTask)
        .where(
            AppVideoTask.app_user_id == app_user_id,
            col(AppVideoTask.output_object_key).is_not(None),
        )
    ).one()
    return HostedMediaPurgeResult(
        uploads_deleted=uploads_deleted,
        video_outputs_deleted=video_outputs_deleted,
        remaining_uploads=remaining_uploads,
        remaining_video_outputs=remaining_video_outputs,
    )
