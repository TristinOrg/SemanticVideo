"""Automatic edit-planning tests."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from semanticvideo.editing import add_edit_plan, create_edit_plan
from semanticvideo.errors import EditPlanningError
from semanticvideo.schema import SemanticVideoDocument


def _document() -> SemanticVideoDocument:
    generated = datetime.now(UTC).isoformat()
    segments = []
    annotations = []
    scores = ((0.2, 0.3, "duplicate.a"), (0.9, 0.8, "duplicate.a"), (0.7, 0.6, None))
    for index, (interest, quality, duplicate) in enumerate(scores, start=1):
        start = (index - 1) * 4
        annotation_id = f"annotation.editorial.{index}"
        segments.append(
            {
                "id": f"shot.{index}",
                "kind": "shot",
                "label": f"Shot {index}",
                "time_range": {
                    "start": {"value": start, "rate": 1},
                    "duration": {"value": 4, "rate": 1},
                },
                "annotation_ids": [annotation_id],
            }
        )
        annotations.append(
            {
                "id": annotation_id,
                "kind": "editorial",
                "time_range": segments[-1]["time_range"],
                "status": "human_authored",
                "provenance": [],
                "value": {
                    "interest_score": interest,
                    "quality_score": quality,
                    "usable": True,
                    "duplicate_group": duplicate,
                },
            }
        )
    return SemanticVideoDocument.model_validate(
        {
            "document_id": "document.test",
            "generated_at": generated,
            "media": {
                "id": "asset.test",
                "uri": str(Path("clip.mp4")),
                "duration": {"value": 12, "rate": 1},
                "streams": [
                    {
                        "kind": "video",
                        "id": "stream.video.0",
                        "index": 0,
                        "codec": "h264",
                        "width": 1920,
                        "height": 1080,
                    }
                ],
            },
            "segments": segments,
            "annotations": annotations,
        }
    )


def test_planner_deduplicates_and_restores_source_order() -> None:
    plan = create_edit_plan(_document())

    assert [clip.source_segment_id for clip in plan.clips] == ["shot.2", "shot.3"]
    assert plan.duration_seconds == 8
    assert "interest=" in (plan.clips[0].reason or "")


def test_planner_fits_target_and_can_keep_ranked_order() -> None:
    plan = create_edit_plan(
        _document(), target_duration_seconds=5, preserve_source_order=False
    )

    assert [clip.source_segment_id for clip in plan.clips] == ["shot.2", "shot.3"]
    assert [clip.source_range.duration.seconds for clip in plan.clips] == [4, 1]
    assert plan.duration_seconds == 5
    assert "trimmed" in (plan.clips[-1].reason or "")


def test_planner_caps_long_clips_for_pacing() -> None:
    plan = create_edit_plan(
        _document(),
        target_duration_seconds=6,
        maximum_clip_seconds=3,
        preserve_source_order=False,
    )

    assert [clip.source_segment_id for clip in plan.clips] == ["shot.2", "shot.3"]
    assert [clip.source_range.duration.seconds for clip in plan.clips] == [3, 3]
    assert all("capped for pacing" in (clip.reason or "") for clip in plan.clips)


def test_planner_rejects_invalid_constraints_and_empty_candidates() -> None:
    with pytest.raises(ValueError, match="target duration"):
        create_edit_plan(_document(), target_duration_seconds=0)
    with pytest.raises(ValueError, match="minimum clip"):
        create_edit_plan(_document(), minimum_clip_seconds=0)
    with pytest.raises(ValueError, match="maximum clip duration must"):
        create_edit_plan(_document(), maximum_clip_seconds=0)
    with pytest.raises(ValueError, match="shorter than the minimum"):
        create_edit_plan(_document(), minimum_clip_seconds=1, maximum_clip_seconds=0.5)
    with pytest.raises(EditPlanningError, match="no usable"):
        empty = _document().model_copy(update={"segments": ()})
        create_edit_plan(empty)
    with pytest.raises(EditPlanningError, match="removed every"):
        create_edit_plan(
            _document(), target_duration_seconds=0.25, minimum_clip_seconds=0.5
        )


def test_add_edit_plan_revalidates_manifest() -> None:
    document = _document()
    updated = add_edit_plan(document, create_edit_plan(document))

    assert len(document.edit_plans) == 0
    assert len(updated.edit_plans) == 1


def test_story() -> None:
    from semanticvideo.editing.story import plan_story

    doc = _document()
    plan = plan_story([doc], ["*", "*"], 3)
    assert [b.clip.source_segment_id for b in plan.beats] == ["shot.2", "shot.3"]
    with pytest.raises(ValueError):
        plan_story([doc], ["absent"])


def test_otio(tmp_path: Path) -> None:
    pytest.importorskip("opentimelineio")
    from semanticvideo.cli.main import main

    doc = _document()
    plan = create_edit_plan(doc, maximum_clip_seconds=2.5)
    manifest = tmp_path / "doc.json"
    manifest.write_bytes(add_edit_plan(doc, plan).model_dump_json().encode())
    args = ["timeline", str(manifest), str(tmp_path / "cut.otio")]
    assert main(args) == 0
    assert main([*args, "--import-otio"]) == 0
    restored = SemanticVideoDocument.model_validate_json(manifest.read_bytes())
    assert (
        len(restored.edit_plans) == 2 and restored.edit_plans[-1].duration_seconds == 5
    )


def test_fcpxml(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET

    from semanticvideo.editing.interchange import export_fcpxml

    data = _document().model_dump()
    data["media"]["streams"][0]["frame_rate"] = {"numerator": 25}
    doc = SemanticVideoDocument.model_validate(data)
    out = tmp_path / "cut.fcpxml"
    export_fcpxml(doc, create_edit_plan(doc), out)
    assert [e.attrib["offset"] for e in ET.parse(out).iter("asset-clip")] == [
        "0s",
        "4s",
    ]


def test_pace() -> None:
    data = _document().model_dump(mode="json")
    data["annotations"].append(
        {
            "id": "speech",
            "kind": "speech",
            "status": "human_authored",
            "provenance": [],
            "value": {"text": "hello", "language": "en"},
            "time_range": {
                "start": {"value": 6, "rate": 1},
                "duration": {"value": 2, "rate": 1},
            },
        }
    )
    plan = create_edit_plan(
        SemanticVideoDocument.model_validate(data),
        bpm=120,
        maximum_clip_seconds=3.8,
        protect_speech=True,
    )
    assert [c.source_range.duration.seconds for c in plan.clips] == [2, 3.5]


def test_detect_pulse() -> None:
    from semanticvideo.analysis.rhythm import tempo

    assert tempo([float(i % 50 == 0) for i in range(800)]) == 120
    with pytest.raises(ValueError):
        tempo([0.0] * 800)
    with pytest.raises(ValueError):
        tempo([1.0])


def test_automatic_story() -> None:
    from semanticvideo.editing.story import plan_story

    first = _document()
    other = first.model_copy(update={"document_id": "other"})
    result = plan_story([first, other], [])
    assert result.beats[0].role == "opening"
    assert result.beats[-1].role == "closing"
    assert result.beats[0].document_id != result.beats[1].document_id
