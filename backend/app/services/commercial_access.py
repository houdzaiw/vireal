"""Signed edge country context; never trust client-supplied geography."""

import hashlib
import hmac
import re
import time
from datetime import UTC, datetime

from fastapi import HTTPException, Request
from sqlmodel import Session, col, select

from app.core.config import settings
from app.models import (
    AppEffect,
    AppEffectCategory,
    AppEffectVariant,
    AppManagedMediaAsset,
    AppOrder,
    AppUser,
    AppUserIdentity,
    AppUserSession,
)
from app.services.app_identity import hash_clerk_session_id
from app.services.clerk_auth import (
    ClerkAPIError,
    ClerkAuthenticationError,
    ClerkSessionClaims,
    ClerkUserProfile,
    get_clerk_auth_service,
)
from app.services.effect_validation import validate_effect_variant

# Reviewed beneficiary only. Deployment must separately bind its exact existing
# Clerk subject and business user ID; this does not move any historical order.
PAYMENT_ONLY_EMAIL = "li522903183@163.com"
PAYMENT_ONLY_COUNTRIES = frozenset({"CN", "HK"})
CREATIVE_CATEGORY_SLUGS = frozenset({"character", "pet", "object"})


def payment_only_acceptance_enabled() -> bool:
    """Fail closed after expiry or an unsafe in-process configuration change."""
    subject = settings.APP_PAYMENT_ONLY_ACCEPTANCE_SUBJECT
    expires = settings.APP_PAYMENT_ONLY_ACCEPTANCE_EXPIRES_AT
    return bool(
        settings.APP_PAYMENT_ONLY_ACCEPTANCE_ENABLED
        and settings.ENVIRONMENT == "production"
        and settings.APP_AUTH_MODE == "clerk"
        and settings.CLERK_ISSUER_URL
        and subject
        and re.fullmatch(r"user_[A-Za-z0-9_-]+", subject)
        and settings.APP_PAYMENT_ONLY_ACCEPTANCE_USER_ID
        and expires
        and expires.tzinfo is not None
        and 0 < (expires - datetime.now(UTC)).total_seconds() <= 86400
        and settings.APP_REGION_ENFORCEMENT_ENABLED
        and settings.APP_EDGE_SIGNING_SECRET
        and len(settings.APP_EDGE_SIGNING_SECRET) >= 32
        and settings.PAYPAL_ENABLED
        and settings.PAYPAL_ENVIRONMENT == "live"
        and settings.APP_COMMERCE_TERMS_APPROVED
        and not settings.APP_PUBLIC_REGISTRATION_ENABLED
        and not settings.APP_CONTROLLED_REGISTRATION_ENABLED
        and not settings.APP_CONTROLLED_CN_ACCOUNT_SETUP_ENABLED
        and not settings.APP_INTERNAL_ACCEPTANCE_ENABLED
        and not settings.APP_LIVE_ACCEPTANCE_ENABLED
        and not settings.APP_LIVE_ACCEPTANCE_SUBJECTS
        and not settings.APP_VIDEO_SUBMISSIONS_ENABLED
        and not settings.ADMIN_PUBLIC_SIGNUP_ENABLED
        and not settings.LOCAL_DEMO_ENABLED
        and not settings.APP_LEGACY_VIDEO_TASKS_ENABLED
        and not settings.APP_GENERATION_ACCEPTANCE_ENABLED
    )


def payment_only_user(
    request: Request, session: Session, *, verify_profile: bool = False
) -> AppUser | None:
    # Only genuine signed CN/HK context; this never changes ordinary region policy.
    if (
        not payment_only_acceptance_enabled()
        or edge_country(request) not in PAYMENT_ONLY_COUNTRIES
    ):
        return None
    claims = getattr(request.state, "clerk_claims", None)
    if claims is None:
        authorization = request.headers.get("authorization", "")
        if not authorization.startswith("Bearer "):
            return None
        try:
            claims = get_clerk_auth_service().verify_session_token(authorization[7:])
        except ClerkAuthenticationError, ValueError:
            return None
    if (
        not isinstance(claims, ClerkSessionClaims)
        or claims.subject != settings.APP_PAYMENT_ONLY_ACCEPTANCE_SUBJECT
        or claims.issuer.rstrip("/") != str(settings.CLERK_ISSUER_URL).rstrip("/")
    ):
        return None
    identity = session.exec(
        select(AppUserIdentity).where(
            AppUserIdentity.app_user_id == settings.APP_PAYMENT_ONLY_ACCEPTANCE_USER_ID,
            AppUserIdentity.subject == claims.subject,
            AppUserIdentity.issuer == claims.issuer,
            col(AppUserIdentity.email_verified).is_(True),
        )
    ).first()
    if not identity or identity.primary_email.casefold() != PAYMENT_ONLY_EMAIL:
        return None
    local_session = session.exec(
        select(AppUserSession).where(
            AppUserSession.app_user_id == identity.app_user_id,
            AppUserSession.session_id_hash == hash_clerk_session_id(claims.session_id),
            col(AppUserSession.revoked_at).is_(None),
        )
    ).first()
    user = session.get(AppUser, identity.app_user_id)
    if (
        not local_session
        or not user
        or user.account_type != "clerk"
        or user.status != "active"
        or user.deleted_at is not None
        or user.payment_hold
    ):
        return None
    if verify_profile:
        try:
            profile = get_clerk_auth_service().get_user_profile(claims.subject)
        except ClerkAPIError:
            return None
        if (
            not profile.email_verified
            or profile.primary_email.casefold() != PAYMENT_ONLY_EMAIL
        ):
            return None
    return user


def payment_only_order_created(session: Session, user: AppUser) -> bool:
    # Lifetime slot, including canceled, failed, unknown and refunded orders.
    # No toggled flag, refreshed tab or new idempotency key resets this slot.
    return (
        session.exec(
            select(AppOrder.id)
            .where(
                AppOrder.app_user_id == user.id,
                AppOrder.provider == "paypal",
                AppOrder.payment_environment == "live",
            )
            .limit(1)
        ).first()
        is not None
    )


def launch_effect_allowed(slug: str) -> bool:
    # Retired real-person intimacy effects must stay unavailable even if an
    # older deployment still has them in APP_LAUNCH_EFFECT_SLUGS.
    if slug.startswith(("kiss-", "romance-")):
        return False
    # Staging is a public preview origin too. Only local development can browse
    # the full legacy fixture catalog while new themes are being qualified.
    return settings.ENVIRONMENT == "local" or slug in settings.APP_LAUNCH_EFFECT_SLUGS


def creative_effect_media_available(
    session: Session, effect: AppEffect, category: AppEffectCategory
) -> bool:
    """Require live cover and preview assets for a new creative theme."""
    if category.slug not in CREATIVE_CATEGORY_SLUGS:
        return True
    if effect.poster_asset_id is None or effect.preview_asset_id is None:
        return False
    for asset_id, kind in (
        (effect.poster_asset_id, "poster"),
        (effect.preview_asset_id, "preview_video"),
    ):
        asset = session.get(AppManagedMediaAsset, asset_id)
        if (
            asset is None
            or asset.kind != kind
            or asset.status != "active"
            or asset.deleted_at is not None
        ):
            return False
    return True


def creative_launch_variant_available(
    category: AppEffectCategory,
    *,
    input_image_count: int,
    duration_seconds: int,
    coin_cost: int,
) -> bool:
    """Keep the first public creative offer within its reviewed one-image scope."""
    return category.slug not in CREATIVE_CATEGORY_SLUGS or (
        input_image_count == 1 and duration_seconds == 5 and coin_cost > 0
    )


def public_effect_variant_available(
    effect: AppEffect, category: AppEffectCategory, variant: AppEffectVariant
) -> bool:
    """Hide records that the generation endpoint would reject after publication."""
    if variant.provider == "fal" and not settings.FAL_ENABLED:
        return False
    if not creative_launch_variant_available(
        category,
        input_image_count=effect.input_image_count,
        duration_seconds=variant.duration_seconds,
        coin_cost=variant.coin_cost,
    ):
        return False
    try:
        validate_effect_variant(
            provider=variant.provider,
            model=variant.model,
            input_image_count=effect.input_image_count,
            duration_seconds=variant.duration_seconds,
            prompt=variant.prompt,
            negative_prompt=variant.negative_prompt,
        )
    except ValueError:
        return False
    return True


def acceptance_subject_allowed(*, subject: str, issuer: str) -> bool:
    return bool(
        settings.ENVIRONMENT == "production"
        and settings.APP_LIVE_ACCEPTANCE_ENABLED
        and not settings.APP_CONTROLLED_CN_ACCOUNT_SETUP_ENABLED
        and not settings.APP_GENERATION_ACCEPTANCE_ENABLED
        and settings.APP_AUTH_MODE == "clerk"
        and settings.APP_COMMERCE_TERMS_APPROVED
        and settings.CLERK_ISSUER_URL
        and issuer.rstrip("/") == str(settings.CLERK_ISSUER_URL).rstrip("/")
        and subject in settings.APP_LIVE_ACCEPTANCE_SUBJECTS
    )


def controlled_registration_enabled() -> bool:
    """Account setup only; never an entitlement to payment or generation."""
    return bool(
        settings.APP_CONTROLLED_REGISTRATION_ENABLED
        and settings.ENVIRONMENT == "production"
        and settings.APP_AUTH_MODE == "clerk"
        and settings.CLERK_ISSUER_URL
        and settings.APP_CONTROLLED_REGISTRATION_EMAIL
        and settings.APP_REGION_ENFORCEMENT_ENABLED
        and not settings.APP_PUBLIC_REGISTRATION_ENABLED
        and not settings.PAYPAL_ENABLED
        and not settings.APP_LIVE_ACCEPTANCE_ENABLED
        and not settings.APP_COMMERCE_TERMS_APPROVED
        and not settings.ADMIN_PUBLIC_SIGNUP_ENABLED
        and not settings.APP_PAYMENT_ONLY_ACCEPTANCE_ENABLED
        and not settings.APP_GENERATION_ACCEPTANCE_ENABLED
        and (
            not settings.APP_CONTROLLED_CN_ACCOUNT_SETUP_ENABLED
            or _controlled_cn_setup_configuration_safe()
        )
    )


def _controlled_cn_setup_configuration_safe() -> bool:
    expires = settings.APP_CONTROLLED_CN_ACCOUNT_SETUP_EXPIRES_AT
    return bool(
        expires
        and expires.tzinfo is not None
        and 0 < (expires - datetime.now(UTC)).total_seconds() <= 8 * 3600
        and settings.APP_EDGE_SIGNING_SECRET
        and len(settings.APP_EDGE_SIGNING_SECRET) >= 32
        and not settings.APP_VIDEO_SUBMISSIONS_ENABLED
        and not settings.APP_PAYMENT_ONLY_REPLACEMENT_ENABLED
        and not settings.APP_INTERNAL_ACCEPTANCE_ENABLED
        and not settings.APP_LIVE_ACCEPTANCE_SUBJECTS
        and not settings.LOCAL_DEMO_ENABLED
        and not settings.APP_LEGACY_VIDEO_TASKS_ENABLED
    )


def controlled_cn_account_setup_enabled() -> bool:
    return bool(
        settings.APP_CONTROLLED_CN_ACCOUNT_SETUP_ENABLED
        and controlled_registration_enabled()
    )


def controlled_cn_account_setup_profile_allowed(
    request: Request, *, profile: ClerkUserProfile, issuer: str
) -> bool:
    """Only verified account setup; never rewrites region_allowed or pays."""
    return bool(
        controlled_cn_account_setup_enabled()
        and edge_country(request) == "CN"
        and controlled_registration_profile_allowed(profile=profile, issuer=issuer)
    )


def controlled_registration_profile_allowed(
    *, profile: ClerkUserProfile, issuer: str
) -> bool:
    # Only the authoritative Clerk profile is used, not a client email/header.
    return bool(
        controlled_registration_enabled()
        and issuer.rstrip("/") == str(settings.CLERK_ISSUER_URL).rstrip("/")
        and profile.email_verified
        and profile.primary_email.casefold()
        == str(settings.APP_CONTROLLED_REGISTRATION_EMAIL).casefold()
    )


def acceptance_request_allowed(request: Request) -> bool:
    claims = getattr(request.state, "clerk_claims", None)
    if claims is None:
        authorization = request.headers.get("authorization", "")
        if not authorization.startswith("Bearer "):
            return False
        try:
            claims = get_clerk_auth_service().verify_session_token(authorization[7:])
        except ClerkAuthenticationError, ValueError:
            return False
    if not isinstance(claims, ClerkSessionClaims):
        return False
    return acceptance_subject_allowed(subject=claims.subject, issuer=claims.issuer)


def require_new_commerce_user(
    request: Request,
    *,
    session: Session | None = None,
    user: AppUser | None = None,
    verify_profile: bool = False,
) -> None:
    from app.services.pilot_access import require_pilot_commerce

    require_pilot_commerce(request, session, user, verify_profile=verify_profile)
    # The raw mode stays a commerce kill switch even after its window expires.
    if settings.APP_GENERATION_ACCEPTANCE_ENABLED:
        raise HTTPException(
            403, "Generation acceptance does not permit other new commerce"
        )
    if settings.APP_CONTROLLED_CN_ACCOUNT_SETUP_ENABLED:
        raise HTTPException(403, "Account setup does not permit new commerce")
    if settings.APP_PAYMENT_ONLY_ACCEPTANCE_ENABLED:
        raise HTTPException(
            403, "Payment-only acceptance does not permit uploads or generation"
        )
    if settings.APP_LIVE_ACCEPTANCE_ENABLED and not acceptance_request_allowed(request):
        raise HTTPException(
            403,
            "Only approved Live acceptance identities may create new commerce actions",
        )


def edge_country(request: Request) -> str | None:
    timestamp = request.headers.get("x-vireal-edge-time", "")
    country = request.headers.get("x-vireal-edge-country", "")
    signature = request.headers.get("x-vireal-edge-signature", "")
    if not settings.APP_EDGE_SIGNING_SECRET or not re.fullmatch(r"[A-Z]{2}", country):
        return None
    try:
        if (
            abs(time.time() - int(timestamp))
            > settings.APP_EDGE_SIGNATURE_TOLERANCE_SECONDS
        ):
            return None
    except ValueError:
        return None
    message = "\n".join((request.method, request.url.path, timestamp, country))
    expected = hmac.new(
        settings.APP_EDGE_SIGNING_SECRET.encode(), message.encode(), hashlib.sha256
    ).hexdigest()
    return country if hmac.compare_digest(expected, signature) else None


def region_allowed(request: Request) -> bool:
    if settings.public_market_restrictions_required():
        country = edge_country(request)
        return bool(
            settings.APP_REGION_ENFORCEMENT_ENABLED
            and country not in {None, "CN", "XX", "T1"}
            and country in settings.APP_PUBLIC_MARKET_COUNTRIES
        )
    if not settings.APP_REGION_ENFORCEMENT_ENABLED:
        return True
    return edge_country(request) not in {None, "CN", "XX", "T1"}


def require_region(request: Request) -> None:
    if not region_allowed(request):
        raise HTTPException(
            403, "Service is unavailable in this region / 当前地区暂未开放服务"
        )


def internal_acceptance_enabled() -> bool:
    """Fail closed even if runtime settings are changed without validation."""
    subject = settings.APP_INTERNAL_ACCEPTANCE_SUBJECT
    return bool(
        settings.APP_INTERNAL_ACCEPTANCE_ENABLED
        and settings.ENVIRONMENT == "production"
        and settings.APP_AUTH_MODE == "clerk"
        and settings.CLERK_ISSUER_URL
        and subject
        and re.fullmatch(r"user_[A-Za-z0-9_-]+", subject)
        and settings.APP_REGION_ENFORCEMENT_ENABLED
        and not settings.APP_PUBLIC_REGISTRATION_ENABLED
        and not settings.PAYPAL_ENABLED
        and not settings.APP_LIVE_ACCEPTANCE_ENABLED
        and not settings.APP_COMMERCE_TERMS_APPROVED
        and not settings.ADMIN_PUBLIC_SIGNUP_ENABLED
        and not settings.LOCAL_DEMO_ENABLED
        and not settings.APP_LEGACY_VIDEO_TASKS_ENABLED
        and not settings.APP_PAYMENT_ONLY_ACCEPTANCE_ENABLED
        and not settings.APP_CONTROLLED_CN_ACCOUNT_SETUP_ENABLED
        and not settings.APP_GENERATION_ACCEPTANCE_ENABLED
    )


def internal_generation_allowed(
    request: Request,
    session: Session,
    user: AppUser,
    *,
    claims: ClerkSessionClaims | None = None,
) -> bool:
    # Callers must authenticate an existing, unrevoked local session first.
    # Never look at email, query strings or identity headers supplied by clients.
    claims = claims or getattr(request.state, "clerk_claims", None)
    if (
        not internal_acceptance_enabled()
        or edge_country(request) != "CN"
        or not isinstance(claims, ClerkSessionClaims)
        or claims.subject != settings.APP_INTERNAL_ACCEPTANCE_SUBJECT
        or claims.issuer.rstrip("/") != str(settings.CLERK_ISSUER_URL).rstrip("/")
        or user.account_type != "clerk"
        or user.status != "active"
        or user.deleted_at is not None
        or user.payment_hold
    ):
        return False
    identity = session.exec(
        select(AppUserIdentity).where(
            AppUserIdentity.app_user_id == user.id,
            AppUserIdentity.subject == claims.subject,
            AppUserIdentity.issuer == claims.issuer,
            col(AppUserIdentity.email_verified).is_(True),
        )
    ).first()
    return identity is not None


def require_generation_region(
    request: Request, session: Session, user: AppUser
) -> None:
    """Narrow exception for upload/task creation; financial guards stay separate."""
    if not region_allowed(request) and not internal_generation_allowed(
        request, session, user
    ):
        require_region(request)


def lock_commercial_user(session: Session, user: AppUser) -> AppUser:
    locked = session.exec(
        select(AppUser)
        .where(AppUser.id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if locked.status != "active" or locked.deleted_at is not None:
        raise HTTPException(403, "Inactive app user")
    from app.services.account_deletion import get_deletion_request

    if get_deletion_request(session, locked.id) is not None:
        raise HTTPException(409, "Account deletion is pending")
    if locked.payment_hold:
        raise HTTPException(
            409,
            "Payment account is under review; contact support / 支付账户审核中，请联系客服",
        )
    return locked
