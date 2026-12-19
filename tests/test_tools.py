from pathlib import Path

from semanticvideo.cli.main import main
from semanticvideo.schema import SemanticVideoDocument

example = Path("examples/japan-trip/GX010231.semantic.json")


def test_migration(tmp_path: Path) -> None:
    from semanticvideo.lifecycle import migrate

    dest = tmp_path / "new.json"
    assert main(["migrate", str(example), "-o", str(dest)]) == 0
    doc = SemanticVideoDocument.model_validate_json(dest.read_bytes())
    assert doc.schema_version == "0.3.0" and migrate(doc) == doc


def test_review(tmp_path: Path) -> None:
    dest = tmp_path / "copy.json"
    dest.write_bytes(example.read_bytes())
    for decision in ("reject", "approve"):
        assert main(["review", str(dest), "annotation.scene.23", decision]) == 0
    doc = SemanticVideoDocument.model_validate_json(dest.read_bytes())
    history = doc.extensions["org.semanticvideo.reviews"]
    assert isinstance(history, list) and len(history) == 2


def test_tracks() -> None:
    from semanticvideo.library import tracks

    result = tracks([SemanticVideoDocument.model_validate_json(example.read_bytes())])
    assert result and all(row.time_range for group in result.values() for row in group)


def test_ask() -> None:
    from semanticvideo.query import ask

    doc = SemanticVideoDocument.model_validate_json(example.read_bytes())
    assert ask(doc, "When does Shibuya appear?")["evidence"]
    assert ask(doc, "unrecorded")["status"] == "unknown"
    assert main(["ask", str(example), "Shibuya"]) == 0


def test_mcp() -> None:
    import asyncio

    import pytest

    pytest.importorskip("mcp")
    from semanticvideo.agent import server

    doc = SemanticVideoDocument.model_validate_json(example.read_bytes())
    app = server((doc,))

    async def check() -> None:
        assert len(await app.list_tools()) == 6
        for method in (
            "video_list",
            "video_moments",
            "video_evidence",
            "video_summary",
            "video_search",
            "video_gaps",
        ):
            args = {} if method == "video_list" else {"video": doc.document_id}
            if method == "video_search":
                args["question"] = "Shibuya"
            if method == "video_gaps":
                args["field"] = "ocr"
            assert await app.call_tool(method, args) is not None

    asyncio.run(check())


def test_benchmark() -> None:
    from semanticvideo.evaluation import evaluate

    judgments = example.parent / "judgments.json"
    doc = SemanticVideoDocument.model_validate_json(example.read_bytes())
    assert evaluate(doc, judgments, 1)["recall@1"] == 1
    assert main(["evaluate", str(example), str(judgments)]) == 0


def test_studio(tmp_path: Path) -> None:
    doc = SemanticVideoDocument.model_validate_json(example.read_bytes())
    path = tmp_path / "test.json"
    data = doc.model_dump()
    data["extensions"]["org.test"] = "<" + "/script><script>alert(1)"
    path.write_bytes(
        SemanticVideoDocument.model_validate(data).model_dump_json().encode()
    )
    html = tmp_path / "studio.html"
    assert main(["studio", str(path), "-o", str(html)]) == 0
    assert "</script><script>alert" not in html.read_text(encoding="utf-8")


def test_encoder_cli(tmp_path: Path) -> None:
    from unittest.mock import MagicMock, patch

    stub = MagicMock()
    stub.SentenceTransformer.return_value.encode.return_value = [0.1, 0.9]
    index = tmp_path / "vectors"
    with patch("importlib.import_module", return_value=stub):
        assert (
            main(["embed", str(example), "--model", str(tmp_path), "-o", str(index)])
            == 0
        )
        assert main(["similar", str(index), "night", "--model", str(tmp_path)]) == 0


def test_no_output_alias(tmp_path: Path) -> None:
    path = tmp_path / "source.mp4"
    path.write_bytes(b"video")
    assert main(["analyze", str(path), "--provider", "offline", "-o", str(path)]) == 1
    assert path.read_bytes() == b"video"


def test_undo_review(tmp_path: Path) -> None:
    dest = tmp_path / "copy.json"
    dest.write_bytes(example.read_bytes())
    original = SemanticVideoDocument.model_validate_json(dest.read_bytes())
    assert main(["review", str(dest), "annotation.scene.23", "reject"]) == 0
    assert main(["undo-review", str(dest)]) == 0
    assert (
        SemanticVideoDocument.model_validate_json(dest.read_bytes()).annotations
        == original.annotations
    )
    assert main(["undo-review", str(dest)]) == 1


def test_timed_ocr() -> None:
    from semanticvideo.analysis.focus import ocr_supplement

    doc = SemanticVideoDocument.model_validate_json(example.read_bytes())
    merged = ocr_supplement(
        doc, [{"time": {"value": 1, "rate": 2}, "results": {"ocr": "EXIT"}}], "eng"
    )
    assert merged.moments[-1].visible_text == ("EXIT",)
    assert merged.capabilities[-1].status == "partial"


def test_association() -> None:
    from fractions import Fraction

    from semanticvideo.analysis.tracking import Detection, associate
    from semanticvideo.schema import SpatialRegion

    region = SpatialRegion(x=0.1, y=0.2, width=0.2, height=0.2)
    obj = Detection("car", 0.8, region, (1.0,))
    doc = SemanticVideoDocument.model_validate_json(example.read_bytes())
    out = associate(
        doc,
        [(Fraction(1), [obj, obj]), (Fraction(2), [obj]), (Fraction(8), [obj])],
        "test",
        2.0,
    )
    assert len(out.entities) == len(doc.entities) + 3
    assert len(out.annotations) == len(doc.annotations) + 4


def test_when_answer() -> None:
    from semanticvideo.query import ask

    doc = SemanticVideoDocument.model_validate_json(example.read_bytes())
    assert str(ask(doc, "When does Shibuya appear?")["answer"]).startswith("41.200")


def test_detector_filters_and_closes_source(tmp_path: Path) -> None:
    from unittest.mock import MagicMock, patch

    from semanticvideo.analysis.tracking import track_video
    from semanticvideo.schema import SubjectAnnotation

    source = tmp_path / "source"
    source.write_bytes(b"local")
    doc = SemanticVideoDocument.model_validate_json(example.read_bytes())
    doc = doc.model_copy(
        update={
            "media": doc.media.model_copy(update={"checksum": None, "uri": str(source)})
        }
    )
    cv = MagicMock()
    cap = cv.VideoCapture.return_value
    cap.grab.side_effect = [True, True, False]
    cap.get.side_effect = [0.0, 20.0]
    image = MagicMock(shape=(240, 320, 3))
    cap.retrieve.return_value = True, image
    net = cv.dnn.readNetFromCaffe.return_value
    net.forward.return_value.__getitem__.return_value = [
        [0, 7, 0.1, 0, 0, 0.5, 0.5],
        [0, 7, 0.95, -0.2, 0.2, 0.9, 1.1],
    ]
    hist = cv.calcHist.return_value.flatten.return_value
    hist.__truediv__.return_value = [0.0, 1.0]
    with patch("semanticvideo.analysis.tracking.import_module", return_value=cv):
        result = track_video(doc, source, source, 2, 0.5)
    cap.release.assert_called_once()
    last = result.annotations[-1]
    assert isinstance(last, SubjectAnnotation)
    assert last.value.label == "car" and last.spatial_region
    assert last.spatial_region.x == 0 and last.spatial_region.height == 0.8
    assert result.analysis_runs[-1].parameters["samples"] == 1
