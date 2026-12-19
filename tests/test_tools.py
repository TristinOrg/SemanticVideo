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
