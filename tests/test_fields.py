from pathlib import Path

import pytest

from semanticvideo.filters import parse_query
from semanticvideo.library import Library
from semanticvideo.lifecycle import review
from semanticvideo.retrieval import index_document, search
from semanticvideo.schema import (
    Artifact,
    Evidence,
    SceneAnnotation,
    SemanticSummary,
    SemanticVideoDocument,
    SummaryLevel,
)


def fixture() -> SemanticVideoDocument:
    doc = SemanticVideoDocument.model_validate_json(
        Path("examples/japan-trip/GX010231.semantic.json").read_bytes()
    )
    scene = doc.annotations[0]
    assert isinstance(scene, SceneAnnotation)
    frame = Artifact(
        id="frame",
        uri="frame.jpg",
        type="representative_frame",
        time_range=scene.time_range,
    )
    updated = scene.model_copy(
        update={
            "value": scene.value.model_copy(
                update={"subjects": ("银色汽车",), "visible_text": ("EXIT 12",)}
            ),
            "evidence": (Evidence(type="representative_frame", artifact_id="frame"),),
        }
    )
    return doc.model_copy(
        update={
            "annotations": (updated, *doc.annotations[1:]),
            "artifacts": (frame, *doc.artifacts),
            "summaries": (
                SemanticSummary(
                    id="derived",
                    text="stale answer",
                    level=SummaryLevel.SHOT,
                    time_range=scene.time_range,
                ),
            ),
        }
    )


def test_fields_and_library(tmp_path: Path) -> None:
    doc = fixture()
    catalog = Library(tmp_path / "test.sqlite")
    for i, name in enumerate(("travel", "second")):
        path = tmp_path / (name + ".semantic.json")
        path.write_text(
            doc.model_copy(
                update={
                    "document_id": f"video.{i}",
                    "media": doc.media.model_copy(update={"uri": name + ".mp4"}),
                }
            ).model_dump_json(),
            encoding="utf8",
        )
        catalog.ingest(path)
    for q in (
        "主体:汽车 after:41 before:48",
        'kind:scene ocr:"EXIT 12"',
        "when does Shibuya appear? tag:night",
        "什么时候出现汽车",
    ):
        hits = search(catalog.candidates(q), q)
        assert hits == search(catalog.records(), q) and len(hits) == 2
        assert hits[0].record.artifact_ids == ("frame",)
        assert hits[0].record.evidence_time == doc.annotations[0].time_range.start
    assert len(search(catalog.records(), "video:travel 主体:汽车")) == 1
    assert len(list(catalog.candidates("ocr:EXIT"))) < len(list(catalog.records()))
    assert (
        search(catalog.records(), "kind:scene", limit=1)
        == search(catalog.records(), "kind:scene")[:1]
    )
    for q in (
        "before:41.2 主体:汽车",
        "after:47.8 主体:汽车",
        "动作:汽车",
        "kind:highlight",
    ):
        assert not search(catalog.records(), q)
    for q in ("before:nan", "after:-1", "before:1 after:2", "ocr:"):
        with pytest.raises(ValueError):
            parse_query(q)
    denied = review(doc, doc.annotations[0].id, False, "")
    assert not search(index_document(denied), "stale")
