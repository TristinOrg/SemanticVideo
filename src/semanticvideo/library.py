"""Portable manifests remain authoritative over this local catalog."""

import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

from semanticvideo.filters import parse_query
from semanticvideo.retrieval import SearchRecord, _terms, index_document
from semanticvideo.schema import SemanticVideoDocument


class Library:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(exist_ok=True, parents=True)
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS assets(
                id TEXT PRIMARY KEY, path TEXT UNIQUE, digest TEXT, uri TEXT);
            CREATE TABLE IF NOT EXISTS records(asset TEXT,payload TEXT);
            CREATE INDEX IF NOT EXISTS by_asset ON records(asset);
            CREATE TABLE IF NOT EXISTS postings(
                token TEXT,asset TEXT,ordinal INTEGER,PRIMARY KEY(token,asset,ordinal));
            CREATE INDEX IF NOT EXISTS postings_by_asset ON postings(asset);
            CREATE TABLE IF NOT EXISTS indexed_records(
                asset TEXT,ordinal INTEGER,payload TEXT,PRIMARY KEY(asset,ordinal));
            """)

    def ingest(self, path: Path) -> int:
        document = SemanticVideoDocument.model_validate_json(path.read_bytes())
        rows = index_document(document)
        asset = document.document_id
        digest = document.media.checksum
        with closing(sqlite3.connect(self.path)) as db, db:
            location = str(path.resolve())
            for table in ("postings", "indexed_records"):
                db.execute(
                    f"DELETE FROM {table} WHERE asset IN "
                    "(SELECT id FROM assets WHERE path=? OR id=?)",
                    (location, asset),
                )
            db.execute(
                "DELETE FROM records WHERE asset IN "
                "(SELECT id FROM assets WHERE path=? OR id=?)",
                (location, asset),
            )
            db.execute(
                "INSERT OR REPLACE INTO assets VALUES(?,?,?,?)",
                (
                    asset,
                    location,
                    digest.value.lower() if digest else None,
                    document.media.uri,
                ),
            )
            db.executemany(
                "INSERT INTO indexed_records VALUES(?,?,?)",
                ((asset, i, r.model_dump_json()) for i, r in enumerate(rows)),
            )
            db.executemany(
                "INSERT INTO postings VALUES(?,?,?)",
                (
                    (token, asset, i)
                    for i, r in enumerate(rows)
                    for token in grams(r.text)
                ),
            )
        return len(rows)

    def candidates(self, query: str) -> Iterator[SearchRecord]:
        # A match on any query term or substring must contain its first n-gram.
        parsed = parse_query(query)
        keys = {token[:3] for token in _terms(parsed.text)}
        if not keys:
            # Textual filters are conjunctive. Seed from one indexed label,
            # then let search() check the requested field and remaining bounds.
            for field, value in parsed.filters:
                if field not in {"after", "before", "status", "video", "kind"}:
                    tokens = _terms(value)
                    if tokens:
                        keys.add(tokens[0][:3])
                        break
        if not keys:
            if parsed.filters:
                yield from self.records()
            return
        if len(keys) > 500:
            yield from self.records()
            return
        with closing(sqlite3.connect(self.path)) as db:
            legacy = db.execute("SELECT 1 FROM records LIMIT 1").fetchone()
            if legacy:
                yield from self.records()
                return
            marks = ",".join("?" for _ in keys)
            sql = (
                "SELECT payload FROM indexed_records JOIN "
                "(SELECT DISTINCT asset,ordinal FROM postings "
                f"WHERE token IN ({marks})) USING(asset,ordinal) ORDER BY asset,ordinal"
            )
            for row in db.execute(sql, tuple(sorted(keys))):
                yield SearchRecord.model_validate_json(row[0])

    def records(self) -> Iterator[SearchRecord]:
        with closing(sqlite3.connect(self.path)) as db:
            for row in db.execute(
                "SELECT payload FROM (SELECT asset,payload FROM records "
                "UNION ALL SELECT asset,payload FROM indexed_records) ORDER BY asset"
            ):
                yield SearchRecord.model_validate_json(row[0])


def grams(text: str) -> set[str]:
    text = unicodedata.normalize("NFKC", text).casefold()
    return {text[i : i + n] for i in range(len(text)) for n in (1, 2, 3)}


def duplicates(paths: list[Path]) -> list[list[str]]:
    """Group exact copies even when their asset IDs coincide."""
    from semanticvideo.storage import fingerprint

    groups: dict[str, list[str]] = {}
    for path in sorted({p.resolve() for p in paths}):
        groups.setdefault(fingerprint(path), []).append(str(path))
    return [group for group in groups.values() if len(group) > 1]


def tracks(documents: list[SemanticVideoDocument]) -> dict[str, list[SearchRecord]]:
    """Follow explicitly linked identities, scoped by document to avoid collisions."""
    from semanticvideo.schema import (
        EventAnnotation,
        LocationAnnotation,
        SpeechAnnotation,
        SubjectAnnotation,
    )

    result: dict[str, list[SearchRecord]] = {}
    from semanticvideo.lifecycle import stale_ids

    for doc in documents:
        stale = stale_ids(doc)
        labels = {e.id: e.label for e in doc.entities}
        for a in doc.annotations:
            if a.status == "rejected" or a.id in stale:
                continue
            ids: tuple[str | None, ...] = ()
            if isinstance(a, SubjectAnnotation | LocationAnnotation):
                ids = (a.value.entity_id,)
            if isinstance(a, EventAnnotation):
                ids = a.value.participant_entity_ids
            if isinstance(a, SpeechAnnotation):
                ids = (a.value.speaker_entity_id,)
            for key in ids:
                if key:
                    result.setdefault(f"{doc.document_id}/{key}", []).append(
                        SearchRecord(
                            document_id=doc.document_id,
                            media_uri=doc.media.uri,
                            source_id=a.id,
                            kind=a.kind,
                            text=labels[key] or key,
                            time_range=a.time_range,
                        )
                    )
    for group in result.values():
        group.sort(key=lambda r: r.time_range.start_fraction if r.time_range else 0)
    return result


def similar_frames(
    paths: list[Path], max_distance: int = 2
) -> list[tuple[str, str, int]]:
    """Return cross-asset visual candidates for review, never auto-delete."""
    from semanticvideo.analysis.signals import analyze_representative_frames
    from semanticvideo.storage import fingerprint

    buckets: dict[tuple[int, int], set[tuple[str, str, int]]] = {}
    matches = []
    if not 0 <= max_distance <= 2:
        raise ValueError("expected distance 0 to 2")
    for path in sorted(set(paths)):
        document = SemanticVideoDocument.model_validate_json(path.read_bytes())
        for item in document.artifacts:
            if item.type != "representative_frame":
                continue
            frame = path.parent / item.uri
            if not item.checksum or fingerprint(frame) != item.checksum:
                raise ValueError("stale frame evidence")
            value = analyze_representative_frames((frame,)).average_hash
            label = f"{path}#{item.id}"
            keys = list(
                enumerate((value >> 42, (value >> 21) & 0x1FFFFF, value & 0x1FFFFF))
            )
            candidates = set().union(*(buckets.setdefault(k, set()) for k in keys))
            for other, ref, previous in sorted(candidates):
                distance = (previous ^ value).bit_count()
                if other != document.document_id and distance <= max_distance:
                    matches.append((ref, label, distance))
            for k in keys:
                buckets[k].add((document.document_id, label, value))
    return matches
