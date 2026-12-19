"""Portable manifests remain authoritative over this local catalog."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

from semanticvideo.retrieval import SearchRecord, index_document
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
            """)

    def ingest(self, path: Path) -> int:
        document = SemanticVideoDocument.model_validate_json(path.read_bytes())
        rows = index_document(document)
        asset = document.document_id
        digest = document.media.checksum
        with closing(sqlite3.connect(self.path)) as db, db:
            location = str(path.resolve())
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
                "INSERT INTO records VALUES (?,?)",
                ((asset, row.model_dump_json()) for row in rows),
            )
        return len(rows)

    def records(self) -> Iterator[SearchRecord]:
        with closing(sqlite3.connect(self.path)) as db:
            for row in db.execute("SELECT payload FROM records ORDER BY asset"):
                yield SearchRecord.model_validate_json(row[0])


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
    for doc in documents:
        labels = {e.id: e.label for e in doc.entities}
        for a in doc.annotations:
            if a.status == "rejected":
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
