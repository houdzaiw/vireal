from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "SECRET_KEY": "test-secret-key-not-default",
        "PROJECT_NAME": "Vireal test",
        "DATABASE_URL": "postgresql://postgres:safe-password@localhost/vireal",
        "FIRST_SUPERUSER": "admin@example.com",
        "FIRST_SUPERUSER_PASSWORD": "safe-password",
        "FASTAPI_ENV": None,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_database_url_is_normalized_and_email_defaults_are_computed() -> None:
    configured = _settings(
        DATABASE_URL="postgres://postgres:safe-password@localhost/vireal",
        SMTP_HOST="smtp.example.com",
        EMAILS_FROM_EMAIL="hello@example.com",
    )
    assert str(configured.DATABASE_URL).startswith("postgresql+psycopg://")
    assert configured.EMAILS_FROM_NAME == "Vireal test"
    assert configured.emails_enabled is True
    already_normalized = _settings(
        DATABASE_URL=("postgresql+psycopg://postgres:safe-password@localhost/vireal")
    )
    assert str(already_normalized.DATABASE_URL).startswith("postgresql+psycopg://")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"DATABASE_POOL_SIZE": 0}, "DATABASE_POOL_SIZE"),
        ({"DATABASE_POOL_MAX_OVERFLOW": -1}, "DATABASE_POOL_MAX_OVERFLOW"),
        ({"DATABASE_POOL_TIMEOUT_SECONDS": 0}, "DATABASE_POOL_TIMEOUT_SECONDS"),
        (
            {"DATABASE_POOL_TIMEOUT_SECONDS": float("inf")},
            "DATABASE_POOL_TIMEOUT_SECONDS",
        ),
        ({"REPLICATE_WEBHOOK_URL": "http://example.com/hook"}, "must use HTTPS"),
        (
            {"REPLICATE_WEBHOOK_SIGNING_SECRET": "invalid"},
            "must start with whsec_",
        ),
        ({"APP_IMAGE_STORAGE_BACKEND": "r2"}, "R2 storage requires"),
        (
            {
                "APP_IMAGE_STORAGE_BACKEND": "r2",
                "R2_ENDPOINT_URL": "http://account.r2.cloudflarestorage.com",
                "R2_ACCESS_KEY_ID": "key",
                "R2_SECRET_ACCESS_KEY": "secret",
                "R2_BUCKET_NAME": "bucket",
            },
            "R2_ENDPOINT_URL must use HTTPS",
        ),
        (
            {
                "APP_IMAGE_STORAGE_BACKEND": "r2",
                "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
                "R2_ACCESS_KEY_ID": "key",
                "R2_SECRET_ACCESS_KEY": "secret",
                "R2_BUCKET_NAME": "bucket",
                "R2_OBJECT_PREFIX": "/",
            },
            "R2_OBJECT_PREFIX must not be empty",
        ),
        (
            {
                "APP_IMAGE_STORAGE_BACKEND": "r2",
                "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
                "R2_ACCESS_KEY_ID": "key",
                "R2_SECRET_ACCESS_KEY": "secret",
                "R2_BUCKET_NAME": "bucket",
                "R2_DOWNLOAD_URL_EXPIRE_SECONDS": 0,
            },
            "R2_DOWNLOAD_URL_EXPIRE_SECONDS",
        ),
        (
            {
                "APP_IMAGE_STORAGE_BACKEND": "r2",
                "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
                "R2_ACCESS_KEY_ID": "key",
                "R2_SECRET_ACCESS_KEY": "secret",
                "R2_BUCKET_NAME": "bucket",
                "R2_REPLICATE_URL_EXPIRE_SECONDS": 604801,
            },
            "R2_REPLICATE_URL_EXPIRE_SECONDS",
        ),
        (
            {
                "APP_IMAGE_STORAGE_BACKEND": "r2",
                "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
                "R2_ACCESS_KEY_ID": "key",
                "R2_SECRET_ACCESS_KEY": "secret",
                "R2_BUCKET_NAME": "bucket",
                "R2_VIDEO_PLAYBACK_URL_EXPIRE_SECONDS": 0,
            },
            "R2_VIDEO_PLAYBACK_URL_EXPIRE_SECONDS",
        ),
        ({"REPLICATE_ENABLED": True}, "video generation requires"),
        (
            {
                "APP_AUTH_MODE": "clerk",
                "CLERK_ISSUER_URL": "https://clerk.example.com",
            },
            "Clerk authentication requires",
        ),
        (
            {
                "CLOUDFLARE_ACCESS_REQUIRED": True,
                "CLOUDFLARE_ACCESS_TEAM_DOMAIN": "https://team.cloudflareaccess.com",
            },
            "Cloudflare Access requires",
        ),
        ({"ADMIN_LOGIN_MAX_FAILURES": 0}, "MAX_FAILURES must be positive"),
        ({"ADMIN_LOGIN_WINDOW_SECONDS": 0}, "WINDOW_SECONDS must be positive"),
        ({"APP_MEDIA_RETENTION_HOURS": 0}, "RETENTION_HOURS must be positive"),
        ({"MAX_GENERATED_VIDEO_BYTES": 0}, "VIDEO_BYTES must be positive"),
        ({"VIDEO_WORKER_POLL_SECONDS": 0}, "POLL_SECONDS must be positive"),
        ({"VIDEO_WORKER_MAX_ATTEMPTS": 0}, "MAX_ATTEMPTS must be positive"),
        ({"VIDEO_CLEANUP_INTERVAL_SECONDS": 0}, "INTERVAL_SECONDS must be positive"),
        ({"APP_USER_DAILY_REAL_SUBMISSIONS": 0}, "SUBMISSIONS must be positive"),
        ({"APP_USER_MAX_CONCURRENT_VIDEO_TASKS": 0}, "TASKS must be positive"),
        (
            {"APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS": 0},
            "APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS must be positive",
        ),
        (
            {"APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS": -1},
            "APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS must be positive",
        ),
        ({"APP_WAN_DAILY_GLOBAL_SUBMISSIONS": 0}, "SUBMISSIONS must be positive"),
        ({"APP_EFFECT_MAX_DURATION_SECONDS": 12}, "APP_EFFECT_MAX_DURATION_SECONDS"),
        ({"MAX_CATALOG_IMAGE_BYTES": 0}, "IMAGE_BYTES must be positive"),
        ({"MAX_CATALOG_VIDEO_BYTES": 0}, "VIDEO_BYTES must be positive"),
        ({"LOCAL_DEMO_FFMPEG_PATH": " "}, "FFMPEG_PATH must not be empty"),
        ({"LOCAL_DEMO_TIMEOUT_SECONDS": 0}, "TIMEOUT_SECONDS must be positive"),
        (
            {"PAYMENT_WEBHOOK_VERIFICATION_MODE": "shared_secret"},
            "PAYMENT_WEBHOOK_SHARED_SECRET is required",
        ),
    ],
)
def test_invalid_production_settings_are_rejected(
    overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        _settings(**overrides)


def test_complete_external_service_configuration_is_accepted() -> None:
    configured = _settings(
        APP_IMAGE_STORAGE_BACKEND="r2",
        R2_ENDPOINT_URL="https://account.r2.cloudflarestorage.com",
        R2_ACCESS_KEY_ID="key",
        R2_SECRET_ACCESS_KEY="secret",
        R2_BUCKET_NAME="bucket",
        REPLICATE_ENABLED=True,
        REPLICATE_API_TOKEN="token",
        REPLICATE_WEBHOOK_URL="https://api.example.com/webhook",
        REPLICATE_WEBHOOK_SIGNING_SECRET="whsec_test",
        APP_AUTH_MODE="clerk",
        CLERK_ISSUER_URL="https://clerk.example.com",
        CLERK_JWKS_URL="https://clerk.example.com/.well-known/jwks.json",
        CLERK_AUDIENCE="vireal",
        CLERK_SECRET_KEY="sk_test",
        CLERK_AUTHORIZED_PARTIES=["https://app.example.com"],
        CLOUDFLARE_ACCESS_REQUIRED=True,
        CLOUDFLARE_ACCESS_TEAM_DOMAIN="https://team.cloudflareaccess.com",
        CLOUDFLARE_ACCESS_AUD="audience",
        PAYMENT_WEBHOOK_VERIFICATION_MODE="shared_secret",
        PAYMENT_WEBHOOK_SHARED_SECRET="payment-secret",
    )
    assert configured.REPLICATE_ENABLED is True
    assert configured.APP_AUTH_MODE == "clerk"


def test_global_concurrency_defaults_to_one_and_is_independent() -> None:
    configured = _settings(APP_USER_MAX_CONCURRENT_VIDEO_TASKS=3)
    assert configured.APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS == 1
    assert (
        _settings(
            APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS=2
        ).APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS
        == 2
    )


def test_effect_duration_release_gate_defaults_to_ten_seconds() -> None:
    assert _settings().APP_EFFECT_MAX_DURATION_SECONDS == 10
    assert (
        _settings(APP_EFFECT_MAX_DURATION_SECONDS="10").APP_EFFECT_MAX_DURATION_SECONDS
        == 10
    )
    assert (
        _settings(APP_EFFECT_MAX_DURATION_SECONDS=15).APP_EFFECT_MAX_DURATION_SECONDS
        == 15
    )


def _commerce_settings(**overrides: Any) -> Settings:
    values = {
        "ENVIRONMENT": "production",
        "PAYPAL_ENABLED": True,
        "PAYPAL_ENVIRONMENT": "live",
        "PAYPAL_CLIENT_ID": "unit-public",
        "PAYPAL_CLIENT_SECRET": "unit-private",
        "PAYPAL_MERCHANT_ID": "unit-merchant",
        "PAYPAL_WEBHOOK_ID": "unit-webhook",
        "APP_PUBLIC_REGISTRATION_ENABLED": True,
        "APP_ACCOUNT_DELETION_DAYS": 14,
        "APP_ACCOUNT_DELETION_RETENTION_NOTICE": "Required payment records remain for the approved retention period.",
        "APP_COMMERCE_TERMS_APPROVED": True,
        "APP_AUTH_MODE": "clerk",
        "CLERK_ISSUER_URL": "https://clerk.example.com",
        "CLERK_JWKS_URL": "https://clerk.example.com/.well-known/jwks.json",
        "CLERK_AUDIENCE": "vireal",
        "CLERK_SECRET_KEY": "unit-clerk-secret",
        "CLERK_AUTHORIZED_PARTIES": ["https://app.example.com"],
        "ADMIN_PUBLIC_SIGNUP_ENABLED": False,
        "APP_REGION_ENFORCEMENT_ENABLED": True,
        "APP_PUBLIC_MARKET_COUNTRIES": ["US"],
        "APP_EDGE_SIGNING_SECRET": "unit-edge-secret-with-at-least-32-characters",
        "LOCAL_DEMO_ENABLED": False,
        "APP_LEGACY_VIDEO_TASKS_ENABLED": False,
        "APP_LAUNCH_EFFECT_SLUGS": ["dance-1"],
        "APP_VIDEO_SUBMISSIONS_ENABLED": True,
    }
    values.update(overrides)
    return _settings(**values)


@pytest.mark.parametrize(
    "overrides",
    [
        {"APP_COMMERCE_TERMS_APPROVED": False},
        {"PAYPAL_ENVIRONMENT": "sandbox"},
        {"APP_REGION_ENFORCEMENT_ENABLED": False},
        {"APP_EDGE_SIGNING_SECRET": "short"},
        {"APP_PUBLIC_MARKET_COUNTRIES": []},
        {"APP_PUBLIC_MARKET_COUNTRIES": ["US", "US"]},
        {"APP_PUBLIC_MARKET_COUNTRIES": ["XX"]},
        {"APP_PUBLIC_MARKET_COUNTRIES": ["us"]},
        {"PAYPAL_ENABLED": False},
        {"PAYPAL_CLIENT_SECRET": None},
        {"LOCAL_DEMO_ENABLED": True},
        {"APP_LEGACY_VIDEO_TASKS_ENABLED": True},
        {"ADMIN_PUBLIC_SIGNUP_ENABLED": True},
        {"APP_AUTH_MODE": "device"},
        {"APP_ACCOUNT_DELETION_DAYS": None},
        {"APP_ACCOUNT_DELETION_RETENTION_NOTICE": "   "},
        {"APP_GLOBAL_DAILY_REAL_SUBMISSIONS": 0},
        {"PAYPAL_REQUEST_TIMEOUT_SECONDS": 0},
    ],
)
def test_unsafe_public_commerce_configuration_is_rejected(overrides: Any) -> None:
    with pytest.raises(ValidationError):
        _commerce_settings(**overrides)


def test_complete_public_commerce_configuration_and_safe_defaults() -> None:
    assert _commerce_settings().PAYPAL_ENABLED
    assert _commerce_settings(
        APP_PUBLIC_MARKET_COUNTRIES=["US", "CN"]
    ).APP_PUBLIC_MARKET_COUNTRIES == ["US", "CN"]
    defaults = _settings()
    assert not defaults.PAYPAL_ENABLED and not defaults.APP_PUBLIC_REGISTRATION_ENABLED
    assert defaults.APP_PUBLIC_MARKET_COUNTRIES == []
    assert defaults.APP_GLOBAL_DAILY_REAL_SUBMISSIONS == 30
    assert defaults.APP_WAN_DAILY_GLOBAL_SUBMISSIONS == 30


def test_public_payment_without_signup_still_requires_approved_buyer_countries() -> (
    None
):
    with pytest.raises(ValidationError, match="approved buyer countries"):
        _commerce_settings(
            APP_PUBLIC_REGISTRATION_ENABLED=False,
            APP_PUBLIC_MARKET_COUNTRIES=[],
        )


def test_railway_environment_is_recognized_without_a_duplicate_variable(
    monkeypatch,
) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    assert _settings().ENVIRONMENT == "production"


def test_cross_service_configuration_guards() -> None:
    replicate = {
        "REPLICATE_ENABLED": True,
        "REPLICATE_API_TOKEN": "token",
        "REPLICATE_WEBHOOK_URL": "https://api.example.com/webhook",
        "REPLICATE_WEBHOOK_SIGNING_SECRET": "whsec_test",
    }
    r2 = {
        "APP_IMAGE_STORAGE_BACKEND": "r2",
        "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
        "R2_ACCESS_KEY_ID": "key",
        "R2_SECRET_ACCESS_KEY": "secret",
        "R2_BUCKET_NAME": "bucket",
    }
    with pytest.raises(ValidationError, match="requires Cloudflare R2"):
        _settings(**replicate)
    with pytest.raises(ValidationError, match="must not be negative"):
        _settings(**r2, **replicate, REPLICATE_POC_MAX_SUBMISSIONS=-1)
    with pytest.raises(ValidationError, match="TOLERANCE_SECONDS must be positive"):
        _settings(**r2, **replicate, REPLICATE_WEBHOOK_TOLERANCE_SECONDS=0)
    with pytest.raises(ValidationError, match="CLERK_AUTHORIZED_PARTIES"):
        _settings(
            APP_AUTH_MODE="clerk",
            CLERK_ISSUER_URL="https://clerk.example.com",
            CLERK_JWKS_URL="https://clerk.example.com/.well-known/jwks.json",
            CLERK_AUDIENCE="vireal",
            CLERK_SECRET_KEY="sk_test",
        )
    with pytest.raises(ValidationError, match='value of SECRET_KEY is "changethis"'):
        _settings(SECRET_KEY="changethis")
