"""Bounded fal queue adapter for the reviewed five-second pet candidate.

A submit call can be billable. An ambiguous submit response must never be
retried automatically; callers retain their existing submission_unknown flow.
"""

import uuid
from typing import Any

import httpx

from app.core.config import settings
from app.services.storage import create_provider_read_url
from app.services.video_generation import (
    VideoTaskResult,
    VideoTaskStatus,
    VideoTaskSubmission,
)

FAL_TURBO_MODEL = "minimax/h3-max-turbo/image-to-video"
FAL_QUEUE_BASE_URL = "https://queue.fal.run/minimax/h3-max-turbo"
FAL_QUEUE_SUBMIT_URL = FAL_QUEUE_BASE_URL + "/image-to-video"


class FalConfigurationError(RuntimeError):
    pass


class FalAPIError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        request_id: str | None = None,
        ambiguous: bool = False,
    ) -> None:
        self.status_code = status_code
        self.request_id = request_id
        self.ambiguous = ambiguous
        super().__init__(message)


def _request_id(value: object) -> str:
    if not isinstance(value, str):
        raise FalAPIError("fal response is missing a request ID")
    try:
        parsed = uuid.UUID(value)
    except ValueError as exc:
        raise FalAPIError("fal returned an invalid request ID") from exc
    if str(parsed) != value.lower():
        raise FalAPIError("fal returned an invalid request ID")
    return str(parsed)


def _payload(response: httpx.Response) -> dict[str, Any]:
    try:
        value = response.json()
    except ValueError as exc:
        raise FalAPIError(
            "fal returned a non-JSON response", status_code=response.status_code
        ) from exc
    if not isinstance(value, dict):
        raise FalAPIError(
            "fal returned an invalid response", status_code=response.status_code
        )
    return value


class FalVideoClient:
    def __init__(
        self,
        *,
        api_key: str,
        timeout_seconds: float = 30.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key:
            raise FalConfigurationError("fal API key is required")
        self._owns_http_client = http_client is None
        self._http_client = http_client or httpx.AsyncClient(timeout=timeout_seconds)
        self._headers = {
            "Authorization": f"Key {api_key}",
            "Content-Type": "application/json",
        }

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http_client.aclose()

    async def submit_image_to_video(
        self, *, image_url: str, prompt: str, duration: int
    ) -> VideoTaskSubmission:
        if duration != 5 or not 1 <= len(prompt.strip()) <= 50_000:
            raise ValueError("fal pet generation requires a five-second prompt")
        provider_image_url = create_provider_read_url(image_url)
        parsed_image_url = httpx.URL(provider_image_url)
        if parsed_image_url.scheme != "https" or not parsed_image_url.host:
            raise ValueError("fal image must have a provider-readable HTTPS URL")

        response = await self._http_client.post(
            FAL_QUEUE_SUBMIT_URL,
            headers={
                **self._headers,
                # Provider-side retries could exceed a single-call budget.
                "X-Fal-No-Retry": "1",
                # Keep queue wait below the signed R2 image URL lifetime.
                "X-Fal-Request-Start-Timeout": "600",
            },
            json={
                "prompt": prompt.strip(),
                "duration": 5,
                "resolution": "768P",
                "prompt_expansion_mode": "balanced",
                "enable_safety_checker": True,
                "sync_mode": False,
                "image_url": provider_image_url,
            },
        )
        try:
            payload = _payload(response)
        except FalAPIError as exc:
            if response.is_error and response.status_code < 500:
                raise
            raise FalAPIError(
                "fal submission response is unavailable",
                status_code=response.status_code,
                ambiguous=True,
            ) from exc
        if response.is_error:
            returned_id = None
            if payload.get("request_id") is not None:
                try:
                    returned_id = _request_id(payload["request_id"])
                except FalAPIError:
                    # Even a malformed returned ID can accompany acceptance.
                    pass
            raise FalAPIError(
                "fal queue submission failed",
                status_code=response.status_code,
                request_id=returned_id,
                ambiguous=response.status_code >= 500
                or payload.get("request_id") is not None,
            )
        try:
            request_id = _request_id(payload.get("request_id"))
        except FalAPIError as exc:
            raise FalAPIError(
                "fal submission response has no usable request ID", ambiguous=True
            ) from exc
        raw_status = payload.get("status", "IN_QUEUE")
        if raw_status not in {"IN_QUEUE", "IN_PROGRESS"}:
            raise FalAPIError(
                "fal returned an unexpected submission state", request_id=request_id
            )
        return VideoTaskSubmission(
            provider_task_id=request_id,
            status=(
                VideoTaskStatus.RUNNING
                if raw_status == "IN_PROGRESS"
                else VideoTaskStatus.PENDING
            ),
        )

    async def get_task(self, provider_task_id: str) -> VideoTaskResult:
        request_id = _request_id(provider_task_id)
        base_url = f"{FAL_QUEUE_BASE_URL}/requests/{request_id}"
        response = await self._http_client.get(
            base_url + "/status", headers=self._headers
        )
        status_payload = _payload(response)
        if response.is_error:
            raise FalAPIError(
                "fal queue status is unavailable", status_code=response.status_code
            )
        if _request_id(status_payload.get("request_id")) != request_id:
            raise FalAPIError("fal queue status ID does not match the task")
        raw_status = status_payload.get("status")
        if raw_status == "IN_QUEUE":
            return VideoTaskResult(request_id, VideoTaskStatus.PENDING)
        if raw_status == "IN_PROGRESS":
            return VideoTaskResult(request_id, VideoTaskStatus.RUNNING)
        if raw_status != "COMPLETED":
            raise FalAPIError("fal returned an unknown queue state")
        error = status_payload.get("error")
        error_type = status_payload.get("error_type")
        if (isinstance(error, str) and error) or (
            isinstance(error_type, str) and error_type
        ):
            return VideoTaskResult(
                request_id,
                VideoTaskStatus.FAILED,
                error="fal generation failed",
            )

        result_response = await self._http_client.get(base_url, headers=self._headers)
        result_payload = _payload(result_response)
        if result_response.is_error:
            # A result may have expired or the provider may be temporarily
            # unavailable. Without a terminal status error, do not refund.
            raise FalAPIError(
                "fal queue result is unavailable",
                status_code=result_response.status_code,
            )
        video = result_payload.get("video")
        output_url = video.get("url") if isinstance(video, dict) else None
        if not isinstance(output_url, str):
            raise FalAPIError("fal completed without a video URL")
        parsed_output_url = httpx.URL(output_url)
        if (
            parsed_output_url.scheme != "https"
            or not parsed_output_url.host
            or not (
                parsed_output_url.host == "fal.media"
                or parsed_output_url.host.endswith(".fal.media")
            )
        ):
            raise FalAPIError("fal returned an invalid video URL")
        metrics = status_payload.get("metrics")
        return VideoTaskResult(
            provider_task_id=request_id,
            status=VideoTaskStatus.SUCCEEDED,
            output_url=output_url,
            metrics=metrics if isinstance(metrics, dict) else None,
        )


def get_fal_video_client() -> FalVideoClient:
    if not settings.FAL_ENABLED:
        raise FalConfigurationError("fal integration is disabled")
    if not settings.FAL_API_KEY:
        raise FalConfigurationError("fal API key is required")
    return FalVideoClient(
        api_key=settings.FAL_API_KEY,
        timeout_seconds=settings.FAL_REQUEST_TIMEOUT_SECONDS,
    )
