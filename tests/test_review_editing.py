"""Rough cuts must respect user review and stay inside their evidence windows."""

from collections.abc import Iterable
from fractions import Fraction
from typing import Any

import pytest

from semanticvideo.editing import add_edit_plan, create_edit_plan
from semanticvideo.editing.story import plan_story
from semanticvideo.errors import EditPlanningError
from semanticvideo.lifecycle import review
from semanticvideo.schema import SemanticVideoDocument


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
