"""Provider-neutral vector rows in a shared embedding space."""

from collections.abc import Callable, Iterable, Sequence
from math import hypot, isfinite
from pathlib import Path

from semanticvideo.retrieval import SearchHit, SearchRecord
from semanticvideo.schema._base import SemanticModel
from semanticvideo.storage import atomic_text

type Encoder = Callable[[str], Sequence[float]]


def unit(values: Sequence[float]) -> tuple[float, ...]:
    length = hypot(*values)
    if not length or not isfinite(length):
        raise ValueError("invalid embedding")
    return tuple(x / length for x in values)


class Vector(SemanticModel):
    record: SearchRecord
    values: tuple[float, ...]
    model: str


def embed(rows: Iterable[SearchRecord], model: str, encode: Encoder) -> list[Vector]:
    return [
        Vector(record=row, model=model, values=unit(encode(row.text))) for row in rows
    ]


def save(path: Path, rows: Iterable[Vector]) -> None:
    atomic_text(path, "".join(row.model_dump_json() + "\n" for row in rows))


def load(path: Path) -> list[Vector]:
    return [Vector.model_validate_json(line) for line in path.read_bytes().splitlines()]


def nearest(
    rows: Iterable[Vector], query: Sequence[float], model: str, limit: int = 20
) -> list[SearchHit]:
    target = unit(query)
    hits = []
    if limit < 1:
        raise ValueError("expected positive limit")
    for row in rows:
        if row.model != model:
            raise ValueError("embedding model mismatch")
        score = sum(a * b for a, b in zip(target, unit(row.values), strict=True))
        if score > 0:
            hits.append(SearchHit(record=row.record, score=min(score, 1.0)))
    return sorted(hits, key=lambda h: -h.score)[:limit]
