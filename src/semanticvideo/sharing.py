"""Build a small share copy by inclusion, without mutating the local manifest."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from semanticvideo.schema import (
    Annotation,
    AnnotationStatus,
    MediaInfo,
    Provenance,
    ProvenanceSource,
    QualityAnnotation,
    SceneAnnotation,
    SceneInfo,
    Segment,
    SemanticSummary,
    SemanticVideoDocument,
    SummaryLevel,
    VideoStream,
)
from semanticvideo.studio import export_studio


def share_copy(
    document: SemanticVideoDocument, *, reviewed_text: bool = False
) -> SemanticVideoDocument:
    """Keep durations, dimensions, segment timings and quality. Text is opt-in."""
    now = datetime.now(UTC)
    return _project(document, reviewed_text, now, uuid4().hex)


def _project(
    doc: SemanticVideoDocument, reviewed: bool, now: datetime, key: str
) -> SemanticVideoDocument:
    video = next(x for x in doc.media.streams if isinstance(x, VideoStream))
    stream = VideoStream(
        id="video", index=0, codec="withheld", width=video.width, height=video.height
    )
    annotations: list[Annotation] = []
    mapping: dict[str, str] = {}
    origin = (Provenance(source=ProvenanceSource.IMPORT, generated_at=now),)
    for row in doc.annotations:
        if row.status == AnnotationStatus.REJECTED:
            continue
        identifier = f"item.{len(annotations) + 1}"
        if isinstance(row, QualityAnnotation):
            annotations.append(
                QualityAnnotation(
                    id=identifier,
                    time_range=row.time_range,
                    status=row.status,
                    claim_nature=row.claim_nature,
                    provenance=origin,
                    value=row.value,
                )
            )
        elif (
            reviewed
            and isinstance(row, SceneAnnotation)
            and row.status
            in {AnnotationStatus.HUMAN_AUTHORED, AnnotationStatus.HUMAN_REVIEWED}
        ):
            annotations.append(
                SceneAnnotation(
                    id=identifier,
                    time_range=row.time_range,
                    status=row.status,
                    claim_nature=row.claim_nature,
                    provenance=origin,
                    value=SceneInfo(summary=row.value.summary or row.value.description),
                )
            )
        else:
            continue
        mapping[row.id] = identifier
    segments = tuple(
        Segment(
            id=f"segment.{i}",
            kind=s.kind,
            time_range=s.time_range,
            annotation_ids=tuple(mapping[k] for k in s.annotation_ids if k in mapping),
        )
        for i, s in enumerate(doc.segments, 1)
    )
    summaries = tuple(
        SemanticSummary(
            id=f"window.{i}",
            level=SummaryLevel.SHOT,
            text=f"Interval {i}",
            time_range=s.time_range,
        )
        for i, s in enumerate(segments, 1)
        if not s.annotation_ids
    )
    return SemanticVideoDocument(
        document_id=f"shared.{key}",
        generated_at=now,
        media=MediaInfo(
            id="withheld",
            uri="source-withheld",
            duration=doc.media.duration,
            streams=(stream,),
        ),
        segments=segments,
        annotations=tuple(annotations),
        summaries=summaries,
    )


def check_share(
    document: SemanticVideoDocument, *, reviewed_text: bool = False
) -> None:
    """Reject anything that is not an exact projection onto the allowed fields."""
    from uuid import UUID

    key = document.document_id.removeprefix("shared.")
    if UUID(key).hex != key or document != _project(
        document, reviewed_text, document.generated_at, key
    ):
        raise ValueError("not a restricted share copy")


def export_share(
    doc: SemanticVideoDocument, output: Path, *, reviewed_text: bool = False
) -> None:
    """Create a new file, refusing existing targets, including the original sidecar."""
    shared = share_copy(doc, reviewed_text=reviewed_text)
    check_share(shared, reviewed_text=reviewed_text)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix.lower() == ".html":
        export_studio(shared, output)
    elif output.suffix.lower() == ".json":
        with output.open("x", encoding="utf-8") as stream:
            stream.write(shared.model_dump_json(exclude_none=True))
    else:
        raise ValueError("choose a new .html or .json output")
