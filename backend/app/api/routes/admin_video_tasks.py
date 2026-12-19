"""Restricted operations for the current paid H5 task lifecycle."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import and_, func, or_
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import Field, SQLModel, col, select
from starlette.background import BackgroundTask

from app import crud
from app.api.deps import (
    SessionDep,
    get_current_active_superuser,
    require_cloudflare_access,
)
from app.core.config import settings
from app.models import (
    AppAdminOperationLog,
    AppCoinLedger,
    AppCoinLedgerPublic,
    AppUpload,
    AppUser,
    AppVideoTask,
    User,
)
from app.services.account_deletion import lock_user_without_pending_deletion
from app.services.coin_wallet import refund_video_task
from app.services.storage import ImageStorageError, get_image_storage
from app.services.video_task_reconciliation import (
    PROVIDER_ACTIVE_STATUSES,
    VideoTaskStateError,
    lock_task,
    reconcile_task,
)

router = APIRouter(
    prefix="/admin/app/video-tasks",
    tags=["admin video tasks"],
    dependencies=[
        Depends(require_cloudflare_access),
        Depends(get_current_active_superuser),
    ],
)


class AdminVideoTaskPublic(SQLModel):
    id: uuid.UUID
    app_user_id: uuid.UUID
    upload_ids: list[uuid.UUID] = Field(default_factory=list)
    effect_id: uuid.UUID | None
    template_id: str
    model: str
    provider: str
    provider_task_id: str | None
    status: str
    delivery_review_status: str
    duration: int
    coin_cost_snapshot: int | None
    coin_refunded_at: datetime | None
    provider_last_checked_at: datetime | None
    provider_next_check_at: datetime | None
    submission_attempted_at: datetime | None
    real_submission_counted_at: datetime | None
    created_at: datetime | None
    updated_at: datetime | None
    completed_at: datetime | None
    expires_at: datetime
    error: str | None
    needs_review: bool = False
    ledger: list[AppCoinLedgerPublic] = Field(default_factory=list)


class AdminVideoTasksPublic(SQLModel):
    data: list[AdminVideoTaskPublic]
    count: int


class AdminVideoTaskAction(SQLModel):
    reason: str = Field(min_length=5, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=120)


class AdminVideoTaskResolve(AdminVideoTaskAction):
    resolution: Literal["not_submitted", "failed", "canceled", "unavailable"]
    evidence: str = Field(min_length=10, max_length=1000)
    provider_confirmed: Literal[True]


VideoReviewCheck = Literal["subject_continuity", "requested_motion", "visual_quality"]
REQUIRED_VIDEO_REVIEW_CHECKS = frozenset(
    {"subject_continuity", "requested_motion", "visual_quality"}
)


class AdminVideoTaskContentReview(AdminVideoTaskAction):
    decision: Literal["approve", "reject"]
    review_checks: list[VideoReviewCheck] = Field(default_factory=list)


def _review_filter() -> ColumnElement[bool]:
    now = datetime.now(UTC)
    return or_(
        col(AppVideoTask.delivery_review_status) == "pending",
        col(AppVideoTask.status) == "submission_unknown",
        and_(
            col(AppVideoTask.status) == "saving",
            col(AppVideoTask.worker_attempts) >= settings.VIDEO_WORKER_MAX_ATTEMPTS,
        ),
        and_(
            col(AppVideoTask.status).in_((*PROVIDER_ACTIVE_STATUSES, "saving")),
            col(AppVideoTask.created_at) < now - timedelta(minutes=15),
        ),
        and_(
            col(AppVideoTask.status) == "expired",
            col(AppVideoTask.completed_at).is_(None),
            col(AppVideoTask.coin_cost_snapshot) > 0,
            col(AppVideoTask.coin_refunded_at).is_(None),
        ),
    )


def _serialize(session: SessionDep, task: AppVideoTask) -> AdminVideoTaskPublic:
    payload = AdminVideoTaskPublic.model_validate(task)
    payload.upload_ids = [
        uuid.UUID(value) for value in json.loads(task.upload_ids_json)
    ]
    payload.needs_review = bool(
        session.exec(
            select(AppVideoTask.id).where(AppVideoTask.id == task.id, _review_filter())
        ).first()
    )
    payload.ledger = [
        AppCoinLedgerPublic.model_validate(row)
        for row in session.exec(
            select(AppCoinLedger)
            .where(AppCoinLedger.task_id == task.id)
            .order_by(col(AppCoinLedger.created_at))
        ).all()
    ]
    return payload


def _get_task(session: SessionDep, task_id: uuid.UUID) -> AppVideoTask:
    task = lock_task(session, task_id)
    if task is None:
        raise HTTPException(404, "Video task not found")
    return task


def _duplicate(
    session: SessionDep, task_id: uuid.UUID, action: str, body: AdminVideoTaskAction
) -> bool:
    logs = session.exec(
        select(AppAdminOperationLog).where(
            AppAdminOperationLog.target_id == task_id,
            AppAdminOperationLog.target_type == "video_task",
            AppAdminOperationLog.action == action,
        )
    ).all()
    expected = body.model_dump()
    for log in logs:
        details = json.loads(log.details_json)
        if details.get("idempotency_key") == body.idempotency_key:
            if details.get("request") != expected:
                raise HTTPException(
                    409, "Idempotency key belongs to a different operation"
                )
            return True
    return False


def _audit(
    session: SessionDep,
    admin: User,
    task: AppVideoTask,
    action: str,
    body: AdminVideoTaskAction,
) -> None:
    crud.create_app_admin_operation_log(
        session=session,
        admin_user=admin,
        action=action,
        target_type="video_task",
        target_id=task.id,
        summary=body.reason,
        details={
            "idempotency_key": body.idempotency_key,
            "request": body.model_dump(),
            "status": task.status,
            "coin_refunded": task.coin_refunded_at is not None,
            "provider_task_id": task.provider_task_id,
        },
    )


@router.get("", response_model=AdminVideoTasksPublic)
def read_video_tasks(
    session: SessionDep,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=100),
    status: str | None = None,
    app_user_id: uuid.UUID | None = None,
    needs_review: bool = False,
) -> AdminVideoTasksPublic:
    statement = select(AppVideoTask)
    count_statement = select(func.count()).select_from(AppVideoTask)
    filters: list[ColumnElement[bool]] = []
    if status:
        filters.append(col(AppVideoTask.status) == status)
    if app_user_id:
        filters.append(col(AppVideoTask.app_user_id) == app_user_id)
    if needs_review:
        filters.append(_review_filter())
    rows = session.exec(
        statement.where(*filters)
        .order_by(col(AppVideoTask.created_at).desc())
        .offset(skip)
        .limit(limit)
    ).all()
    return AdminVideoTasksPublic(
        data=[_serialize(session, row) for row in rows],
        count=session.exec(count_statement.where(*filters)).one(),
    )


@router.get("/{task_id}", response_model=AdminVideoTaskPublic)
def read_video_task(session: SessionDep, task_id: uuid.UUID) -> AdminVideoTaskPublic:
    return _serialize(session, _get_task(session, task_id))


@router.get("/{task_id}/review-video", response_class=StreamingResponse)
def read_video_for_review(
    session: SessionDep,
    task_id: uuid.UUID,
    current_admin: User = Depends(get_current_active_superuser),
) -> StreamingResponse:
    task = session.get(AppVideoTask, task_id)
    if task is None:
        raise HTTPException(404, "Video task not found")
    if (
        task.status != "succeeded"
        or task.delivery_review_status != "pending"
        or not task.output_object_key
        or task.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(409, "Video is not awaiting content review")
    try:
        video = get_image_storage().open_video(task.output_object_key)
    except ImageStorageError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    try:
        crud.create_app_admin_operation_log(
            session=session,
            admin_user=current_admin,
            action="video_task.review_video_opened",
            target_type="video_task",
            target_id=task.id,
            summary="Private output video preview opened",
        )
    except Exception:
        video.close()
        raise
    return StreamingResponse(
        video.chunks,
        media_type="video/mp4",
        headers={
            "Content-Length": str(video.size),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
        background=BackgroundTask(video.close),
    )


@router.get("/{task_id}/review-source-image/{upload_id}", response_class=Response)
def read_source_image_for_review(
    session: SessionDep,
    task_id: uuid.UUID,
    upload_id: uuid.UUID,
    current_admin: User = Depends(get_current_active_superuser),
) -> Response:
    task = session.get(AppVideoTask, task_id)
    if task is None:
        raise HTTPException(404, "Video task not found")
    if (
        task.status != "succeeded"
        or task.delivery_review_status != "pending"
        or task.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(409, "Video is not awaiting content review")
    if str(upload_id) not in json.loads(task.upload_ids_json):
        raise HTTPException(404, "Source image does not belong to this task")
    upload = session.get(AppUpload, upload_id)
    if (
        upload is None
        or upload.app_user_id != task.app_user_id
        or upload.status != "active"
        or upload.review_status != "approved"
        or upload.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(409, "Source image is unavailable for review")
    try:
        image = get_image_storage().read_app_image(upload.url)
    except ImageStorageError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    crud.create_app_admin_operation_log(
        session=session,
        admin_user=current_admin,
        action="video_task.review_source_image_opened",
        target_type="video_task",
        target_id=task.id,
        summary="Private source image preview opened for output review",
        details={"upload_id": str(upload_id)},
    )
    return Response(
        content=image.content,
        media_type=image.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{task_id}/content-review", response_model=AdminVideoTaskPublic)
def review_video_delivery(
    session: SessionDep,
    task_id: uuid.UUID,
    body: AdminVideoTaskContentReview,
    current_admin: User = Depends(get_current_active_superuser),
) -> AdminVideoTaskPublic:
    task = _get_task(session, task_id)
    if _duplicate(session, task_id, "video_task.content_review", body):
        return _serialize(session, task)
    if (
        task.status != "succeeded"
        or task.delivery_review_status != "pending"
        or not task.output_object_key
        or task.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(409, "Video is not awaiting content review")
    now = datetime.now(UTC)
    if body.decision == "reject":
        debit = session.exec(
            select(AppCoinLedger).where(
                AppCoinLedger.task_id == task.id,
                AppCoinLedger.entry_type == "generation_debit",
            )
        ).first()
        if task.coin_cost_snapshot and (
            debit is None or debit.delta != -task.coin_cost_snapshot
        ):
            raise HTTPException(
                409, "Original task debit must be verified before refund"
            )
        try:
            get_image_storage().delete_object(task.output_object_key)
        except ImageStorageError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc
        refund_video_task(
            session=session, task=task, reason="作品未通过内容审核，金币退回"
        )
        task.output_object_key = None
        task.provider_output_url = None
        task.status = "failed"
        task.error = "作品未通过内容审核"
        task.delivery_review_status = "rejected"
    else:
        owner = session.get(AppUser, task.app_user_id)
        if owner is None:
            raise HTTPException(409, "Video owner is unavailable")
        lock_user_without_pending_deletion(session, owner)
        preview = session.exec(
            select(AppAdminOperationLog.id).where(
                AppAdminOperationLog.admin_user_id == current_admin.id,
                AppAdminOperationLog.target_type == "video_task",
                AppAdminOperationLog.target_id == task.id,
                AppAdminOperationLog.action == "video_task.review_video_opened",
                col(AppAdminOperationLog.created_at) >= now - timedelta(minutes=15),
            )
        ).first()
        if preview is None:
            raise HTTPException(409, "Open the private video before approval")
        source_previews = session.exec(
            select(AppAdminOperationLog.details_json).where(
                AppAdminOperationLog.admin_user_id == current_admin.id,
                AppAdminOperationLog.target_type == "video_task",
                AppAdminOperationLog.target_id == task.id,
                AppAdminOperationLog.action == "video_task.review_source_image_opened",
                col(AppAdminOperationLog.created_at) >= now - timedelta(minutes=15),
            )
        ).all()
        opened_upload_ids = {
            json.loads(details).get("upload_id") for details in source_previews
        }
        source_ids = set(json.loads(task.upload_ids_json))
        if not source_ids or not source_ids.issubset(opened_upload_ids):
            raise HTTPException(409, "Open every source image before approval")
        if (
            len(body.review_checks) != len(REQUIRED_VIDEO_REVIEW_CHECKS)
            or set(body.review_checks) != REQUIRED_VIDEO_REVIEW_CHECKS
        ):
            raise HTTPException(422, "Complete the video quality review checklist")
        task.delivery_review_status = "approved"
    task.delivery_reviewed_at = now
    task.delivery_reviewed_by_admin_id = current_admin.id
    task.delivery_review_note = body.reason.strip()
    task.updated_at = now
    session.add(task)
    _audit(session, current_admin, task, "video_task.content_review", body)
    return _serialize(session, task)


@router.post("/{task_id}/reconcile", response_model=AdminVideoTaskPublic)
async def reconcile_video_task(
    session: SessionDep,
    task_id: uuid.UUID,
    body: AdminVideoTaskAction,
    current_admin: User = Depends(get_current_active_superuser),
) -> AdminVideoTaskPublic:
    task = _get_task(session, task_id)
    if _duplicate(session, task_id, "video_task.reconcile", body):
        return _serialize(session, task)
    if not task.provider_task_id:
        raise HTTPException(
            409, "No prediction ID: obtain provider evidence; do not retry generation"
        )
    try:
        task = await reconcile_task(session=session, task_id=task_id)
    except VideoTaskStateError as exc:
        raise HTTPException(409, str(exc)) from exc
    # A concurrent administrative retry can finish while the provider GET runs.
    if not _duplicate(session, task_id, "video_task.reconcile", body):
        _audit(session, current_admin, task, "video_task.reconcile", body)
    session.commit()
    return _serialize(session, task)


@router.post("/{task_id}/resolve", response_model=AdminVideoTaskPublic)
def resolve_video_task(
    session: SessionDep,
    task_id: uuid.UUID,
    body: AdminVideoTaskResolve,
    current_admin: User = Depends(get_current_active_superuser),
) -> AdminVideoTaskPublic:
    task = _get_task(session, task_id)
    if _duplicate(session, task_id, "video_task.resolve", body):
        return _serialize(session, task)
    historical_unknown = task.status == "expired" and task.completed_at is None
    if task.deleted_at is not None or (
        task.status not in (*PROVIDER_ACTIVE_STATUSES, "saving")
        and not historical_unknown
    ):
        raise HTTPException(
            409, "Task is already settled; it cannot be manually rewritten"
        )
    now = datetime.now(UTC)
    if (
        task.status == "submitting"
        and task.submission_attempted_at
        and task.submission_attempted_at > now - timedelta(minutes=2)
    ):
        raise HTTPException(
            409, "Submission is still in flight; verify it before resolving"
        )
    if task.worker_locked_at and task.worker_locked_at > now - timedelta(minutes=10):
        raise HTTPException(
            409, "Video persistence is in progress; reconcile before resolving"
        )
    if body.resolution == "not_submitted" and (
        task.provider_task_id or task.real_submission_counted_at
    ):
        raise HTTPException(
            409, "An accepted prediction cannot be classified as not submitted"
        )
    # Verify an actual debit before any compensation, not just a client amount.
    debit = session.exec(
        select(AppCoinLedger).where(
            AppCoinLedger.task_id == task.id,
            AppCoinLedger.entry_type == "generation_debit",
        )
    ).first()
    if task.coin_cost_snapshot and (
        debit is None or debit.delta != -task.coin_cost_snapshot
    ):
        raise HTTPException(
            409, "Original task debit must be verified before settlement"
        )
    if body.resolution != "not_submitted" and task.real_submission_counted_at is None:
        task.real_submission_counted_at = now
    task.status = "canceled" if body.resolution == "canceled" else "failed"
    task.error = "Confirmed manual resolution; see audited provider evidence"
    task.completed_at = now
    task.updated_at = now
    task.provider_next_check_at = None
    task.next_attempt_at = None
    task.provider_output_url = None
    refund_video_task(session=session, task=task)
    session.add(task)
    _audit(session, current_admin, task, "video_task.resolve", body)
    session.commit()
    return _serialize(session, task)
