"""Long recordings should not require an in-memory copy of the raw preview."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from semanticvideo.analysis.movement import _stream, scan_motion, translations
from semanticvideo.analysis.shots import differences, motion_scores
from semanticvideo.errors import FFmpegExecutionError, FFmpegNotFoundError


def test_preview_process_errors(tmp_path: Path) -> None:
    with pytest.raises(FFmpegNotFoundError):
        list(_stream([str(tmp_path / "missing-ffmpeg")], 1))
    with pytest.raises(FFmpegExecutionError, match="timed out"):
        list(_stream([sys.executable, "-c", "import time;time.sleep(15)"], 0.05))
    with pytest.raises(FFmpegExecutionError, match="incomplete thumbnail"):
        list(_stream([sys.executable, "-c", "print('truncated')"], 10))
    with pytest.raises(FFmpegExecutionError, match="diagnostic") as exc:
        list(
            _stream(
                [
                    sys.executable,
                    "-c",
                    "import sys;sys.stderr.write('x'*100000+'diagnostic');sys.exit(7)",
                ],
                10,
            )
        )
    assert len(exc.value.stderr) <= 4096 and exc.value.returncode == 7


def test_preview_consumer_can_stop_early() -> None:
    frames = _stream(
        [
            sys.executable,
            "-c",
            "import sys,time;sys.stdout.buffer.write(bytes(65536));time.sleep(15)",
        ],
        10,
    )
    assert next(frames).size == (64, 36)
    frames.close()


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("requires FFmpeg")
    path = tmp_path / "source.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x90:rate=12",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=500:sample_rate=48000",
            "-af",
            "volume='if(lt(t,2),0.5,1.0)':eval=frame",
            "-t",
            "4",
            "-c:v",
            "mpeg4",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        check=True,
    )
    return path


@pytest.mark.integration
def test_streamed_previews_match_buffered_decoding(clip: Path) -> None:
    def raw(fps: int) -> bytes:
        return subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(clip),
                "-an",
                "-vf",
                f"fps={fps},scale=64:36",
                "-pix_fmt",
                "gray",
                "-f",
                "rawvideo",
                "-",
            ]
        )

    assert scan_motion(clip, "ffmpeg", 20) == translations(raw(5))
    assert motion_scores(clip) == differences(raw(2), 64 * 36)
