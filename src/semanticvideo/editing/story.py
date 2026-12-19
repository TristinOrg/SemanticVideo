"""Match ordered story beats to distinct usable source clips."""

from pathlib import Path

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
    beats: list[Beat] = []
    for query in queries:
        scored = []
        for index, (_, _, matches) in enumerate(candidates):
            hits = search(matches, query, limit=1)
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


def render_story(
    plan: StoryPlan, documents: list[SemanticVideoDocument], output: Path
) -> None:
    """Normalize mixed source geometry and audio before concatenating beats."""
    from tempfile import TemporaryDirectory

    from semanticvideo.analysis.shots import _run_ffmpeg
    from semanticvideo.schema import AudioStream
    from semanticvideo.storage import relink

    if output.exists() or not plan.beats:
        raise ValueError("expected a new output and nonempty story")
    catalog = {d.document_id: d for d in documents}
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as work:
        folder = Path(work)
        names = []
        for i, beat in enumerate(plan.beats):
            doc = catalog[beat.document_id]
            path = Path(doc.media.uri)
            if doc.media.checksum:
                relink(doc, path)
            span = beat.clip.source_range
            if span.end_fraction > doc.media.duration.fraction:
                raise ValueError("beat exceeds source")
            name = f"{i}.mp4"
            names.append("file " + name)
            cmd = [
                "ffmpeg",
                "-nostdin",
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
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(folder / name),
            ]
            _run_ffmpeg(cmd, "story beat", 600)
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
