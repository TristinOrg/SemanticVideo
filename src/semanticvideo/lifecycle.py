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


def undo(doc: SemanticVideoDocument) -> SemanticVideoDocument:
    """Restore the previous annotation and retain the audit trail."""
    data = doc.model_dump(mode="json")
    history = data["extensions"].get("org.semanticvideo.reviews", [])
    if not isinstance(history, list):
        raise ValueError("invalid review history")
    undone = {row["undo"] for row in history if "undo" in row}
    for i in reversed(range(len(history))):
        row = history[i]
        if "undo" in row or i in undone:
            continue
        for item in data["annotations"]:
            if item["id"] != row["id"]:
                continue
            if (
                item["status"] != row["decision"]
                or not item["provenance"]
                or item["provenance"][-1]["source"] != "manual"
            ):
                raise ValueError("annotation changed since review")
            item["status"] = row["previous"]
            item["provenance"].pop()
            now = datetime.now(UTC).isoformat()
            history.append({"time": now, "id": item["id"], "undo": i})
            data["generated_at"] = now
            return SemanticVideoDocument.model_validate(data)
        raise ValueError("missing reviewed annotation")
    raise ValueError("no review to undo")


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
