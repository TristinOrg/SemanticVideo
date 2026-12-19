from pathlib import Path

import pytest
from test_fields import fixture

from semanticvideo.cli.main import main
from semanticvideo.lifecycle import review
from semanticvideo.schema import (
    AnnotationStatus,
    QualityAnnotation,
    QualityMetrics,
    SemanticVideoDocument,
)
from semanticvideo.sharing import check_share, export_share, share_copy


def test_share_boundaries(tmp_path: Path) -> None:
    doc = fixture()
    a = doc.annotations[0]
    quality = QualityAnnotation(
        id="private",
        status=AnnotationStatus.MACHINE_GENERATED,
        value=QualityMetrics(sharpness=0.8),
        time_range=a.time_range,
        provenance=a.provenance,
    )
    doc = doc.model_copy(
        update={
            "annotations": (*doc.annotations, quality),
            "extensions": {"private": "secret text"},
        }
    )
    safe = share_copy(doc)
    check_share(safe)
    assert safe.annotations and all(a.kind == "quality" for a in safe.annotations)
    for term in [
        "private",
        doc.media.uri,
        "Shibuya",
        "EXIT",
        "secret text",
        doc.document_id,
        "frame.jpg",
    ]:
        assert term not in safe.model_dump_json()
    with pytest.raises(ValueError):
        check_share(safe.model_copy(update={"extensions": {"extra": True}}))
    opted = share_copy(doc, reviewed_text=True)
    check_share(opted, reviewed_text=True)
    assert (
        "Shibuya" in opted.model_dump_json() and "EXIT" not in opted.model_dump_json()
    )
    with pytest.raises(ValueError):
        check_share(opted)
    assert (
        "Shibuya"
        not in share_copy(
            review(doc, a.id, False, ""), reviewed_text=True
        ).model_dump_json()
    )
    html = tmp_path / "share.html"
    export_share(doc, html)
    assert "Shibuya" not in html.read_text(encoding="utf8")
    with pytest.raises(ValueError):
        export_share(doc, html.with_suffix(".txt"))
    src = tmp_path / "private.json"
    src.write_bytes(doc.model_dump_json().encode())
    target = tmp_path / "share.json"
    assert main(["share", str(src), "-o", str(target)]) == 0
    assert main(["share", str(target), "--check"]) == 0
    assert main(["share", str(src), "--check"]) == 1
    assert main(["share", str(src), "-o", str(src)]) == 1
    assert SemanticVideoDocument.model_validate_json(src.read_bytes()) == doc
