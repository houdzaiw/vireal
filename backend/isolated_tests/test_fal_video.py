import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services.effect_validation import (
    execution_type_for_model,
    validate_effect_variant,
)
from app.services.fal_video import FAL_TURBO_MODEL, FalAPIError, FalVideoClient
from app.services.video_generation import VideoTaskStatus

REQUEST_ID = "764cabcf-b745-4b3e-ae38-1200304cf45b"


def test_fal_submit_uses_bounded_reviewed_image_schema() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200, json={"request_id": REQUEST_ID, "status": "IN_QUEUE"}
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = FalVideoClient(api_key="test-key", http_client=http)
            submission = await client.submit_image_to_video(
                image_url="https://images.example.com/cat.jpg",
                prompt=" One cat blinks. ",
                duration=5,
            )
            assert submission.provider_task_id == REQUEST_ID
            assert submission.status == VideoTaskStatus.PENDING

    asyncio.run(run())
    assert len(captured) == 1
    request = captured[0]
    assert request.url == "https://queue.fal.run/minimax/h3-max-turbo/image-to-video"
    assert request.headers["Authorization"] == "Key test-key"
    assert request.headers["X-Fal-No-Retry"] == "1"
    assert request.headers["X-Fal-Request-Start-Timeout"] == "600"
    assert json.loads(request.content) == {
        "prompt": "One cat blinks.",
        "duration": 5,
        "resolution": "768P",
        "prompt_expansion_mode": "balanced",
        "enable_safety_checker": True,
        "sync_mode": False,
        "image_url": "https://images.example.com/cat.jpg",
    }


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("IN_QUEUE", VideoTaskStatus.PENDING),
        ("IN_PROGRESS", VideoTaskStatus.RUNNING),
    ],
)
def test_fal_poll_keeps_nonterminal_request_pending(
    status: str, expected: VideoTaskStatus
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"request_id": REQUEST_ID, "status": status})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            result = await FalVideoClient(api_key="test", http_client=http).get_task(
                REQUEST_ID
            )
            assert result.status == expected
            assert result.output_url is None

    asyncio.run(run())
    assert [request.url.path for request in requests] == [
        f"/minimax/h3-max-turbo/requests/{REQUEST_ID}/status"
    ]


def test_fal_completed_fetches_video_from_owner_app_result_url() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/status"):
            return httpx.Response(
                200,
                json={
                    "request_id": REQUEST_ID,
                    "status": "COMPLETED",
                    "metrics": {"inference_time": 4.2},
                },
            )
        return httpx.Response(
            200, json={"video": {"url": "https://v3.fal.media/files/a/cat.mp4"}}
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            result = await FalVideoClient(api_key="test", http_client=http).get_task(
                REQUEST_ID
            )
            assert result.status == VideoTaskStatus.SUCCEEDED
            assert result.output_url == "https://v3.fal.media/files/a/cat.mp4"
            assert result.metrics == {"inference_time": 4.2}

    asyncio.run(run())
    assert paths == [
        f"/minimax/h3-max-turbo/requests/{REQUEST_ID}/status",
        f"/minimax/h3-max-turbo/requests/{REQUEST_ID}",
    ]


@pytest.mark.parametrize("error_field", ["error", "error_type"])
def test_fal_completed_error_is_terminal_without_fetching_video(
    error_field: str,
) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "request_id": REQUEST_ID,
                "status": "COMPLETED",
                error_field: "model failure with private detail",
            },
        )

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            result = await FalVideoClient(api_key="test", http_client=http).get_task(
                REQUEST_ID
            )
            assert result.status == VideoTaskStatus.FAILED
            assert result.error == "fal generation failed"

    asyncio.run(run())
    assert calls == 1


@pytest.mark.parametrize(
    "output_url",
    [
        "http://v3.fal.media/files/a/pet.mp4",
        "https://v3.fal.media.evil.example/files/a/pet.mp4",
        "https://127.0.0.1/files/a/pet.mp4",
    ],
)
def test_fal_rejects_untrusted_output_url(output_url: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/status"):
            return httpx.Response(
                200, json={"request_id": REQUEST_ID, "status": "COMPLETED"}
            )
        return httpx.Response(200, json={"video": {"url": output_url}})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(FalAPIError, match="invalid video URL"):
                await FalVideoClient(api_key="test", http_client=http).get_task(
                    REQUEST_ID
                )

    asyncio.run(run())


def test_fal_expired_result_does_not_become_confirmed_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/status"):
            return httpx.Response(
                200, json={"request_id": REQUEST_ID, "status": "COMPLETED"}
            )
        return httpx.Response(404, json={"detail": "Result expired"})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(FalAPIError, match="result is unavailable"):
                await FalVideoClient(api_key="test", http_client=http).get_task(
                    REQUEST_ID
                )

    asyncio.run(run())


def test_fal_missing_submit_id_is_ambiguous_and_never_safe_to_resubmit() -> None:
    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(200, json={"status": "IN_QUEUE"})
            )
        ) as http:
            with pytest.raises(FalAPIError) as caught:
                await FalVideoClient(
                    api_key="test", http_client=http
                ).submit_image_to_video(
                    image_url="https://images.example.com/cat.jpg",
                    prompt="One cat blinks.",
                    duration=5,
                )
            assert caught.value.ambiguous is True

    asyncio.run(run())


def test_fal_effect_variant_has_fixed_model_and_shape() -> None:
    validate_effect_variant(
        provider="fal",
        model=FAL_TURBO_MODEL,
        input_image_count=1,
        duration_seconds=5,
        prompt="A cat blinks.",
        negative_prompt=None,
    )
    assert execution_type_for_model(FAL_TURBO_MODEL) == "minimax"
    for model, images, duration, negative in (
        ("minimax/h3-max/image-to-video", 1, 5, None),
        (FAL_TURBO_MODEL, 2, 5, None),
        (FAL_TURBO_MODEL, 1, 10, None),
        (FAL_TURBO_MODEL, 1, 5, "no audio"),
    ):
        with pytest.raises(ValueError):
            validate_effect_variant(
                provider="fal",
                model=model,
                input_image_count=images,
                duration_seconds=duration,
                prompt="A cat blinks.",
                negative_prompt=negative,
            )


def test_fal_rejects_invalid_request_id_before_provider_io() -> None:
    async def run() -> None:
        async with httpx.AsyncClient() as http:
            with pytest.raises(FalAPIError, match="invalid request ID"):
                await FalVideoClient(api_key="test", http_client=http).get_task("bad")

    asyncio.run(run())


def test_fal_requires_explicit_key_and_managed_media() -> None:
    base = {
        "SECRET_KEY": "test-secret-key",
        "PROJECT_NAME": "Fal isolated test",
        "DATABASE_URL": "postgresql://postgres:password@localhost/vireal",
        "FIRST_SUPERUSER": "admin@example.com",
        "FIRST_SUPERUSER_PASSWORD": "password123",
        "FAL_ENABLED": True,
    }
    with pytest.raises(ValidationError, match="FAL_API_KEY"):
        Settings(_env_file=None, **{**base, "FAL_POC_MAX_SUBMISSIONS": 1})
    with pytest.raises(ValidationError, match="finite submission cap"):
        Settings(_env_file=None, **{**base, "FAL_API_KEY": "test-key"})
    with pytest.raises(ValidationError, match="Cloudflare R2"):
        Settings(
            _env_file=None,
            **{**base, "FAL_API_KEY": "test-key", "FAL_POC_MAX_SUBMISSIONS": 1},
        )
