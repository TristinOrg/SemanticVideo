"""Opt-in Python analyzers operating on disposable local frame evidence."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import JsonValue


@dataclass(frozen=True)
class Analyzer:
    run: Callable[[Path, Mapping[str, JsonValue]], JsonValue]
    requires: tuple[str, ...] = ()


class Registry:
    def __init__(self) -> None:
        self.nodes: dict[str, Analyzer] = {}

    def register(self, name: str, analyzer: Analyzer) -> None:
        if name in self.nodes:
            raise ValueError("duplicate analyzer")
        self.nodes[name] = analyzer
