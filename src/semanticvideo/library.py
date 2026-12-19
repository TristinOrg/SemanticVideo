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
