"""Restricted review of user source images before hosted generation."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import func
from sqlmodel import Field, SQLModel, col, select

from app import crud
from app.api.deps import (
    SessionDep,
    get_current_active_superuser,
    require_cloudflare_access,
)
from app.core.config import settings
from app.models import (
    AppAdminOperationLog,
    AppEffect,
    AppEffectCategory,
    AppUpload,
    AppUser,
    User,
)
from app.services.account_deletion import lock_user_without_pending_deletion
from app.services.storage import ImageStorageError, get_image_storage


def require_upload_review_access(request: Request) -> None:
    if settings.ENVIRONMENT != "local" and not settings.CLOUDFLARE_ACCESS_REQUIRED:
        raise HTTPException(503, "Source image review requires Cloudflare Access")
    require_cloudflare_access(request)


router = APIRouter(
    prefix="/admin/app/uploads",
    tags=["admin upload reviews"],
    dependencies=[
        Depends(require_upload_review_access),
        Depends(get_current_active_superuser),
    ],
)


class AdminUploadPublic(SQLModel):
    id: uuid.UUID
    app_user_id: uuid.UUID
    effect_id: uuid.UUID | None
    effect_slug: str | None = None
    effect_title: str | None = None
    category_slug: str | None = None
    content_type: str
    size: int
    rights_confirmed: bool
    status: str
    review_status: str
    created_at: datetime | None
    expires_at: datetime
    reviewed_at: datetime | None
    reviewed_by_admin_id: uuid.UUID | None
    review_note: str | None


class AdminUploadsPublic(SQLModel):
    data: list[AdminUploadPublic]
    count: int


UploadReviewCheck = Literal[
    "usage_rights",
    "effect_scope",
    "content_safety",
    "subject_visibility",
    "image_quality",
]
REQUIRED_UPLOAD_REVIEW_CHECKS = frozenset(
    {
        "usage_rights",
        "effect_scope",
        "content_safety",
        "subject_visibility",
        "image_quality",
    }
)


class AdminUploadReview(SQLModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=5, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=120)
    review_checks: list[UploadReviewCheck] = Field(default_factory=list)


def _get_upload(session: SessionDep, upload_id: uuid.UUID) -> AppUpload:
    upload = session.exec(
        select(AppUpload).where(AppUpload.id == upload_id).with_for_update()
    ).first()
    if upload is None:
        raise HTTPException(404, "Image upload not found")
    return upload


def _public_upload(session: SessionDep, upload: AppUpload) -> AdminUploadPublic:
    effect = session.get(AppEffect, upload.effect_id) if upload.effect_id else None
    category = session.get(AppEffectCategory, effect.category_id) if effect else None
    return AdminUploadPublic.model_validate(upload).model_copy(
        update={
            "effect_slug": effect.slug if effect else None,
            "effect_title": effect.title_zh if effect else None,
            "category_slug": category.slug if category else None,
        }
    )


@router.get("", response_model=AdminUploadsPublic)
def read_uploads(
    session: SessionDep,
    pending_only: bool = True,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=100),
) -> AdminUploadsPublic:
    filters = [col(AppUpload.review_status) == "pending"] if pending_only else []
    rows = session.exec(
        select(AppUpload)
        .where(*filters)
        .order_by(col(AppUpload.created_at).asc())
        .offset(skip)
        .limit(limit)
    ).all()
    count = session.exec(
        select(func.count()).select_from(AppUpload).where(*filters)
    ).one()
    return AdminUploadsPublic(
        data=[_public_upload(session, row) for row in rows], count=count
    )


@router.get("/{upload_id}/review-image", response_class=Response)
def read_image_for_review(
    session: SessionDep,
    upload_id: uuid.UUID,
    current_admin: User = Depends(get_current_active_superuser),
) -> Response:
    upload = session.get(AppUpload, upload_id)
    if upload is None:
        raise HTTPException(404, "Image upload not found")
    if (
        upload.status != "active"
        or upload.review_status != "pending"
        or upload.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(409, "Image is not awaiting content review")
    try:
        image = get_image_storage().read_app_image(upload.url)
    except ImageStorageError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    crud.create_app_admin_operation_log(
        session=session,
        admin_user=current_admin,
        action="app_upload.review_image_opened",
        target_type="app_upload",
        target_id=upload.id,
        summary="Private source image preview opened",
    )
    return Response(
        content=image.content,
        media_type=image.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{upload_id}/content-review", response_model=AdminUploadPublic)
def review_upload(
    session: SessionDep,
    upload_id: uuid.UUID,
    body: AdminUploadReview,
    current_admin: User = Depends(get_current_active_superuser),
) -> AdminUploadPublic:
    upload = _get_upload(session, upload_id)
    expected = body.model_dump()
    logs = session.exec(
        select(AppAdminOperationLog).where(
            AppAdminOperationLog.target_type == "app_upload",
            AppAdminOperationLog.target_id == upload_id,
            AppAdminOperationLog.action == "app_upload.content_review",
        )
    ).all()
    for log in logs:
        details = json.loads(log.details_json)
        if details.get("idempotency_key") == body.idempotency_key:
            if details.get("request") != expected:
                raise HTTPException(
                    409, "Idempotency key belongs to a different operation"
                )
            return _public_upload(session, upload)
    if len(body.reason.strip()) < 5:
        raise HTTPException(422, "Review reason must contain at least five characters")
    if (
        upload.status != "active"
        or upload.review_status != "pending"
        or upload.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(409, "Image is not awaiting content review")
    now = datetime.now(UTC)
    if body.decision == "reject":
        try:
            get_image_storage().delete_object(upload.object_key)
        except ImageStorageError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc
        upload.status = "deleted"
        upload.deleted_at = now
        upload.review_status = "rejected"
    else:
        owner = session.get(AppUser, upload.app_user_id)
        if owner is None:
            raise HTTPException(409, "Upload owner is unavailable")
        lock_user_without_pending_deletion(session, owner)
        if settings.ENVIRONMENT != "local" and not upload.rights_confirmed:
            raise HTTPException(409, "Source image rights were not confirmed")
        if (
            len(body.review_checks) != len(REQUIRED_UPLOAD_REVIEW_CHECKS)
            or set(body.review_checks) != REQUIRED_UPLOAD_REVIEW_CHECKS
        ):
            raise HTTPException(422, "Complete the source image review checklist")
        preview = session.exec(
            select(AppAdminOperationLog.id).where(
                AppAdminOperationLog.admin_user_id == current_admin.id,
                AppAdminOperationLog.target_type == "app_upload",
                AppAdminOperationLog.target_id == upload.id,
                AppAdminOperationLog.action == "app_upload.review_image_opened",
                col(AppAdminOperationLog.created_at) >= now - timedelta(minutes=15),
            )
        ).first()
        if preview is None:
            raise HTTPException(409, "Open the private source image before approval")
        upload.review_status = "approved"
    upload.reviewed_at = now
    upload.reviewed_by_admin_id = current_admin.id
    upload.review_note = body.reason.strip()
    session.add(upload)
    crud.create_app_admin_operation_log(
        session=session,
        admin_user=current_admin,
        action="app_upload.content_review",
        target_type="app_upload",
        target_id=upload.id,
        summary=body.reason.strip(),
        details={"idempotency_key": body.idempotency_key, "request": expected},
    )
    return _public_upload(session, upload)
