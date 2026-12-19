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
        import os

        if directory := os.environ.get("SEMANTICVIDEO_TESSDATA"):
            from importlib import import_module

            from PIL import Image

            try:
                engine = import_module("tesserocr")
            except ImportError as exc:
                raise ValueError(
                    "install tesserocr for SEMANTICVIDEO_TESSDATA"
                ) from exc
            with (
                engine.PyTessBaseAPI(path=directory, lang=language, psm=3) as api,
                Image.open(path) as image,
            ):
                api.SetImage(image.convert("L"))
                text = str(api.GetUTF8Text()).strip()
                if not text:
                    api.SetPageSegMode(11)
                    text = str(api.GetUTF8Text()).strip()
                return text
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


def ocr_supplement(
    doc: SemanticVideoDocument, rows: list[dict[str, JsonValue]], language: str
) -> SemanticVideoDocument:
    from semanticvideo.analysis.incremental import SemanticSupplement, apply_supplement
    from semanticvideo.schema import (
        CapabilityReport,
        CapabilityStatus,
        RationalTime,
        SemanticMoment,
    )

    moments = []
    ranges = []
    for row in rows:
        t = RationalTime.model_validate(row["time"])
        span = TimeRange(start=t, duration=RationalTime(value=1, rate=t.rate * 1000000))
        values = row["results"]
        if not isinstance(values, dict) or "ocr" not in values:
            raise ValueError("missing OCR result")
        ranges.append(span)
        text = str(values["ocr"]).strip()
        if text:
            moments.append(
                SemanticMoment(
                    id=f"ocr.{t.value}.{t.rate}",
                    time_range=span,
                    visible_text=(text,),
                    summary=text,
                )
            )
    return apply_supplement(
        doc,
        SemanticSupplement(
            analyzer="tesseract-" + language,
            capabilities=(
                CapabilityReport(
                    name="ocr",
                    status=CapabilityStatus.PARTIAL,
                    analyzed_fields=("visible_text",),
                    covered_ranges=tuple(ranges),
                ),
            ),
            moments=tuple(moments),
        ),
    )
