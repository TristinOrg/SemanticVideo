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


@pytest.mark.integration
def test_audio_windows_match_per_window_decoding(clip: Path) -> None:
    from semanticvideo.analysis.shots import interval_ranges
    from semanticvideo.analysis.signals import (
        measure_audio_levels,
        measure_audio_windows,
    )
    from semanticvideo.schema import RationalTime

    spans = interval_ranges(RationalTime(value=4, rate=1), (), 0.5)
    batch = measure_audio_windows(
        clip, spans[1:], executable="ffmpeg", timeout_seconds=20
    )
    separate = tuple(measure_audio_levels(clip, span) for span in spans[1:])
    assert batch[0] != batch[-1]
    assert batch == separate


@pytest.mark.integration
def test_audio_cache_survives_partial_track(
    clip: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from semanticvideo.analysis import pipeline, rhythm
    from semanticvideo.analysis.signals import AudioLevels
    from semanticvideo.providers.local import Offline
    from semanticvideo.schema import SemanticVideoDocument

    def partial(*args: object, **kwargs: object) -> tuple[AudioLevels | None, ...]:
        return (AudioLevels(-20, -8), AudioLevels(-15, -5), None, None)

    def run() -> SemanticVideoDocument:
        return pipeline.analyze_video(
            clip, describer=Offline(), cache_path=tmp_path / "cache", interval_seconds=1
        )

    monkeypatch.setattr(pipeline, "measure_audio_windows", partial)
    monkeypatch.setattr(rhythm, "estimate_bpm", lambda *_: 120.0)
    doc = run()
    report = next(c for c in doc.capabilities if c.name == "audio_levels")
    assert report.status == "partial"
    assert report.covered_ranges == tuple(s.time_range for s in doc.segments[:2])
    assert len([a for a in doc.annotations if a.kind == "audio"]) == 2

    def unexpected(*args: object, **kwargs: object) -> None:
        raise AssertionError("no second decode")

    for name in (
        "measure_audio_levels",
        "measure_audio_windows",
        "extract_frame",
        "scan_motion",
    ):
        monkeypatch.setattr(pipeline, name, unexpected)
    monkeypatch.setattr(rhythm, "estimate_bpm", unexpected)
    assert run().analysis_runs[0].parameters["pulse_bpm_first_120s"] == 120.0


@pytest.mark.integration
def test_untagged_audio_falls_back_without_repeating_timeouts(
    clip: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from semanticvideo.analysis import pipeline
    from semanticvideo.analysis.signals import AudioLevels
    from semanticvideo.providers.local import Offline

    code = 0

    def failed(*a: object, **kw: object) -> None:
        raise FFmpegExecutionError("audio", code, "unsupported")

    singles: list[object] = []

    def single(*a: object, **kw: object) -> AudioLevels:
        singles.append(a[1])
        return AudioLevels(-80, -80)

    monkeypatch.setattr(pipeline, "measure_audio_windows", failed)
    monkeypatch.setattr(pipeline, "measure_audio_levels", single)
    for code, status in [(0, "complete"), (-1, "failed")]:
        doc = pipeline.analyze_video(
            clip,
            describer=Offline(),
            interval_seconds=1,
            cache_path=tmp_path / f"{code}.sqlite",
        )
        assert (
            next(c for c in doc.capabilities if c.name == "audio_levels").status
            == status
        )
    assert len(singles) == 4


@pytest.mark.integration
def test_neighboring_evidence_matches_independent_cfr_seeks(
    clip: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from semanticvideo.analysis import pipeline
    from semanticvideo.providers.local import Offline
    from semanticvideo.storage import fingerprint

    def expect_batch(*args: object, **kwargs: object) -> None:
        raise AssertionError("individual decode on a short, constant-rate clip")

    from semanticvideo.analysis.shots import extract_frame as single

    monkeypatch.setattr(pipeline, "extract_frame", expect_batch)
    document = pipeline.analyze_video(
        clip,
        describer=Offline(),
        interval_seconds=1,
        evidence_directory=tmp_path / "evidence",
    )
    assert len(document.artifacts) == 4
    for frame in document.artifacts:
        assert frame.time_range
        target = tmp_path / "single.jpg"
        single(clip, frame.time_range.start, target)
        assert frame.checksum == fingerprint(target)
