"""Cross-version exchange fixtures validated by SDK and standalone JSON Schema."""

import json
from pathlib import Path

import pytest

from semanticvideo.lifecycle import migrate
from semanticvideo.schema import SemanticVideoDocument


@pytest.mark.parametrize("version", ["0.1.0", "0.2.0", "0.3.0"])
def test_compatible_versions(version: str) -> None:
    schema = json.loads(Path("semanticvideo.schema.json").read_bytes())
    assert schema == SemanticVideoDocument.model_json_schema()
    for path in Path("examples").rglob("*.semantic.json"):
        payload = json.loads(path.read_bytes())
        payload["schema_version"] = version
        doc = SemanticVideoDocument.model_validate(payload)
        restored = SemanticVideoDocument.model_validate_json(doc.model_dump_json())
        assert doc == restored
        assert migrate(doc).annotations[0].id == doc.annotations[0].id
        validator = pytest.importorskip("jsonschema").Draft202012Validator(schema)
        validator.validate(payload)
        validator.validate(migrate(doc).model_dump(mode="json"))
