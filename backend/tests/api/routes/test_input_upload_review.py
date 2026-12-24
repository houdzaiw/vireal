"""Hosted source photos cannot enter generation before a restricted review."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api import deps
from app.api.routes import admin_uploads, admin_video_tasks, app_video_tasks
from app.core.config import settings
from app.models import (
    AppAdminOperationLog,
    AppEffect,
    AppEffectCategory,
    AppUpload,
    AppUser,
    AppVideoTask,
)
from app.services.storage import ReadImage, VideoStream
from tests.utils.app_user import app_authentication_headers


class ReviewStorage:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def read_app_image(self, _url: str) -> ReadImage:
        return ReadImage(content=b"\x89PNG\r\n\x1a\nsource", content_type="image/png")

    def delete_object(self, object_key: str) -> None:
        self.deleted.append(object_key)

    def open_video(self, _object_key: str) -> VideoStream:
        content = b"\x00\x00\x00\x18ftypmp42review-test"
        return VideoStream(
            chunks=iter((content,)), close=lambda: None, size=len(content)
        )


def _hosted_access(
    monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]
) -> dict[str, str]:
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "CLOUDFLARE_ACCESS_REQUIRED", True)
    monkeypatch.setattr(
        deps,
        "get_cloudflare_access_verifier",
        lambda: SimpleNamespace(verify=lambda _token: None),
    )
    return {**headers, "Cf-Access-Jwt-Assertion": "synthetic-review-access"}


def _pending(
    db: Session,
    client: TestClient,
    *,
    rights: bool = True,
    effect_id: uuid.UUID | None = None,
) -> tuple[AppUpload, dict[str, str]]:
    owner_headers, login = app_authentication_headers(client=client)
    upload = AppUpload(
        app_user_id=uuid.UUID(login["app_user"]["id"]),
        effect_id=effect_id,
        url=f"/private/{uuid.uuid4()}.png",
        object_key=f"vireal/images/{uuid.uuid4()}.png",
        content_type="image/png",
        size=14,
        rights_confirmed=rights,
        review_status="pending",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(upload)
    db.commit()
    db.refresh(upload)
    return upload, owner_headers


def test_pending_image_needs_review_and_owner_only_preview(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload, owner_headers = _pending(db, client)
    other_headers, _ = app_authentication_headers(client=client)
    storage = ReviewStorage()
    monkeypatch.setattr(admin_uploads, "get_image_storage", lambda: storage)
    admin_headers = _hosted_access(monkeypatch, superuser_token_headers)
    with pytest.raises(HTTPException) as blocked:
        app_video_tasks._get_owned_uploads(
            session=db,
            current_app_user=db.get(AppUser, upload.app_user_id),
            upload_ids=[upload.id],
        )
    assert blocked.value.status_code == 409
    db.rollback()  # Release the test's SELECT FOR UPDATE before API review requests.
    base = f"{settings.API_V1_STR}/app/uploads/{upload.id}"
    assert client.get(base, headers=owner_headers).json()["review_status"] == "pending"
    assert client.get(base, headers=other_headers).status_code == 404
    admin_base = f"{settings.API_V1_STR}/admin/app/uploads"
    assert client.get(admin_base, headers=owner_headers).status_code in (401, 403, 404)
    assert client.get(admin_base, headers=superuser_token_headers).status_code == 403
    assert client.get(admin_base, headers=admin_headers).json()["count"] >= 1
    body = {
        "decision": "approve",
        "reason": "Reviewed source image",
        "idempotency_key": f"qa-{uuid.uuid4()}",
        "review_checks": [
            "usage_rights",
            "effect_scope",
            "content_safety",
            "subject_visibility",
            "image_quality",
        ],
    }
    assert (
        client.post(
            f"{admin_base}/{upload.id}/content-review",
            headers=admin_headers,
            json=body,
        ).status_code
        == 409
    )
    preview = client.get(
        f"{admin_base}/{upload.id}/review-image", headers=admin_headers
    )
    assert preview.status_code == 200
    assert preview.headers["cache-control"] == "private, no-store"
    preview_log = db.exec(
        select(AppAdminOperationLog).where(
            AppAdminOperationLog.target_id == upload.id,
            AppAdminOperationLog.action == "app_upload.review_image_opened",
        )
    ).one()
    preview_log.created_at = datetime.now(UTC) - timedelta(minutes=16)
    db.add(preview_log)
    db.commit()
    assert (
        client.post(
            f"{admin_base}/{upload.id}/content-review",
            headers=admin_headers,
            json=body,
        ).status_code
        == 409
    )
    assert (
        client.get(
            f"{admin_base}/{upload.id}/review-image", headers=admin_headers
        ).status_code
        == 200
    )
    incomplete = {**body, "review_checks": ["usage_rights", "effect_scope"]}
    assert (
        client.post(
            f"{admin_base}/{upload.id}/content-review",
            headers=admin_headers,
            json=incomplete,
        ).status_code
        == 422
    )
    approved = client.post(
        f"{admin_base}/{upload.id}/content-review",
        headers=admin_headers,
        json=body,
    )
    assert approved.status_code == 200
    assert approved.json()["review_status"] == "approved"
    assert (
        client.post(
            f"{admin_base}/{upload.id}/content-review",
            headers=admin_headers,
            json=body,
        ).status_code
        == 200
    )
    assert storage.deleted == []


def test_rejection_deletes_source_and_unconfirmed_rights_cannot_be_approved(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload, owner_headers = _pending(db, client, rights=False)
    storage = ReviewStorage()
    monkeypatch.setattr(admin_uploads, "get_image_storage", lambda: storage)
    admin_headers = _hosted_access(monkeypatch, superuser_token_headers)
    path = f"{settings.API_V1_STR}/admin/app/uploads/{upload.id}/content-review"
    body = {
        "decision": "approve",
        "reason": "Reviewed source image",
        "idempotency_key": f"qa-{uuid.uuid4()}",
        "review_checks": [
            "usage_rights",
            "effect_scope",
            "content_safety",
            "subject_visibility",
            "image_quality",
        ],
    }
    assert client.post(path, headers=admin_headers, json=body).status_code == 409
    body["decision"] = "reject"
    body["idempotency_key"] = f"qa-{uuid.uuid4()}"
    body["review_checks"] = []
    rejected = client.post(path, headers=admin_headers, json=body)
    assert rejected.status_code == 200
    assert rejected.json()["review_status"] == "rejected"
    assert storage.deleted == [upload.object_key]
    assert (
        client.get(
            f"{settings.API_V1_STR}/app/uploads/{upload.id}/content",
            headers=owner_headers,
        ).status_code
        == 410
    )


def test_deletion_request_blocks_admin_approval_but_allows_rejection(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload, owner_headers = _pending(db, client)
    task = AppVideoTask(
        app_user_id=upload.app_user_id,
        idempotency_key=f"review-deletion-{uuid.uuid4()}",
        template_id="test",
        upload_ids_json="[]",
        model="test-model",
        duration=5,
        seed=1,
        status="succeeded",
        delivery_review_status="pending",
        output_object_key=f"videos/{upload.app_user_id}/{uuid.uuid4()}.mp4",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(task)
    db.commit()
    storage = ReviewStorage()
    monkeypatch.setattr(admin_uploads, "get_image_storage", lambda: storage)
    monkeypatch.setattr(admin_video_tasks, "get_image_storage", lambda: storage)
    admin_headers = _hosted_access(monkeypatch, superuser_token_headers)
    upload_root = f"{settings.API_V1_STR}/admin/app/uploads/{upload.id}"
    task_root = f"{settings.API_V1_STR}/admin/app/video-tasks/{task.id}"
    assert (
        client.get(upload_root + "/review-image", headers=admin_headers).status_code
        == 200
    )
    assert (
        client.get(task_root + "/review-video", headers=admin_headers).status_code
        == 200
    )

    monkeypatch.setattr(settings, "APP_ACCOUNT_DELETION_DAYS", 14)
    monkeypatch.setattr(
        settings,
        "APP_ACCOUNT_DELETION_RETENTION_NOTICE",
        "Payment history may be retained; personal media will be removed.",
    )
    requested = client.post(
        f"{settings.API_V1_STR}/app/users/me/deletion-request",
        headers=owner_headers,
        json={"confirm": True},
    )
    assert requested.status_code == 200

    upload_approval = {
        "decision": "approve",
        "reason": "Reviewed image before deletion request",
        "idempotency_key": str(uuid.uuid4()),
        "review_checks": [
            "usage_rights",
            "effect_scope",
            "content_safety",
            "subject_visibility",
            "image_quality",
        ],
    }
    task_approval = {
        "decision": "approve",
        "reason": "Reviewed video before deletion request",
        "idempotency_key": str(uuid.uuid4()),
    }
    assert (
        client.post(
            upload_root + "/content-review", headers=admin_headers, json=upload_approval
        ).status_code
        == 409
    )
    assert (
        client.post(
            task_root + "/content-review", headers=admin_headers, json=task_approval
        ).status_code
        == 409
    )
    db.expire_all()
    assert db.get(AppUpload, upload.id).review_status == "pending"
    assert db.get(AppVideoTask, task.id).delivery_review_status == "pending"

    upload_rejection = {
        **upload_approval,
        "decision": "reject",
        "idempotency_key": str(uuid.uuid4()),
    }
    task_rejection = {
        **task_approval,
        "decision": "reject",
        "idempotency_key": str(uuid.uuid4()),
    }
    assert (
        client.post(
            upload_root + "/content-review",
            headers=admin_headers,
            json=upload_rejection,
        ).status_code
        == 200
    )
    assert (
        client.post(
            task_root + "/content-review", headers=admin_headers, json=task_rejection
        ).status_code
        == 200
    )
    assert set(storage.deleted) == {upload.object_key, task.output_object_key}


def test_hosted_review_fails_closed_without_access_configuration(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "CLOUDFLARE_ACCESS_REQUIRED", False)
    response = client.get(
        f"{settings.API_V1_STR}/admin/app/uploads", headers=superuser_token_headers
    )
    assert response.status_code == 503
    assert "Cloudflare Access" in response.text


def test_approved_image_cannot_be_used_for_another_effect(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    category = AppEffectCategory(
        slug=f"review-scope-{uuid.uuid4().hex}",
        name_zh="审核范围测试",
        name_en="Review scope test",
    )
    db.add(category)
    db.flush()
    first = AppEffect(
        category_id=category.id,
        slug=f"review-first-{uuid.uuid4().hex}",
        title_zh="效果一",
        title_en="First",
        publish_status="published",
    )
    second = AppEffect(
        category_id=category.id,
        slug=f"review-second-{uuid.uuid4().hex}",
        title_zh="效果二",
        title_en="Second",
        publish_status="published",
    )
    db.add(first)
    db.add(second)
    db.commit()
    upload, _ = _pending(db, client, effect_id=first.id)
    upload.review_status = "approved"
    db.add(upload)
    db.commit()
    admin_headers = _hosted_access(monkeypatch, superuser_token_headers)
    queue = client.get(
        f"{settings.API_V1_STR}/admin/app/uploads?pending_only=false",
        headers=admin_headers,
    )
    assert queue.status_code == 200
    reviewed = next(row for row in queue.json()["data"] if row["id"] == str(upload.id))
    assert reviewed["effect_id"] == str(first.id)
    assert reviewed["effect_slug"] == first.slug
    assert reviewed["effect_title"] == first.title_zh
    assert reviewed["category_slug"] == category.slug
    owner = db.get(AppUser, upload.app_user_id)
    assert owner is not None
    with pytest.raises(HTTPException) as wrong:
        app_video_tasks._get_owned_uploads(
            session=db,
            current_app_user=owner,
            upload_ids=[upload.id],
            effect_id=second.id,
        )
    assert wrong.value.status_code == 409
    db.rollback()
    with pytest.raises(HTTPException) as unbound:
        app_video_tasks._get_owned_uploads(
            session=db,
            current_app_user=owner,
            upload_ids=[upload.id],
        )
    assert unbound.value.status_code == 409
    db.rollback()
    assert (
        app_video_tasks._get_owned_uploads(
            session=db,
            current_app_user=owner,
            upload_ids=[upload.id],
            effect_id=first.id,
        )[0].id
        == upload.id
    )
    db.rollback()
