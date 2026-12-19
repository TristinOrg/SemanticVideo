"""Automatic, explainable rough-cut planning from structured editing signals."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from fractions import Fraction
from math import isfinite
from pathlib import Path

from semanticvideo.errors import EditPlanningError
from semanticvideo.schema import (
    EditClip,
    EditorialAnnotation,
    EditPlan,
    RationalTime,
    SceneAnnotation,
    Segment,
    SemanticVideoDocument,
    TimeRange,
)


@dataclass(frozen=True)
class _Candidate:
    segment: Segment
    source_range: TimeRange
    score: float
    duplicate_group: str | None
    reason: str
    anchor: Fraction | None
    approved: bool


def create_edit_plan(
    document: SemanticVideoDocument,
    *,
    target_duration_seconds: float | None = None,
    minimum_clip_seconds: float = 0.5,
    maximum_clip_seconds: float | None = None,
    preserve_source_order: bool = True,
    bpm: float | None = None,
    protect_speech: bool = False,
    name: str = "Automatic rough cut",
) -> EditPlan:
    """Rank eligible shots after applying scene and editorial review.

    Rejection on either linked record vetoes a shot. Explicitly approved shots
    rank above unreviewed ones but must still satisfy usability and pacing.
    The target is an upper bound, even if a protected utterance removes a clip.
    """

    if target_duration_seconds is not None and (
        not isfinite(target_duration_seconds) or target_duration_seconds <= 0
    ):
        raise ValueError("target duration must be greater than zero")
    if not isfinite(minimum_clip_seconds) or minimum_clip_seconds <= 0:
        raise ValueError("minimum clip duration must be greater than zero")
    if maximum_clip_seconds is not None and (
        not isfinite(maximum_clip_seconds) or maximum_clip_seconds <= 0
    ):
        raise ValueError("maximum clip duration must be greater than zero")
    if maximum_clip_seconds is not None and maximum_clip_seconds < minimum_clip_seconds:
        raise ValueError("maximum clip duration cannot be shorter than the minimum")

    if bpm is not None and (not isfinite(bpm) or bpm <= 0):
        raise ValueError("bpm must be positive")
    candidates = _candidates(document)
    if not candidates:
        raise EditPlanningError("manifest contains no usable shot candidates")

    minimum = Fraction(str(minimum_clip_seconds))
    maximum = Fraction(str(maximum_clip_seconds)) if maximum_clip_seconds else None
    remaining = (
        Fraction(str(target_duration_seconds)) if target_duration_seconds else None
    )
    beat = Fraction(60) / Fraction(str(bpm)) if bpm else None
    speech = _speech_ranges(document) if protect_speech else []
    selected: list[_Candidate] = []
    groups: set[str] = set()
    for item in sorted(
        candidates, key=lambda c: (not c.approved, -c.score, c.segment.id)
    ):
        if remaining is not None and remaining < minimum:
            break
        if item.duplicate_group in groups:
            continue
        length = item.source_range.duration_fraction
        reason = item.reason
        if maximum is not None and length > maximum:
            length = maximum
            reason += "; capped for pacing"
        if remaining is not None and length > remaining:
            length = remaining
            reason += "; trimmed to target duration"
        if beat or protect_speech:
            reason += "; paced"
        span = _place(item, length, minimum, beat, speech)
        if span is None:
            continue
        # Charge only usable footage. Another take can replace a blocked duplicate.
        selected.append(replace(item, source_range=span, reason=reason))
        if item.duplicate_group is not None:
            groups.add(item.duplicate_group)
        if remaining is not None:
            remaining -= span.duration_fraction
    if not selected:
        if beat or protect_speech:
            raise EditPlanningError("no safe cut satisfies pacing constraints")
        raise EditPlanningError("duration constraints removed every candidate")
    if preserve_source_order:
        selected.sort(key=lambda item: item.source_range.start_fraction)
    clips = tuple(
        EditClip(
            id=f"edit.clip.{index + 1:04d}",
            source_segment_id=item.segment.id,
            source_range=item.source_range,
            order=index,
            label=item.segment.label,
            reason=item.reason,
        )
        for index, item in enumerate(selected)
    )
    target = (
        _time(Fraction(str(target_duration_seconds)))
        if target_duration_seconds is not None
        else None
    )
    return EditPlan(
        id=next_plan_id(document),
        name=name,
        generated_at=datetime.now(UTC),
        strategy="rank-usable-deduplicate",
        target_duration=target,
        clips=clips,
        parameters={
            "minimum_clip_seconds": minimum_clip_seconds,
            "maximum_clip_seconds": maximum_clip_seconds,
            "bpm": bpm,
            "protect_speech": protect_speech,
            "preserve_source_order": preserve_source_order,
            "approved_segments": [
                item.segment.id for item in selected if item.approved
            ],
        },
    )


def add_edit_plan(
    document: SemanticVideoDocument, plan: EditPlan
) -> SemanticVideoDocument:
    """Return a revalidated manifest containing the additional plan."""

    data = document.model_dump()
    data["edit_plans"] = [
        *(item.model_dump() for item in document.edit_plans),
        plan.model_dump(),
    ]
    return SemanticVideoDocument.model_validate(data)


def _reviewed_shots(
    document: SemanticVideoDocument,
) -> dict[str, tuple[SceneAnnotation | EditorialAnnotation, ...]]:
    annotations = {
        a.id: a
        for a in document.annotations
        if isinstance(a, (SceneAnnotation, EditorialAnnotation))
    }
    return {
        segment.id: tuple(
            annotations[k] for k in segment.annotation_ids if k in annotations
        )
        for segment in document.segments
    }


def next_plan_id(doc: SemanticVideoDocument) -> str:
    """Skip IDs already taken by imported, deleted or reordered plans."""
    ids = {item.id for item in doc.edit_plans}
    counter = len(ids) + 1
    while f"edit.plan.{counter:04d}" in ids:
        counter += 1
    return f"edit.plan.{counter:04d}"


def validate_selection(
    doc: SemanticVideoDocument, clips: Iterable[EditClip], output: Path | None = None
) -> None:
    """Guard detached plans and plans made before a later review decision."""
    if output is not None and output.resolve() == Path(doc.media.uri).resolve():
        raise ValueError("timeline cannot overwrite source media")
    linked = _reviewed_shots(doc)
    segments = {s.id: s for s in doc.segments}
    for clip in clips:
        key = clip.source_segment_id
        segment = segments.get(key)
        if not segment or not (
            segment.time_range.start_fraction <= clip.source_range.start_fraction
            and clip.source_range.end_fraction <= segment.time_range.end_fraction
        ):
            raise ValueError(f"clip {clip.id} outside source segment {key}")
        if any(a.status == "rejected" for a in linked[key]):
            raise ValueError(f"shot {key} was rejected, regenerate the edit plan")


def _candidates(document: SemanticVideoDocument) -> list[_Candidate]:
    linked = _reviewed_shots(document)
    candidates: list[_Candidate] = []
    for segment in document.segments:
        if segment.kind != "shot":
            continue
        records = linked[segment.id]
        if any(a.status == "rejected" for a in records):
            continue
        approved = any(a.status == "human_reviewed" for a in records)
        editorial = max(
            (a for a in records if isinstance(a, EditorialAnnotation)),
            key=lambda a: a.status == "human_reviewed",
            default=None,
        )
        if editorial is not None and editorial.value.usable is False:
            continue
        span = segment.time_range
        anchors = [t.fraction for t in segment.representative_times]
        if editorial and (recommended := editorial.value.recommended_range):
            lo = max(span.start_fraction, recommended.start_fraction)
            hi = min(span.end_fraction, recommended.end_fraction)
            if hi <= lo:
                continue
            inside = [t for t in anchors if lo <= t < hi]
            if not inside and anchors and editorial.status == "machine_generated":
                # A machine-generated handle can trim away the only sampled frame.
                # Shift this recommendation within the shot. Manual ranges are fixed.
                length = hi - lo
                lo = _center(span, length, anchors[len(anchors) // 2])
                hi = lo + length
                inside = [t for t in anchors if lo <= t < hi]
            anchors = inside
            span = _range(lo, hi)
        anchor = anchors[len(anchors) // 2] if anchors else None
        interest = (
            editorial.value.interest_score
            if editorial is not None and editorial.value.interest_score is not None
            else 0.5
        )
        quality = (
            editorial.value.quality_score
            if editorial is not None and editorial.value.quality_score is not None
            else 0.5
        )
        score = 0.65 * interest + 0.35 * quality
        duplicate_group = (
            editorial.value.duplicate_group if editorial is not None else None
        )
        candidates.append(
            _Candidate(
                segment=segment,
                source_range=span,
                anchor=anchor,
                approved=approved,
                score=score,
                duplicate_group=duplicate_group,
                reason=(
                    f"interest={interest:.3f}; quality={quality:.3f}"
                    + ("; human approved" if approved else "")
                ),
            )
        )
    return candidates


def _time(value: Fraction) -> RationalTime:
    return RationalTime(value=value.numerator, rate=value.denominator)


def _range(start: Fraction, end: Fraction) -> TimeRange:
    return TimeRange(start=_time(start), duration=_time(end - start))


def _center(span: TimeRange, length: Fraction, anchor: Fraction | None) -> Fraction:
    if anchor is None:
        return span.start_fraction
    preferred = anchor - length / 2
    return max(span.start_fraction, min(preferred, span.end_fraction - length))


def _speech_ranges(doc: SemanticVideoDocument) -> list[tuple[Fraction, Fraction]]:
    """Merge overlap but keep adjoining utterances as legal cut points."""
    merged: list[tuple[Fraction, Fraction]] = []
    for start, end in sorted(
        (a.time_range.start_fraction, a.time_range.end_fraction)
        for a in doc.annotations
        if a.kind == "speech" and a.status != "rejected"
    ):
        if merged and start < merged[-1][1]:
            left, right = merged.pop()
            merged.append((left, max(right, end)))
        else:
            merged.append((start, end))
    return merged


def _place(
    item: _Candidate,
    length: Fraction,
    minimum: Fraction,
    beat: Fraction | None,
    speech: list[tuple[Fraction, Fraction]],
) -> TimeRange | None:
    """Try the evidence-centered window and safe cuts around nearby utterances."""
    if beat:
        length = (length // beat) * beat
    if length < minimum:
        return None
    span = item.source_range
    preferred = _center(span, length, item.anchor)
    left = span.start_fraction
    right = span.end_fraction
    first = bisect_right(speech, left, key=lambda pair: pair[1])
    last = bisect_left(speech, right, key=lambda pair: pair[0])
    if first == last:
        return _range(preferred, preferred + length)
    starts = {left, preferred}
    for a, b in speech[first:last]:
        starts.update((a, b, a - length, b - length))
    best: tuple[bool, Fraction, Fraction, Fraction] | None = None
    for start in sorted(starts):
        if not left <= start <= right - minimum:
            continue
        i = bisect_left(speech, start, key=lambda pair: pair[0])
        if i and speech[i - 1][1] > start:
            continue
        end = min(start + length, right)
        while end - start >= minimum:
            if beat:
                end = start + ((end - start) // beat) * beat
            i = bisect_left(speech, end, key=lambda pair: pair[0])
            if i and speech[i - 1][1] > end:
                end = speech[i - 1][0]
                continue
            if end - start >= minimum:
                if item.anchor is None:
                    return _range(start, end)
                witnessed = start <= item.anchor < end
                rank = (witnessed, end - start, -abs(start - preferred), -start)
                if best is None or rank > best:
                    best = rank
            break
    if not best:
        return None
    start = -best[-1]
    return _range(start, start + best[1])
