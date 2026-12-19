"""Non-destructive schema conversion and recorded human decisions."""

from datetime import UTC, datetime

from semanticvideo.schema import SemanticVideoDocument


def migrate(doc: SemanticVideoDocument) -> SemanticVideoDocument:
    data = doc.model_dump()
    data["schema_version"] = "0.3.0"
    for row in data["annotations"]:
        if row["kind"] == "scene" and not row["value"]["summary"]:
            row["value"]["summary"] = row["value"]["description"]
    return SemanticVideoDocument.model_validate(data)


def review(
    doc: SemanticVideoDocument, key: str, approve: bool, note: str
) -> SemanticVideoDocument:
    now = datetime.now(UTC)
    data = doc.model_dump(mode="json")
    history = data["extensions"].setdefault("org.semanticvideo.reviews", [])
    if not isinstance(history, list):
        raise ValueError("invalid review history")
    for item in data["annotations"]:
        if item["id"] == key:
            status = "human_reviewed" if approve else "rejected"
            history.append(
                {
                    "time": now.isoformat(),
                    "id": key,
                    "previous": item["status"],
                    "decision": status,
                    "note": note,
                }
            )
            item["status"] = status
            item["provenance"].append(
                {"source": "manual", "generated_at": now.isoformat()}
            )
            data["generated_at"] = now.isoformat()
            return SemanticVideoDocument.model_validate(data)
    raise ValueError("unknown annotation")
