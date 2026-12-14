import json
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, or_
from sqlmodel import Field, SQLModel, col, select

from app import crud
from app.api.deps import (
    SessionDep,
    get_current_active_superuser,
    require_cloudflare_access,
)
from app.api.routes.app_contents import serialize_app_content
from app.core.config import settings
from app.models import (
    AdminAppWalletPublic,
    AppAccountDeletionInventoryPublic,
    AppAccountDeletionRequest,
    AppAccountDeletionRequestAdminPublic,
    AppAccountDeletionRequestsPublic,
    AppAdminOperationLog,
    AppAdminOperationLogPublic,
    AppAdminOperationLogsPublic,
    AppCoinAccount,
    AppCoinLedger,
    AppCoinLedgerPublic,
    AppConfigCreate,
    AppConfigPublic,
    AppConfigsPublic,
    AppConfigUpdate,
    AppContent,
    AppContentAdminPublic,
    AppContentImage,
    AppContentsAdminPublic,
    AppDevice,
    AppGeneration,
    AppGenerationAdminPublic,
    AppGenerationsAdminPublic,
    AppOrder,
    AppOrderEvent,
    AppOrderEventPublic,
    AppOrderEventsPublic,
    AppOrderPublic,
    AppOrdersPublic,
    AppPaymentCase,
    AppPaymentCasePublic,
    AppPaymentCaseResolve,
    AppPayPalReplacement,
    AppPayPalReplacementApproval,
    AppPayPalReplacementPublic,
    AppUpload,
    AppUser,
    AppUserAdminPublic,
    AppUserIdentity,
    AppUserPublic,
    AppUserSession,
    AppUsersPublic,
    AppUserStatusUpdate,
    AppVideoTask,
    AppVideoTaskReport,
    AppVideoTaskWebhookEvent,
    Message,
    User,
)
from app.models_resources import AppMediaReadGrant
from app.services.account_deletion import deletion_policy
from app.services.account_deletion_media import (
    INFLIGHT_TASK_STATUSES,
    purge_account_hosted_media,
)
from app.services.app_identity import identity_providers, revoke_local_app_sessions
from app.services.clerk_auth import ClerkAPIError, get_clerk_auth_service
from app.services.paypal_client import PayPalError, get_paypal_client
from app.services.paypal_replacement import approve_replacement
from app.services.storage import ImageStorageError, get_image_storage

router = APIRouter(
    prefix="/admin/app",
    tags=["admin app"],
    dependencies=[
        Depends(require_cloudflare_access),
        Depends(get_current_active_superuser),
    ],
)


class HostedMediaPurgeBody(SQLModel):
    confirm: Literal[True]
    reason: str = Field(min_length=10, max_length=500)
    batch_size: int = Field(default=25, ge=1, le=25)


class HostedMediaPurgePublic(SQLModel):
    request_id: uuid.UUID
    uploads_deleted: int
    video_outputs_deleted: int
    remaining_uploads: int
    remaining_video_outputs: int


def require_deletion_purge_access(request: Request) -> None:
    if settings.ENVIRONMENT != "local" and not settings.CLOUDFLARE_ACCESS_REQUIRED:
        raise HTTPException(503, "Account media deletion requires Cloudflare Access")
    require_cloudflare_access(request)


@router.get(
    "/account-deletion-requests", response_model=AppAccountDeletionRequestsPublic
)
def read_account_deletion_requests(
    session: SessionDep,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    status: Literal["open", "requested", "processing", "completed"] | None = None,
) -> AppAccountDeletionRequestsPublic:
    """Expose the manual fulfillment queue only to the protected admin API."""
    if status == "open":
        filters = [AppAccountDeletionRequest.status != "completed"]
    elif status:
        filters = [AppAccountDeletionRequest.status == status]
    else:
        filters = []
    count = session.exec(
        select(func.count()).select_from(AppAccountDeletionRequest).where(*filters)
    ).one()
    requests = session.exec(
        select(AppAccountDeletionRequest)
        .where(*filters)
        .order_by(
            col(AppAccountDeletionRequest.requested_at),
            col(AppAccountDeletionRequest.id),
        )
        .offset(skip)
        .limit(limit)
    ).all()
    return AppAccountDeletionRequestsPublic(
        data=[
            AppAccountDeletionRequestAdminPublic.model_validate(request)
            for request in requests
        ],
        count=count,
    )


@router.post(
    "/account-deletion-requests/{request_id}/purge-hosted-media",
    response_model=HostedMediaPurgePublic,
    dependencies=[Depends(require_deletion_purge_access)],
)
def purge_account_deletion_hosted_media(
    request_id: uuid.UUID,
    body: HostedMediaPurgeBody,
    session: SessionDep,
    response: Response,
    current_admin: Annotated[User, Depends(get_current_active_superuser)],
) -> HostedMediaPurgePublic:
    """Explicit, audited batch step; never completes the account deletion."""
    deletion_policy()
    request = session.get(AppAccountDeletionRequest, request_id)
    if request is None:
        raise HTTPException(404, "Account deletion request not found")
    if request.app_user_id is None or request.status == "completed":
        raise HTTPException(409, "Open account deletion request required")
    reason = body.reason.strip()
    if len(reason) < 10:
        raise HTTPException(422, "Reason must contain at least ten characters")

    def log(action: str, details: dict[str, Any]) -> None:
        session.add(
            AppAdminOperationLog(
                admin_user_id=current_admin.id,
                admin_email=current_admin.email,
                action=action,
                target_type="app_account_deletion_request",
                target_id=request_id,
                summary=reason,
                details_json=json.dumps(details),
            )
        )

    log(
        "app_account_deletion.hosted_media_purge_attempt",
        {"batch_size": body.batch_size},
    )
    session.commit()

    def audit_deleted(_session: SessionDep, kind: str, object_id: uuid.UUID) -> None:
        log(
            "app_account_deletion.hosted_media_object_deleted",
            {"kind": kind, "object_id": str(object_id)},
        )

    try:
        result = purge_account_hosted_media(
            session,
            request_id,
            get_image_storage(),
            batch_size=body.batch_size,
            on_deleted=audit_deleted,
        )
    except ImageStorageError as exc:
        session.rollback()
        log(
            "app_account_deletion.hosted_media_purge_failed",
            {"storage_status_code": exc.status_code},
        )
        session.commit()
        raise HTTPException(502, "Hosted media deletion failed; retry is safe") from exc
    except HTTPException as exc:
        session.rollback()
        log(
            "app_account_deletion.hosted_media_purge_blocked",
            {"status_code": exc.status_code},
        )
        session.commit()
        raise

    log(
        "app_account_deletion.hosted_media_purge_result",
        {
            "uploads_deleted": result.uploads_deleted,
            "video_outputs_deleted": result.video_outputs_deleted,
            "remaining_uploads": result.remaining_uploads,
            "remaining_video_outputs": result.remaining_video_outputs,
        },
    )
    session.commit()
    response.headers["Cache-Control"] = "private, no-store"
    return HostedMediaPurgePublic(request_id=request_id, **result.__dict__)


@router.get(
    "/account-deletion-requests/{request_id}/inventory",
    response_model=AppAccountDeletionInventoryPublic,
)
def read_account_deletion_inventory(
    request_id: uuid.UUID, session: SessionDep, response: Response
) -> AppAccountDeletionInventoryPublic:
    """Count linked records before a separately approved fulfillment operation."""
    response.headers["Cache-Control"] = "private, no-store"
    request = session.get(AppAccountDeletionRequest, request_id)
    if request is None:
        raise HTTPException(404, "Account deletion request not found")
    if request.app_user_id is None:
        raise HTTPException(409, "Account has already been unlinked")
    app_user_id = request.app_user_id

    def count_rows(model: type[SQLModel], *filters: Any) -> int:
        return session.exec(
            select(func.count()).select_from(model).where(*filters)
        ).one()

    counts = {
        "devices": count_rows(AppDevice, AppDevice.app_user_id == app_user_id),
        "identities": count_rows(
            AppUserIdentity, AppUserIdentity.app_user_id == app_user_id
        ),
        "sessions": count_rows(
            AppUserSession, AppUserSession.app_user_id == app_user_id
        ),
        "uploads": count_rows(AppUpload, AppUpload.app_user_id == app_user_id),
        "video_tasks": count_rows(
            AppVideoTask, AppVideoTask.app_user_id == app_user_id
        ),
        "contents": count_rows(AppContent, AppContent.app_user_id == app_user_id),
        "generations": count_rows(
            AppGeneration, AppGeneration.app_user_id == app_user_id
        ),
        "coin_accounts": count_rows(
            AppCoinAccount, AppCoinAccount.app_user_id == app_user_id
        ),
        "coin_ledger_entries": count_rows(
            AppCoinLedger, AppCoinLedger.app_user_id == app_user_id
        ),
        "orders": count_rows(AppOrder, AppOrder.app_user_id == app_user_id),
        "payment_cases": count_rows(
            AppPaymentCase, AppPaymentCase.app_user_id == app_user_id
        ),
        "paypal_replacements": count_rows(
            AppPayPalReplacement, AppPayPalReplacement.app_user_id == app_user_id
        ),
        "reports_as_reporter": count_rows(
            AppVideoTaskReport,
            AppVideoTaskReport.reporter_app_user_id == app_user_id,
        ),
        "content_images": session.exec(
            select(func.count())
            .select_from(AppContentImage)
            .join(AppContent)
            .where(AppContent.app_user_id == app_user_id)
        ).one(),
        "video_webhook_events": session.exec(
            select(func.count())
            .select_from(AppVideoTaskWebhookEvent)
            .join(AppVideoTask)
            .where(AppVideoTask.app_user_id == app_user_id)
        ).one(),
        "reports_on_owned_tasks": session.exec(
            select(func.count())
            .select_from(AppVideoTaskReport)
            .join(AppVideoTask)
            .where(AppVideoTask.app_user_id == app_user_id)
        ).one(),
        "order_events": session.exec(
            select(func.count())
            .select_from(AppOrderEvent)
            .join(AppOrder)
            .where(AppOrder.app_user_id == app_user_id)
        ).one(),
        # These are subsets of the totals above. They identify work that must
        # settle before any account/media cleanup can be marked complete.
        "inflight_video_tasks": count_rows(
            AppVideoTask,
            AppVideoTask.app_user_id == app_user_id,
            col(AppVideoTask.status).in_(INFLIGHT_TASK_STATUSES),
        ),
        "open_payment_cases": count_rows(
            AppPaymentCase,
            AppPaymentCase.app_user_id == app_user_id,
            AppPaymentCase.status != "resolved",
        ),
        "orders_scheduled_for_reconciliation": count_rows(
            AppOrder,
            AppOrder.app_user_id == app_user_id,
            col(AppOrder.next_reconcile_at).is_not(None),
        ),
        "upload_object_keys": count_rows(
            AppUpload,
            AppUpload.app_user_id == app_user_id,
        ),
        # A deleted upload retains its historical object key in the row, but
        # storage deletion succeeded before that status was committed.
        "upload_objects_pending_deletion": count_rows(
            AppUpload,
            AppUpload.app_user_id == app_user_id,
            AppUpload.status != "deleted",
        ),
        "video_output_object_keys": count_rows(
            AppVideoTask,
            AppVideoTask.app_user_id == app_user_id,
            col(AppVideoTask.output_object_key).is_not(None),
        ),
        "video_outputs_awaiting_review": count_rows(
            AppVideoTask,
            AppVideoTask.app_user_id == app_user_id,
            AppVideoTask.delivery_review_status == "pending",
            col(AppVideoTask.output_object_key).is_not(None),
        ),
        "profile_avatar_urls": count_rows(
            AppUser,
            AppUser.id == app_user_id,
            col(AppUser.avatar_url).is_not(None),
        ),
        "generation_reference_image_urls": count_rows(
            AppGeneration,
            AppGeneration.app_user_id == app_user_id,
            col(AppGeneration.reference_image_url).is_not(None),
        ),
        "generation_character_image_urls": count_rows(
            AppGeneration,
            AppGeneration.app_user_id == app_user_id,
            col(AppGeneration.character_image_url).is_not(None),
        ),
        "generation_output_urls": count_rows(
            AppGeneration,
            AppGeneration.app_user_id == app_user_id,
            col(AppGeneration.output_url).is_not(None),
        ),
        "provider_output_urls": count_rows(
            AppVideoTask,
            AppVideoTask.app_user_id == app_user_id,
            col(AppVideoTask.provider_output_url).is_not(None),
        ),
        "media_read_grants": count_rows(
            AppMediaReadGrant,
            or_(
                col(AppMediaReadGrant.object_key).in_(
                    select(AppUpload.object_key).where(
                        AppUpload.app_user_id == app_user_id
                    )
                ),
                col(AppMediaReadGrant.object_key).in_(
                    select(AppVideoTask.output_object_key).where(
                        AppVideoTask.app_user_id == app_user_id,
                        col(AppVideoTask.output_object_key).is_not(None),
                    )
                ),
            ),
        ),
    }
    return AppAccountDeletionInventoryPublic(
        request_id=request.id, app_user_id=app_user_id, counts=counts
    )


@router.post(
    "/orders/{order_id}/replacement-approval", response_model=AppPayPalReplacementPublic
)
def approve_paypal_replacement(
    order_id: uuid.UUID,
    body: AppPayPalReplacementApproval,
    session: SessionDep,
    current_admin: User = Depends(get_current_active_superuser),
) -> AppPayPalReplacementPublic:
    """Record an explicit grant, never create/pay/cancel a provider order."""
    client = None
    try:
        client = get_paypal_client()
        result = approve_replacement(session, order_id, body, current_admin, client)
        return AppPayPalReplacementPublic.model_validate(result)
    except PayPalError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    finally:
        if client:
            client.close()


def serialize_admin_content(content: AppContent) -> AppContentAdminPublic:
    app_content = serialize_app_content(content)
    return AppContentAdminPublic(
        **app_content.model_dump(),
        status=content.status,
        deleted_at=content.deleted_at,
    )


def serialize_admin_generation(generation: AppGeneration) -> AppGenerationAdminPublic:
    app_generation = AppGenerationAdminPublic.model_validate(generation)
    if generation.deleted_at:
        app_generation.status = "deleted"
    return app_generation


def serialize_admin_app_user(
    app_user: AppUser,
    identity: AppUserIdentity | None,
) -> AppUserAdminPublic:
    public_user = AppUserPublic.model_validate(app_user)
    return AppUserAdminPublic(
        **public_user.model_dump(),
        email=identity.primary_email if identity else None,
        email_verified=identity.email_verified if identity else None,
        auth_providers=identity_providers(identity) if identity else [],
        last_login_at=identity.last_login_at if identity else None,
        login_count=identity.login_count if identity else 0,
    )


def app_user_identity(
    *, session: SessionDep, app_user_id: uuid.UUID
) -> AppUserIdentity | None:
    return session.exec(
        select(AppUserIdentity).where(AppUserIdentity.app_user_id == app_user_id)
    ).first()


def _normalize_config_create(config_in: AppConfigCreate) -> AppConfigCreate:
    key = config_in.key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="Config key cannot be empty")
    description = config_in.description.strip() if config_in.description else None
    return AppConfigCreate(
        key=key,
        value=config_in.value.strip(),
        description=description,
        is_enabled=config_in.is_enabled,
    )


def _normalize_config_update(config_in: AppConfigUpdate) -> AppConfigUpdate:
    config_data = config_in.model_dump(exclude_unset=True)
    if "key" in config_data and config_data["key"] is not None:
        config_data["key"] = config_data["key"].strip()
        if not config_data["key"]:
            raise HTTPException(status_code=400, detail="Config key cannot be empty")
    if "value" in config_data and config_data["value"] is not None:
        config_data["value"] = config_data["value"].strip()
    if "description" in config_data and config_data["description"] is not None:
        config_data["description"] = config_data["description"].strip() or None
    return AppConfigUpdate.model_validate(config_data)


def serialize_operation_log(log: AppAdminOperationLog) -> AppAdminOperationLogPublic:
    try:
        details = json.loads(log.details_json)
    except json.JSONDecodeError:
        details = {}
    return AppAdminOperationLogPublic(
        id=log.id,
        admin_user_id=log.admin_user_id,
        admin_email=log.admin_email,
        action=log.action,
        target_type=log.target_type,
        target_id=log.target_id,
        summary=log.summary,
        details=details,
        created_at=log.created_at,
    )


def log_admin_operation(
    *,
    session: SessionDep,
    current_admin: User,
    action: str,
    target_type: str,
    target_id: uuid.UUID | None = None,
    summary: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    crud.create_app_admin_operation_log(
        session=session,
        admin_user=current_admin,
        action=action,
        target_type=target_type,
        target_id=target_id,
        summary=summary,
        details=details,
    )


@router.get("/users", response_model=AppUsersPublic)
def read_app_users(
    session: SessionDep,
    skip: int = 0,
    limit: int = 100,
    status: Literal["active", "disabled", "deleted"] | None = None,
    account_type: Literal["clerk", "legacy_test"] | None = None,
    q: str | None = None,
) -> Any:
    """
    Retrieve App users for admin management.
    """
    app_users, count = crud.list_app_users_for_admin(
        session=session,
        skip=skip,
        limit=limit,
        status=status,
        account_type=account_type,
        query=q,
    )
    return AppUsersPublic(
        data=[
            serialize_admin_app_user(app_user, identity)
            for app_user, identity in app_users
        ],
        count=count,
    )


@router.get("/users/{app_user_id}/wallet", response_model=AdminAppWalletPublic)
def read_app_user_wallet(
    app_user_id: uuid.UUID,
    session: SessionDep,
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
) -> AdminAppWalletPublic:
    """Inspect an existing wallet without initializing accounts or changing money."""
    if session.get(AppUser, app_user_id) is None:
        raise HTTPException(status_code=404, detail="App user not found")
    response.headers["Cache-Control"] = "no-store"
    account = session.get(AppCoinAccount, app_user_id)
    count = session.exec(
        select(func.count())
        .select_from(AppCoinLedger)
        .where(AppCoinLedger.app_user_id == app_user_id)
    ).one()
    ledger = session.exec(
        select(AppCoinLedger)
        .where(AppCoinLedger.app_user_id == app_user_id)
        .order_by(col(AppCoinLedger.created_at).desc(), col(AppCoinLedger.id).desc())
        .offset(skip)
        .limit(limit)
    ).all()
    return AdminAppWalletPublic(
        app_user_id=app_user_id,
        balance=account.balance if account else 0,
        account_initialized=account is not None,
        ledger=[AppCoinLedgerPublic.model_validate(row) for row in ledger],
        count=count,
        skip=skip,
        limit=limit,
    )


@router.patch("/users/{app_user_id}/status", response_model=AppUserAdminPublic)
def update_app_user_status(
    *,
    session: SessionDep,
    current_admin: User = Depends(get_current_active_superuser),
    app_user_id: uuid.UUID,
    status_in: AppUserStatusUpdate,
) -> Any:
    """
    Enable or disable an App user.
    """
    app_user = crud.get_app_user_for_admin(session=session, app_user_id=app_user_id)
    if not app_user:
        raise HTTPException(status_code=404, detail="App user not found")
    previous_status = app_user.status
    updated_user = crud.update_app_user_status(
        session=session, app_user=app_user, status=status_in.status
    )
    identity = app_user_identity(session=session, app_user_id=app_user_id)
    revoked_sessions = 0
    revocation_error: str | None = None
    if (
        status_in.status == "disabled"
        and identity is not None
        and settings.APP_AUTH_MODE in {"dual", "clerk"}
    ):
        revoke_local_app_sessions(session=session, app_user_id=app_user_id)
        try:
            revoked_sessions = get_clerk_auth_service().revoke_user_sessions(
                identity.subject
            )
        except ClerkAPIError as exc:
            revocation_error = str(exc)
    log_admin_operation(
        session=session,
        current_admin=current_admin,
        action="app_user.status_update",
        target_type="app_user",
        target_id=app_user_id,
        summary=f"Set App user status to {status_in.status}",
        details={
            "previous_status": previous_status,
            "new_status": status_in.status,
            "revoked_sessions": revoked_sessions,
            "revocation_error": revocation_error,
        },
    )
    return serialize_admin_app_user(updated_user, identity)


@router.delete("/users/{app_user_id}", response_model=Message)
def delete_app_user(
    session: SessionDep,
    app_user_id: uuid.UUID,
    current_admin: User = Depends(get_current_active_superuser),
) -> Message:
    """
    Soft delete an App user.
    """
    app_user = crud.get_app_user_for_admin(session=session, app_user_id=app_user_id)
    if not app_user:
        raise HTTPException(status_code=404, detail="App user not found")
    previous_status = app_user.status
    identity = app_user_identity(session=session, app_user_id=app_user_id)
    revoked_sessions = 0
    revocation_error: str | None = None
    if identity is not None and settings.APP_AUTH_MODE in {"dual", "clerk"}:
        revoke_local_app_sessions(session=session, app_user_id=app_user_id)
        try:
            revoked_sessions = get_clerk_auth_service().revoke_user_sessions(
                identity.subject
            )
        except ClerkAPIError as exc:
            revocation_error = str(exc)
    crud.soft_delete_app_user(session=session, app_user=app_user)
    log_admin_operation(
        session=session,
        current_admin=current_admin,
        action="app_user.delete",
        target_type="app_user",
        target_id=app_user_id,
        summary="Soft deleted App user",
        details={
            "previous_status": previous_status,
            "nickname": app_user.nickname,
            "revoked_sessions": revoked_sessions,
            "revocation_error": revocation_error,
        },
    )
    return Message(message="App user access disabled; account data retained")


@router.get("/contents", response_model=AppContentsAdminPublic)
def read_app_contents(
    session: SessionDep,
    skip: int = 0,
    limit: int = 100,
    status: Literal["active", "deleted"] | None = None,
) -> Any:
    """
    Retrieve App contents for admin management.
    """
    contents, count = crud.list_app_contents_for_admin(
        session=session, skip=skip, limit=limit, status=status
    )
    return AppContentsAdminPublic(
        data=[serialize_admin_content(content) for content in contents],
        count=count,
    )


@router.delete("/contents/{content_id}", response_model=Message)
def delete_app_content(
    session: SessionDep,
    content_id: uuid.UUID,
    current_admin: User = Depends(get_current_active_superuser),
) -> Message:
    """
    Soft delete an App content.
    """
    content = crud.get_app_content_for_admin(session=session, content_id=content_id)
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")
    previous_status = content.status
    crud.soft_delete_app_content(session=session, content=content)
    log_admin_operation(
        session=session,
        current_admin=current_admin,
        action="app_content.delete",
        target_type="app_content",
        target_id=content_id,
        summary="Soft deleted App content",
        details={
            "previous_status": previous_status,
            "app_user_id": str(content.app_user_id),
            "text_preview": (content.text or "")[:120],
        },
    )
    return Message(message="Content deleted successfully")


@router.get("/generations", response_model=AppGenerationsAdminPublic)
def read_app_generations(
    session: SessionDep,
    skip: int = 0,
    limit: int = 100,
    status: Literal["processing", "succeeded", "failed", "deleted"] | None = None,
    kind: Literal["video", "image"] | None = None,
    provider: str | None = None,
) -> Any:
    """
    Retrieve App AI generation works for admin management.
    """
    generations, count = crud.list_app_generations_for_admin(
        session=session,
        skip=skip,
        limit=limit,
        status=status,
        kind=kind,
        provider=provider,
    )
    return AppGenerationsAdminPublic(
        data=[serialize_admin_generation(generation) for generation in generations],
        count=count,
    )


@router.get("/generations/{generation_id}", response_model=AppGenerationAdminPublic)
def read_app_generation(session: SessionDep, generation_id: uuid.UUID) -> Any:
    """
    Get an App AI generation work by ID.
    """
    generation = crud.get_app_generation_for_admin(
        session=session,
        generation_id=generation_id,
    )
    if not generation:
        raise HTTPException(status_code=404, detail="Generation not found")
    return serialize_admin_generation(generation)


@router.delete("/generations/{generation_id}", response_model=Message)
def delete_app_generation(
    session: SessionDep,
    generation_id: uuid.UUID,
    current_admin: User = Depends(get_current_active_superuser),
) -> Message:
    """
    Soft delete an App AI generation work.
    """
    generation = crud.get_app_generation_for_admin(
        session=session,
        generation_id=generation_id,
    )
    if not generation or generation.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Generation not found")
    previous_status = generation.status
    crud.soft_delete_app_generation(session=session, generation=generation)
    log_admin_operation(
        session=session,
        current_admin=current_admin,
        action="app_generation.delete",
        target_type="app_generation",
        target_id=generation_id,
        summary="Soft deleted App generation",
        details={
            "previous_status": previous_status,
            "app_user_id": str(generation.app_user_id),
            "kind": generation.kind,
            "provider": generation.provider,
            "provider_task_id": generation.provider_task_id,
            "prompt_preview": generation.prompt[:120],
        },
    )
    return Message(message="Generation deleted successfully")


@router.get("/orders", response_model=AppOrdersPublic)
def read_app_orders(
    session: SessionDep,
    skip: int = 0,
    limit: int = 100,
    status: Literal[
        "created",
        "approved",
        "capture_pending",
        "payment_review",
        "paid",
        "failed",
        "refunded",
        "reversed",
        "canceled",
    ]
    | None = None,
    provider: Literal["apple", "google", "paypal"] | None = None,
) -> Any:
    """
    Retrieve App payment orders for admin management.
    """
    orders, count = crud.list_app_orders_for_admin(
        session=session,
        skip=skip,
        limit=limit,
        status=status,
        provider=provider,
    )
    return AppOrdersPublic(
        data=[AppOrderPublic.model_validate(order) for order in orders],
        count=count,
    )


@router.get("/orders/{order_id}", response_model=AppOrderPublic)
def read_app_order(session: SessionDep, order_id: uuid.UUID) -> Any:
    """
    Get an App payment order by ID.
    """
    order = crud.get_app_order(session=session, order_id=order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@router.get("/orders/{order_id}/events", response_model=AppOrderEventsPublic)
def read_app_order_events(session: SessionDep, order_id: uuid.UUID) -> Any:
    """
    Retrieve callback events for an App payment order.
    """
    order = crud.get_app_order(session=session, order_id=order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    events = crud.list_app_order_events(session=session, order_id=order_id)
    return AppOrderEventsPublic(
        data=[AppOrderEventPublic.model_validate(event) for event in events],
        count=len(events),
    )


@router.get(
    "/orders/{order_id}/payment-cases", response_model=list[AppPaymentCasePublic]
)
def read_payment_cases(
    order_id: uuid.UUID, session: SessionDep
) -> list[AppPaymentCasePublic]:
    return [
        AppPaymentCasePublic.model_validate(case)
        for case in session.exec(
            select(AppPaymentCase).where(AppPaymentCase.order_id == order_id)
        ).all()
    ]


@router.post("/payment-cases/{case_id}/resolve", response_model=AppPaymentCasePublic)
def resolve_payment_case(
    case_id: uuid.UUID,
    body: AppPaymentCaseResolve,
    session: SessionDep,
    current_admin: Annotated[User, Depends(get_current_active_superuser)],
) -> AppPaymentCasePublic:
    from app.services.coin_wallet import CoinBalanceError
    from app.services.paypal_client import PayPalError, get_paypal_client
    from app.services.paypal_orders import resolve_case

    client = None
    try:
        client = get_paypal_client()
        case = resolve_case(
            session,
            case_id,
            resolution=body.resolution,
            reason=body.reason,
            admin_id=current_admin.id,
            client=client,
        )
        session.add(
            AppAdminOperationLog(
                admin_user_id=current_admin.id,
                admin_email=current_admin.email,
                action="app_payment_case.resolve",
                target_type="app_payment_case",
                target_id=case.id,
                summary=body.reason,
                details_json=json.dumps(
                    {
                        "resolution": body.resolution,
                        "recovered_coins": case.recovered_coins,
                    }
                ),
            )
        )
        session.commit()
        session.refresh(case)
        return AppPaymentCasePublic.model_validate(case)
    except CoinBalanceError as exc:
        session.rollback()
        raise HTTPException(
            409, "Insufficient coin balance; account remains under review"
        ) from exc
    except PayPalError as exc:
        session.rollback()
        raise HTTPException(exc.status_code, str(exc)) from exc
    finally:
        if client:
            client.close()


@router.get("/operation-logs", response_model=AppAdminOperationLogsPublic)
def read_app_admin_operation_logs(
    session: SessionDep,
    skip: int = 0,
    limit: int = 100,
    action: str | None = None,
    target_type: str | None = None,
) -> Any:
    """
    Retrieve admin operation logs for App management actions.
    """
    logs, count = crud.list_app_admin_operation_logs(
        session=session,
        skip=skip,
        limit=limit,
        action=action,
        target_type=target_type,
    )
    return AppAdminOperationLogsPublic(
        data=[serialize_operation_log(log) for log in logs],
        count=count,
    )


@router.get("/configs", response_model=AppConfigsPublic)
def read_app_configs(
    session: SessionDep,
    skip: int = 0,
    limit: int = 100,
    is_enabled: bool | None = None,
) -> Any:
    """
    Retrieve App key-value configs for admin management.
    """
    configs, count = crud.list_app_configs_for_admin(
        session=session,
        skip=skip,
        limit=limit,
        is_enabled=is_enabled,
    )
    return AppConfigsPublic(
        data=[AppConfigPublic.model_validate(config) for config in configs],
        count=count,
    )


@router.post("/configs", response_model=AppConfigPublic)
def create_app_config(
    *,
    session: SessionDep,
    current_admin: User = Depends(get_current_active_superuser),
    config_in: AppConfigCreate,
) -> Any:
    """
    Create an App key-value config.
    """
    normalized_config = _normalize_config_create(config_in)
    existing_config = crud.get_app_config_by_key(
        session=session, key=normalized_config.key
    )
    if existing_config:
        raise HTTPException(status_code=400, detail="Config key already exists")
    config = crud.create_app_config(session=session, config_in=normalized_config)
    log_admin_operation(
        session=session,
        current_admin=current_admin,
        action="app_config.create",
        target_type="app_config",
        target_id=config.id,
        summary=f"Created App config {config.key}",
        details={
            "key": config.key,
            "is_enabled": config.is_enabled,
        },
    )
    return config


@router.get("/configs/{config_id}", response_model=AppConfigPublic)
def read_app_config(session: SessionDep, config_id: uuid.UUID) -> Any:
    """
    Get an App key-value config by ID.
    """
    config = crud.get_app_config(session=session, config_id=config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Config not found")
    return config


@router.patch("/configs/{config_id}", response_model=AppConfigPublic)
def update_app_config(
    *,
    session: SessionDep,
    current_admin: User = Depends(get_current_active_superuser),
    config_id: uuid.UUID,
    config_in: AppConfigUpdate,
) -> Any:
    """
    Update an App key-value config.
    """
    config = crud.get_app_config(session=session, config_id=config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Config not found")
    normalized_config = _normalize_config_update(config_in)
    if normalized_config.key and normalized_config.key != config.key:
        existing_config = crud.get_app_config_by_key(
            session=session, key=normalized_config.key
        )
        if existing_config:
            raise HTTPException(status_code=400, detail="Config key already exists")
    previous_data = AppConfigPublic.model_validate(config).model_dump(mode="json")
    updated_config = crud.update_app_config(
        session=session,
        db_config=config,
        config_in=normalized_config,
    )
    log_admin_operation(
        session=session,
        current_admin=current_admin,
        action="app_config.update",
        target_type="app_config",
        target_id=config_id,
        summary=f"Updated App config {updated_config.key}",
        details={
            "previous": previous_data,
            "updated": AppConfigPublic.model_validate(updated_config).model_dump(
                mode="json"
            ),
        },
    )
    return updated_config
