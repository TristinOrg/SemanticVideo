"""Export an offline review workspace without bundling source video."""

from pathlib import Path

from semanticvideo.schema import SemanticVideoDocument
from semanticvideo.storage import atomic_text


def export_studio(doc: SemanticVideoDocument, output: Path) -> None:
    if output.exists():
        raise ValueError("choose a new HTML output")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    safe = doc.model_dump_json().replace("<", "\\u003c")
    atomic_text(output, template.replace("__MANIFEST__", safe))
