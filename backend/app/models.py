import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import EmailStr, field_validator, model_validator
from sqlalchemy import CheckConstraint, Column, DateTime, Text, UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel
from sqlmodel.main import SQLModelConfig  # type: ignore[attr-defined]


def get_datetime_utc() -> datetime:
    return datetime.now(UTC)


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    is_superuser: bool = False
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on creation
class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)


class UserRegister(SQLModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on update, all are optional
class UserUpdate(SQLModel):
    email: EmailStr | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    is_superuser: bool | None = None
    full_name: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UserUpdateMe(SQLModel):
    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)


class UpdatePassword(SQLModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    items: list[Item] = Relationship(back_populates="owner", cascade_delete=True)


# Properties to return via API, id is always required
class UserPublic(UserBase):
    id: uuid.UUID
    created_at: datetime | None = None


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


class AppUserBase(SQLModel):
    nickname: str | None = Field(default=None, max_length=50)
    avatar_url: str | None = Field(default=None, max_length=2048)
    status: str = Field(default="active", max_length=20, index=True)
    account_type: str = Field(default="legacy_test", max_length=20, index=True)


class AppUser(AppUserBase, table=True):
    __tablename__ = "app_user"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    payment_hold: bool = Field(default=False)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    deleted_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    devices: list[AppDevice] = Relationship(
        back_populates="app_user", cascade_delete=True
    )
    contents: list[AppContent] = Relationship(
        back_populates="app_user", cascade_delete=True
    )
    orders: list[AppOrder] = Relationship(
        back_populates="app_user", cascade_delete=True
    )
    generations: list[AppGeneration] = Relationship(
        back_populates="app_user", cascade_delete=True
    )
    uploads: list[AppUpload] = Relationship(
        back_populates="app_user", cascade_delete=True
    )
    video_tasks: list[AppVideoTask] = Relationship(
        back_populates="app_user", cascade_delete=True
    )
    identities: list[AppUserIdentity] = Relationship(
        back_populates="app_user", cascade_delete=True
    )
    sessions: list[AppUserSession] = Relationship(
        back_populates="app_user", cascade_delete=True
    )


class AppDevice(SQLModel, table=True):
    __tablename__ = "app_device"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", nullable=False, ondelete="CASCADE", index=True
    )
    device_uuid_hash: str = Field(unique=True, index=True, max_length=64)
    platform: str = Field(max_length=20)
    last_login_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    app_user: AppUser | None = Relationship(back_populates="devices")


class AppUserIdentity(SQLModel, table=True):
    __tablename__ = "app_user_identity"
    __table_args__ = (
        UniqueConstraint(
            "issuer",
            "subject",
            name="uq_app_user_identity_issuer_subject",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id",
        nullable=False,
        ondelete="CASCADE",
        unique=True,
        index=True,
    )
    issuer: str = Field(max_length=2048)
    subject: str = Field(max_length=255, index=True)
    primary_email: str = Field(max_length=255, index=True)
    email_verified: bool = False
    providers_json: str = Field(default="[]", sa_type=Text)
    last_login_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    login_count: int = 0
    last_session_id_hash: str | None = Field(default=None, max_length=64)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    app_user: AppUser | None = Relationship(back_populates="identities")


class AppUserSession(SQLModel, table=True):
    __tablename__ = "app_user_session"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id",
        nullable=False,
        ondelete="CASCADE",
        index=True,
    )
    session_id_hash: str = Field(unique=True, index=True, max_length=64)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    last_seen_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    revoked_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    app_user: AppUser | None = Relationship(back_populates="sessions")


class AppUserPublic(AppUserBase):
    id: uuid.UUID
    created_at: datetime | None = None


class AppUserIdentityPublic(SQLModel):
    email: EmailStr
    email_verified: bool
    auth_providers: list[Literal["email", "google", "apple"]]
    last_login_at: datetime | None = None
    login_count: int = 0


class AppUserWithIdentityPublic(AppUserPublic):
    identity: AppUserIdentityPublic | None = None


class AppAuthSessionResponse(SQLModel):
    app_user: AppUserWithIdentityPublic
    is_new_user: bool
    internal_generation_allowed: bool = False
    generation_acceptance_read_allowed: bool = False


class AppDeviceLoginRequest(SQLModel):
    device_uuid: str = Field(min_length=8, max_length=255)
    platform: Literal["ios", "android"]


class AppDeviceLoginResponse(SQLModel):
    access_token: str
    token_type: str = "bearer"
    app_user: AppUserPublic
    is_new_user: bool


class AppTokenPayload(SQLModel):
    sub: str | None = None
    typ: str | None = None


class AppUserProfileUpdate(SQLModel):
    nickname: str | None = Field(default=None, min_length=1, max_length=50)
    avatar_url: str | None = Field(default=None, max_length=2048)


class AppAccountDeletionRequest(SQLModel, table=True):
    """A user initiated request; completion is a separate, audited operation."""

    __tablename__ = "app_account_deletion_request"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # Keep the request receipt after the user row is removed, without retaining
    # an account identifier in the receipt indefinitely.
    app_user_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="app_user.id",
        ondelete="SET NULL",
        unique=True,
        index=True,
    )
    status: str = Field(default="requested", max_length=20, index=True)
    retention_notice: str = Field(sa_type=Text)
    requested_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    due_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    completed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


class AppAccountDeletionConfirmation(SQLModel):
    model_config = SQLModelConfig(extra="forbid")
    confirm: Literal[True]


class AppAccountDeletionRequestPublic(SQLModel):
    id: uuid.UUID
    status: Literal["requested", "processing", "completed"]
    retention_notice: str
    requested_at: datetime
    due_at: datetime
    completed_at: datetime | None = None


class AppAccountDeletionPolicyPublic(SQLModel):
    processing_days: int
    retention_notice: str


class AppAccountDeletionRequestAdminPublic(AppAccountDeletionRequestPublic):
    app_user_id: uuid.UUID | None


class AppAccountDeletionRequestsPublic(SQLModel):
    data: list[AppAccountDeletionRequestAdminPublic]
    count: int


class AppAccountDeletionInventoryPublic(SQLModel):
    request_id: uuid.UUID
    app_user_id: uuid.UUID
    counts: dict[str, int]


class AppUpload(SQLModel, table=True):
    __tablename__ = "app_upload"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", nullable=False, ondelete="CASCADE", index=True
    )
    effect_id: uuid.UUID | None = Field(
        default=None, foreign_key="app_effect.id", ondelete="SET NULL", index=True
    )
    url: str
    object_key: str = Field(max_length=2048)
    content_type: str = Field(max_length=100)
    size: int
    rights_confirmed: bool = Field(default=False)
    status: str = Field(default="active", max_length=20, index=True)
    # Existing uploads remain approved; hosted uploads require a new review.
    review_status: str = Field(default="approved", max_length=20, index=True)
    reviewed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    reviewed_by_admin_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    review_note: str | None = Field(default=None, max_length=500)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    expires_at: datetime = Field(sa_type=DateTime(timezone=True), index=True)  # type: ignore
    deleted_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    app_user: AppUser | None = Relationship(back_populates="uploads")


class AppUploadPublic(SQLModel):
    id: uuid.UUID
    effect_id: uuid.UUID | None = None
    url: str
    content_type: str
    size: int
    expires_at: datetime
    review_status: Literal["approved", "pending", "rejected", "expired"] = "approved"


class AppVideoTask(SQLModel, table=True):
    __tablename__ = "app_video_task"
    __table_args__ = (
        UniqueConstraint(
            "app_user_id",
            "idempotency_key",
            name="uq_app_video_task_user_idempotency_key",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", nullable=False, ondelete="CASCADE", index=True
    )
    idempotency_key: str = Field(max_length=255)
    template_id: str = Field(max_length=50)
    effect_id: uuid.UUID | None = Field(
        default=None, foreign_key="app_effect.id", ondelete="SET NULL", index=True
    )
    variant_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="app_effect_variant.id",
        ondelete="SET NULL",
        index=True,
    )
    coin_cost_snapshot: int | None = Field(default=None, ge=0)
    prompt_version_snapshot: str | None = Field(default=None, max_length=40)
    upload_ids_json: str = Field(sa_type=Text)
    mode: str = Field(default="advanced", max_length=20, index=True)
    provider: str = Field(default="replicate", max_length=30)
    model: str = Field(max_length=255)
    execution_type: str = Field(default="wan", max_length=30, index=True)
    is_demo: bool = Field(default=False, index=True)
    fallback_reason: str | None = Field(default=None, max_length=80, index=True)
    provider_task_id: str | None = Field(
        default=None, unique=True, index=True, max_length=255
    )
    status: str = Field(default="submitting", max_length=30, index=True)
    duration: int
    source_duration: int | None = None
    resolution: str = Field(default="720p", max_length=20)
    aspect_ratio: str = Field(default="9:16", max_length=20)
    seed: int
    provider_output_url: str | None = Field(default=None, sa_type=Text)
    output_object_key: str | None = Field(default=None, max_length=2048)
    # Historical delivered tasks remain approved; new Worker outputs enter review.
    delivery_review_status: str = Field(default="approved", max_length=20, index=True)
    delivery_reviewed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    delivery_reviewed_by_admin_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    delivery_review_note: str | None = Field(default=None, max_length=500)
    error: str | None = Field(default=None, sa_type=Text)
    metrics_json: str | None = Field(default=None, sa_type=Text)
    submission_attempted_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    real_submission_counted_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    provider_last_checked_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True, index=True),
    )
    provider_next_check_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True, index=True),
    )
    worker_attempts: int = Field(default=0)
    worker_locked_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    next_attempt_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    completed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    coin_refunded_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    deleted_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    expires_at: datetime = Field(sa_type=DateTime(timezone=True), index=True)  # type: ignore
    app_user: AppUser | None = Relationship(back_populates="video_tasks")
    webhook_events: list[AppVideoTaskWebhookEvent] = Relationship(
        back_populates="video_task", cascade_delete=True
    )


class AppVideoTaskWebhookEvent(SQLModel, table=True):
    __tablename__ = "app_video_task_webhook_event"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    video_task_id: uuid.UUID = Field(
        foreign_key="app_video_task.id",
        nullable=False,
        ondelete="CASCADE",
        index=True,
    )
    webhook_id: str = Field(unique=True, index=True, max_length=255)
    provider_task_id: str = Field(index=True, max_length=255)
    provider_status: str = Field(max_length=30)
    payload_sha256: str = Field(max_length=64)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    video_task: AppVideoTask | None = Relationship(back_populates="webhook_events")


class AppVideoTaskReport(SQLModel, table=True):
    __tablename__ = "app_video_task_report"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    video_task_id: uuid.UUID = Field(
        foreign_key="app_video_task.id",
        nullable=False,
        ondelete="CASCADE",
        unique=True,
        index=True,
    )
    reporter_app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", nullable=False, ondelete="CASCADE", index=True
    )
    reason: str = Field(max_length=40)
    details: str | None = Field(default=None, max_length=500)
    status: str = Field(default="open", max_length=20, index=True)
    resolution_note: str | None = Field(default=None, max_length=500)
    reviewed_by_admin_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    resolved_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class AppVideoTaskReportCreate(SQLModel):
    reason: Literal["unsafe", "identity", "copyright", "other"]
    details: str | None = Field(default=None, max_length=500)


class AppVideoTaskReportPublic(SQLModel):
    id: uuid.UUID
    video_task_id: uuid.UUID
    reason: str
    status: Literal["open", "dismissed", "removed"]
    created_at: datetime
    resolved_at: datetime | None = None


class AppVideoTaskCreate(SQLModel):
    template_id: Literal["dance"] | None = None
    effect_id: uuid.UUID | None = None
    variant_id: uuid.UUID | None = None
    upload_ids: list[uuid.UUID] = Field(min_length=1, max_length=2)
    # Advanced preserves compatibility while v1.0 H5 and v1.1 API overlap.
    # The v1.1 client always sends this field explicitly and defaults to standard.
    mode: Literal["standard", "advanced"] = "advanced"
    duration: Literal[5, 10] | None = None

    @model_validator(mode="after")
    def validate_task_shape(self) -> AppVideoTaskCreate:
        uses_effect = self.effect_id is not None or self.variant_id is not None
        if uses_effect:
            if self.effect_id is None or self.variant_id is None:
                raise ValueError("effect_id and variant_id must be provided together")
            return self
        if self.template_id != "dance" or self.duration is None:
            raise ValueError("legacy tasks require template_id and duration")
        if len(self.upload_ids) != 1:
            raise ValueError("legacy dance tasks require exactly one upload")
        return self


class AppVideoTaskQuotaPublic(SQLModel):
    user_real_limit: int
    user_real_remaining: int
    wan_global_limit: int
    wan_global_remaining: int
    resets_at: datetime
    concurrent_limit: int = 1
    concurrent_remaining: int = 0
    global_real_limit: int = 30
    global_real_remaining: int = 0


class AppVideoTaskPublic(SQLModel):
    id: uuid.UUID
    template_id: str
    status: Literal[
        "submitting",
        "pending",
        "running",
        "rendering_demo",
        "saving",
        "succeeded",
        "failed",
        "canceled",
        "submission_unknown",
        "expired",
    ]
    mode: Literal["standard", "advanced", "effect"]
    execution_type: Literal["minimax", "wan", "seedance", "local_demo"]
    is_demo: bool
    fallback_reason: str | None = None
    duration: int
    effect_id: uuid.UUID | None = None
    variant_id: uuid.UUID | None = None
    effect_slug: str | None = None
    effect_title: str | None = None
    coin_cost: int | None = None
    balance: int | None = None
    resolution: str
    aspect_ratio: str
    error: str | None = None
    playback_url: str | None = None
    playback_url_expires_at: datetime | None = None
    content_review_status: Literal[
        "available", "pending", "dismissed", "removed", "rejected", "expired"
    ] = "available"
    coin_refunded_at: datetime | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None
    expires_at: datetime
    quota: AppVideoTaskQuotaPublic | None = None


class AppVideoTasksPublic(SQLModel):
    data: list[AppVideoTaskPublic]
    count: int


class AppManagedMediaAsset(SQLModel, table=True):
    __tablename__ = "app_managed_media_asset"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    kind: str = Field(max_length=30, index=True)
    object_key: str = Field(unique=True, max_length=2048)
    content_type: str = Field(max_length=100)
    size_bytes: int = Field(ge=0)
    checksum_sha256: str = Field(max_length=64)
    status: str = Field(default="active", max_length=20, index=True)
    uploaded_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    deleted_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore


class AppEffectCategory(SQLModel, table=True):
    __tablename__ = "app_effect_category"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    slug: str = Field(unique=True, index=True, min_length=1, max_length=80)
    name_zh: str = Field(max_length=120)
    name_en: str = Field(max_length=120)
    tones_json: str = Field(default='["#476b70","#18262c","#98d9de"]', sa_type=Text)
    sort_order: int = Field(default=0, index=True)
    is_enabled: bool = Field(default=True, index=True)
    created_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    updated_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class AppEffect(SQLModel, table=True):
    __tablename__ = "app_effect"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    category_id: uuid.UUID = Field(
        foreign_key="app_effect_category.id", ondelete="RESTRICT", index=True
    )
    slug: str = Field(unique=True, index=True, min_length=1, max_length=120)
    title_zh: str = Field(max_length=160)
    title_en: str = Field(max_length=160)
    description: str | None = Field(default=None, sa_type=Text)
    input_image_count: int = Field(default=1, ge=1, le=2)
    poster_asset_id: uuid.UUID | None = Field(
        default=None, foreign_key="app_managed_media_asset.id", ondelete="SET NULL"
    )
    preview_asset_id: uuid.UUID | None = Field(
        default=None, foreign_key="app_managed_media_asset.id", ondelete="SET NULL"
    )
    sort_order: int = Field(default=0, index=True)
    publish_status: str = Field(default="draft", max_length=20, index=True)
    is_enabled: bool = Field(default=True, index=True)
    recommendation_label: str | None = Field(default=None, max_length=80)
    created_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    updated_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    published_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class AppEffectVariant(SQLModel, table=True):
    __tablename__ = "app_effect_variant"
    __table_args__ = (
        UniqueConstraint(
            "effect_id", "duration_seconds", name="uq_app_effect_variant_duration"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    effect_id: uuid.UUID = Field(
        foreign_key="app_effect.id", ondelete="CASCADE", index=True
    )
    duration_seconds: int = Field(ge=1, le=60)
    coin_cost: int = Field(ge=0)
    provider: str = Field(default="replicate", max_length=30)
    model: str = Field(max_length=255)
    model_type: str = Field(max_length=80)
    prompt: str = Field(sa_type=Text)
    negative_prompt: str | None = Field(default=None, sa_type=Text)
    prompt_version: str = Field(default="v1", max_length=40)
    is_default: bool = False
    is_enabled: bool = True
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class AppEffectRecommendation(SQLModel, table=True):
    __tablename__ = "app_effect_recommendation"

    effect_id: uuid.UUID = Field(
        foreign_key="app_effect.id", ondelete="CASCADE", primary_key=True
    )
    recommended_effect_id: uuid.UUID = Field(
        foreign_key="app_effect.id", ondelete="CASCADE", primary_key=True
    )
    sort_order: int = 0
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class AppCoinAccount(SQLModel, table=True):
    __tablename__ = "app_coin_account"

    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", ondelete="CASCADE", primary_key=True
    )
    balance: int = Field(default=0, ge=0)
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class AppCoinLedger(SQLModel, table=True):
    __tablename__ = "app_coin_ledger"
    __table_args__ = (
        UniqueConstraint(
            "app_user_id",
            "idempotency_key",
            name="uq_app_coin_ledger_user_idempotency_key",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", ondelete="CASCADE", index=True
    )
    delta: int
    balance_after: int = Field(ge=0)
    entry_type: str = Field(max_length=40, index=True)
    idempotency_key: str = Field(max_length=255)
    task_id: uuid.UUID | None = Field(
        default=None, foreign_key="app_video_task.id", ondelete="SET NULL", index=True
    )
    order_id: uuid.UUID | None = Field(
        default=None, foreign_key="app_order.id", ondelete="SET NULL", index=True
    )
    admin_user_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    reason: str = Field(max_length=500)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )


class AppCoinLedgerPublic(SQLModel):
    id: uuid.UUID
    delta: int
    balance_after: int
    entry_type: str
    reason: str
    task_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    created_at: datetime | None = None


class AppWalletPublic(SQLModel):
    balance: int
    daily_remaining: int
    concurrent_remaining: int
    resets_at: datetime
    ledger: list[AppCoinLedgerPublic] = Field(default_factory=list)
    payment_hold: bool = False
    global_real_limit: int = 30
    global_real_remaining: int = 0


class AdminAppWalletPublic(SQLModel):
    app_user_id: uuid.UUID
    balance: int
    account_initialized: bool
    ledger: list[AppCoinLedgerPublic]
    count: int
    skip: int
    limit: int


class AppContent(SQLModel, table=True):
    __tablename__ = "app_content"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", nullable=False, ondelete="CASCADE", index=True
    )
    text: str | None = Field(default=None, max_length=2000)
    status: str = Field(default="active", max_length=20, index=True)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    deleted_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    app_user: AppUser | None = Relationship(back_populates="contents")
    images: list[AppContentImage] = Relationship(
        back_populates="content", cascade_delete=True
    )


class AppContentImage(SQLModel, table=True):
    __tablename__ = "app_content_image"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    content_id: uuid.UUID = Field(
        foreign_key="app_content.id", nullable=False, ondelete="CASCADE", index=True
    )
    url: str = Field(max_length=2048)
    sort_order: int = Field(default=0)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    content: AppContent | None = Relationship(back_populates="images")


class AppContentCreate(SQLModel):
    text: str | None = Field(default=None, max_length=2000)
    image_urls: list[str] = Field(default_factory=list)


class AppContentImagePublic(SQLModel):
    id: uuid.UUID
    url: str
    sort_order: int


class AppContentAuthorPublic(SQLModel):
    id: uuid.UUID
    nickname: str | None = None
    avatar_url: str | None = None


class AppContentPublic(SQLModel):
    id: uuid.UUID
    app_user_id: uuid.UUID
    author: AppContentAuthorPublic
    text: str | None = None
    images: list[AppContentImagePublic]
    created_at: datetime | None = None


class AppContentsPublic(SQLModel):
    data: list[AppContentPublic]
    count: int


class AppGeneration(SQLModel, table=True):
    __tablename__ = "app_generation"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", nullable=False, ondelete="CASCADE", index=True
    )
    kind: str = Field(max_length=20, index=True)
    model: str = Field(max_length=80)
    provider: str = Field(default="local", max_length=40, index=True)
    provider_task_id: str | None = Field(default=None, max_length=200, index=True)
    status: str = Field(default="processing", max_length=20, index=True)
    prompt: str = Field(max_length=2000)
    style: str = Field(default="写实", max_length=50)
    aspect_ratio: str = Field(default="9:16", max_length=20)
    duration_seconds: int | None = Field(default=None, ge=1, le=60)
    consistency: bool = Field(default=True)
    reference_image_url: str | None = Field(default=None, max_length=2048)
    character_image_url: str | None = Field(default=None, max_length=2048)
    output_url: str | None = Field(default=None, max_length=2048)
    error_message: str | None = Field(default=None, max_length=500)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    completed_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    deleted_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    app_user: AppUser | None = Relationship(back_populates="generations")


class AppGenerationCreate(SQLModel):
    kind: Literal["video", "image"]
    prompt: str = Field(min_length=1, max_length=2000)
    style: str = Field(default="写实", min_length=1, max_length=50)
    aspect_ratio: str = Field(default="9:16", min_length=1, max_length=20)
    duration_seconds: int | None = Field(default=None, ge=1, le=60)
    consistency: bool = True
    reference_image_url: str | None = Field(default=None, max_length=2048)
    character_image_url: str | None = Field(default=None, max_length=2048)


class AppGenerationPublic(SQLModel):
    id: uuid.UUID
    app_user_id: uuid.UUID
    kind: str
    model: str
    provider: str
    provider_task_id: str | None = None
    status: str
    prompt: str
    style: str
    aspect_ratio: str
    duration_seconds: int | None = None
    consistency: bool
    reference_image_url: str | None = None
    character_image_url: str | None = None
    output_url: str | None = None
    error_message: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None


class AppGenerationsPublic(SQLModel):
    data: list[AppGenerationPublic]
    count: int


class AppGenerationQuotaPublic(SQLModel):
    video_total: int
    video_used: int
    video_remaining: int
    image_total: int
    image_used: int
    image_remaining: int


class AppGenerationAdminPublic(AppGenerationPublic):
    deleted_at: datetime | None = None


class AppGenerationsAdminPublic(SQLModel):
    data: list[AppGenerationAdminPublic]
    count: int


class AppUserAdminPublic(AppUserPublic):
    email: EmailStr | None = None
    email_verified: bool | None = None
    auth_providers: list[Literal["email", "google", "apple"]] = Field(
        default_factory=list
    )
    last_login_at: datetime | None = None
    login_count: int = 0
    updated_at: datetime | None = None
    deleted_at: datetime | None = None


class AppUsersPublic(SQLModel):
    data: list[AppUserAdminPublic]
    count: int


class AppUserStatusUpdate(SQLModel):
    status: Literal["active", "disabled"]


class AppContentAdminPublic(AppContentPublic):
    status: str
    deleted_at: datetime | None = None


class AppContentsAdminPublic(SQLModel):
    data: list[AppContentAdminPublic]
    count: int


class AppConfigBase(SQLModel):
    key: str = Field(min_length=1, max_length=120, index=True)
    value: str = Field(max_length=5000)
    description: str | None = Field(default=None, max_length=255)
    is_enabled: bool = Field(default=True, index=True)


class AppConfig(AppConfigBase, table=True):
    __tablename__ = "app_config"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    key: str = Field(unique=True, index=True, min_length=1, max_length=120)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )


class AppConfigCreate(AppConfigBase):
    pass


class AppConfigUpdate(SQLModel):
    key: str | None = Field(default=None, min_length=1, max_length=120)
    value: str | None = Field(default=None, max_length=5000)
    description: str | None = Field(default=None, max_length=255)
    is_enabled: bool | None = None


class AppConfigPublic(AppConfigBase):
    id: uuid.UUID
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AppConfigsPublic(SQLModel):
    data: list[AppConfigPublic]
    count: int


class AppConfigValuesPublic(SQLModel):
    data: dict[str, str]
    count: int


class AppOrder(SQLModel, table=True):
    __tablename__ = "app_order"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "payment_environment",
            "provider_order_id",
            name="uq_app_order_paypal_provider_order",
        ),
        UniqueConstraint(
            "provider",
            "payment_environment",
            "capture_id",
            name="uq_app_order_paypal_capture",
        ),
        UniqueConstraint(
            "app_user_id",
            "payment_idempotency_key",
            name="uq_app_order_paypal_idempotency",
        ),
        CheckConstraint(
            "provider <> 'paypal' OR (amount IS NOT NULL AND amount > 0 AND "
            "currency IS NOT NULL AND currency = 'USD' AND coin_quantity IS NOT NULL "
            "AND coin_quantity > 0 AND payment_environment IS NOT NULL AND "
            "payment_environment IN ('sandbox','live') AND payment_idempotency_key IS NOT NULL)",
            name="ck_app_order_paypal_snapshot",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", nullable=False, ondelete="CASCADE", index=True
    )
    provider: str = Field(max_length=20, index=True)
    product_id: str = Field(max_length=255)
    status: str = Field(default="created", max_length=20, index=True)
    amount: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=3)
    transaction_id: str | None = Field(default=None, max_length=255, index=True)
    payment_environment: str | None = Field(default=None, max_length=10)
    payment_idempotency_key: str | None = Field(default=None, max_length=120)
    provider_order_id: str | None = Field(default=None, max_length=255, index=True)
    capture_id: str | None = Field(default=None, max_length=255)
    coin_quantity: int | None = Field(default=None, ge=1)
    fulfilled_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    next_reconcile_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True, index=True),
    )
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    updated_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    paid_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))  # type: ignore
    app_user: AppUser | None = Relationship(back_populates="orders")
    events: list[AppOrderEvent] = Relationship(
        back_populates="order", cascade_delete=True
    )


class AppOrderEvent(SQLModel, table=True):
    __tablename__ = "app_order_event"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "event_id",
            name="uq_app_order_event_provider_event_id",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    order_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="app_order.id",
        nullable=True,
        ondelete="SET NULL",
        index=True,
    )
    provider: str = Field(max_length=20, index=True)
    event_id: str = Field(max_length=255, index=True)
    event_type: str = Field(max_length=100)
    status: str = Field(max_length=20, index=True)
    transaction_id: str | None = Field(default=None, max_length=255)
    raw_payload: str = Field(sa_type=Text)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    order: AppOrder | None = Relationship(back_populates="events")


class AppOrderCreate(SQLModel):
    provider: Literal["apple", "google"]
    product_id: str = Field(min_length=1, max_length=255)
    amount: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class AppOrderPublic(SQLModel):
    id: uuid.UUID
    app_user_id: uuid.UUID
    provider: str
    product_id: str
    status: str
    amount: int | None = None
    currency: str | None = None
    transaction_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    paid_at: datetime | None = None
    payment_environment: str | None = None
    provider_order_id: str | None = None
    capture_id: str | None = None
    coin_quantity: int | None = None
    fulfilled_at: datetime | None = None


class AppPayPalOrderCreate(SQLModel):
    model_config = SQLModelConfig(extra="forbid")
    product_id: str = Field(min_length=1, max_length=100)


class AppPayPalOrderRecoveryPublic(SQLModel):
    """Read-only guidance, never an entitlement to create a replacement."""

    order_id: uuid.UUID
    checked_at: datetime
    decision: Literal[
        "resume_original",
        "authorization_required",
        "settlement_pending",
        "credited",
        "manual_review",
        "replacement_candidate",
    ] = "manual_review"
    reason_code: str = Field(default="verification_required", max_length=80)
    provider_order_status: str | None = Field(default=None, max_length=30)
    provider_http_status: int | None = Field(default=None, ge=100, le=599)
    resume_allowed: bool = False
    replacement_candidate: bool = False
    replacement_allowed: Literal[False] = False


class AppPayPalReplacement(SQLModel, table=True):
    """One lifetime replacement grant; never erase either payment's history."""

    __tablename__ = "app_paypal_replacement"
    __table_args__ = (
        UniqueConstraint("app_user_id"),
        UniqueConstraint("original_order_id"),
        UniqueConstraint("replacement_order_id"),
        CheckConstraint(
            "replacement_order_id IS NULL OR replacement_order_id <> original_order_id"
        ),
        CheckConstraint("(replacement_order_id IS NULL) = (consumed_at IS NULL)"),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    app_user_id: uuid.UUID = Field(foreign_key="app_user.id", ondelete="RESTRICT")
    original_order_id: uuid.UUID = Field(
        foreign_key="app_order.id", ondelete="RESTRICT"
    )
    original_provider_order_id: str = Field(max_length=255)
    replacement_order_id: uuid.UUID | None = Field(
        default=None, foreign_key="app_order.id", ondelete="RESTRICT"
    )
    approved_by: uuid.UUID = Field(foreign_key="user.id", ondelete="RESTRICT")
    subject: str = Field(max_length=255)
    issuer: str = Field(max_length=500)
    idempotency_key: str = Field(max_length=120)
    reason: str = Field(max_length=500)
    evidence_reference: str = Field(max_length=500)
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    consumed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


class AppPayPalReplacementApproval(SQLModel):
    model_config = SQLModelConfig(extra="forbid")
    reason: str = Field(min_length=10, max_length=500)
    evidence_reference: str = Field(min_length=10, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=120)
    merchant_checked_no_payment: Literal[True]
    payer_confirmed_no_payment: Literal[True]
    expires_at: datetime

    @field_validator("reason", "evidence_reference", "idempotency_key")
    @classmethod
    def substantive_replacement_evidence(cls, value: str) -> str:
        if len(value.strip()) < 10:
            raise ValueError("Substantive evidence is required")
        return value.strip()


class AppPayPalReplacementPublic(SQLModel):
    id: uuid.UUID
    original_order_id: uuid.UUID
    replacement_order_id: uuid.UUID | None
    expires_at: datetime
    consumed_at: datetime | None


class AppPaymentCase(SQLModel, table=True):
    __tablename__ = "app_payment_case"
    __table_args__ = (
        UniqueConstraint("order_id", "kind", "external_id"),
        CheckConstraint("required_coins >= 0 AND recovered_coins >= 0"),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    order_id: uuid.UUID = Field(
        foreign_key="app_order.id", ondelete="CASCADE", index=True
    )
    app_user_id: uuid.UUID = Field(
        foreign_key="app_user.id", ondelete="CASCADE", index=True
    )
    kind: str = Field(max_length=40)
    external_id: str = Field(max_length=255)
    status: str = Field(default="open", max_length=20, index=True)
    required_coins: int = Field(default=0, ge=0)
    recovered_coins: int = Field(default=0, ge=0)
    reason: str = Field(default="", max_length=500)
    resolution: str | None = Field(default=None, max_length=20)
    resolved_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    resolved_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


class AppPaymentCasePublic(SQLModel):
    id: uuid.UUID
    order_id: uuid.UUID
    kind: str
    external_id: str
    status: str
    required_coins: int
    recovered_coins: int
    reason: str
    resolution: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class AppPaymentCaseResolve(SQLModel):
    resolution: Literal["recover", "dismiss"]
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def substantive_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("A substantive review reason is required")
        return value


class AppOrdersPublic(SQLModel):
    data: list[AppOrderPublic]
    count: int


class PaymentCallbackRequest(SQLModel):
    order_id: uuid.UUID
    event_id: str = Field(min_length=1, max_length=255)
    event_type: str = Field(min_length=1, max_length=100)
    status: Literal["paid", "failed", "refunded", "canceled"]
    transaction_id: str | None = Field(default=None, max_length=255)
    raw_data: dict[str, Any] = Field(default_factory=dict)


class AppOrderEventPublic(SQLModel):
    id: uuid.UUID
    order_id: uuid.UUID | None = None
    provider: str
    event_id: str
    event_type: str
    status: str
    transaction_id: str | None = None
    raw_payload: str
    created_at: datetime | None = None


class AppOrderEventsPublic(SQLModel):
    data: list[AppOrderEventPublic]
    count: int


class PaymentCallbackResponse(SQLModel):
    order: AppOrderPublic | None = None
    event: AppOrderEventPublic
    is_duplicate: bool
    message: str


class AppAdminOperationLog(SQLModel, table=True):
    __tablename__ = "app_admin_operation_log"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    admin_user_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="user.id",
        nullable=True,
        ondelete="SET NULL",
        index=True,
    )
    admin_email: str = Field(max_length=255, index=True)
    action: str = Field(max_length=120, index=True)
    target_type: str = Field(max_length=80, index=True)
    target_id: uuid.UUID | None = Field(default=None, index=True)
    summary: str | None = Field(default=None, max_length=500)
    details_json: str = Field(default="{}", sa_type=Text)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
        index=True,
    )


class AppAdminOperationLogPublic(SQLModel):
    id: uuid.UUID
    admin_user_id: uuid.UUID | None = None
    admin_email: str
    action: str
    target_type: str
    target_id: uuid.UUID | None = None
    summary: str | None = None
    details: dict[str, Any]
    created_at: datetime | None = None


class AppAdminOperationLogsPublic(SQLModel):
    data: list[AppAdminOperationLogPublic]
    count: int


# Shared properties
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Properties to receive on item creation
class ItemCreate(ItemBase):
    pass


# Properties to receive on item update
class ItemUpdate(SQLModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Database model, database table inferred from class name
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),  # type: ignore
    )
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: str | None = None


class NewPassword(SQLModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


# Register additive operational tables with Alembic/SQLModel metadata.
from app.models_operations import (  # noqa: E402, F401
    AppBudgetWindow,
    AppCostObservation,
    AppCostReservation,
    AppOperationalAlert,
)
from app.models_resources import (  # noqa: E402, F401
    AppMediaReadGrant,
    AppResourceAttempt,
    AppResourcePolicy,
)
