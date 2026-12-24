import logging
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentAppUser, SessionDep
from app.core.config import settings
from app.models import AppEffect, AppUpload, AppUploadPublic
from app.services.account_deletion import get_deletion_request
from app.services.commercial_access import (
    lock_commercial_user,
)
from app.services.generation_acceptance import (
    require_generation_access,
    require_new_generation,
)
from app.services.storage import (
    ImageStorageError,
    build_r2_app_image_url,
    get_image_storage,
)

router = APIRouter(prefix="/app/uploads", tags=["app uploads"])
logger = logging.getLogger(__name__)


@router.post("/images", response_model=AppUploadPublic)
async def upload_app_image(
    request: Request,
    session: SessionDep,
    current_app_user: CurrentAppUser,
    file: UploadFile = File(...),
    rights_confirmed: bool = Form(False),
    effect_id: uuid.UUID | None = Form(None),
) -> AppUploadPublic:
    """
    Store an App image and return a stable application URL.
    """
    require_generation_access(request, session, current_app_user, verify_profile=True)
    lock_commercial_user(session, current_app_user)
    require_new_generation(request, session, current_app_user)
    if settings.ENVIRONMENT != "local" and not rights_confirmed:
        raise HTTPException(422, "Confirm rights to use the uploaded image")
    if effect_id is not None:
        effect = session.get(AppEffect, effect_id)
        if (
            effect is None
            or effect.publish_status != "published"
            or not effect.is_enabled
        ):
            raise HTTPException(404, "Effect is unavailable for image upload")
    from app.services.operational_budget import reserve_cost

    reserve_cost(session, key=f"upload:{uuid.uuid4()}", source="r2", price_key="upload")
    # Do not retain the account lock during object storage network I/O.
    session.commit()
    content = await file.read(settings.MAX_UPLOAD_IMAGE_BYTES + 1)
    image_storage = get_image_storage()
    try:
        stored_image = await run_in_threadpool(
            image_storage.store_app_image,
            app_user_id=current_app_user.id,
            content=content,
            uploaded_content_type=file.content_type,
        )
    except ImageStorageError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        ) from exc

    expires_at = datetime.now(UTC) + timedelta(hours=settings.APP_MEDIA_RETENTION_HOURS)
    upload = AppUpload(
        app_user_id=current_app_user.id,
        effect_id=effect_id,
        url=stored_image.url,
        object_key=stored_image.object_key,
        content_type=stored_image.content_type,
        size=stored_image.size,
        rights_confirmed=rights_confirmed,
        expires_at=expires_at,
        review_status="approved" if settings.ENVIRONMENT == "local" else "pending",
    )
    try:
        lock_commercial_user(session, current_app_user)
        # An expiry, paused release or concurrent task during storage I/O must
        # not persist another upload. Only clean up this request's own object.
        require_new_generation(request, session, current_app_user)
        session.add(upload)
        session.commit()
        session.refresh(upload)
    except (SQLAlchemyError, HTTPException) as exc:
        session.rollback()
        try:
            await run_in_threadpool(
                image_storage.delete_object, stored_image.object_key
            )
        except ImageStorageError as cleanup_exc:
            # A policy/eligibility change can win while storage is in flight.
            # For a policy/eligibility rejection with a healthy database, keep
            # the key in a non-readable row so the Worker can retry cleanup.
            if not isinstance(exc, HTTPException):
                raise HTTPException(
                    503, "Unable to clean up image upload"
                ) from cleanup_exc
            upload.status = "cleanup_pending"
            upload.review_status = "expired"
            upload.expires_at = datetime.now(UTC)
            session.add(upload)
            try:
                session.commit()
            except SQLAlchemyError as record_exc:
                session.rollback()
                raise HTTPException(
                    503, "Unable to track image cleanup"
                ) from record_exc
            logger.error(
                "Upload cleanup queued after storage deletion failed",
                extra={"app_upload_id": str(upload.id)},
            )
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail="Unable to record image upload")
    return AppUploadPublic.model_validate(upload)


@router.get("/{upload_id}", response_model=AppUploadPublic)
def read_owned_upload(
    session: SessionDep,
    upload_id: uuid.UUID,
    current_app_user: CurrentAppUser,
) -> AppUploadPublic:
    upload = session.get(AppUpload, upload_id)
    if upload is None or upload.app_user_id != current_app_user.id:
        raise HTTPException(404, "Image upload not found")
    return AppUploadPublic.model_validate(upload)


@router.get("/{upload_id}/content", include_in_schema=False)
def read_owned_upload_content(
    session: SessionDep,
    upload_id: uuid.UUID,
    current_app_user: CurrentAppUser,
) -> Response:
    upload = session.get(AppUpload, upload_id)
    if upload is None or upload.app_user_id != current_app_user.id:
        raise HTTPException(404, "Image upload not found")
    if (
        upload.status != "active"
        or upload.expires_at <= datetime.now(UTC)
        or get_deletion_request(session, current_app_user.id) is not None
    ):
        raise HTTPException(410, "Image upload is unavailable")
    try:
        image = get_image_storage().read_app_image(upload.url)
    except ImageStorageError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return Response(
        content=image.content,
        media_type=image.content_type,
        headers={"Cache-Control": "private, no-store"},
    )


def _get_active_upload(
    *,
    session: SessionDep,
    current_app_user: CurrentAppUser,
    url: str,
) -> AppUpload:
    upload = session.exec(
        select(AppUpload).where(
            AppUpload.app_user_id == current_app_user.id,
            AppUpload.url == url,
            AppUpload.status == "active",
            AppUpload.expires_at > datetime.now(UTC),
        )
    ).first()
    if upload is None:
        raise HTTPException(status_code=404, detail="Image upload not found")
    if get_deletion_request(session, current_app_user.id) is not None:
        raise HTTPException(status_code=404, detail="Image upload not found")
    return upload


@router.get("/images/{app_user_id}/{filename}", include_in_schema=False)
def read_app_image(
    session: SessionDep,
    app_user_id: uuid.UUID,
    filename: str,
    current_app_user: CurrentAppUser,
) -> RedirectResponse:
    """Authorize an App user and redirect to a short-lived private image URL."""
    image_url = build_r2_app_image_url(
        app_user_id=app_user_id,
        filename=filename,
    )
    upload = _get_active_upload(
        session=session,
        current_app_user=current_app_user,
        url=image_url,
    )
    try:
        signed_url = get_image_storage().create_object_read_url(
            upload.object_key,
            expires_in=settings.R2_DOWNLOAD_URL_EXPIRE_SECONDS,
        )
    except ImageStorageError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        ) from exc
    return RedirectResponse(
        signed_url,
        status_code=307,
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/images/{app_user_id}/{filename}/content", include_in_schema=False)
def read_app_image_content(
    session: SessionDep,
    app_user_id: uuid.UUID,
    filename: str,
    current_app_user: CurrentAppUser,
) -> Response:
    """Read a private image through the API to avoid browser-to-R2 CORS issues."""
    image_url = (
        build_r2_app_image_url(app_user_id=app_user_id, filename=filename)
        if settings.APP_IMAGE_STORAGE_BACKEND == "r2"
        else f"/uploads/images/{app_user_id}/{filename}"
    )
    _get_active_upload(
        session=session,
        current_app_user=current_app_user,
        url=image_url,
    )
    try:
        image = get_image_storage().read_app_image(image_url)
    except ImageStorageError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        ) from exc
    return Response(
        content=image.content,
        media_type=image.content_type,
        headers={"Cache-Control": "private, no-store"},
    )
