"""Validated local checkpoints. A database is disposable and never authoritative."""

import hashlib
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from pydantic import TypeAdapter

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

    def stage[T](
        self,
        stage: str,
        settings: object,
        codec: TypeAdapter[T],
        compute: Callable[[], T],
    ) -> T:
        key = hashlib.sha256(
            json.dumps(
                [__version__, self.source, stage, settings], sort_keys=True
            ).encode()
        ).hexdigest()
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT payload FROM shots WHERE key=?", (key,)).fetchone()
        if row:
            try:
                return codec.validate_json(row[0])
            except ValueError:
                pass
        value = compute()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO shots VALUES (?,?)",
                (key, codec.dump_json(value)),
            )
        return value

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
            None
            if getattr(provider, "frame_only", False)
            else (shot, span.model_dump()),
            getattr(provider, "cache_namespace", None),
            "presence-v1",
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
                payload = json.loads(row[0])
                result = ShotDescription.model_validate(payload["value"])
                result._invalid_fields = frozenset(payload["invalid"])
                return result
            except (ValueError, KeyError, TypeError):
                return None
        return None

    def write(self, key: str, result: ShotDescription) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO shots VALUES (?,?)",
                (
                    key,
                    json.dumps(
                        {
                            "value": result.model_dump(mode="json", exclude_unset=True),
                            "invalid": sorted(result._invalid_fields),
                        }
                    ),
                ),
            )
