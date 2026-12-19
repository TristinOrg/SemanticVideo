"""Timed signal events without guessing object identity or intent."""

from semanticvideo.analysis.incremental import exact
from semanticvideo.analysis.signals import hash_similarity
from semanticvideo.schema import RationalTime, SemanticMoment, TimeRange


def visual_changes(
    shot: str, times: tuple[RationalTime, ...], hashes: tuple[int, ...]
) -> tuple[SemanticMoment, ...]:
    events = []
    for i in range(1, len(hashes)):
        if hash_similarity(hashes[i - 1], hashes[i]) < 0.62:
            events.append(
                SemanticMoment(
                    id=f"change.{shot}.{i}",
                    parent_segment_id=shot,
                    summary="Large visual change between sampled frames",
                    time_range=TimeRange(
                        start=times[i - 1],
                        duration=exact(times[i].fraction - times[i - 1].fraction),
                    ),
                )
            )
    return tuple(events)
