"""Exchange a single ordered cuts-only track with external editors."""

from datetime import UTC, datetime
from fractions import Fraction
from importlib import import_module
from pathlib import Path
from typing import Any

from semanticvideo.analysis.incremental import exact
from semanticvideo.editing.planner import add_edit_plan
from semanticvideo.schema import (
    EditClip,
    EditPlan,
    RationalTime,
    SemanticVideoDocument,
    TimeRange,
)
from semanticvideo.storage import atomic_text


def _otio() -> Any:
    try:
        return import_module("opentimelineio")
    except ImportError as exc:
        raise ValueError("install semanticvideo[interchange]") from exc


def export_otio(doc: SemanticVideoDocument, plan: EditPlan, output: Path) -> None:
    ot = _otio()
    timeline = ot.schema.Timeline(name=plan.name)
    track = ot.schema.Track(name="V1", kind=ot.schema.TrackKind.Video)

    def rt(t: RationalTime) -> Any:
        return ot.opentime.RationalTime(t.value, t.rate)

    for item in plan.clips:
        span = item.source_range
        ref = ot.schema.ExternalReference(
            target_url=Path(doc.media.uri).resolve().as_uri()
        )
        clip = ot.schema.Clip(
            name=item.label or item.id,
            media_reference=ref,
            source_range=ot.opentime.TimeRange(rt(span.start), rt(span.duration)),
        )
        clip.metadata["semanticvideo"] = {
            "segment": item.source_segment_id,
            "document": doc.document_id,
        }
        track.append(clip)
    timeline.tracks.append(track)
    atomic_text(output, ot.adapters.write_to_string(timeline, adapter_name="otio_json"))


def import_otio(doc: SemanticVideoDocument, path: Path) -> SemanticVideoDocument:
    ot = _otio()
    timeline = ot.adapters.read_from_string(
        path.read_text(encoding="utf-8"), adapter_name="otio_json"
    )
    if len(timeline.tracks) != 1:
        raise ValueError("expected one cuts-only track")
    clips = []

    def tick(t: Any) -> RationalTime:
        return exact(Fraction(str(t.value)) / Fraction(str(t.rate)))

    for index, item in enumerate(timeline.tracks[0]):
        if (
            not isinstance(item, ot.schema.Clip)
            or item.effects
            or not item.source_range
        ):
            raise ValueError("expected simple cuts with source ranges")
        info = item.metadata.get("semanticvideo", {})
        if (
            info.get("document") != doc.document_id
            or not info.get("segment")
            or getattr(item.media_reference, "target_url", None)
            != Path(doc.media.uri).resolve().as_uri()
        ):
            raise ValueError("unmatched source or segment metadata")
        clips.append(
            EditClip(
                id=f"import.{index}",
                order=index,
                label=item.name,
                source_segment_id=info["segment"],
                source_range=TimeRange(
                    start=tick(item.source_range.start_time),
                    duration=tick(item.source_range.duration),
                ),
            )
        )
    return add_edit_plan(
        doc,
        EditPlan(
            id=f"edit.plan.{len(doc.edit_plans) + 1:04d}",
            name=timeline.name or "Imported",
            strategy="otio",
            generated_at=datetime.now(UTC),
            clips=tuple(clips),
        ),
    )
