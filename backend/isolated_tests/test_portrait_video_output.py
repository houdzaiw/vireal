import json
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from app.core.config import settings
from app.workers.video_tasks import label_generated_video, normalize_provider_video


def _pixel(frame: bytes, x: int, y: int) -> tuple[int, int, int]:
    offset = (y * 720 + x) * 3
    return tuple(frame[offset : offset + 3])  # type: ignore[return-value]


def test_landscape_subject_survives_portrait_delivery_without_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and ffprobe are needed for video delivery verification")
    monkeypatch.setattr(settings, "LOCAL_DEMO_FFMPEG_PATH", ffmpeg)

    source = tmp_path / "landscape-with-audio.mp4"
    normalized = tmp_path / "normalized.mp4"
    delivered = tmp_path / "delivered.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=white:s=1024x768:d=1:r=25",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-vf",
            "drawbox=x=0:y=0:w=150:h=768:c=red:t=fill,"
            "drawbox=x=874:y=0:w=150:h=768:c=blue:t=fill",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )

    normalize_provider_video(source, normalized, 1)
    label_generated_video(
        normalized, delivered, uuid.UUID("00000000-0000-0000-0000-000000000001"), 1
    )
    probe = subprocess.run(
        [ffprobe, "-v", "error", "-show_streams", "-of", "json", str(delivered)],
        check=True,
        capture_output=True,
        timeout=30,
    )
    streams = json.loads(probe.stdout)["streams"]
    assert [stream["codec_type"] for stream in streams] == ["video"]
    assert (streams[0]["width"], streams[0]["height"]) == (720, 1280)

    frame = subprocess.run(
        [
            ffmpeg,
            "-loglevel",
            "error",
            "-ss",
            "0.5",
            "-i",
            str(delivered),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout
    assert len(frame) == 720 * 1280 * 3
    left = _pixel(frame, 40, 640)
    right = _pixel(frame, 680, 640)
    assert left[0] > 150 and left[1] < 90 and left[2] < 90
    assert right[2] > 120 and right[0] < 90 and right[1] < 90

    # Older advanced tasks can reach the labeler without normalization. Their
    # provider audio must not survive the final delivery step either.
    direct_delivery = tmp_path / "directly-labeled.mp4"
    label_generated_video(
        source, direct_delivery, uuid.UUID("00000000-0000-0000-0000-000000000002"), 1
    )
    direct_probe = subprocess.run(
        [ffprobe, "-v", "error", "-show_streams", "-of", "json", str(direct_delivery)],
        check=True,
        capture_output=True,
        timeout=30,
    )
    direct_streams = json.loads(direct_probe.stdout)["streams"]
    assert [stream["codec_type"] for stream in direct_streams] == ["video"]
