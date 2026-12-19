"""Exchange a single ordered cuts-only track with external editors."""

from datetime import UTC, datetime
from fractions import Fraction
from importlib import import_module
from math import ceil, floor
from pathlib import Path
from typing import Any

from semanticvideo.analysis.incremental import exact
from semanticvideo.editing.planner import (
    add_edit_plan,
    next_plan_id,
    validate_selection,
)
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
    validate_selection(doc, plan.clips, output)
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
    if (
        not isinstance(timeline, ot.schema.Timeline)
        or len(timeline.tracks) != 1
        or not isinstance(timeline.tracks[0], ot.schema.Track)
        or timeline.tracks[0].kind != ot.schema.TrackKind.Video
        or any(
            not stack.enabled or stack.effects or stack.source_range
            for stack in (timeline.tracks, timeline.tracks[0])
        )
    ):
        raise ValueError("expected one cuts-only track")
    clips = []

    def tick(t: Any) -> RationalTime:
        return exact(Fraction(str(t.value)) / Fraction(str(t.rate)))

    for index, item in enumerate(timeline.tracks[0]):
        if (
            not isinstance(item, ot.schema.Clip)
            or not item.enabled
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
    validate_selection(doc, clips)
    return add_edit_plan(
        doc,
        EditPlan(
            id=next_plan_id(doc),
            name=timeline.name or "Imported",
            strategy="otio",
            generated_at=datetime.now(UTC),
            clips=tuple(clips),
        ),
    )


def export_fcpxml(doc: SemanticVideoDocument, plan: EditPlan, output: Path) -> None:
    """Export frame-aligned Final Cut Pro XML on a constant-rate timeline."""
    import xml.etree.ElementTree as ET

    from semanticvideo.schema import AudioStream, VideoStream

    validate_selection(doc, plan.clips, output)
    video = next((s for s in doc.media.streams if isinstance(s, VideoStream)), None)
    if not video or not video.frame_rate or video.variable_frame_rate:
        raise ValueError("FCPXML requires a known constant frame rate")
    rate = video.frame_rate.fraction

    def stamp(frames: int) -> str:
        return f"{frames / rate}s"

    root = ET.Element("fcpxml", version="1.10")
    res = ET.SubElement(root, "resources")
    ET.SubElement(
        res,
        "format",
        id="r1",
        frameDuration=stamp(1),
        width=str(video.width),
        height=str(video.height),
    )
    asset = ET.SubElement(
        res,
        "asset",
        id="r2",
        format="r1",
        name=Path(doc.media.uri).name,
        start="0s",
        duration=stamp(floor(doc.media.duration.fraction * rate)),
        hasVideo="1",
        hasAudio=str(int(any(isinstance(s, AudioStream) for s in doc.media.streams))),
    )
    ET.SubElement(
        asset,
        "media-rep",
        kind="original-media",
        src=Path(doc.media.uri).resolve().as_uri(),
    )
    event = ET.SubElement(ET.SubElement(root, "library"), "event", name="SemanticVideo")
    project = ET.SubElement(event, "project", name=plan.name)
    sequence = ET.SubElement(
        project, "sequence", format="r1", tcStart="0s", tcFormat="NDF"
    )
    spine = ET.SubElement(sequence, "spine")
    offset = 0
    for clip in plan.clips:
        # Round inward. A rounded-out boundary can include a rejected frame.
        start = ceil(clip.source_range.start_fraction * rate)
        duration = floor(clip.source_range.end_fraction * rate) - start
        if duration <= 0:
            raise ValueError("clip below frame resolution")
        ET.SubElement(
            spine,
            "asset-clip",
            ref="r2",
            name=clip.label or clip.id,
            offset=stamp(offset),
            start=stamp(start),
            duration=stamp(duration),
        )
        offset += duration
    sequence.set("duration", stamp(offset))
    atomic_text(
        output,
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n'
        + ET.tostring(root, encoding="unicode"),
    )
