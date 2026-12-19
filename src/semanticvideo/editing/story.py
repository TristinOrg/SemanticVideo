"""Match ordered story beats to distinct usable source clips."""

from semanticvideo.editing.planner import create_edit_plan
from semanticvideo.errors import EditPlanningError
from semanticvideo.retrieval import index_document, search
from semanticvideo.schema import EditClip, SemanticVideoDocument
from semanticvideo.schema._base import SemanticModel


class Beat(SemanticModel):
    query: str
    document_id: str
    clip: EditClip


class StoryPlan(SemanticModel):
    beats: tuple[Beat, ...]


def plan_story(
    documents: list[SemanticVideoDocument], queries: list[str], seconds: float = 5
) -> StoryPlan:
    if not queries or len({d.document_id for d in documents}) != len(documents):
        raise ValueError("provide beats and unique documents")
    candidates = []
    for doc in documents:
        rows = index_document(doc)
        try:
            plan = create_edit_plan(
                doc, maximum_clip_seconds=seconds, preserve_source_order=False
            )
        except EditPlanningError:
            continue
        for clip in plan.clips:
            span = clip.source_range
            evidence = [
                r
                for r in rows
                if r.time_range
                and r.kind not in {"summary:video", "summary:chapter"}
                and r.time_range.start_fraction < span.end_fraction
                and r.time_range.end_fraction > span.start_fraction
            ]
            candidates.append((doc.document_id, clip, evidence))
    beats = []
    for query in queries:
        scored = []
        for index, (_, _, rows) in enumerate(candidates):
            hits = search(rows, query, limit=1)
            if hits or query == "*":
                scored.append((hits[0].score if hits else 0, -index))
        if not scored:
            raise ValueError(f"no unused shot for {query}")
        key, clip, _ = candidates.pop(-max(scored)[1])
        beats.append(
            Beat(
                query=query,
                document_id=key,
                clip=clip.model_copy(
                    update={"order": len(beats), "id": f"story.{len(beats)}"}
                ),
            )
        )
    return StoryPlan(beats=tuple(beats))
