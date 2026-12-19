"""Validated local checkpoints. A database is disposable and never authoritative."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from semanticvideo import __version__
from semanticvideo.analysis.types import ShotDescriber, ShotDescription
from semanticvideo.schema import TimeRange
from semanticvideo.storage import fingerprint


class ShotCache:
    def __init__(self, path: Path, source: Path):
        self.path = path
        self.source = fingerprint(source)
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS shots "
                "(key TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )

    def key(
        self,
        provider: ShotDescriber,
        shot: str,
        span: TimeRange,
        frames: tuple[Path, ...],
        language: str,
    ) -> str:
        data = [
            __version__,
            self.source,
            shot,
            span.model_dump(),
            provider.name,
            provider.version,
            provider.provider,
            provider.model,
            language,
            [fingerprint(p) for p in frames],
        ]
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def read(self, key: str) -> ShotDescription | None:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT payload FROM shots WHERE key=?", (key,)).fetchone()
        if row:
            try:
                return ShotDescription.model_validate_json(row[0])
            except ValueError:
                return None
        return None

    def write(self, key: str, result: ShotDescription) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO shots VALUES (?,?)",
                (key, result.model_dump_json()),
            )
