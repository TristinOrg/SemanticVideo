"""Focused inspection uses source time without rebuilding a whole manifest."""

from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import JsonValue

from semanticvideo.analysis.registry import Analyzer, Registry
from semanticvideo.analysis.shots import extract_frame, representative_times
from semanticvideo.analysis.signals import analyze_representative_frames
from semanticvideo.schema import SemanticVideoDocument, TimeRange
from semanticvideo.storage import relink


def defaults() -> Registry:
    registry = Registry()
    registry.register(
        "quality", Analyzer(lambda p, _: asdict(analyze_representative_frames((p,))))
    )
    return registry


def inspect_range(
    doc: SemanticVideoDocument,
    span: TimeRange,
    targets: tuple[str, ...] = ("quality",),
    count: int = 3,
    registry: Registry | None = None,
) -> list[dict[str, JsonValue]]:
    if span.end_fraction > doc.media.duration.fraction:
        raise ValueError("outside media")
    source = Path(doc.media.uri)
    if doc.media.checksum:
        relink(doc, source)
    registry = registry or defaults()
    rows = []
    with TemporaryDirectory() as temp:
        for index, timestamp in enumerate(representative_times(span, count=count)):
            path = Path(temp) / f"{index}.jpg"
            extract_frame(source, timestamp, path)
            item: dict[str, JsonValue] = {
                "time": timestamp.model_dump(),
                "results": registry.execute(path, targets),
            }
            rows.append(item)
    return rows
