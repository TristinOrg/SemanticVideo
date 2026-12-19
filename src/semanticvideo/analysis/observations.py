"""Evidence-linked concept mentions and coverage for interval analysis."""

from semanticvideo.analysis.types import ShotDescription
from semanticvideo.schema import (
    Annotation,
    AnnotationStatus,
    CapabilityReport,
    CapabilityStatus,
    ClaimNature,
    EditorialAnnotation,
    Entity,
    EntityType,
    RationalTime,
    SceneAnnotation,
    Segment,
    SemanticMoment,
    SubjectAnnotation,
    SubjectInfo,
    TimeRange,
)


def enrich(
    annotations: list[Annotation],
    segments: list[Segment],
    descriptions: list[ShotDescription] | None = None,
) -> tuple[
    tuple[Entity, ...], tuple[SemanticMoment, ...], tuple[CapabilityReport, ...]
]:
    concepts: dict[str, Entity] = {}
    by_id = {a.id: a for a in annotations}
    fields = (
        "environment",
        "subjects",
        "actions",
        "objects",
        "visible_text",
        "location_hint",
        "shot_type",
        "camera_movement",
        "editorial_role",
    )
    covered: dict[str, list[TimeRange]] = {k: [] for k in fields}
    attempted = dict.fromkeys(fields, 0)
    errors = dict.fromkeys(fields, 0)
    candidates: list[tuple[float, int, SemanticMoment]] = []
    for index, segment in enumerate(segments):
        scene = by_id[segment.annotation_ids[0]]
        editorial = by_id[segment.annotation_ids[1]]
        assert isinstance(scene, SceneAnnotation) and isinstance(
            editorial, EditorialAnnotation
        )
        v = scene.value
        desc = descriptions[index] if descriptions else None
        for field in fields:
            if desc and field in desc._invalid_fields:
                errors[field] += 1
            if getattr(v, field) or (desc and field in desc.model_fields_set):
                attempted[field] += 1
            if getattr(v, field):
                covered[field].append(
                    TimeRange(
                        start=segment.representative_times[0],
                        duration=RationalTime(value=1, rate=1000000),
                    )
                )
        ids: list[str] = []
        for label in dict.fromkeys((*v.subjects, *v.objects)):
            key = label.strip().casefold()
            if not key:
                continue
            if key not in concepts:
                concepts[key] = Entity(
                    id=f"concept.{len(concepts) + 1:04d}",
                    label=label,
                    type=(
                        EntityType.PERSON
                        if label.endswith(
                            ("行人", "男人", "女人", "男孩", "女孩", "person")
                        )
                        else EntityType.VEHICLE
                        if label.endswith(("车", "飞机", "car", "bus", "bicycle"))
                        else EntityType.OBJECT
                    ),
                    notes="Label cluster only. Physical identity unverified.",
                )
            entity = concepts[key]
            mid = f"mention.{index + 1:04d}.{len(ids) + 1:02d}"
            annotations.append(
                SubjectAnnotation(
                    id=mid,
                    time_range=scene.time_range,
                    status=AnnotationStatus.MACHINE_GENERATED,
                    claim_nature=ClaimNature.INFERENCE,
                    provenance=scene.provenance,
                    evidence=scene.evidence,
                    value=SubjectInfo(
                        label=label,
                        entity_id=entity.id,
                        type="subject" if label in v.subjects else "object",
                    ),
                )
            )
            ids.append(mid)
        segments[index] = segment.model_copy(
            update={"annotation_ids": (*segment.annotation_ids, *ids)}
        )
        signals = editorial.value
        if signals.usable and v.summary:
            candidates.append(
                (
                    signals.interest_score or 0,
                    index,
                    SemanticMoment(
                        id=f"highlight.{index + 1:04d}",
                        summary=v.summary,
                        subjects=v.subjects,
                        actions=v.actions,
                        objects=v.objects,
                        visible_text=v.visible_text,
                        parent_segment_id=segment.id,
                        annotation_ids=(scene.id, editorial.id),
                        time_range=scene.time_range,
                    ),
                )
            )
    highlights = []
    selected: set[int] = set()
    seen = set()
    for _, idx, moment in sorted(candidates, reverse=True):
        if moment.summary in seen or any(abs(idx - i) < 2 for i in selected):
            continue
        highlights.append(moment)
        selected.add(idx)
        seen.add(moment.summary)
        if len(highlights) >= min(10, (len(segments) + 4) // 5):
            break
    reports = [
        CapabilityReport(
            name="scene." + k,
            status=CapabilityStatus.PARTIAL
            if attempted[k]
            else (CapabilityStatus.FAILED if errors[k] else CapabilityStatus.OMITTED),
            analyzed_fields=(k,) if attempted[k] else (),
            covered_ranges=tuple(spans),
            message=(
                f"{len(spans)}/{len(segments)} observed. "
                f"{attempted[k] - len(spans)} empty. {errors[k]} malformed. "
                "Empty is unknown."
            ),
        )
        for k, spans in covered.items()
    ]
    reports.append(
        CapabilityReport(
            name="quality",
            status=CapabilityStatus.COMPLETE,
            analyzed_fields=("sharpness", "exposure_quality", "usable"),
            covered_ranges=tuple(s.time_range for s in segments),
        )
    )
    return tuple(concepts.values()), tuple(highlights), tuple(reports)
