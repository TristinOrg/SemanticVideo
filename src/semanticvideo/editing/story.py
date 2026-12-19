"""Match ordered story beats to distinct usable source clips."""

from pathlib import Path

from semanticvideo.editing.planner import create_edit_plan, validate_selection
from semanticvideo.errors import EditPlanningError
from semanticvideo.retrieval import index_document, search
from semanticvideo.schema import EditClip, SemanticVideoDocument
from semanticvideo.schema._base import SemanticModel


class Beat(SemanticModel):
    query: str
    role: str = "detail"
    document_id: str
    clip: EditClip


class StoryPlan(SemanticModel):
    beats: tuple[Beat, ...]


def plan_story(
    documents: list[SemanticVideoDocument], queries: list[str], seconds: float = 5
) -> StoryPlan:
    automatic = not queries
    if len({d.document_id for d in documents}) != len(documents):
        raise ValueError("provide beats and unique documents")
    approved: set[tuple[str, str]] = set()
    candidates = []
    for doc in documents:
        rows = index_document(doc)
        try:
            plan = create_edit_plan(
                doc,
                minimum_clip_seconds=min(0.5, seconds, doc.media.duration.seconds),
                maximum_clip_seconds=seconds,
                preserve_source_order=False,
            )
        except EditPlanningError:
            continue
        preferred = plan.parameters["approved_segments"]
        assert isinstance(preferred, list)
        reviewed_ids = {key for key in preferred if isinstance(key, str)}
        for clip in plan.clips:
            if clip.source_segment_id in reviewed_ids:
                approved.add((doc.document_id, clip.source_segment_id))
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
    if automatic:
        queries = ["*"] * min(5, len(candidates))
        if not queries:
            raise ValueError("no usable shots")
    beats: list[Beat] = []
    seen: set[str] = set()
    previous: set[str] = set()
    for query in queries:
        scored = []
        role = (
            "opening"
            if not beats
            else "closing"
            if len(beats) == len(queries) - 1
            else "detail"
        )
        for index, (asset, candidate, matches) in enumerate(candidates):
            hits = search(matches, query, limit=1)
            if hits or query == "*":
                score = hits[0].score if hits else 0.0
                if automatic:
                    tags = {t for row in matches for t in row.terms}
                    role_words = {
                        "opening": {"wide", "establishing", "intro"},
                        "closing": {"sunset", "outro", "closing"},
                        "detail": {"action", "detail", "close"},
                    }[role]
                    score += 2 * bool(role_words & tags) + (asset not in seen)
                    score += len(tags & previous) / max(1, len(tags | previous))
                    score += 0.25 / (index + 1)
                scored.append(
                    ((asset, candidate.source_segment_id) in approved, score, -index)
                )
        if not scored:
            raise ValueError(f"no unused shot for {query}")
        key, clip, evidence_rows = candidates.pop(-max(scored)[-1])
        seen.add(key)
        previous = {t for row in evidence_rows for t in row.terms}
        beats.append(
            Beat(
                query=query,
                role=role,
                document_id=key,
                clip=clip.model_copy(
                    update={"order": len(beats), "id": f"story.{len(beats)}"}
                ),
            )
        )
    return StoryPlan(beats=tuple(beats))


def render_story(
    plan: StoryPlan, documents: list[SemanticVideoDocument], output: Path
) -> None:
    """Normalize mixed source geometry and audio before concatenating beats."""
    from tempfile import TemporaryDirectory

    from semanticvideo.analysis.shots import _run_ffmpeg
    from semanticvideo.editing.renderer import _encode_h264
    from semanticvideo.schema import AudioStream
    from semanticvideo.storage import relink

    if output.exists() or not plan.beats:
        raise ValueError("expected a new output and nonempty story")
    catalog = {d.document_id: d for d in documents}
    if len(catalog) != len(documents):
        raise ValueError("duplicate story document ID")
    chosen: dict[str, list[EditClip]] = {}
    for beat in plan.beats:
        if beat.document_id not in catalog:
            raise ValueError(f"missing source document {beat.document_id}")
        chosen.setdefault(beat.document_id, []).append(beat.clip)
    for key, clips in chosen.items():
        doc = catalog[key]
        validate_selection(doc, clips, output)
        if doc.media.checksum:
            relink(doc, Path(doc.media.uri))
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as work:
        folder = Path(work)
        names = []
        encoder = "auto"
        for i, beat in enumerate(plan.beats):
            doc = catalog[beat.document_id]
            path = Path(doc.media.uri)
            span = beat.clip.source_range
            name = f"{i}.mp4"
            names.append("file " + name)
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-protocol_whitelist",
                "file,pipe",
                "-v",
                "error",
                "-ss",
                str(span.start.seconds),
                "-i",
                str(path),
            ]
            if not any(isinstance(s, AudioStream) for s in doc.media.streams):
                cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            cmd += [
                "-t",
                str(span.duration.seconds),
                "-vf",
                "scale=1280:720:force_original_aspect_ratio=decrease,"
                "pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(folder / name),
            ]
            encoder = _encode_h264(cmd, encoder, 600)
        listing = folder / "list.txt"
        listing.write_text("\n".join(names) + "\n", encoding="ascii")
        target = folder / "result.mp4"
        _run_ffmpeg(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "concat",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(listing),
                "-c",
                "copy",
                str(target),
            ],
            "story render",
            600,
        )
        target.replace(output)
