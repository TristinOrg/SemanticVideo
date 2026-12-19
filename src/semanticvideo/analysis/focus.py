"""Focused inspection uses source time without rebuilding a whole manifest."""

import subprocess
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import JsonValue

from semanticvideo.analysis.registry import Analyzer, Registry
from semanticvideo.analysis.shots import extract_batch, representative_times
from semanticvideo.analysis.signals import analyze_representative_frames
from semanticvideo.schema import SemanticVideoDocument, TimeRange
from semanticvideo.storage import relink


def defaults(language: str = "eng") -> Registry:
    registry = Registry()
    registry.register(
        "quality", Analyzer(lambda p, _: asdict(analyze_representative_frames((p,))))
    )

    def ocr(path: Path) -> str:
        proc = subprocess.run(
            ["tesseract", str(path), "stdout", "-l", language],
            timeout=60,
            capture_output=True,
        )
        if proc.returncode:
            raise ValueError(proc.stderr.decode(errors="replace"))
        return proc.stdout.decode().strip()

    registry.register("ocr", Analyzer(lambda p, _: ocr(p)))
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
        times = representative_times(span, count=count)
        paths = tuple(Path(temp) / f"{index}.jpg" for index in range(len(times)))
        extract_batch(source, times, paths)
        for path, timestamp in zip(paths, times, strict=True):
            item: dict[str, JsonValue] = {
                "time": timestamp.model_dump(),
                "results": registry.execute(path, targets),
            }
            rows.append(item)
    return rows
