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
