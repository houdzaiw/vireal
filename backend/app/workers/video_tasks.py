import json
import logging
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import and_, case, or_
from sqlalchemy.exc import DisconnectionError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeoutError
from sqlmodel import Session, col, select

from app.core.config import settings
from app.core.db import engine
from app.models import AppCoinLedger, AppUpload, AppUser, AppVideoTask
from app.schema_readiness import require_schema_ready
from app.services.account_deletion import get_deletion_request
from app.services.coin_wallet import refund_video_task
from app.services.storage import ImageStorage, ImageStorageError, get_image_storage
from app.services.video_task_reconciliation import lock_task, reconcile_video_tasks

logger = logging.getLogger(__name__)
WORKER_LOCK_TIMEOUT = timedelta(minutes=10)
DOWNLOAD_TIMEOUT = httpx.Timeout(120.0, connect=15.0)
DATABASE_RETRY_INITIAL_SECONDS = 1.0
DATABASE_RETRY_MAX_SECONDS = 60.0
LocalDemoRenderer = Callable[[Path, Path, int], None]
ProviderVideoNormalizer = Callable[[Path, Path, int], None]
GeneratedVideoLabeler = Callable[[Path, Path, uuid.UUID, int], None]
AI_LABEL_IMAGE = (
    Path(__file__).resolve().parents[1] / "assets" / "ai_generated_label.png"
)
PORTRAIT_COMPOSITE_FILTER = (
    "[0:v]split=2[background_source][foreground_source];"
    "[background_source]scale=720:1280:force_original_aspect_ratio=increase,"
    "crop=720:1280,boxblur=20:1[background];"
    "[foreground_source]scale=720:1280:force_original_aspect_ratio=decrease"
    "[foreground];"
    "[background][foreground]overlay=(W-w)/2:(H-h)/2:shortest=1,"
    "fps=25,format=yuv420p[base]"
)


class VideoOutputError(RuntimeError):
    pass


class VideoProcessingUnavailable(VideoOutputError):
    """Local processing availability is not evidence of provider failure."""


def _claim_video_task(session: Session) -> uuid.UUID | None:
    now = datetime.now(UTC)
    stale_before = now - WORKER_LOCK_TIMEOUT
    statement = (
        select(AppVideoTask)
        .where(
            or_(
                and_(
                    col(AppVideoTask.status) == "saving",
                    col(AppVideoTask.provider_output_url).is_not(None),
                ),
                col(AppVideoTask.status) == "rendering_demo",
            ),
            or_(
                col(AppVideoTask.next_attempt_at).is_(None),
                col(AppVideoTask.next_attempt_at) <= now,
            ),
            or_(
                col(AppVideoTask.worker_locked_at).is_(None),
                col(AppVideoTask.worker_locked_at) < stale_before,
            ),
        )
        .order_by(col(AppVideoTask.next_attempt_at).asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    task = session.exec(statement).first()
    if task is None:
        return None
    task.worker_locked_at = now
    task.worker_attempts += 1
    task.updated_at = now
    session.add(task)
    session.commit()
    return task.id


def _download_video(
    *,
    url: str,
    target: Path,
    http_client: httpx.Client,
) -> str:
    parsed = httpx.URL(url)
    if parsed.scheme != "https" or not parsed.host:
        raise VideoOutputError("Replicate output URL must use HTTPS")

    total = 0
    content_type = "video/mp4"
    with http_client.stream("GET", url) as response:
        response.raise_for_status()
        if response.url.scheme != "https":
            raise VideoOutputError("Replicate output redirect must use HTTPS")
        response_type = response.headers.get("content-type", "").split(";", 1)[0]
        if response_type and not (
            response_type.startswith("video/")
            or response_type == "application/octet-stream"
        ):
            raise VideoOutputError("Replicate output is not a video")
        content_length = response.headers.get("content-length")
        if content_length:
            try:
                declared_size = int(content_length)
            except ValueError as exc:
                raise VideoOutputError("Replicate output size is invalid") from exc
            if declared_size > settings.MAX_GENERATED_VIDEO_BYTES:
                raise VideoOutputError("Generated video exceeds the size limit")
        if response_type.startswith("video/"):
            content_type = response_type
        with target.open("wb") as output:
            for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                total += len(chunk)
                if total > settings.MAX_GENERATED_VIDEO_BYTES:
                    raise VideoOutputError("Generated video exceeds the size limit")
                output.write(chunk)

    if total < 12:
        raise VideoOutputError("Generated video is empty")
    with target.open("rb") as downloaded:
        header = downloaded.read(12)
    if header[4:8] != b"ftyp":
        raise VideoOutputError("Generated output is not an MP4 file")
    return content_type


def _validate_local_video(path: Path) -> None:
    try:
        size = path.stat().st_size
        with path.open("rb") as video_file:
            header = video_file.read(12)
    except OSError as exc:
        raise VideoOutputError("Local demo output could not be read") from exc
    if size < 12 or header[4:8] != b"ftyp":
        raise VideoOutputError("Local demo output is not a valid MP4 file")
    if size > settings.MAX_GENERATED_VIDEO_BYTES:
        raise VideoOutputError("Local demo output exceeds the size limit")


def _run_ffmpeg(command: list[str], *, operation: str) -> None:
    try:
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            timeout=settings.LOCAL_DEMO_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise VideoProcessingUnavailable(
            "FFmpeg is not installed for local video rendering"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise VideoProcessingUnavailable(f"FFmpeg timed out while {operation}") from exc
    except subprocess.CalledProcessError as exc:
        raise VideoProcessingUnavailable(f"FFmpeg failed while {operation}") from exc


def render_local_demo(source: Path, output: Path, duration: int) -> None:
    motion_filter = (
        "scale=720:1280:force_original_aspect_ratio=increase,"
        "crop=720:1280,"
        "zoompan=z='min(zoom+0.0008,1.08)':"
        "x='iw/2-(iw/zoom/2)+sin(on/18)*4':"
        "y='ih/2-(ih/zoom/2)+cos(on/22)*4':"
        "d=1:s=720x1280:fps=25,format=yuv420p"
    )
    _run_ffmpeg(
        [
            settings.LOCAL_DEMO_FFMPEG_PATH,
            "-y",
            "-loop",
            "1",
            "-i",
            str(source),
            "-vf",
            motion_filter,
            "-t",
            str(duration),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-movflags",
            "+faststart",
            str(output),
        ],
        operation="rendering a local demo",
    )
    _validate_local_video(output)


def normalize_provider_video(source: Path, output: Path, duration: int) -> None:
    _run_ffmpeg(
        [
            settings.LOCAL_DEMO_FFMPEG_PATH,
            "-y",
            "-i",
            str(source),
            "-filter_complex",
            PORTRAIT_COMPOSITE_FILTER,
            "-map",
            "[base]",
            "-t",
            str(duration),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-movflags",
            "+faststart",
            str(output),
        ],
        operation="normalizing a provider video",
    )
    _validate_local_video(output)


def _aigc_metadata(task_id: uuid.UUID) -> str:
    """GB 45438-2025 Annex E fields for a Vireal-created video."""
    return json.dumps(
        {
            "AIGC": {
                "Label": "1",
                "ContentProducer": "Vireal",
                "ProduceID": str(task_id),
                "ReservedCode1": "",
                "ContentPropagator": "Vireal",
                "PropagateID": str(task_id),
                "ReservedCode2": "",
            }
        },
        ensure_ascii=True,
        separators=(",", ":"),
    )


def label_generated_video(
    source: Path, output: Path, task_id: uuid.UUID, duration: int
) -> None:
    """Burn a visible opening label and preserve a traceable MP4 metadata tag."""
    if not AI_LABEL_IMAGE.is_file():
        raise VideoProcessingUnavailable("AI video label asset is unavailable")
    metadata = _aigc_metadata(task_id)
    _run_ffmpeg(
        [
            settings.LOCAL_DEMO_FFMPEG_PATH,
            "-y",
            "-i",
            str(source),
            "-loop",
            "1",
            "-i",
            str(AI_LABEL_IMAGE),
            "-filter_complex",
            PORTRAIT_COMPOSITE_FILTER + ";"
            "[base][1:v]overlay=x=W-w-20:y=20:enable='lt(t,3)':"
            "format=auto,format=yuv420p[v]",
            "-map",
            "[v]",
            "-an",
            "-t",
            str(duration),
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-preset",
            "veryfast",
            "-metadata",
            f"AIGC={metadata}",
            "-movflags",
            "+faststart+use_metadata_tags",
            str(output),
        ],
        operation="labeling a generated video",
    )
    _validate_local_video(output)
    try:
        probe = subprocess.run(
            [
                str(Path(settings.LOCAL_DEMO_FFMPEG_PATH).with_name("ffprobe")),
                "-v",
                "error",
                "-show_entries",
                "format_tags=AIGC:stream=codec_type",
                "-of",
                "json",
                str(output),
            ],
            check=True,
            capture_output=True,
            timeout=settings.LOCAL_DEMO_TIMEOUT_SECONDS,
        )
        probe_data = json.loads(probe.stdout)
        observed = probe_data.get("format", {}).get("tags", {}).get("AIGC")
        stream_types = [
            stream.get("codec_type") for stream in probe_data.get("streams", [])
        ]
    except (
        OSError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        ValueError,
    ) as exc:
        raise VideoProcessingUnavailable(
            "AI video metadata could not be verified"
        ) from exc
    if observed != metadata:
        raise VideoProcessingUnavailable("AI video metadata was not preserved")
    if stream_types != ["video"]:
        raise VideoProcessingUnavailable("Generated video must be silent")


def _record_worker_failure(
    session: Session, task: AppVideoTask, exc: Exception
) -> None:
    now = datetime.now(UTC)
    task.worker_locked_at = None
    task.updated_at = now
    confirmed_invalid_output = isinstance(exc, VideoOutputError) and not isinstance(
        exc, VideoProcessingUnavailable
    )
    if (
        task.worker_attempts >= settings.VIDEO_WORKER_MAX_ATTEMPTS
        and confirmed_invalid_output
    ):
        task.status = "failed"
        task.error = f"Unable to persist generated video: {exc}"
        task.completed_at = now
        task.next_attempt_at = None
        refund_video_task(session=session, task=task)
    else:
        # Even repeated HTTP 404/timeouts or an R2 outage cannot prove an output
        # is permanently unavailable. Keep the debit/capacity for human review;
        # retry delivery only, never POST another provider prediction.
        delay_seconds = min(15 * (2 ** min(task.worker_attempts - 1, 5)), 300)
        task.next_attempt_at = now + timedelta(seconds=delay_seconds)
        if task.worker_attempts >= settings.VIDEO_WORKER_MAX_ATTEMPTS:
            task.error = "Video delivery remains unconfirmed; manual review required"
    session.add(task)
    session.commit()


def _cancel_for_account_deletion(
    session: Session, task: AppVideoTask, storage: ImageStorage
) -> None:
    if task.output_object_key:
        try:
            storage.delete_object(task.output_object_key)
        except ImageStorageError as exc:
            # Keep the key and task retryable until the external object is gone.
            _record_worker_failure(session, task, exc)
            return
    now = datetime.now(UTC)
    task.status = "canceled"
    task.output_object_key = None
    task.provider_output_url = None
    task.error = "Account deletion requested"
    task.worker_locked_at = None
    task.next_attempt_at = None
    task.completed_at = now
    task.updated_at = now
    refund_video_task(
        session=session, task=task, reason="账户删除申请期间取消生成，金币退回"
    )
    session.add(task)
    session.commit()


def process_next_video_task(
    *,
    storage: ImageStorage | None = None,
    http_client: httpx.Client | None = None,
    local_demo_renderer: LocalDemoRenderer = render_local_demo,
    provider_video_normalizer: ProviderVideoNormalizer = normalize_provider_video,
    generated_video_labeler: GeneratedVideoLabeler = label_generated_video,
) -> bool:
    with Session(engine) as session:
        task_id = _claim_video_task(session)
    if task_id is None:
        return False

    owns_http_client = http_client is None
    client = http_client or httpx.Client(
        timeout=DOWNLOAD_TIMEOUT,
        follow_redirects=True,
    )
    media_storage = storage or get_image_storage()
    temp_paths: list[Path] = []
    try:
        with Session(engine) as session:
            task = lock_task(session, task_id)
            if task is None or task.status not in {"saving", "rendering_demo"}:
                return True
            if get_deletion_request(session, task.app_user_id) is not None:
                _cancel_for_account_deletion(session, task, media_storage)
                return True
            try:
                if task.status == "rendering_demo":
                    try:
                        upload_ids = json.loads(task.upload_ids_json)
                        upload_id = uuid.UUID(upload_ids[0])
                    except (
                        IndexError,
                        TypeError,
                        ValueError,
                        json.JSONDecodeError,
                    ) as exc:
                        raise VideoOutputError(
                            "Local demo task has an invalid source upload"
                        ) from exc
                    upload = session.get(AppUpload, upload_id)
                    if (
                        upload is None
                        or upload.app_user_id != task.app_user_id
                        or upload.status != "active"
                        or upload.review_status != "approved"
                        or upload.expires_at <= datetime.now(UTC)
                    ):
                        raise VideoOutputError(
                            "Local demo source upload is unavailable"
                        )
                    from app.services.resource_limits import delivery_reads

                    with delivery_reads():
                        source_image = media_storage.read_app_image(upload.url)
                    suffix = (
                        ".png" if source_image.content_type == "image/png" else ".jpg"
                    )
                    with tempfile.NamedTemporaryFile(
                        suffix=suffix,
                        delete=False,
                    ) as source_file:
                        source_path = Path(source_file.name)
                        source_file.write(source_image.content)
                    temp_paths.append(source_path)
                    with tempfile.NamedTemporaryFile(
                        suffix=".mp4",
                        delete=False,
                    ) as output_file:
                        output_path = Path(output_file.name)
                    temp_paths.append(output_path)
                    local_demo_renderer(source_path, output_path, task.duration)
                    _validate_local_video(output_path)
                    video_path = output_path
                else:
                    if not task.provider_output_url:
                        raise VideoOutputError("Replicate output URL is missing")
                    with tempfile.NamedTemporaryFile(
                        suffix=".mp4",
                        delete=False,
                    ) as downloaded_file:
                        downloaded_path = Path(downloaded_file.name)
                    temp_paths.append(downloaded_path)
                    _download_video(
                        url=task.provider_output_url,
                        target=downloaded_path,
                        http_client=client,
                    )
                    video_path = downloaded_path
                    # v1.2 uses mode="effect" for every catalog variant. Keep
                    # MiniMax's five-second normalization model-driven too.
                    if task.mode == "standard" or task.execution_type == "minimax":
                        with tempfile.NamedTemporaryFile(
                            suffix=".mp4",
                            delete=False,
                        ) as normalized_file:
                            normalized_path = Path(normalized_file.name)
                        temp_paths.append(normalized_path)
                        provider_video_normalizer(
                            downloaded_path,
                            normalized_path,
                            task.duration,
                        )
                        _validate_local_video(normalized_path)
                        video_path = normalized_path
                with tempfile.NamedTemporaryFile(
                    suffix=".mp4", delete=False
                ) as labeled_file:
                    labeled_path = Path(labeled_file.name)
                temp_paths.append(labeled_path)
                generated_video_labeler(
                    video_path, labeled_path, task.id, task.duration
                )
                _validate_local_video(labeled_path)
                stored = media_storage.store_video_file(
                    app_user_id=task.app_user_id,
                    task_id=task.id,
                    file_path=labeled_path,
                    content_type="video/mp4",
                )
            except (
                httpx.HTTPError,
                OSError,
                ImageStorageError,
                VideoOutputError,
            ) as exc:
                logger.warning(
                    "Generated video persistence failed",
                    extra={
                        "video_task_id": str(task.id),
                        "attempt": task.worker_attempts,
                    },
                )
                _record_worker_failure(session, task, exc)
                return True

            # Serialize the final publish with deletion intake. The external
            # upload happened without holding the user row for network I/O;
            # if intake won the race, remove that object before settling.
            session.exec(
                select(AppUser).where(AppUser.id == task.app_user_id).with_for_update()
            ).one()
            if get_deletion_request(session, task.app_user_id) is not None:
                task.output_object_key = stored.object_key
                _cancel_for_account_deletion(session, task, media_storage)
                return True

            now = datetime.now(UTC)
            task.status = "succeeded"
            task.output_object_key = stored.object_key
            task.delivery_review_status = "pending"
            task.delivery_reviewed_at = None
            task.delivery_reviewed_by_admin_id = None
            task.delivery_review_note = None
            task.provider_output_url = None
            task.error = None
            task.worker_locked_at = None
            task.next_attempt_at = None
            task.completed_at = now
            task.expires_at = now + timedelta(hours=settings.APP_MEDIA_RETENTION_HOURS)
            task.updated_at = now
            session.add(task)
            session.commit()
            return True
    finally:
        for temp_path in temp_paths:
            temp_path.unlink(missing_ok=True)
        if owns_http_client:
            client.close()


def cleanup_expired_media(*, storage: ImageStorage | None = None) -> int:
    media_storage = storage or get_image_storage()
    now = datetime.now(UTC)
    cleaned = 0
    with Session(engine) as session:
        uploads = list(
            session.exec(
                select(AppUpload)
                .where(
                    or_(
                        and_(
                            col(AppUpload.status) == "active",
                            col(AppUpload.expires_at) <= now,
                        ),
                        col(AppUpload.status) == "cleanup_pending",
                    ),
                )
                .order_by(
                    case((col(AppUpload.status) == "cleanup_pending", 0), else_=1),
                    col(AppUpload.expires_at),
                    col(AppUpload.id),
                )
                .with_for_update(skip_locked=True)
                .limit(100)
            ).all()
        )
        for upload in uploads:
            try:
                media_storage.delete_object(upload.object_key)
            except ImageStorageError:
                logger.exception(
                    "Expired upload deletion failed",
                    extra={"app_upload_id": str(upload.id)},
                )
                continue
            upload.status = "deleted"
            if upload.review_status == "pending":
                upload.review_status = "expired"
            upload.deleted_at = now
            session.add(upload)
            cleaned += 1

        tasks = list(
            session.exec(
                select(AppVideoTask)
                .where(
                    col(AppVideoTask.status).in_(("succeeded", "failed", "canceled")),
                    AppVideoTask.expires_at <= now,
                )
                .with_for_update(skip_locked=True)
                .limit(100)
            ).all()
        )
        for task in tasks:
            if task.delivery_review_status == "pending" and task.coin_cost_snapshot:
                debit = session.exec(
                    select(AppCoinLedger).where(
                        AppCoinLedger.task_id == task.id,
                        AppCoinLedger.entry_type == "generation_debit",
                    )
                ).first()
                if debit is None or debit.delta != -task.coin_cost_snapshot:
                    logger.error(
                        "Expired review needs verified debit before cleanup",
                        extra={"video_task_id": str(task.id)},
                    )
                    continue
            if task.output_object_key:
                try:
                    media_storage.delete_object(task.output_object_key)
                except ImageStorageError:
                    logger.exception(
                        "Expired video deletion failed",
                        extra={"video_task_id": str(task.id)},
                    )
                    continue
            if task.delivery_review_status == "pending":
                refunded = refund_video_task(
                    session=session,
                    task=task,
                    reason="作品审核超时，金币退回",
                )
                task.delivery_review_status = "expired"
                task.status = "failed"
                task.error = "作品审核超时，金币已退回" if refunded else "作品审核超时"
            else:
                task.status = "expired"
            task.output_object_key = None
            task.provider_output_url = None
            task.updated_at = now
            session.add(task)
            cleaned += 1
        session.commit()
    return cleaned


def _reconciliation_loop(
    stop: threading.Event, callback: Callable[[], object], interval: float, label: str
) -> None:
    while not stop.is_set():
        started = time.monotonic()
        try:
            callback()
        except Exception:
            # No payloads or credentials in operational failure messages.
            logger.error("%s reconciliation failed; will retry", label)
        stop.wait(max(0.1, interval - (time.monotonic() - started)))


def _retryable_database_error(
    exc: DisconnectionError | InterfaceError | OperationalError | DatabaseTimeoutError,
) -> bool:
    if isinstance(exc, (InterfaceError, OperationalError)):
        sqlstate = getattr(exc.orig, "sqlstate", None)
        # Connection setup failures may have no server SQLSTATE. Never inspect
        # or log their text: it can contain a DSN, query parameters or secrets.
        return sqlstate is None or (
            isinstance(sqlstate, str)
            and (
                sqlstate.startswith(("08", "53"))
                or sqlstate
                in {"40001", "40P01", "55P03", "57014", "57P01", "57P02", "57P03"}
            )
        )
    return True


def run_worker(*, stop: threading.Event | None = None) -> None:
    from app.services.operational_alerts import operational_tick, record_worker_progress
    from app.services.paypal_orders import reconcile_paypal_orders

    if stop is None:
        stop = threading.Event()
    if stop.is_set():
        return
    if settings.ENVIRONMENT != "local":
        startup_retry_seconds = DATABASE_RETRY_INITIAL_SECONDS
        while not stop.is_set():
            try:
                require_schema_ready()
                break
            except (
                DisconnectionError,
                InterfaceError,
                OperationalError,
                DatabaseTimeoutError,
            ) as exc:
                if not _retryable_database_error(exc):
                    raise
                # Do not start reconciliation or task polling until the hosted
                # schema and role boundary have actually been verified.
                logger.warning(
                    "Worker startup database unavailable; waiting before retry",
                    extra={"retry_seconds": startup_retry_seconds},
                )
                stop.wait(startup_retry_seconds)
                startup_retry_seconds = min(
                    startup_retry_seconds * 2, DATABASE_RETRY_MAX_SECONDS
                )
        if stop.is_set():
            return
    logger.info("Video task worker started")
    # Scheduling is independent of slow R2/FFmpeg work, not merely a future
    # dispatched after that work has finished. No new service/process is needed.
    for callback, interval, label in (
        (
            reconcile_paypal_orders,
            settings.PAYPAL_RECONCILE_INTERVAL_SECONDS,
            "Payment",
        ),
        (reconcile_video_tasks, 60.0, "Video"),
        (operational_tick, 20.0, "Operations"),
    ):
        threading.Thread(
            target=_reconciliation_loop,
            args=(stop, callback, interval, label),
            name=f"{label.lower()}-reconcile",
            daemon=True,
        ).start()
    next_cleanup_at = 0.0
    retry_seconds = DATABASE_RETRY_INITIAL_SECONDS
    database_unavailable = False
    try:
        while not stop.is_set():
            phase = "poll"
            try:
                processed = process_next_video_task()
                if stop.is_set():
                    break
                monotonic_now = time.monotonic()
                if monotonic_now >= next_cleanup_at:
                    phase = "cleanup"
                    cleanup_expired_media()
                    next_cleanup_at = (
                        monotonic_now + settings.VIDEO_CLEANUP_INTERVAL_SECONDS
                    )
                if stop.is_set():
                    break
                phase = "progress"
                # Only a successful poll/cleanup pass may refresh the heartbeat.
                record_worker_progress()
            except (
                DisconnectionError,
                InterfaceError,
                OperationalError,
                DatabaseTimeoutError,
            ) as exc:
                if not _retryable_database_error(exc):
                    raise
                # Session contexts have unwound before waiting. Do not mark a
                # task failed, refund it, or re-submit a provider request here.
                logger.warning(
                    "Worker database unavailable; waiting before retry",
                    extra={"worker_phase": phase, "retry_seconds": retry_seconds},
                )
                database_unavailable = True
                stop.wait(retry_seconds)
                retry_seconds = min(retry_seconds * 2, DATABASE_RETRY_MAX_SECONDS)
                continue
            if database_unavailable:
                logger.info("Worker database access recovered")
                database_unavailable = False
            retry_seconds = DATABASE_RETRY_INITIAL_SECONDS
            if not processed:
                stop.wait(settings.VIDEO_WORKER_POLL_SECONDS)
    finally:
        stop.set()


if __name__ == "__main__":
    run_worker()
