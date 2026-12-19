"""Provider-neutral vector rows in a shared embedding space."""

from collections.abc import Callable, Iterable, Sequence
from math import hypot, isfinite
from pathlib import Path

from semanticvideo.retrieval import SearchHit, SearchRecord, search
from semanticvideo.schema import SemanticVideoDocument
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


def embed_frames(
    doc: SemanticVideoDocument,
    base: Path,
    model: str,
    encode: Callable[[Path], Sequence[float]],
) -> list[Vector]:
    from semanticvideo.storage import fingerprint

    result = []
    for frame in doc.artifacts:
        if frame.type != "representative_frame" or not frame.time_range:
            continue
        path = base / frame.uri
        if not frame.checksum or fingerprint(path) != frame.checksum:
            raise ValueError("frame checksum mismatch")
        row = SearchRecord(
            document_id=doc.document_id,
            source_id=frame.id,
            kind="image",
            time_range=frame.time_range,
            text=frame.uri,
            media_uri=doc.media.uri,
        )
        result.append(Vector(record=row, model=model, values=unit(encode(path))))
    return result


def hybrid(
    rows: list[Vector], text: str, query: Sequence[float], model: str, limit: int = 20
) -> list[SearchHit]:
    """Reciprocal rank fusion keeps lexical and dense scales independent."""
    dense = nearest(rows, query, model, limit * 3)
    lexical = search((v.record for v in rows), text, limit=limit * 3)
    scores: dict[tuple[str, str, str], float] = {}
    items = {}
    for ranking in (dense, lexical):
        for rank, hit in enumerate(ranking, 1):
            r = hit.record
            key = (r.document_id, r.kind, r.source_id)
            scores[key] = scores.get(key, 0) + 30.5 / (60 + rank)
            items[key] = r
    return [
        SearchHit(record=items[k], score=scores[k])
        for k in sorted(scores, key=lambda k: -scores[k])[:limit]
    ]


class LocalEncoder:
    """Use an explicitly installed model directory, with no network fallback."""

    def __init__(self, path: Path):
        from importlib import import_module

        if not path.is_dir():
            raise ValueError("expected a local encoder directory")
        try:
            factory = import_module("sentence_transformers").SentenceTransformer
        except ImportError as exc:
            raise ValueError("install sentence-transformers") from exc
        self.encoder = factory(str(path.resolve()), local_files_only=True)
        self.name = str(path.resolve())

    def encode(self, value: str | Path) -> Sequence[float]:
        from PIL import Image

        if isinstance(value, Path):
            with Image.open(value) as image:
                return list(self.encoder.encode(image.convert("RGB")))
        return list(self.encoder.encode(value))
