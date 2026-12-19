"""Per-shot execution with optional restart checkpoints."""

from decimal import Decimal
from math import isfinite
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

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
        price: float = 0,
        budget: float | None = None,
        rpm: float | None = None,
        refresh_missing: tuple[str, ...] = (),
    ):
        if (
            not isfinite(price)
            or price < 0
            or (
                budget is not None and (not isfinite(budget) or budget < 0 or not price)
            )
        ):
            raise ValueError(
                "budget requires positive cost per request and nonnegative amount"
            )
        if rpm is not None and (not isfinite(rpm) or rpm <= 0):
            raise ValueError("invalid rate")
        self.price = Decimal(str(price))
        self.budget = Decimal(str(budget)) if budget is not None else None
        self.interval = 60 / rpm if rpm else 0
        self.next_call = 0.0
        self.refresh_missing = refresh_missing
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
        cached = None
        key = ""
        if self.cache:
            key = self.cache.key(self.provider, shot, span, frames, self.language)
            cached = self.cache.read(key)
            if cached and all(getattr(cached, k) for k in self.refresh_missing):
                with self.lock:
                    self.hits += 1
                return cached
        with self.lock:
            if (self.limit is not None and self.calls >= self.limit) or (
                self.budget is not None and self.price * (self.calls + 1) > self.budget
            ):
                raise ValueError("visual request budget exhausted, resume with --cache")
            self.calls += 1
            if self.interval:
                sleep(max(0.0, self.next_call - monotonic()))
                self.next_call = monotonic() + self.interval
        result = self.provider.describe(shot, frames, language=self.language)
        if cached:
            fresh = result
            result = cached.model_copy(
                update={
                    field: getattr(result, field)
                    for field in self.refresh_missing
                    if not getattr(cached, field) and field in fresh.model_fields_set
                }
            )
            retried = set(self.refresh_missing) & (
                fresh.model_fields_set | fresh._invalid_fields
            )
            result._invalid_fields = (cached._invalid_fields - retried) | (
                fresh._invalid_fields & retried
            )
        if self.cache:
            self.cache.write(key, result)
        return result
