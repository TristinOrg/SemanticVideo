"""Rough cuts must respect user review and stay inside their evidence windows."""

from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from semanticvideo.editing import add_edit_plan, create_edit_plan, render_edit_plan
from semanticvideo.editing.interchange import export_fcpxml, export_otio, import_otio
from semanticvideo.editing.story import Beat, StoryPlan, plan_story, render_story
from semanticvideo.errors import EditPlanningError, RenderError
from semanticvideo.lifecycle import review
from semanticvideo.schema import SemanticVideoDocument, TimeRange


def _span(start: int, duration: int) -> dict[str, dict[str, int]]:
    return {
        "start": {"value": start, "rate": 1000},
        "duration": {"value": duration, "rate": 1000},
    }


def _fixture(
    data: dict[str, Any], scores: Iterable[float], *, duplicate: bool = False
) -> SemanticVideoDocument:
    data["media"]["streams"][0]["frame_rate"] = {"numerator": 25}
    data["segments"] = []
    data["annotations"] = []
    for i, score in enumerate(scores):
        start = i * 5000
        scene = f"scene.{i}"
        editor = f"editor.{i}"
        info = dict(
            status="human_authored", provenance=[], time_range=_span(start, 5000)
        )
        data["annotations"].extend(
            [
                dict(info, id=scene, kind="scene", value={"summary": "A busy market"}),
                dict(
                    info,
                    id=editor,
                    kind="editorial",
                    value={
                        "interest_score": score,
                        "duplicate_group": "dup" if duplicate else None,
                    },
                ),
            ]
        )
        data["segments"].append(
            dict(
                id=f"shot.{i}",
                kind="shot",
                time_range=_span(start, 5000),
                annotation_ids=[scene, editor],
                representative_times=[{"value": start + 4650, "rate": 1000}],
            )
        )
    return SemanticVideoDocument.model_validate(data)


@pytest.mark.parametrize("kind", ["scene", "editor"])
def test_linked_review_beats_duplicate_and_default_scores(
    valid_document_data: dict[str, Any], kind: str
) -> None:
    doc = _fixture(valid_document_data, [0.1, 0.9], duplicate=True)
    approved = review(doc, f"{kind}.0", True, "use this shot")
    clip = create_edit_plan(approved).clips[0]
    assert clip.source_segment_id == "shot.0"
    assert "approved" in (clip.reason or "")
    denied = review(
        approved, "editor.0" if kind == "scene" else "scene.0", False, "discard"
    )
    assert create_edit_plan(denied).clips[0].source_segment_id == "shot.1"
    assert plan_story([denied], ["*"]).beats[0].clip.source_segment_id == "shot.1"
    with pytest.raises(EditPlanningError):
        create_edit_plan(review(denied, f"{kind}.1", False, "discard"))


def test_late_frame_survives_capping_target_and_beats(
    valid_document_data: dict[str, Any],
) -> None:
    doc = _fixture(valid_document_data, [0.3, 0.9])
    doc = review(doc, "scene.0", True, "keep")
    plan = create_edit_plan(
        doc, target_duration_seconds=1.4, maximum_clip_seconds=2, bpm=120
    )
    assert len(plan.clips) == 1
    assert plan.duration_seconds == 1
    clip = plan.clips[0]
    assert (
        clip.source_range.start_fraction
        <= Fraction(465, 100)
        < clip.source_range.end_fraction
        <= 5
    )
    assert add_edit_plan(doc, plan).edit_plans == (plan,)


def test_short_recommendations_do_not_steal_the_duplicate_slot(
    valid_document_data: dict[str, Any],
) -> None:
    data = _fixture(valid_document_data, [0.8, 0.7], duplicate=True).model_dump()
    data["annotations"][1]["value"]["recommended_range"] = _span(0, 300)
    doc = SemanticVideoDocument.model_validate(data)
    assert (
        create_edit_plan(doc, minimum_clip_seconds=1).clips[0].source_segment_id
        == "shot.1"
    )


def test_protected_speech_does_not_consume_unused_budget(
    valid_document_data: dict[str, Any],
) -> None:
    data = _fixture(valid_document_data, [0.8, 0.7]).model_dump(mode="json")
    data["annotations"].append(
        {
            "kind": "speech",
            "id": "line",
            "time_range": _span(0, 5000),
            "value": {"text": "hello", "language": "en"},
            "provenance": [],
            "status": "human_authored",
        }
    )
    doc = SemanticVideoDocument.model_validate(data)
    plan = create_edit_plan(doc, target_duration_seconds=2, protect_speech=True)
    assert plan.clips[0].source_segment_id == "shot.1"
    assert plan.duration_seconds == 2


def test_machine_handles_can_shift_to_the_first_evidence_frame(
    valid_document_data: dict[str, Any],
) -> None:
    data = _fixture(valid_document_data, [0.9]).model_dump(mode="json")
    data["segments"][0]["representative_times"] = [{"value": 0, "rate": 1}]
    editor = data["annotations"][1]
    editor["value"]["recommended_range"] = _span(150, 4700)
    editor.update(
        status="machine_generated",
        provenance=[
            {
                "source": "signal_analysis",
                "generator": {"name": "test", "version": "1"},
                "generated_at": data["generated_at"],
            }
        ],
    )
    doc = SemanticVideoDocument.model_validate(data)
    assert create_edit_plan(doc).clips[0].source_range.start_fraction == 0
    reviewed = review(doc, "editor.0", True, "exact range")
    assert create_edit_plan(reviewed).clips[0].source_range.start_fraction == Fraction(
        15, 100
    )


def test_approved_matching_story_beat_has_priority_across_documents(
    valid_document_data: dict[str, Any],
) -> None:
    first = _fixture(valid_document_data, [0.9])
    other = review(
        first.model_copy(update={"document_id": "another"}), "scene.0", True, "keep"
    )
    assert plan_story([first, other], ["market"]).beats[0].document_id == "another"


def test_crossing_speech_keeps_evidence_and_avoids_partial_words(
    valid_document_data: dict[str, Any],
) -> None:
    data = _fixture(valid_document_data, [0.9]).model_dump(mode="json")
    for i, (start, length) in enumerate([(2600, 1300), (3600, 500), (4100, 900)]):
        data["annotations"].append(
            dict(
                kind="speech",
                id=f"s.{i}",
                time_range=_span(start, length),
                value={"text": "hello", "language": "en"},
                provenance=[],
                status="human_authored",
            )
        )
    doc = SemanticVideoDocument.model_validate(data)
    plan = create_edit_plan(doc, target_duration_seconds=2, protect_speech=True)
    assert plan.clips[0].source_range.start_fraction == Fraction(41, 10)
    assert plan.clips[0].source_range.end_fraction == 5
    with pytest.raises(EditPlanningError, match="safe cut"):
        create_edit_plan(doc, bpm=5)
    with pytest.raises(ValueError, match="bpm"):
        create_edit_plan(doc, bpm=float("nan"))


@pytest.mark.parametrize("forged", [False, True])
def test_stale_and_out_of_bounds_plans_cannot_leave_the_manifest(
    valid_document_data: dict[str, Any], tmp_path: Path, forged: bool
) -> None:
    doc = _fixture(valid_document_data, [0.7])
    cut = create_edit_plan(doc)
    if forged:
        clip = cut.clips[0].model_copy(
            update={"source_range": TimeRange.model_validate(_span(4900, 2000))}
        )
        cut = cut.model_copy(update={"clips": (clip,)})
        expected = "outside"
    else:
        doc = review(add_edit_plan(doc, cut), "scene.0", False, "withdraw shot")
        expected = "rejected"
    out = tmp_path / "preview.mp4"
    with pytest.raises(RenderError, match=expected):
        render_edit_plan(doc, cut, out)
    for exporter in (export_fcpxml, export_otio):
        with pytest.raises(ValueError, match=expected):
            exporter(doc, cut, out)
    beat = Beat(query="*", document_id=doc.document_id, clip=cut.clips[0])
    with pytest.raises(ValueError, match=expected):
        render_story(StoryPlan(beats=(beat,)), [doc], out)
    assert not out.exists()


def test_fcpxml_uses_only_complete_frames_inside_approved_ranges(
    valid_document_data: dict[str, Any], tmp_path: Path
) -> None:
    import xml.etree.ElementTree as ET

    data = _fixture(valid_document_data, [0.4]).model_dump(mode="json")
    data["media"]["streams"][0]["frame_rate"] = {
        "numerator": 30000,
        "denominator": 1001,
    }
    data["annotations"][1]["value"]["recommended_range"] = _span(10, 1970)
    doc = SemanticVideoDocument.model_validate(data)
    output = tmp_path / "cut.fcpxml"
    plan = create_edit_plan(doc)
    export_fcpxml(doc, plan, output)
    clip = next(ET.parse(output).iter("asset-clip"))
    start, length = [
        Fraction(clip.attrib[k].removesuffix("s")) for k in ("start", "duration")
    ]
    assert start == Fraction(1001, 30000)
    assert length == 58 * Fraction(1001, 30000)
    assert start + length <= plan.clips[0].source_range.end_fraction
    tiny = create_edit_plan(doc, maximum_clip_seconds=0.01, minimum_clip_seconds=0.01)
    with pytest.raises(ValueError, match="resolution"):
        export_fcpxml(doc, tiny, output)


def test_otio_roundtrip_retains_exact_ranges_and_rejects_stale_import(
    valid_document_data: dict[str, Any], tmp_path: Path
) -> None:
    ot = pytest.importorskip("opentimelineio")
    doc = _fixture(valid_document_data, [0.8])
    plan = create_edit_plan(doc, target_duration_seconds=1.001)
    file = tmp_path / "cut.otio"
    export_otio(doc, plan, file)
    restored = import_otio(doc, file)
    assert restored.edit_plans[-1].clips[0].source_range == plan.clips[0].source_range
    with pytest.raises(ValueError, match="rejected"):
        import_otio(review(doc, "editor.0", False, "withhold"), file)
    timeline = ot.adapters.read_from_string(
        file.read_text(encoding="utf-8"), adapter_name="otio_json"
    )
    timeline.tracks[0].enabled = False
    file.write_text(
        ot.adapters.write_to_string(timeline, adapter_name="otio_json"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="cuts-only"):
        import_otio(doc, file)


def test_export_cannot_overwrite_the_source(
    valid_document_data: dict[str, Any], tmp_path: Path
) -> None:
    path = tmp_path / "source.mp4"
    path.write_bytes(b"original")
    valid_document_data["media"]["uri"] = str(path)
    doc = _fixture(valid_document_data, [0.8])
    for exporter in (export_fcpxml, export_otio):
        with pytest.raises(ValueError, match="overwrite"):
            exporter(doc, create_edit_plan(doc), path)
    assert path.read_bytes() == b"original"


def test_replanning_skips_an_existing_nonsequential_id(
    valid_document_data: dict[str, Any],
) -> None:
    doc = _fixture(valid_document_data, [0.6])
    first = create_edit_plan(doc).model_copy(update={"id": "edit.plan.0002"})
    updated = add_edit_plan(doc, first)
    assert create_edit_plan(updated).id == "edit.plan.0003"


def test_auto_encoder_retries_only_missing_x264(
    valid_document_data: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"input")
    valid_document_data["media"]["uri"] = str(source)
    doc = _fixture(valid_document_data, [0.8])
    plan = create_edit_plan(doc)
    out = tmp_path / "final.mp4"
    attempted: list[str] = []

    def capture(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        assert cmd.index("-protocol_whitelist") < cmd.index("-i")
        codec = cmd[cmd.index("-c:v") + 1]
        attempted.append(codec)
        if codec == "libx264":
            return SimpleNamespace(returncode=1, stderr="Unknown encoder 'libx264'")
        assert "-crf" not in cmd and "-preset" not in cmd
        Path(cmd[-1]).write_bytes(b"output")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr("semanticvideo.editing.renderer.subprocess.run", capture)
    render_edit_plan(doc, plan, out)
    assert attempted == ["libx264", "libopenh264"]
    assert out.read_bytes() == b"output"
    with pytest.raises(RenderError, match="Unknown encoder"):
        render_edit_plan(doc, plan, out, overwrite=True, encoder="libx264")
    with pytest.raises(ValueError, match="unsupported"):
        render_edit_plan(doc, plan, out, overwrite=True, encoder="other")
    assert attempted == ["libx264", "libopenh264", "libx264"]
    assert not list(tmp_path.glob(".final.*"))


@pytest.mark.integration
def test_local_render_uses_bounded_plan_on_an_actual_video(
    valid_document_data: dict[str, Any], tmp_path: Path
) -> None:
    import shutil
    import subprocess

    from semanticvideo.media import inspect_media

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("requires FFmpeg and ffprobe")
    source = tmp_path / "recording.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=192x108:rate=25",
            "-t",
            "5",
            "-c:v",
            "mpeg4",
            str(source),
        ],
        check=True,
    )
    valid_document_data["media"]["uri"] = str(source)
    doc = _fixture(valid_document_data, [0.9])
    output = tmp_path / "reviewed.mp4"
    plan = create_edit_plan(doc, target_duration_seconds=1)
    render_edit_plan(doc, plan, output)
    assert inspect_media(output).duration.seconds == pytest.approx(1, abs=0.04)
    story_out = tmp_path / "story.mp4"
    render_story(plan_story([doc], ["*"], 1), [doc], story_out)
    assert inspect_media(story_out).duration.seconds == pytest.approx(1, abs=0.1)
