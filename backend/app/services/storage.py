import logging
import re
import shutil
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast
from urllib.parse import urlsplit

import boto3  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import (  # type: ignore[import-untyped]
    BotoCoreError,
    ClientError,
)

from app.core.config import settings

logger = logging.getLogger(__name__)

IMAGE_SIGNATURES: tuple[tuple[bytes, str, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"GIF87a", "image/gif", ".gif"),
    (b"GIF89a", "image/gif", ".gif"),
)


def _metered_range_request(
    header: str | None, limit: int
) -> tuple[int | None, int | None, int | None, int]:
    """Return requested start/end/suffix and a pre-I/O byte upper bound."""
    if header is None:
        return None, None, None, limit
    if len(header) > 80:
        raise ImageStorageError("Invalid media range", 416)
    offset = re.fullmatch(r"bytes=([0-9]+)-([0-9]*)", header)
    if offset is not None:
        start = int(offset[1])
        end = int(offset[2]) if offset[2] else None
        if start >= limit or (end is not None and end < start):
            raise ImageStorageError("Invalid media range", 416)
        return (
            start,
            end,
            None,
            min(end if end is not None else limit - 1, limit - 1) - start + 1,
        )
    suffix_match = re.fullmatch(r"bytes=-([0-9]+)", header)
    if suffix_match is not None:
        suffix = int(suffix_match[1])
        if suffix == 0:
            raise ImageStorageError("Invalid media range", 416)
        return None, None, suffix, min(suffix, limit)
    raise ImageStorageError("Invalid media range", 416)


@dataclass(frozen=True)
class StoredImage:
    url: str
    object_key: str
    content_type: str
    size: int


@dataclass(frozen=True)
class ReadImage:
    content: bytes
    content_type: str


@dataclass(frozen=True)
class StoredVideo:
    object_key: str
    content_type: str
    size: int


@dataclass(frozen=True)
class StoredManagedAsset:
    object_key: str
    content_type: str
    size: int


@dataclass(frozen=True)
class VideoStream:
    chunks: Iterator[bytes]
    close: Callable[[], None]
    size: int


class ImageStorageError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        self.detail = detail
        self.status_code = status_code
        super().__init__(detail)


class ImageStorage(Protocol):
    def store_app_image(
        self,
        *,
        app_user_id: uuid.UUID,
        content: bytes,
        uploaded_content_type: str | None,
    ) -> StoredImage:
        """Store an App image and return the URL visible to API clients."""

    def create_read_url(self, url: str, *, expires_in: int) -> str:
        """Return a URL that can read one previously stored App image."""

    def read_app_image(self, url: str) -> ReadImage:
        """Read one private App image through the backend."""

    def create_object_read_url(self, object_key: str, *, expires_in: int) -> str:
        """Return a short-lived URL for one managed object key."""

    def open_video(self, object_key: str) -> VideoStream:
        """Open a backend-authorized object without exposing its storage URL."""

    def store_video_file(
        self,
        *,
        app_user_id: uuid.UUID,
        task_id: uuid.UUID,
        file_path: Path,
        content_type: str,
    ) -> StoredVideo:
        """Store one generated video without loading it fully into memory."""

    def delete_object(self, object_key: str) -> None:
        """Delete one managed object if it exists."""

    def store_managed_asset(
        self,
        *,
        kind: str,
        content: bytes,
        uploaded_content_type: str | None,
    ) -> StoredManagedAsset:
        """Store one long-lived catalogue poster or preview video."""


class S3ObjectClient(Protocol):
    def put_object(self, **kwargs: Any) -> Any: ...

    def get_object(self, **kwargs: Any) -> Any: ...

    def upload_fileobj(
        self, Fileobj: Any, Bucket: str, Key: str, **kwargs: Any
    ) -> Any: ...

    def delete_object(self, **kwargs: Any) -> Any: ...

    def generate_presigned_url(
        self,
        client_method: str,
        *,
        Params: dict[str, str],
        ExpiresIn: int,
    ) -> str: ...


def get_local_upload_root() -> Path:
    root = Path(settings.LOCAL_UPLOAD_DIR)
    if not root.is_absolute():
        root = Path.cwd() / root
    return root


def detect_image_type(content: bytes) -> tuple[str, str] | None:
    for signature, content_type, extension in IMAGE_SIGNATURES:
        if content.startswith(signature):
            return content_type, extension
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return None


def validate_image_upload(
    *,
    content: bytes,
    uploaded_content_type: str | None,
) -> tuple[str, str]:
    if len(content) > settings.MAX_UPLOAD_IMAGE_BYTES:
        raise ImageStorageError("Image is too large", status_code=413)

    detected = detect_image_type(content)
    if detected is None:
        raise ImageStorageError("File must be an image")

    if uploaded_content_type and not uploaded_content_type.startswith("image/"):
        raise ImageStorageError("File must be an image")

    return detected


def validate_managed_asset(
    *, kind: str, content: bytes, uploaded_content_type: str | None
) -> tuple[str, str]:
    if kind == "poster":
        if len(content) > settings.MAX_CATALOG_IMAGE_BYTES:
            raise ImageStorageError("Catalogue image is too large", status_code=413)
        detected = detect_image_type(content)
        if detected is None:
            raise ImageStorageError("Poster must be a supported image")
        return detected
    if kind != "preview_video":
        raise ImageStorageError("Unsupported catalogue asset kind")
    if len(content) > settings.MAX_CATALOG_VIDEO_BYTES:
        raise ImageStorageError("Preview video is too large", status_code=413)
    if len(content) >= 12 and content[4:8] == b"ftyp":
        return "video/mp4", ".mp4"
    if content.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm", ".webm"
    if uploaded_content_type not in {"video/mp4", "video/webm"}:
        raise ImageStorageError("Preview must be MP4 or WebM")
    raise ImageStorageError("Preview video signature is invalid")


class LocalImageStorage:
    def __init__(self, upload_root: Path | None = None) -> None:
        self.upload_root = upload_root or get_local_upload_root()

    def store_app_image(
        self,
        *,
        app_user_id: uuid.UUID,
        content: bytes,
        uploaded_content_type: str | None,
    ) -> StoredImage:
        content_type, extension = validate_image_upload(
            content=content,
            uploaded_content_type=uploaded_content_type,
        )
        image_dir = self.upload_root / "images" / str(app_user_id)
        image_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4()}{extension}"
        object_key = f"images/{app_user_id}/{filename}"
        image_path = self.upload_root / object_key
        image_path.write_bytes(content)

        return StoredImage(
            url=f"/uploads/{object_key}",
            object_key=object_key,
            content_type=content_type,
            size=len(content),
        )

    def create_read_url(self, url: str, *, expires_in: int) -> str:
        del expires_in
        if not url.startswith("/uploads/images/"):
            raise ImageStorageError("Image URL is not managed by local storage")
        return url

    def read_app_image(self, url: str) -> ReadImage:
        if not url.startswith("/uploads/images/"):
            raise ImageStorageError("Image URL is not managed by local storage")
        relative_path = url.removeprefix("/uploads/")
        upload_root = self.upload_root.resolve()
        image_path = (upload_root / relative_path).resolve()
        if upload_root not in image_path.parents:
            raise ImageStorageError("Image URL is invalid")
        try:
            content = image_path.read_bytes()
        except FileNotFoundError as exc:
            raise ImageStorageError("Image not found", status_code=404) from exc
        detected = detect_image_type(content)
        if detected is None:
            raise ImageStorageError("Stored file is not a supported image")
        return ReadImage(content=content, content_type=detected[0])

    def create_object_read_url(self, object_key: str, *, expires_in: int) -> str:
        del expires_in
        self._object_path(object_key)
        return f"/uploads/{object_key}"

    def open_video(self, object_key: str) -> VideoStream:
        path = self._object_path(object_key)
        try:
            size = path.stat().st_size
            if not 0 < size <= settings.MAX_GENERATED_VIDEO_BYTES:
                raise ImageStorageError("Stored video size is invalid", 502)
            stream = path.open("rb")
        except FileNotFoundError as exc:
            raise ImageStorageError("Video not found", 404) from exc

        def chunks() -> Iterator[bytes]:
            try:
                while chunk := stream.read(64 * 1024):
                    yield chunk
            finally:
                stream.close()

        return VideoStream(chunks=chunks(), close=stream.close, size=size)

    def store_video_file(
        self,
        *,
        app_user_id: uuid.UUID,
        task_id: uuid.UUID,
        file_path: Path,
        content_type: str,
    ) -> StoredVideo:
        object_key = f"videos/{app_user_id}/{task_id}.mp4"
        target = self._object_path(object_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file_path, target)
        return StoredVideo(
            object_key=object_key,
            content_type=content_type,
            size=target.stat().st_size,
        )

    def delete_object(self, object_key: str) -> None:
        path = self._object_path(object_key)
        path.unlink(missing_ok=True)

    def store_managed_asset(
        self,
        *,
        kind: str,
        content: bytes,
        uploaded_content_type: str | None,
    ) -> StoredManagedAsset:
        content_type, extension = validate_managed_asset(
            kind=kind,
            content=content,
            uploaded_content_type=uploaded_content_type,
        )
        object_key = f"catalog/{kind}/{uuid.uuid4()}{extension}"
        path = self._object_path(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return StoredManagedAsset(
            object_key=object_key, content_type=content_type, size=len(content)
        )

    def _object_path(self, object_key: str) -> Path:
        upload_root = self.upload_root.resolve()
        object_path = (upload_root / object_key).resolve()
        if upload_root not in object_path.parents:
            raise ImageStorageError("Object key is invalid")
        return object_path


class R2ImageStorage:
    def __init__(
        self,
        *,
        client: S3ObjectClient | None = None,
        bucket_name: str | None = None,
        object_prefix: str | None = None,
    ) -> None:
        resolved_bucket_name = bucket_name or settings.R2_BUCKET_NAME
        if not resolved_bucket_name:
            raise RuntimeError("R2_BUCKET_NAME is required")
        self.bucket_name = resolved_bucket_name
        self.object_prefix = (
            object_prefix if object_prefix is not None else settings.R2_OBJECT_PREFIX
        ).strip("/")
        if not self.object_prefix:
            raise RuntimeError("R2_OBJECT_PREFIX must not be empty")
        self.client = client or _create_r2_client()

    @staticmethod
    def _meter(
        operation: str, units: dict[str, int], *, admission: bool = False
    ) -> None:
        from fastapi import HTTPException

        from app.services.resource_limits import consume, read_units

        try:
            if operation in {"media-get", "image-get"}:
                units = read_units(units["read_bytes"])
            consume(operation, units, admission=admission)
        except HTTPException as exc:
            raise ImageStorageError(str(exc.detail), exc.status_code) from exc

    def store_app_image(
        self,
        *,
        app_user_id: uuid.UUID,
        content: bytes,
        uploaded_content_type: str | None,
    ) -> StoredImage:
        content_type, extension = validate_image_upload(
            content=content,
            uploaded_content_type=uploaded_content_type,
        )
        filename = f"{uuid.uuid4()}{extension}"
        object_key = self._object_key(app_user_id=app_user_id, filename=filename)
        self._meter(
            "image-put",
            {
                "uploads": 1,
                "upload_bytes": len(content),
                "storage_bytes": len(content),
                "class_a_upload": 1,
            },
            admission=True,
        )
        try:
            self.client.put_object(
                Bucket=self.bucket_name,
                Key=object_key,
                Body=content,
                ContentLength=len(content),
                ContentType=content_type,
                CacheControl="private, no-store",
                Metadata={"app-user-id": str(app_user_id)},
            )
        except (BotoCoreError, ClientError) as exc:
            logger.exception(
                "Cloudflare R2 put_object failed",
                extra={"bucket": self.bucket_name, "key": object_key},
            )
            raise ImageStorageError(
                "Unable to store image in Cloudflare R2",
                status_code=502,
            ) from exc

        return StoredImage(
            url=build_r2_app_image_url(
                app_user_id=app_user_id,
                filename=filename,
            ),
            object_key=object_key,
            content_type=content_type,
            size=len(content),
        )

    def create_read_url(self, url: str, *, expires_in: int) -> str:
        image_location = parse_r2_app_image_url(url)
        if image_location is None:
            raise ImageStorageError("Image URL is not managed by Cloudflare R2")
        app_user_id, filename = image_location
        object_key = self._object_key(app_user_id=app_user_id, filename=filename)
        return self.create_object_read_url(
            object_key, expires_in=expires_in, delivery=True
        )

    def create_object_read_url(
        self, object_key: str, *, expires_in: int, delivery: bool = False
    ) -> str:
        self._validate_object_key(object_key)
        from app.services.resource_limits import enabled

        if enabled():
            from fastapi import HTTPException

            from app.services.media_grants import issue_read_url

            try:
                return issue_read_url(object_key, expires_in, delivery=delivery)
            except HTTPException as exc:
                raise ImageStorageError(str(exc.detail), exc.status_code) from exc
        try:
            return self.client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket_name, "Key": object_key},
                ExpiresIn=expires_in,
            )
        except (BotoCoreError, ClientError) as exc:
            logger.exception(
                "Cloudflare R2 generate_presigned_url failed",
                extra={"bucket": self.bucket_name},
            )
            raise ImageStorageError(
                "Unable to create Cloudflare R2 read URL",
                status_code=502,
            ) from exc

    def open_video(self, object_key: str) -> VideoStream:
        return self.open_metered_object(object_key)[0]

    def open_metered_object(
        self, object_key: str, range_header: str | None = None
    ) -> tuple[VideoStream, str, str | None]:
        self._validate_object_key(object_key)
        requested_start, requested_end, requested_suffix, read_budget = (
            _metered_range_request(range_header, settings.MAX_GENERATED_VIDEO_BYTES)
        )
        self._meter("media-get", {"reads": 1, "read_bytes": read_budget})
        params: dict[str, Any] = {"Bucket": self.bucket_name, "Key": object_key}
        if range_header is not None:
            params["Range"] = range_header
        try:
            response = self.client.get_object(**params)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            raise ImageStorageError(
                "Unable to read private video",
                416 if code in {"InvalidRange", "416"} else 502,
            ) from exc
        except BotoCoreError as exc:
            raise ImageStorageError("Unable to read private video", 502) from exc
        body = response["Body"]
        try:
            size = int(response.get("ContentLength", -1))
            if not 0 < size <= settings.MAX_GENERATED_VIDEO_BYTES:
                raise ValueError("size")
            content_range = response.get("ContentRange")
            if range_header is not None:
                m = re.fullmatch(
                    r"bytes ([0-9]+)-([0-9]+)/([0-9]+)", str(content_range)
                )
                if m is None:
                    raise ValueError("range")
                start, end, total = map(int, m.groups())
                if not (
                    0 <= start <= end < total <= settings.MAX_GENERATED_VIDEO_BYTES
                    and end - start + 1 == size
                    and size <= read_budget
                ):
                    raise ValueError("range")
                if requested_suffix is not None:
                    if start != max(0, total - requested_suffix) or end != total - 1:
                        raise ValueError("range")
                elif start != requested_start or end != min(
                    requested_end if requested_end is not None else total - 1,
                    total - 1,
                ):
                    raise ValueError("range")
            elif content_range is not None:
                raise ValueError("unexpected range")
        except (ValueError, TypeError) as exc:
            body.close()
            raise ImageStorageError("Stored media size is invalid", 502) from exc
        content_type = response.get("ContentType", "application/octet-stream")
        if content_type not in {
            "video/mp4",
            "video/webm",
            "image/jpeg",
            "image/png",
            "image/gif",
            "image/webp",
        }:
            content_type = "application/octet-stream"

        def chunks() -> Iterator[bytes]:
            try:
                remaining = size
                while remaining > 0:
                    part = body.read(min(64 * 1024, remaining))
                    if not part:
                        break
                    remaining -= len(part)
                    yield part
            finally:
                body.close()

        return (
            VideoStream(chunks=chunks(), close=body.close, size=size),
            content_type,
            content_range,
        )

    def read_app_image(self, url: str) -> ReadImage:
        image_location = parse_r2_app_image_url(url)
        if image_location is None:
            raise ImageStorageError("Image URL is not managed by Cloudflare R2")
        app_user_id, filename = image_location
        self._meter(
            "image-get", {"reads": 1, "read_bytes": settings.MAX_UPLOAD_IMAGE_BYTES}
        )
        try:
            response = self.client.get_object(
                Bucket=self.bucket_name,
                Key=self._object_key(
                    app_user_id=app_user_id,
                    filename=filename,
                ),
            )
            body = response["Body"]
            try:
                content = body.read(settings.MAX_UPLOAD_IMAGE_BYTES + 1)
            finally:
                body.close()
            if len(content) > settings.MAX_UPLOAD_IMAGE_BYTES:
                raise ImageStorageError("Stored image is too large", 502)
            content_type = response.get("ContentType") or "application/octet-stream"
        except (BotoCoreError, ClientError, KeyError) as exc:
            logger.exception(
                "Cloudflare R2 get_object failed",
                extra={
                    "bucket": self.bucket_name,
                    "key": self._object_key(
                        app_user_id=app_user_id,
                        filename=filename,
                    ),
                },
            )
            raise ImageStorageError(
                "Unable to read image from Cloudflare R2",
                status_code=502,
            ) from exc
        return ReadImage(content=content, content_type=content_type)

    def store_video_file(
        self,
        *,
        app_user_id: uuid.UUID,
        task_id: uuid.UUID,
        file_path: Path,
        content_type: str,
    ) -> StoredVideo:
        object_key = f"{self.object_prefix}/videos/{app_user_id}/{task_id}.mp4"
        size = file_path.stat().st_size
        if not 0 < size <= settings.MAX_GENERATED_VIDEO_BYTES:
            raise ImageStorageError("Generated video is too large", 413)
        self._meter(
            "video-put",
            {"delivery_bytes": size, "storage_bytes": size, "class_a_delivery": 1},
        )
        from app.services.resource_limits import enabled

        try:
            with file_path.open("rb") as video_file:
                if enabled():
                    # A single bounded PUT avoids SDK multipart expansion and
                    # incomplete-part storage. Every worker retry is metered.
                    self.client.put_object(
                        Bucket=self.bucket_name,
                        Key=object_key,
                        Body=video_file,
                        ContentLength=size,
                        ContentType=content_type,
                        CacheControl="private, no-store",
                        Metadata={
                            "app-user-id": str(app_user_id),
                            "video-task-id": str(task_id),
                        },
                    )
                else:
                    self.client.upload_fileobj(
                        video_file,
                        self.bucket_name,
                        object_key,
                        ExtraArgs={
                            "ContentType": content_type,
                            "CacheControl": "private, no-store",
                            "Metadata": {
                                "app-user-id": str(app_user_id),
                                "video-task-id": str(task_id),
                            },
                        },
                    )
        except (BotoCoreError, ClientError, OSError) as exc:
            logger.exception(
                "Cloudflare R2 video upload failed",
                extra={"bucket": self.bucket_name, "key": object_key},
            )
            raise ImageStorageError(
                "Unable to store generated video in Cloudflare R2",
                status_code=502,
            ) from exc
        return StoredVideo(
            object_key=object_key,
            content_type=content_type,
            size=size,
        )

    def delete_object(self, object_key: str) -> None:
        self._validate_object_key(object_key)
        try:
            self.client.delete_object(Bucket=self.bucket_name, Key=object_key)
        except (BotoCoreError, ClientError) as exc:
            logger.exception(
                "Cloudflare R2 delete_object failed",
                extra={"bucket": self.bucket_name, "key": object_key},
            )
            raise ImageStorageError(
                "Unable to delete object from Cloudflare R2",
                status_code=502,
            ) from exc

    def store_managed_asset(
        self,
        *,
        kind: str,
        content: bytes,
        uploaded_content_type: str | None,
    ) -> StoredManagedAsset:
        content_type, extension = validate_managed_asset(
            kind=kind,
            content=content,
            uploaded_content_type=uploaded_content_type,
        )
        object_key = f"{self.object_prefix}/catalog/{kind}/{uuid.uuid4()}{extension}"
        self._meter(
            "catalog-put",
            {
                "uploads": 1,
                "upload_bytes": len(content),
                "storage_bytes": len(content),
                "class_a_upload": 1,
            },
            admission=True,
        )
        try:
            self.client.put_object(
                Bucket=self.bucket_name,
                Key=object_key,
                Body=content,
                ContentLength=len(content),
                ContentType=content_type,
                CacheControl="private, max-age=300",
                Metadata={"asset-kind": kind},
            )
        except (BotoCoreError, ClientError) as exc:
            logger.exception(
                "Cloudflare R2 catalogue upload failed",
                extra={"bucket": self.bucket_name, "key": object_key},
            )
            raise ImageStorageError(
                "Unable to store catalogue media in Cloudflare R2",
                status_code=502,
            ) from exc
        return StoredManagedAsset(
            object_key=object_key, content_type=content_type, size=len(content)
        )

    def _object_key(self, *, app_user_id: uuid.UUID, filename: str) -> str:
        return f"{self.object_prefix}/images/{app_user_id}/{filename}"

    def _validate_object_key(self, object_key: str) -> None:
        if (
            not object_key.startswith(f"{self.object_prefix}/")
            or ".." in Path(object_key).parts
        ):
            raise ImageStorageError("Object key is not managed by Cloudflare R2")


def _create_r2_client() -> S3ObjectClient:
    if not settings.R2_ENDPOINT_URL:
        raise RuntimeError("R2_ENDPOINT_URL is required")
    if not settings.R2_ACCESS_KEY_ID or not settings.R2_SECRET_ACCESS_KEY:
        raise RuntimeError("Cloudflare R2 S3 credentials are required")
    client = boto3.client(
        "s3",
        endpoint_url=str(settings.R2_ENDPOINT_URL).rstrip("/"),
        aws_access_key_id=settings.R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        region_name="auto",
        config=Config(
            signature_version="s3v4",
            retries={"mode": "standard", "total_max_attempts": 1},
            connect_timeout=10,
            read_timeout=60,
            max_pool_connections=20,
        ),
    )
    return cast(S3ObjectClient, client)


def build_r2_app_image_url(*, app_user_id: uuid.UUID, filename: str) -> str:
    return (
        f"{settings.API_V1_STR.rstrip('/')}/app/uploads/images/{app_user_id}/{filename}"
    )


def parse_r2_app_image_url(url: str) -> tuple[uuid.UUID, str] | None:
    parsed_url = urlsplit(url)
    path_prefix = f"{settings.API_V1_STR.rstrip('/')}/app/uploads/images/"
    if not parsed_url.path.startswith(path_prefix):
        return None
    path_parts = parsed_url.path.removeprefix(path_prefix).split("/")
    if len(path_parts) != 2:
        return None
    app_user_id_text, filename = path_parts
    try:
        app_user_id = uuid.UUID(app_user_id_text)
        uuid.UUID(Path(filename).stem)
    except ValueError:
        return None
    if Path(filename).suffix.lower() not in {".jpg", ".png", ".gif", ".webp"}:
        return None
    return app_user_id, filename


def get_image_storage() -> ImageStorage:
    if settings.APP_IMAGE_STORAGE_BACKEND == "local":
        return LocalImageStorage()
    if settings.APP_IMAGE_STORAGE_BACKEND == "r2":
        return R2ImageStorage()
    raise RuntimeError(
        f"Unsupported image storage backend: {settings.APP_IMAGE_STORAGE_BACKEND}"
    )


def is_supported_uploaded_image_url(url: str) -> bool:
    if settings.APP_IMAGE_STORAGE_BACKEND == "local":
        return url.startswith("/uploads/")
    if settings.APP_IMAGE_STORAGE_BACKEND == "r2":
        parsed_url = urlsplit(url)
        return (
            not parsed_url.scheme
            and not parsed_url.netloc
            and parse_r2_app_image_url(url) is not None
        )
    return False


def create_provider_read_url(url: str) -> str:
    """Resolve a stored App URL into a URL readable by an external provider."""
    parsed_url = urlsplit(url)
    if (
        settings.APP_IMAGE_STORAGE_BACKEND == "r2"
        and not parsed_url.scheme
        and not parsed_url.netloc
        and parse_r2_app_image_url(url) is not None
    ):
        return get_image_storage().create_read_url(
            url,
            expires_in=settings.R2_REPLICATE_URL_EXPIRE_SECONDS,
        )

    if parsed_url.scheme in {"http", "https"} and parsed_url.netloc:
        from app.services.resource_limits import enabled

        if enabled():
            raise ValueError("Guarded provider inputs must use managed metered media")
        return url
    raise ValueError("Asset URL must be provider-readable or stored in Cloudflare R2")
