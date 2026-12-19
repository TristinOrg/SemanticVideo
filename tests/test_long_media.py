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


@pytest.mark.integration
def test_multiframe_evidence_preserves_shot_order(
    clip: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fractions import Fraction

    from semanticvideo.analysis import pipeline
    from semanticvideo.providers.local import Offline
    from semanticvideo.storage import fingerprint

    class Middle(Offline):
        center_only = True

    def evidence_digest(path: Path) -> str:
        assert path != clip, "reuse the source fingerprint from ShotCache"
        return fingerprint(path)

    monkeypatch.setattr(pipeline, "_sha256", evidence_digest)
    monkeypatch.setattr(
        pipeline,
        "detect_shot_boundaries",
        lambda *a, **kwargs: (Fraction(1), Fraction(2)),
    )
    document = pipeline.analyze_video(
        clip,
        describer=Middle(),
        workers=2,
        cache_path=tmp_path / "checkpoints.sqlite",
        include={"checksum"},
        evidence_directory=tmp_path / "images",
    )
    assert document.media.checksum and document.media.checksum.value == fingerprint(
        clip
    )
    assert len(document.artifacts) == 9
    scenes = [a for a in document.annotations if a.kind == "scene"]
    for scene, artifact in zip(scenes, document.artifacts[1::3], strict=True):
        assert scene.evidence[0].artifact_id == artifact.id
        assert artifact.time_range
        assert scene.evidence[0].value == artifact.time_range.start.model_dump()
