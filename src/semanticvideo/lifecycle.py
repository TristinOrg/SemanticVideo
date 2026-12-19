"""Non-destructive schema conversion and recorded human decisions."""

from semanticvideo.schema import SemanticVideoDocument


def migrate(doc: SemanticVideoDocument) -> SemanticVideoDocument:
    data = doc.model_dump()
    data["schema_version"] = "0.3.0"
    for row in data["annotations"]:
        if row["kind"] == "scene" and not row["value"]["summary"]:
            row["value"]["summary"] = row["value"]["description"]
    return SemanticVideoDocument.model_validate(data)
