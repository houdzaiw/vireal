import uuid
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.models import (
    AppGeneration,
    AppOrder,
    AppPaymentCase,
    AppUpload,
    AppUser,
    AppVideoTask,
    User,
)
from app.models_resources import AppMediaReadGrant
from app.services.commercial_access import lock_commercial_user
from app.services.media_grants import live_object
from app.services.paypal_client import PayPalClient
from app.services.paypal_orders import resolve_case
from tests.utils.app_user import app_authentication_headers
from tests.utils.resources import SCOPE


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
    profile_update = client.patch(
        f"{settings.API_V1_STR}/app/users/me",
        headers=headers,
        json={"nickname": "late profile change"},
    )
    assert profile_update.status_code == 409
    assert (
        client.get(f"{settings.API_V1_STR}/app/users/me", headers=headers).json()[
            "nickname"
        ]
        != "late profile change"
    )

    db.expire_all()
    user = db.get(AppUser, user_id)
    assert user is not None and user.payment_hold
    with pytest.raises(HTTPException, match="Account deletion is pending"):
        lock_commercial_user(db, user)
    db.rollback()

    # Even if an older code path clears the cached hold, the durable request
    # itself blocks both commerce and new public content.
    user.payment_hold = False
    db.add(user)
    db.commit()
    assert (
        client.post(
            f"{settings.API_V1_STR}/app/contents/",
            headers=headers,
            json={"text": "late post", "image_urls": []},
        ).status_code
        == 409
    )
    with pytest.raises(HTTPException, match="Account deletion is pending"):
        lock_commercial_user(db, user)
    db.rollback()
    repeated = client.post(path, headers=headers, json={"confirm": True})
    assert repeated.status_code == 200 and repeated.json() == receipt
    db.expire_all()
    repaired_user = db.get(AppUser, user_id)
    assert repaired_user is not None and repaired_user.payment_hold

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
    inventory_path = f"{settings.API_V1_STR}/admin/app/account-deletion-requests/{receipt['id']}/inventory"
    assert client.get(inventory_path, headers=headers).status_code == 404
    inventory = client.get(inventory_path, headers=superuser_token_headers)
    assert inventory.status_code == 200
    assert inventory.headers["cache-control"] == "private, no-store"
    assert inventory.json()["request_id"] == receipt["id"]
    assert inventory.json()["app_user_id"] == str(user_id)
    assert inventory.json()["counts"]["identities"] == 0
    assert inventory.json()["counts"]["orders"] == 0
    assert inventory.json()["counts"]["inflight_video_tasks"] == 0
    assert inventory.json()["counts"]["open_payment_cases"] == 0
    assert inventory.json()["counts"]["upload_object_keys"] == 0
    assert inventory.json()["counts"]["video_output_object_keys"] == 0
    assert inventory.json()["counts"]["profile_avatar_urls"] == 0
    assert inventory.json()["counts"]["generation_reference_image_urls"] == 0
    assert inventory.json()["counts"]["generation_character_image_urls"] == 0
    assert inventory.json()["counts"]["generation_output_urls"] == 0
    assert inventory.json()["counts"]["provider_output_urls"] == 0

    # Every provider and delivery phase must block a premature fulfillment.
    for status in (
        "submitting",
        "submission_unknown",
        "pending",
        "running",
        "rendering_demo",
        "saving",
    ):
        db.add(
            AppVideoTask(
                app_user_id=user_id,
                idempotency_key=f"deletion-inflight-{status}",
                template_id="test",
                upload_ids_json="[]",
                model="test/model",
                status=status,
                duration=5,
                seed=1,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
    db.commit()
    inventory = client.get(inventory_path, headers=superuser_token_headers)
    assert inventory.status_code == 200
    assert inventory.json()["counts"]["inflight_video_tasks"] == 6

    # A later payment reconciliation may close its own hold, but cannot lift
    # the independent deletion hold and admit new charges.
    order = AppOrder(
        app_user_id=user_id,
        provider="apple",
        product_id="test-item",
        next_reconcile_at=datetime.now(UTC),
    )
    db.add(order)
    db.flush()
    case = AppPaymentCase(
        order_id=order.id,
        app_user_id=user_id,
        kind="refund",
        external_id="synthetic-refund",
        required_coins=0,
    )
    db.add(case)
    db.commit()
    inventory = client.get(inventory_path, headers=superuser_token_headers)
    assert inventory.status_code == 200
    assert inventory.json()["counts"]["orders"] == 1
    assert inventory.json()["counts"]["payment_cases"] == 1
    assert inventory.json()["counts"]["orders_scheduled_for_reconciliation"] == 1
    assert inventory.json()["counts"]["open_payment_cases"] == 1
    admin = db.exec(select(User).where(User.is_superuser)).first()
    assert admin is not None
    resolve_case(
        db,
        case.id,
        resolution="recover",
        reason="synthetic refund reconciliation",
        admin_id=admin.id,
        client=cast(PayPalClient, object()),
    )
    db.commit()
    inventory = client.get(inventory_path, headers=superuser_token_headers)
    assert inventory.status_code == 200
    assert inventory.json()["counts"]["open_payment_cases"] == 0
    db.expire_all()
    user = db.get(AppUser, user_id)
    assert user is not None and user.payment_hold
    with pytest.raises(HTTPException, match="Account deletion is pending"):
        lock_commercial_user(db, user)
    db.rollback()


def test_deletion_request_immediately_hides_public_content_and_media(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    superuser_token_headers: dict[str, str],
) -> None:
    headers, login_data = app_authentication_headers(client=client)
    user_id = uuid.UUID(login_data["app_user"]["id"])
    content = client.post(
        f"{settings.API_V1_STR}/app/contents/",
        headers=headers,
        json={"text": "remove from public view", "image_urls": []},
    )
    assert content.status_code == 200
    content_id = content.json()["id"]
    owner = db.get(AppUser, user_id)
    assert owner is not None
    owner.avatar_url = "https://example.invalid/avatar.png"
    db.add(owner)

    now = datetime.now(UTC)
    image_key = f"images/{user_id}/synthetic.png"
    video_key = f"videos/{user_id}/synthetic.mp4"
    upload = AppUpload(
        app_user_id=user_id,
        url=f"/uploads/{image_key}",
        object_key=image_key,
        content_type="image/png",
        size=32,
        expires_at=now + timedelta(hours=1),
    )
    db.add(upload)
    task = AppVideoTask(
        app_user_id=user_id,
        idempotency_key="deletion-media-test",
        template_id="test",
        upload_ids_json="[]",
        model="minimax/video-01",
        duration=5,
        seed=1,
        status="succeeded",
        provider_output_url="https://replicate.delivery/synthetic.mp4",
        output_object_key=video_key,
        expires_at=now + timedelta(hours=1),
    )
    db.add(task)
    db.add(
        AppMediaReadGrant(
            scope=SCOPE,
            object_key=image_key,
            expires_at=now + timedelta(minutes=5),
        )
    )
    db.add(
        AppMediaReadGrant(
            scope=SCOPE,
            object_key=video_key,
            expires_at=now + timedelta(minutes=5),
        )
    )
    generation = AppGeneration(
        app_user_id=user_id,
        kind="video",
        model="legacy",
        status="succeeded",
        prompt="legacy work",
        reference_image_url="https://example.invalid/reference.png",
        character_image_url="https://example.invalid/character.png",
        output_url="https://example.invalid/legacy.mp4",
    )
    db.add(generation)
    db.commit()
    assert live_object(db, image_key, now)
    assert live_object(db, video_key, now)
    feed_path = f"{settings.API_V1_STR}/app/contents/feed"
    detail_path = f"{settings.API_V1_STR}/app/contents/{content_id}"
    assert any(
        item["id"] == content_id
        for item in client.get(feed_path, headers=headers).json()["data"]
    )
    assert client.get(detail_path, headers=headers).status_code == 200
    generations_path = f"{settings.API_V1_STR}/app/generations/"
    assert client.get(generations_path, headers=headers).json()["count"] == 1

    monkeypatch.setattr(settings, "APP_ACCOUNT_DELETION_DAYS", 14)
    monkeypatch.setattr(
        settings, "APP_ACCOUNT_DELETION_RETENTION_NOTICE", "Payment records retained."
    )
    request = client.post(
        f"{settings.API_V1_STR}/app/users/me/deletion-request",
        headers=headers,
        json={"confirm": True},
    )
    assert request.status_code == 200
    inventory = client.get(
        f"{settings.API_V1_STR}/admin/app/account-deletion-requests/{request.json()['id']}/inventory",
        headers=superuser_token_headers,
    )
    assert inventory.status_code == 200
    assert inventory.json()["counts"]["contents"] == 1
    assert inventory.json()["counts"]["uploads"] == 1
    assert inventory.json()["counts"]["video_tasks"] == 1
    assert inventory.json()["counts"]["generations"] == 1
    assert inventory.json()["counts"]["upload_object_keys"] == 1
    assert inventory.json()["counts"]["video_output_object_keys"] == 1
    assert inventory.json()["counts"]["profile_avatar_urls"] == 1
    assert inventory.json()["counts"]["generation_reference_image_urls"] == 1
    assert inventory.json()["counts"]["generation_character_image_urls"] == 1
    assert inventory.json()["counts"]["generation_output_urls"] == 1
    assert inventory.json()["counts"]["provider_output_urls"] == 1
    assert inventory.json()["counts"]["inflight_video_tasks"] == 0
    assert inventory.json()["counts"]["media_read_grants"] == 2
    assert not any(
        item["id"] == content_id
        for item in client.get(feed_path, headers=headers).json()["data"]
    )
    assert client.get(detail_path, headers=headers).status_code == 404
    assert client.get(generations_path, headers=headers).json()["count"] == 0
    assert (
        client.get(f"{generations_path}{generation.id}", headers=headers).status_code
        == 404
    )
    task_path = f"{settings.API_V1_STR}/app/video-tasks/{task.id}"
    task_response = client.get(task_path, headers=headers)
    assert task_response.status_code == 200
    assert task_response.json()["playback_url"] is None
    assert client.get(f"{task_path}/download", headers=headers).status_code == 410
    assert (
        client.get(
            f"{settings.API_V1_STR}/app/uploads/{upload.id}/content",
            headers=headers,
        ).status_code
        == 410
    )
    assert (
        client.get(
            f"{settings.API_V1_STR}/app/uploads/images/{user_id}/synthetic.png/content",
            headers=headers,
        ).status_code
        == 404
    )
    db.expire_all()
    assert not live_object(db, image_key, datetime.now(UTC))
    assert not live_object(db, video_key, datetime.now(UTC))
