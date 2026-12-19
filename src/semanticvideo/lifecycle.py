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


def stale_ids(doc: SemanticVideoDocument) -> set[str]:
    """Hide machine derivatives of rejected or corrected facts until recomputed."""
    from semanticvideo.schema import SceneAnnotation

    history = doc.extensions.get("org.semanticvideo.reviews")
    changed = set()
    if isinstance(history, list):
        undone = {
            r.get("undo")
            for r in history
            if isinstance(r, dict) and isinstance(r.get("undo"), int)
        }
        changed = {
            r["id"]
            for i, r in enumerate(history)
            if i not in undone
            and isinstance(r, dict)
            and isinstance(r.get("id"), str)
            and "before" in r
        }
    rejected = {a.id for a in doc.annotations if a.status == "rejected"}
    changed.update(rejected)
    if not changed:
        return set()
    dirty = {
        a.time_range.start_fraction
        for a in doc.annotations
        if a.id in changed and isinstance(a, SceneAnnotation)
    }
    stale = {
        a.id
        for a in doc.annotations
        if a.id.startswith("mention.")
        and a.status == "machine_generated"
        and a.time_range.start_fraction in dirty
    }
    stale.update(m.id for m in doc.moments if changed.intersection(m.annotation_ids))
    from bisect import bisect_left

    starts = sorted(dirty)
    for summary in doc.summaries:
        i = bisect_left(starts, summary.time_range.start_fraction)
        if i < len(starts) and starts[i] < summary.time_range.end_fraction:
            stale.add(summary.id)
    return stale
