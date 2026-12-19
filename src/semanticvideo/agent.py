"""Read-only stdio MCP tools confined to an explicit manifest list."""

from importlib import import_module
from typing import Any

from semanticvideo.analysis.incremental import missing_ranges
from semanticvideo.query import ask
from semanticvideo.schema import SemanticVideoDocument


def server(documents: tuple[SemanticVideoDocument, ...]) -> Any:
    try:
        app = import_module("mcp.server.fastmcp").FastMCP("SemanticVideo")
    except ImportError as exc:
        raise ValueError("install semanticvideo[agent]") from exc
    catalog = {d.document_id: d for d in documents}
    if len(catalog) != len(documents):
        raise ValueError("duplicate document identifiers")

    def video_list() -> list[str]:
        """List available video IDs."""
        return sorted(catalog)

    def video_summary(video: str) -> list[dict[str, Any]]:
        """Read hierarchical summaries and exact time ranges."""
        return [s.model_dump(mode="json") for s in catalog[video].summaries]

    def video_search(video: str, question: str) -> dict[str, Any]:
        """Find matching passages and source times."""
        return ask(catalog[video], question)

    def video_gaps(video: str, field: str) -> list[dict[str, Any]]:
        """List source intervals requiring additional analysis."""
        return [
            r.model_dump(mode="json") for r in missing_ranges(catalog[video], field)
        ]

    def video_moments(video: str) -> list[dict[str, Any]]:
        """Read timed events."""
        return [m.model_dump(mode="json") for m in catalog[video].moments]

    def video_evidence(video: str) -> list[dict[str, Any]]:
        """List artifact metadata without reading media bytes."""
        return [a.model_dump(mode="json") for a in catalog[video].artifacts]

    for function in (
        video_list,
        video_summary,
        video_search,
        video_gaps,
        video_moments,
        video_evidence,
    ):
        app.add_tool(function)
    return app
