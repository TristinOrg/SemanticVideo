"""Opt-in Python analyzers operating on disposable local frame evidence."""

from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from graphlib import TopologicalSorter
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

    def execute(
        self, path: Path, targets: tuple[str, ...], workers: int = 1
    ) -> dict[str, JsonValue]:
        graph: TopologicalSorter[str] = TopologicalSorter()
        pending = list(targets)
        seen = set()
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            if name not in self.nodes:
                raise ValueError(f"unknown analyzer {name}")
            seen.add(name)
            deps = self.nodes[name].requires
            graph.add(name, *deps)
            pending.extend(deps)
        graph.prepare()
        results: dict[str, JsonValue] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while graph.is_active():
                ready = graph.get_ready()
                jobs = {
                    n: pool.submit(
                        self.nodes[n].run,
                        path,
                        {k: results[k] for k in self.nodes[n].requires},
                    )
                    for n in ready
                }
                results.update((n, job.result()) for n, job in jobs.items())
                graph.done(*ready)
        return results
