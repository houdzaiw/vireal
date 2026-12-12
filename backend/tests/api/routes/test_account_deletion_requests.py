import uuid
from datetime import datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.models import AppUser
from app.services.commercial_access import lock_commercial_user
from tests.utils.app_user import app_authentication_headers


def test_deletion_request_requires_a_fulfillable_policy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, _ = app_authentication_headers(client=client)
    monkeypatch.setattr(settings, "APP_ACCOUNT_DELETION_DAYS", None)
    monkeypatch.setattr(settings, "APP_ACCOUNT_DELETION_RETENTION_NOTICE", None)

    policy = client.get(
        f"{settings.API_V1_STR}/app/users/me/deletion-policy", headers=headers
    )
    assert policy.status_code == 503

    response = client.post(
        f"{settings.API_V1_STR}/app/users/me/deletion-request",
        headers=headers,
        json={"confirm": True},
    )
    assert response.status_code == 503


def test_deletion_request_is_explicit_idempotent_and_stops_new_commerce(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    superuser_token_headers: dict[str, str],
) -> None:
    headers, login_data = app_authentication_headers(client=client)
    user_id = uuid.UUID(login_data["app_user"]["id"])
    monkeypatch.setattr(settings, "APP_ACCOUNT_DELETION_DAYS", 14)
    monkeypatch.setattr(
        settings,
        "APP_ACCOUNT_DELETION_RETENTION_NOTICE",
        "Payment records required by law may be retained; personal media will be removed.",
    )
    path = f"{settings.API_V1_STR}/app/users/me/deletion-request"
    policy = client.get(
        f"{settings.API_V1_STR}/app/users/me/deletion-policy", headers=headers
    )
    assert policy.status_code == 200
    assert policy.json()["processing_days"] == 14
    assert policy.json()["retention_notice"].startswith("Payment records")

    unconfirmed = client.post(path, headers=headers, json={"confirm": False})
    assert unconfirmed.status_code == 422

    first = client.post(path, headers=headers, json={"confirm": True})
    assert first.status_code == 200
    receipt = first.json()
    assert receipt["status"] == "requested"
    assert receipt["completed_at"] is None
    assert receipt["retention_notice"].startswith("Payment records")
    assert datetime.fromisoformat(receipt["due_at"]) > datetime.fromisoformat(
        receipt["requested_at"]
    )
    assert first.headers["cache-control"] == "private, no-store"

    second = client.post(path, headers=headers, json={"confirm": True})
    assert second.status_code == 200
    assert second.json() == receipt
    read = client.get(path, headers=headers)
    assert read.status_code == 200
    assert read.json() == receipt
    new_content = client.post(
        f"{settings.API_V1_STR}/app/contents/",
        headers=headers,
        json={"text": "new post", "image_urls": []},
    )
    assert new_content.status_code == 409

    db.expire_all()
    user = db.get(AppUser, user_id)
    assert user is not None and user.payment_hold
    with pytest.raises(HTTPException, match="Account deletion is pending"):
        lock_commercial_user(db, user)
    db.rollback()

    queue = client.get(
        f"{settings.API_V1_STR}/admin/app/account-deletion-requests",
        headers=superuser_token_headers,
        params={"status": "requested"},
    )
    assert queue.status_code == 200
    assert any(
        entry["id"] == receipt["id"] and entry["app_user_id"] == str(user_id)
        for entry in queue.json()["data"]
    )
    open_queue = client.get(
        f"{settings.API_V1_STR}/admin/app/account-deletion-requests",
        headers=superuser_token_headers,
        params={"status": "open"},
    )
    assert open_queue.status_code == 200
    assert any(entry["id"] == receipt["id"] for entry in open_queue.json()["data"])
