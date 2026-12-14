import uuid
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.routes import admin_app
from app.core.config import settings
from app.models import (
    AppAdminOperationLog,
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
from app.services.storage import ImageStorageError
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
    assert inventory.json()["counts"]["upload_objects_pending_deletion"] == 0
    assert inventory.json()["counts"]["video_output_object_keys"] == 0
    assert inventory.json()["counts"]["video_outputs_awaiting_review"] == 0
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
    assert inventory.json()["counts"]["upload_objects_pending_deletion"] == 1
    assert inventory.json()["counts"]["video_output_object_keys"] == 1
    assert inventory.json()["counts"]["video_outputs_awaiting_review"] == 0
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


def test_admin_hosted_media_purge_is_confirmed_and_audited(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    superuser_token_headers: dict[str, str],
) -> None:
    headers, login_data = app_authentication_headers(client=client)
    user_id = uuid.UUID(login_data["app_user"]["id"])
    monkeypatch.setattr(settings, "APP_ACCOUNT_DELETION_DAYS", 14)
    monkeypatch.setattr(
        settings, "APP_ACCOUNT_DELETION_RETENTION_NOTICE", "Test media deletion policy."
    )
    request = client.post(
        f"{settings.API_V1_STR}/app/users/me/deletion-request",
        headers=headers,
        json={"confirm": True},
    )
    assert request.status_code == 200
    request_id = uuid.UUID(request.json()["id"])
    image_key = f"images/{user_id}/source.png"
    video_key = f"videos/{user_id}/result.mp4"
    upload = AppUpload(
        app_user_id=user_id,
        url=f"/uploads/{image_key}",
        object_key=image_key,
        content_type="image/png",
        size=32,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    task = AppVideoTask(
        app_user_id=user_id,
        idempotency_key=f"deletion-purge-{uuid.uuid4()}",
        template_id="test",
        upload_ids_json="[]",
        model="test/model",
        status="succeeded",
        duration=5,
        seed=1,
        output_object_key=video_key,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(upload)
    db.add(task)
    db.commit()

    class Storage:
        def __init__(self) -> None:
            self.deleted: list[str] = []

        def delete_object(self, key: str) -> None:
            self.deleted.append(key)

    storage = Storage()
    monkeypatch.setattr(admin_app, "get_image_storage", lambda: storage)
    path = f"{settings.API_V1_STR}/admin/app/account-deletion-requests/{request_id}/purge-hosted-media"
    body = {"confirm": True, "reason": "Owner requested media removal"}
    assert client.post(path, headers=headers, json=body).status_code == 404
    assert (
        client.post(
            path,
            headers=superuser_token_headers,
            json={"reason": body["reason"]},
        ).status_code
        == 422
    )
    assert storage.deleted == []
    with monkeypatch.context() as patcher:
        patcher.setattr(settings, "ENVIRONMENT", "staging")
        patcher.setattr(settings, "CLOUDFLARE_ACCESS_REQUIRED", False)
        assert (
            client.post(path, headers=superuser_token_headers, json=body).status_code
            == 503
        )
    assert storage.deleted == []

    first = client.post(path, headers=superuser_token_headers, json=body)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "private, no-store"
    assert first.json() == {
        "request_id": str(request_id),
        "uploads_deleted": 1,
        "video_outputs_deleted": 1,
        "remaining_uploads": 0,
        "remaining_video_outputs": 0,
    }
    assert storage.deleted == [image_key, video_key]
    db.expire_all()
    stored_upload = db.get(AppUpload, upload.id)
    stored_task = db.get(AppVideoTask, task.id)
    assert stored_upload is not None and stored_upload.status == "deleted"
    assert stored_task is not None and stored_task.output_object_key is None
    logs = db.exec(
        select(AppAdminOperationLog).where(
            AppAdminOperationLog.target_id == request_id,
            AppAdminOperationLog.target_type == "app_account_deletion_request",
        )
    ).all()
    assert [log.action for log in logs].count(
        "app_account_deletion.hosted_media_object_deleted"
    ) == 2
    assert any(log.action.endswith("hosted_media_purge_attempt") for log in logs)
    assert any(log.action.endswith("hosted_media_purge_result") for log in logs)
    assert all(image_key not in log.details_json for log in logs)
    assert all(video_key not in log.details_json for log in logs)
    inventory = client.get(
        f"{settings.API_V1_STR}/admin/app/account-deletion-requests/{request_id}/inventory",
        headers=superuser_token_headers,
    )
    assert inventory.status_code == 200
    assert inventory.json()["counts"]["upload_object_keys"] == 1
    assert inventory.json()["counts"]["upload_objects_pending_deletion"] == 0
    assert inventory.json()["counts"]["video_output_object_keys"] == 0

    repeated = client.post(path, headers=superuser_token_headers, json=body)
    assert repeated.status_code == 200
    assert repeated.json()["uploads_deleted"] == 0
    assert repeated.json()["video_outputs_deleted"] == 0
    assert storage.deleted == [image_key, video_key]


def test_admin_hosted_media_purge_failure_is_audited_and_retryable(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    superuser_token_headers: dict[str, str],
) -> None:
    headers, login_data = app_authentication_headers(client=client)
    user_id = uuid.UUID(login_data["app_user"]["id"])
    monkeypatch.setattr(settings, "APP_ACCOUNT_DELETION_DAYS", 14)
    monkeypatch.setattr(
        settings, "APP_ACCOUNT_DELETION_RETENTION_NOTICE", "Test media deletion policy."
    )
    request = client.post(
        f"{settings.API_V1_STR}/app/users/me/deletion-request",
        headers=headers,
        json={"confirm": True},
    )
    assert request.status_code == 200
    request_id = uuid.UUID(request.json()["id"])
    keys = [f"images/{user_id}/source-{index}.png" for index in (1, 2)]
    for key in keys:
        db.add(
            AppUpload(
                app_user_id=user_id,
                url=f"/uploads/{key}",
                object_key=key,
                content_type="image/png",
                size=32,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
    db.commit()

    class Storage:
        def __init__(self) -> None:
            self.fail = True
            self.deleted: list[str] = []

        def delete_object(self, object_key: str) -> None:
            if self.fail and self.deleted:
                raise ImageStorageError("R2 unavailable", 502)
            self.deleted.append(object_key)

    storage = Storage()
    monkeypatch.setattr(admin_app, "get_image_storage", lambda: storage)
    path = f"{settings.API_V1_STR}/admin/app/account-deletion-requests/{request_id}/purge-hosted-media"
    body = {"confirm": True, "reason": "Owner requested media removal"}
    failed = client.post(path, headers=superuser_token_headers, json=body)
    assert failed.status_code == 502
    assert "R2 unavailable" not in failed.text
    db.expire_all()
    uploads = db.exec(select(AppUpload).where(AppUpload.app_user_id == user_id)).all()
    assert sorted(upload.status for upload in uploads) == ["active", "deleted"]
    assert len(storage.deleted) == 1
    inventory = client.get(
        f"{settings.API_V1_STR}/admin/app/account-deletion-requests/{request_id}/inventory",
        headers=superuser_token_headers,
    )
    assert inventory.status_code == 200
    assert inventory.json()["counts"]["upload_object_keys"] == 2
    assert inventory.json()["counts"]["upload_objects_pending_deletion"] == 1
    actions = [
        log.action
        for log in db.exec(
            select(AppAdminOperationLog).where(
                AppAdminOperationLog.target_id == request_id
            )
        ).all()
    ]
    assert "app_account_deletion.hosted_media_purge_attempt" in actions
    assert "app_account_deletion.hosted_media_purge_failed" in actions
    assert actions.count("app_account_deletion.hosted_media_object_deleted") == 1

    storage.fail = False
    succeeded = client.post(path, headers=superuser_token_headers, json=body)
    assert succeeded.status_code == 200
    assert succeeded.json()["uploads_deleted"] == 1
    assert set(storage.deleted) == set(keys)
    assert len(storage.deleted) == 2
