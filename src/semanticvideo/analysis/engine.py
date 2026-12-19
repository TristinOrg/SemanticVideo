"""Per-shot execution with optional restart checkpoints."""

from pathlib import Path
from threading import Lock

from semanticvideo.analysis.cache import ShotCache
from semanticvideo.analysis.types import ShotDescriber, ShotDescription
from semanticvideo.schema import ProvenanceSource, TimeRange


class Engine:
    def __init__(
        self,
        provider: ShotDescriber,
        language: str,
        cache: ShotCache | None,
        limit: int | None = None,
    ):
        self.provider = provider
        self.language = language
        self.cache = None if provider.source == ProvenanceSource.IMPORT else cache
        self.lock = Lock()
        self.limit = limit
        self.hits = 0
        self.calls = 0

    def describe(
        self, shot: str, span: TimeRange, frames: tuple[Path, ...]
    ) -> ShotDescription:
        key = ""
        if self.cache:
            key = self.cache.key(self.provider, shot, span, frames, self.language)
            if result := self.cache.read(key):
                with self.lock:
                    self.hits += 1
                return result
        with self.lock:
            if self.limit is not None and self.calls >= self.limit:
                raise ValueError("visual request budget exhausted, resume with --cache")
            self.calls += 1
        result = self.provider.describe(shot, frames, language=self.language)
        if self.cache:
            self.cache.write(key, result)
        return result
