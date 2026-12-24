"""Local, database-free check of the delivered MP4 disclosure and metadata."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

# The worker settings object needs these values at import time. No database is used.
os.environ.update(
    {
        "ENVIRONMENT": "local",
        "SECRET_KEY": "SYNTHETIC-LABEL-TEST-ONLY-1234567890",
        "PROJECT_NAME": "VirealLabelTest",
        "DATABASE_URL": "postgresql://postgres@localhost/vireal_label_test",
        "FIRST_SUPERUSER": "admin@example.com",
        "FIRST_SUPERUSER_PASSWORD": "SYNTHETIC-LABEL-TEST-ONLY-1234567890",
    }
)

from app.core.config import settings  # noqa: E402
from app.workers import video_tasks  # noqa: E402


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools unavailable"
)
class VideoLabelTests(unittest.TestCase):
    def test_export_has_visible_opening_label_and_aigc_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            output = Path(directory) / "output.mp4"
            ffmpeg = shutil.which("ffmpeg")
            assert ffmpeg is not None
            task_id = uuid.UUID("12345678-1234-1234-1234-123456789012")
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=320x480:r=25:d=4",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(source),
                ],
                check=True,
                capture_output=True,
                timeout=45,
            )
            with patch.object(settings, "LOCAL_DEMO_FFMPEG_PATH", ffmpeg):
                video_tasks.label_generated_video(source, output, task_id, 4)

            probe = subprocess.run(
                [
                    shutil.which("ffprobe") or "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format_tags=AIGC",
                    "-of",
                    "json",
                    str(output),
                ],
                check=True,
                capture_output=True,
                timeout=15,
            )
            tag = json.loads(probe.stdout)["format"]["tags"]["AIGC"]
            fields = json.loads(tag)["AIGC"]
            self.assertEqual(fields["Label"], "1")
            self.assertEqual(fields["ContentProducer"], "Vireal")
            self.assertEqual(fields["ProduceID"], str(task_id))
            self.assertEqual(fields["ContentPropagator"], "Vireal")
            self.assertEqual(fields["PropagateID"], str(task_id))

            def bright_rows(at_seconds: str) -> list[int]:
                frame = subprocess.run(
                    [
                        ffmpeg,
                        "-v",
                        "error",
                        "-ss",
                        at_seconds,
                        "-i",
                        str(output),
                        "-vf",
                        "crop=216:76:484:20,format=rgb24",
                        "-frames:v",
                        "1",
                        "-f",
                        "rawvideo",
                        "-",
                    ],
                    check=True,
                    capture_output=True,
                    timeout=20,
                ).stdout
                self.assertEqual(len(frame), 216 * 76 * 3)
                return [
                    index // 216
                    for index in range(216 * 76)
                    if min(frame[index * 3 : index * 3 + 3]) > 225
                ]

            opening = bright_rows("1")
            self.assertGreater(len(opening), 100)
            self.assertGreaterEqual(max(opening) - min(opening) + 1, 36)
            self.assertGreater(len(bright_rows("2.5")), 100)
            self.assertLess(len(bright_rows("3.5")), 10)

    def test_missing_label_asset_stops_delivery(self) -> None:
        with patch.object(video_tasks, "AI_LABEL_IMAGE", Path("/not-a-real-label.png")):
            with self.assertRaises(video_tasks.VideoProcessingUnavailable):
                video_tasks.label_generated_video(
                    Path("source.mp4"), Path("output.mp4"), uuid.uuid4(), 5
                )


if __name__ == "__main__":
    unittest.main()
