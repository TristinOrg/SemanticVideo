"""Shot observations and similarity relations."""

from __future__ import annotations

from dataclasses import dataclass

from semanticvideo.analysis.signals import (
    FrameSignals,
    hash_similarity,
)
from semanticvideo.analysis.types import ShotDescription
from semanticvideo.schema import (
    RationalTime,
    SegmentRelation,
    SegmentRelationType,
    TimeRange,
)


@dataclass(frozen=True)
class _ShotObservation:
    index: int
    time_range: TimeRange
    representative_times: tuple[RationalTime, ...]
    description: ShotDescription
    frame_signals: FrameSignals

    @property
    def shot_id(self) -> str:
        return f"shot.{self.index:04d}"


def _infer_relations(
    observations: list[_ShotObservation],
) -> tuple[SegmentRelation, ...]:
    relations: list[SegmentRelation] = []
    relation_index = 1

    # A duplicate differs by at most two bits. At least one of three
    # disjoint bands must therefore match, even at the threshold.
    def bands(value: int) -> tuple[int, ...]:
        return value >> 42, (value >> 21) & 0x1FFFFF, value & 0x1FFFFF

    buckets: dict[tuple[int, int], set[int]] = {}
    for index, obs in enumerate(observations):
        for key in enumerate(bands(obs.frame_signals.average_hash)):
            buckets.setdefault(key, set()).add(index)
    for left_index, left in enumerate(observations):
        candidates = set(range(left_index + 1, min(len(observations), left_index + 2)))
        for key in enumerate(bands(left.frame_signals.average_hash)):
            buckets[key].discard(left_index)
            candidates.update(buckets[key])
        for j in sorted(candidates):
            right = observations[j]
            semantic = _semantic_similarity(left.description, right.description)
            visual = hash_similarity(
                left.frame_signals.average_hash, right.frame_signals.average_hash
            )
            if right.index == left.index + 1 and semantic >= 0.35:
                relations.append(
                    SegmentRelation(
                        id=f"relation.{relation_index:04d}",
                        type=SegmentRelationType.SAME_SCENE,
                        source_segment_id=left.shot_id,
                        target_segment_id=right.shot_id,
                        confidence=semantic,
                        reasons=("overlapping structured visual semantics",),
                    )
                )
                relation_index += 1
            if semantic >= 0.6 and visual >= 0.96:
                relations.append(
                    SegmentRelation(
                        id=f"relation.{relation_index:04d}",
                        type=SegmentRelationType.DUPLICATE,
                        source_segment_id=left.shot_id,
                        target_segment_id=right.shot_id,
                        confidence=(semantic + visual) / 2,
                        reasons=(
                            "high representative-frame similarity",
                            "high structured-semantic overlap",
                        ),
                    )
                )
                relation_index += 1
    return tuple(relations)


def _duplicate_groups(relations: tuple[SegmentRelation, ...]) -> dict[str, str]:
    parents: dict[str, str] = {}

    def find(item: str) -> str:
        parents.setdefault(item, item)
        while parents[item] != item:
            parents[item] = parents[parents[item]]
            item = parents[item]
        return item

    for relation in relations:
        if relation.type is not SegmentRelationType.DUPLICATE:
            continue
        left = find(relation.source_segment_id)
        right = find(relation.target_segment_id)
        parents[right] = left
    roots = sorted({find(item) for item in parents})
    root_names = {root: f"duplicate.{index:04d}" for index, root in enumerate(roots, 1)}
    return {item: root_names[find(item)] for item in parents}


def _semantic_similarity(left: ShotDescription, right: ShotDescription) -> float:
    left_values = _semantic_values(left)
    right_values = _semantic_values(right)
    if not left_values and not right_values:
        return 0.0
    return len(left_values & right_values) / len(left_values | right_values)


def _semantic_values(description: ShotDescription) -> set[str]:
    values = (
        *description.environment,
        *description.subjects,
        *description.actions,
        *description.objects,
    )
    return {value.casefold() for value in values}
