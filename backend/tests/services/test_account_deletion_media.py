import uuid
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from fastapi import HTTPException
from sqlmodel import Session

from app.models import (
    AppAccountDeletionRequest,
    AppOrder,
    AppPaymentCase,
    AppUpload,
    AppUser,
    AppVideoTask,
)
from app.services.account_deletion_media import purge_account_hosted_media
from app.services.storage import ImageStorage, ImageStorageError


class DeletionStorage:
    def __init__(self, fail_key: str | None = None) -> None:
        self.deleted: list[str] = []
        self.fail_key = fail_key

    def delete_object(self, object_key: str) -> None:
        if object_key == self.fail_key:
            raise ImageStorageError("storage unavailable", 502)
        self.deleted.append(object_key)


def _request(db: Session) -> tuple[AppUser, AppAccountDeletionRequest]:
    now = datetime.now(UTC)
    user = AppUser(payment_hold=True)
    db.add(user)
    db.flush()
    request = AppAccountDeletionRequest(
        app_user_id=user.id,
        retention_notice="Test retention notice",
        requested_at=now,
        due_at=now + timedelta(days=14),
    )
    db.add(request)
    db.commit()
    return user, request


def _upload(db: Session, user: AppUser, key: str) -> AppUpload:
    upload = AppUpload(
        app_user_id=user.id,
        url=f"/uploads/{key}",
        object_key=key,
        content_type="image/png",
        size=10,
        expires_at=datetime.now(UTC) + timedelta(days=1),
        review_status="pending",
    )
    db.add(upload)
    db.commit()
    return upload


def _task(
    db: Session, user: AppUser, key: str, *, status: str = "succeeded"
) -> AppVideoTask:
    task = AppVideoTask(
        app_user_id=user.id,
        idempotency_key=str(uuid.uuid4()),
        template_id="test",
        upload_ids_json="[]",
        model="test",
        duration=5,
        seed=1,
        status=status,
        output_object_key=key,
        provider_output_url="https://example.invalid/video",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db.add(task)
    db.commit()
    return task


def test_hosted_media_purge_is_bounded_and_idempotent(db: Session) -> None:
    user, request = _request(db)
    upload = _upload(db, user, f"images/{user.id}/a.png")
    task = _task(db, user, f"videos/{user.id}/v.mp4")
    storage = DeletionStorage()

    first = purge_account_hosted_media(
        db, request.id, cast(ImageStorage, storage), batch_size=1
    )
    assert (first.uploads_deleted, first.video_outputs_deleted) == (1, 0)
    assert (first.remaining_uploads, first.remaining_video_outputs) == (0, 1)
    db.refresh(upload)
    assert upload.status == "deleted"
    assert upload.review_status == "expired"
    assert upload.deleted_at is not None

    second = purge_account_hosted_media(
        db, request.id, cast(ImageStorage, storage), batch_size=1
    )
    assert (second.uploads_deleted, second.video_outputs_deleted) == (0, 1)
    db.refresh(task)
    assert task.output_object_key is None
    assert task.provider_output_url is None
    assert task.deleted_at is not None
    assert task.status == "succeeded"
    assert request.status == "requested"
    assert storage.deleted == [f"images/{user.id}/a.png", f"videos/{user.id}/v.mp4"]

    again = purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    assert (again.uploads_deleted, again.video_outputs_deleted) == (0, 0)
    assert len(storage.deleted) == 2


def test_storage_failure_keeps_pointer_for_retry(db: Session) -> None:
    user, request = _request(db)
    upload = _upload(db, user, f"images/{user.id}/a.png")
    task = _task(db, user, f"videos/{user.id}/v.mp4")
    storage = DeletionStorage(task.output_object_key)

    with pytest.raises(ImageStorageError):
        purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    db.refresh(upload)
    db.refresh(task)
    assert upload.status == "deleted"
    assert task.output_object_key is not None
    assert storage.deleted == [upload.object_key]

    storage.fail_key = None
    result = purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    assert result.video_outputs_deleted == 1
    assert result.remaining_video_outputs == 0


@pytest.mark.parametrize("status", ["running", "submission_unknown"])
def test_active_task_blocks_purge(db: Session, status: str) -> None:
    user, request = _request(db)
    upload = _upload(db, user, f"images/{user.id}/a.png")
    _task(db, user, f"videos/{user.id}/v.mp4", status=status)
    storage = DeletionStorage()

    with pytest.raises(HTTPException) as error:
        purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    assert error.value.status_code == 409
    db.rollback()
    db.refresh(upload)
    assert upload.status == "active"
    assert storage.deleted == []


def test_pending_output_review_blocks_purge(db: Session) -> None:
    user, request = _request(db)
    task = _task(db, user, f"videos/{user.id}/v.mp4")
    task.delivery_review_status = "pending"
    db.add(task)
    db.commit()
    storage = DeletionStorage()

    with pytest.raises(HTTPException) as error:
        purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    assert error.value.status_code == 409
    assert storage.deleted == []


def test_unfrozen_account_blocks_purge(db: Session) -> None:
    user, request = _request(db)
    upload = _upload(db, user, f"images/{user.id}/a.png")
    user.payment_hold = False
    db.add(user)
    db.commit()
    storage = DeletionStorage()

    with pytest.raises(HTTPException) as error:
        purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    assert error.value.status_code == 409
    db.rollback()
    db.refresh(upload)
    assert upload.status == "active"
    assert storage.deleted == []


@pytest.mark.parametrize("key", ["images/other-user/a.png", "images/../a.png"])
def test_foreign_or_unsafe_object_key_blocks_purge(db: Session, key: str) -> None:
    user, request = _request(db)
    upload = _upload(db, user, key)
    storage = DeletionStorage()

    with pytest.raises(HTTPException) as error:
        purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    assert error.value.status_code == 409
    db.rollback()
    db.refresh(upload)
    assert upload.status == "active"
    assert storage.deleted == []


def test_unsettled_payment_blocks_media_purge(db: Session) -> None:
    user, request = _request(db)
    upload = _upload(db, user, f"images/{user.id}/a.png")
    order = AppOrder(
        app_user_id=user.id,
        provider="apple",
        product_id="test-item",
        next_reconcile_at=datetime.now(UTC),
    )
    db.add(order)
    db.flush()
    case = AppPaymentCase(
        order_id=order.id,
        app_user_id=user.id,
        kind="refund",
        external_id=str(uuid.uuid4()),
    )
    db.add(case)
    db.commit()
    storage = DeletionStorage()

    with pytest.raises(HTTPException) as error:
        purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    assert error.value.status_code == 409
    db.rollback()
    assert storage.deleted == []

    case.status = "resolved"
    order.next_reconcile_at = None
    db.add(case)
    db.add(order)
    db.commit()
    result = purge_account_hosted_media(db, request.id, cast(ImageStorage, storage))
    assert result.uploads_deleted == 1
    db.refresh(upload)
    assert upload.status == "deleted"
