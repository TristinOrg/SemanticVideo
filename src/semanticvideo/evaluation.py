"""Evaluate ranked retrieval against time-aligned human judgments."""

import json
from pathlib import Path

from pydantic import Field

from semanticvideo.retrieval import index_document, search
from semanticvideo.schema import SemanticVideoDocument, TimeRange
from semanticvideo.schema._base import SemanticModel


class Judgment(SemanticModel):
    query: str = Field(min_length=1)
    source_ids: tuple[str, ...] = Field(min_length=1)
    expected: TimeRange


def iou(a: TimeRange, b: TimeRange) -> float:
    overlap = min(a.end_fraction, b.end_fraction) - max(
        a.start_fraction, b.start_fraction
    )
    return max(
        0.0,
        float(
            overlap
            / (
                max(a.end_fraction, b.end_fraction)
                - min(a.start_fraction, b.start_fraction)
            )
        ),
    )


def evaluate(doc: SemanticVideoDocument, labels: Path, k: int = 10) -> dict[str, float]:
    cases = [Judgment.model_validate(j) for j in json.loads(labels.read_bytes())]
    if not cases:
        raise ValueError("empty judgments")
    records = index_document(doc)
    recall = mrr = temporal = 0.0
    for case in cases:
        hits = search(records, case.query, limit=k)
        expected = set(case.source_ids)
        matched = [
            (i, h.record.time_range)
            for i, h in enumerate(hits, 1)
            if h.record.source_id in expected
        ]
        recall += len({h.record.source_id for h in hits} & expected) / len(expected)
        if matched:
            mrr += 1 / matched[0][0]
            temporal += max(
                (iou(case.expected, span) for _, span in matched if span), default=0.0
            )
    n = len(cases)
    return {
        f"recall@{k}": recall / n,
        f"mrr@{k}": mrr / n,
        "mean_best_iou": temporal / n,
    }
