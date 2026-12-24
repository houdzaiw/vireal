"""Restricted review of user reported videos."""

import json
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlmodel import Field, SQLModel, col, select

from app.api.deps import (
    SessionDep,
    get_current_active_superuser,
    require_cloudflare_access,
)
from app.models import (
    AppAdminOperationLog,
    AppCoinLedger,
    AppVideoTask,
    AppVideoTaskReport,
    User,
)
from app.services.coin_wallet import refund_video_task
from app.services.storage import ImageStorageError, get_image_storage

router = APIRouter(
    prefix="/admin/app/video-reports",
    tags=["admin video reports"],
    dependencies=[
        Depends(require_cloudflare_access),
        Depends(get_current_active_superuser),
    ],
)


class VideoReportAdminPublic(SQLModel):
    id: uuid.UUID
    video_task_id: uuid.UUID
    reporter_app_user_id: uuid.UUID
    reason: str
    details: str | None
    status: str
    resolution_note: str | None
    reviewed_by_admin_id: uuid.UUID | None
    created_at: datetime
    resolved_at: datetime | None


class VideoReportsAdminPublic(SQLModel):
    data: list[VideoReportAdminPublic]
    count: int


class VideoReportResolve(SQLModel):
    decision: Literal["dismiss", "remove"]
    note: str = Field(min_length=8, max_length=500)


@router.get("", response_model=VideoReportsAdminPublic)
def list_video_reports(
    session: SessionDep,
    status: Literal["open", "dismissed", "removed"] | None = None,
    skip: int = 0,
    limit: int = 50,
) -> VideoReportsAdminPublic:
    filters = [AppVideoTaskReport.status == status] if status else []
    count = session.exec(
        select(func.count()).select_from(AppVideoTaskReport).where(*filters)
    ).one()
    reports = session.exec(
        select(AppVideoTaskReport)
        .where(*filters)
        .order_by(col(AppVideoTaskReport.created_at).desc())
        .offset(max(skip, 0))
        .limit(min(max(limit, 1), 100))
    ).all()
    return VideoReportsAdminPublic(
        data=[VideoReportAdminPublic.model_validate(report) for report in reports],
        count=int(count),
    )


@router.post("/{report_id}/resolve", response_model=VideoReportAdminPublic)
def resolve_video_report(
    *,
    session: SessionDep,
    report_id: uuid.UUID,
    body: VideoReportResolve,
    current_admin: User = Depends(get_current_active_superuser),
) -> VideoReportAdminPublic:
    report = session.exec(
        select(AppVideoTaskReport)
        .where(AppVideoTaskReport.id == report_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if report is None:
        raise HTTPException(404, "Video report not found")
    if report.status != "open":
        if (
            report.status == ("removed" if body.decision == "remove" else "dismissed")
            and report.resolution_note == body.note.strip()
        ):
            return VideoReportAdminPublic.model_validate(report)
        raise HTTPException(409, "Video report has already been resolved")
    task = session.exec(
        select(AppVideoTask)
        .where(AppVideoTask.id == report.video_task_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    now = datetime.now(UTC)
    if body.decision == "remove":
        if task.output_object_key:
            try:
                get_image_storage().delete_object(task.output_object_key)
            except ImageStorageError as exc:
                raise HTTPException(exc.status_code, exc.detail) from exc
        debit = session.exec(
            select(AppCoinLedger.id).where(
                AppCoinLedger.task_id == task.id,
                AppCoinLedger.entry_type == "generation_debit",
            )
        ).first()
        if debit is not None:
            refund_video_task(
                session=session, task=task, reason="作品审核下架，金币退回"
            )
        task.output_object_key = None
        task.provider_output_url = None
        task.status = "expired"
        task.error = "作品因内容审核已下架"
        task.updated_at = now
        session.add(task)
    report.status = "removed" if body.decision == "remove" else "dismissed"
    report.resolution_note = body.note.strip()
    report.reviewed_by_admin_id = current_admin.id
    report.resolved_at = now
    session.add(report)
    session.add(
        AppAdminOperationLog(
            admin_user_id=current_admin.id,
            admin_email=current_admin.email,
            action="video_report.resolve",
            target_type="video_report",
            target_id=report.id,
            summary=report.status,
            details_json=json.dumps(
                {
                    "decision": body.decision,
                    "note": report.resolution_note,
                    "video_task_id": str(task.id),
                },
                ensure_ascii=False,
            ),
        )
    )
    session.commit()
    session.refresh(report)
    return VideoReportAdminPublic.model_validate(report)
