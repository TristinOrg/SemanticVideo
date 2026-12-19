"""Exercise the desktop profile through the public SDK without downloading a model."""

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest

from semanticvideo.analysis.movement import active_frame, movement, translations
from semanticvideo.analysis.pipeline import analyze_video
from semanticvideo.analysis.shots import interval_ranges
from semanticvideo.analysis.structured import parse_scene
from semanticvideo.analysis.transcription import read_subtitles
from semanticvideo.analysis.types import ShotDescription
from semanticvideo.schema import (
    AnnotationStatus,
    ProvenanceSource,
    RationalTime,
    SemanticVideoDocument,
)


class Fixture:
    name = "fixture"
    model: str | None = "visual"
    provider: str | None = "local"
    version = "1"
    frame_only = True
    source = ProvenanceSource.LOCAL_MODEL
    status = AnnotationStatus.MACHINE_GENERATED

    def describe(
        self, shot_id: str, frames: tuple[Path, ...], *, language: str
    ) -> ShotDescription:
        assert len(frames) == 1
        return parse_scene(
            json.dumps(
                dict(
                    summary=shot_id,
                    subjects=["cup"],
                    environment=["studio"],
                    actions=[],
                    objects=["cup", "table"],
                    visible_text=["cup", "TEST42", "2"],
                    shot_type="close",
                    editorial_role="detail",
                )
            )
        )


def test_structure_and_windows() -> None:
    assert parse_scene("legacy").summary == "legacy"
    for bad in ("", "[]", "null", "{}", '{"summary":"   "}', '{"summary":42}'):
        with pytest.raises(ValueError):
            parse_scene(bad)
    assert parse_scene(
        '```json\n{"summary":"cup","objects":["cup","cup",null]}\n```'
    ).objects == ("cup",)
    assert parse_scene('{"summary":"x","subjects":1}').subjects == ()
    with pytest.raises(ValueError):
        parse_scene('{"summary":')
    end = RationalTime(value=8, rate=1)
    with pytest.raises(ValueError):
        interval_ranges(end, (), 0)
    spans = interval_ranges(end, (Fraction(3),), 2)
    assert [s.start.seconds for s in spans] == [0, 2, 3, 5, 7]
    assert len(interval_ranges(end, (), 1, 2)) == 2
    long = interval_ranges(end, (), 10)[0]
    assert active_frame(long, []) == long.start
    assert active_frame(long, [(0, 0, 0.0)] * 12 + [(0, 0, 0.4)] * 3).seconds == 2.9
    assert movement([], spans[0]) == (0, None, None)
    assert movement([(1, 0, 0.7)] * 10, spans[0])[2] == "horizontal pan"
    assert movement([(0, 0, 0.6)] * 10, spans[0])[1] is None
    assert movement([(0, 0, 0.0)] * 10, spans[0])[2] == "static"
    assert (
        movement([(2, 0, 0.4), (-2, 0, 0.4)] * 5, spans[0])[2]
        == "irregular translation"
    )
    raw = bytes(range(64)) * 36
    assert translations(raw + raw) == [(0, 0, 0.0)]


def test_vtt(tmp_path: Path) -> None:
    p = tmp_path / "test.vtt"
    p.write_text("WEBVTT\n\n00:01.100 --> 00:02.200\n<b>Test</b>")
    assert read_subtitles(p).segments[0].text == "Test"
    p.write_text("bad")
    with pytest.raises(ValueError):
        read_subtitles(p)


@pytest.mark.integration
def test_profile(tmp_path: Path) -> None:
    if not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")):
        pytest.skip("requires FFmpeg")
    path = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x90:rate=25",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000",
            "-t",
            "2",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    cues = tmp_path / "clip.srt"
    cues.write_text("1\n00:00:00,100 --> 00:00:00,800\nVoice")
    progress: list[int] = []

    def run(fields: tuple[str, ...] = ()) -> SemanticVideoDocument:
        return analyze_video(
            path,
            describer=Fixture(),
            subtitles=cues,
            interval_seconds=1,
            refresh_missing=fields,
            rough_cut_seconds=2,
            cache_path=tmp_path / "cache",
            evidence_directory=tmp_path,
            artifact_uri_base=tmp_path,
            progress=lambda i, n: progress.append(i),
        )

    doc = run()
    assert progress == [1, 2]
    coverage = {c.name: c for c in doc.capabilities}
    assert coverage["scene.actions"].status == "partial"
    assert coverage["scene.location_hint"].status == "omitted"
    assert len(doc.entities) == 2
    assert doc.edit_plans and doc.moments and len(doc.summaries) == 4
    assert all((tmp_path / a.uri).is_file() for a in doc.artifacts)
    assert {"quality", "scene", "subject", "speech", "audio", "editorial"} == {
        a.kind for a in doc.annotations
    }
    assert any(
        a.kind == "scene" and a.value.visible_text == ("TEST42",)
        for a in doc.annotations
    )
    assert any(
        c.name == "scene.actions" and not c.covered_ranges for c in doc.capabilities
    )
    cues.write_text("bad")
    again = run()
    assert (
        next(c.status for c in again.capabilities if c.name == "scene.location_hint")
        == "omitted"
    )
    assert again.analysis_runs[0].parameters["cache_hits"] == 2
    assert any(
        c.name == "transcript" and c.status == "failed" for c in again.capabilities
    )

    assert run(("subjects",)).analysis_runs[0].parameters["description_calls"] == 0
    assert run(("actions",)).analysis_runs[0].parameters["description_calls"] == 2
    with pytest.raises(ValueError):
        run(("nonsense",))


def test_bad_fields_survive_cache_round_trip(tmp_path: Path) -> None:
    from semanticvideo.analysis.cache import ShotCache

    source = tmp_path / "input"
    source.write_bytes(b"video")
    cache = ShotCache(tmp_path / "cache", source)
    desc = parse_scene(
        json.dumps(
            {
                "summary": "station",
                "actions": [],
                "objects": "train",
                "subject": None,
                "shot_type": False,
                "visible_text": ["车牌", "红色", "12", "KL92", "海淀站", "KL92"],
                "location_hint": "海淀",
            }
        )
    )
    cache.write("sample", desc)
    saved = cache.read("sample")
    assert saved and saved.visible_text == ("KL92", "海淀站")
    assert saved.location_hint == "海淀"
    assert saved._invalid_fields == {"objects", "shot_type", "visible_text"}
    assert (
        "actions" in saved.model_fields_set and "subjects" not in saved.model_fields_set
    )
    assert (
        parse_scene('{"summary":"x","location_hint":"Beijing"}').location_hint is None
    )
