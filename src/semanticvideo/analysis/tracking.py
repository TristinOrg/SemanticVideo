"""Offline MobileNet-SSD observations and anonymous, short-lived object tracks."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import uuid4

from semanticvideo.analysis.incremental import exact
from semanticvideo.schema import (
    AnalysisRun,
    AnnotationStatus,
    Entity,
    EntityType,
    GeneratorInfo,
    Provenance,
    ProvenanceSource,
    SemanticVideoDocument,
    SpatialRegion,
    SubjectAnnotation,
    SubjectInfo,
    TimeRange,
)
from semanticvideo.storage import fingerprint, relink

VOC = [
    "background",
    "aeroplane",
    "bicycle",
    "bird",
    "boat",
    "bottle",
    "bus",
    "car",
    "cat",
    "chair",
    "cow",
    "diningtable",
    "dog",
    "horse",
    "motorbike",
    "person",
    "pottedplant",
    "sheep",
    "sofa",
    "train",
    "tvmonitor",
]


@dataclass(frozen=True)
class Detection:
    label: str
    score: float
    region: SpatialRegion
    color: tuple[float, ...]


def similarity(a: Detection, b: Detection) -> float:
    if a.label != b.label:
        return 0.0
    x, y = a.region, b.region
    dx = abs(x.x + x.width / 2 - y.x - y.width / 2)
    dy = abs(x.y + x.height / 2 - y.y - y.height / 2)
    distance = float((dx * dx + dy * dy) ** 0.5)
    overlap = sum(min(left, r) for left, r in zip(a.color, b.color, strict=True))
    return 0.55 * overlap + 0.45 * max(0.0, 1 - 2 * distance)


def infer_frame(cv: Any, net: Any, image: Any, threshold: float) -> list[Detection]:
    """Run a single BGR frame through the loaded MobileNet-SSD network."""
    h, w = image.shape[:2]
    net.setInput(cv.dnn.blobFromImage(image, 1 / 127.5, (300, 300), (127.5,) * 3))
    found = []
    for row in net.forward()[0, 0]:
        score = float(row[2])
        if score < threshold:
            continue
        a, b, c, d = (min(1.0, max(0.0, float(n))) for n in row[3:7])
        crop = image[int(b * h) : int(d * h), int(a * w) : int(c * w)]
        if crop.size == 0:
            continue
        hist = cv.calcHist([crop], [0, 1, 2], None, [4, 4, 4], [0, 256] * 3).flatten()
        found.append(
            Detection(
                VOC[int(row[1])],
                score,
                SpatialRegion(x=a, y=b, width=c - a, height=d - b),
                tuple(float(x) for x in hist / hist.sum()),
            )
        )
    return found


def detect(
    source: Path, config: Path, weights: Path, rate: float, threshold: float
) -> Iterator[tuple[Fraction, list[Detection]]]:
    try:
        cv = import_module("cv2")
    except ImportError as exc:
        raise ValueError("install opencv-python-headless<5") from exc
    if not hasattr(cv.dnn, "readNetFromCaffe"):
        raise ValueError("requires OpenCV 4.x with Caffe support")
    net = cv.dnn.readNetFromCaffe(str(config), str(weights))
    video = cv.VideoCapture(str(source))
    try:
        if not video.isOpened():
            raise ValueError("cannot decode local source")
        target = 0.0
        while video.grab():
            time = video.get(cv.CAP_PROP_POS_MSEC) / 1000
            if time < target:
                continue
            target = time + 1 / rate - 1e-6
            ok, image = video.retrieve()
            if not ok:
                raise ValueError("missing video frame")
            found = infer_frame(cv, net, image, threshold)
            yield Fraction(str(time)).limit_denominator(1000000), found
    finally:
        video.release()


def associate(
    doc: SemanticVideoDocument,
    samples: Iterable[tuple[Fraction, list[Detection]]],
    model: str,
    rate: float,
) -> SemanticVideoDocument:
    start = datetime.now(UTC)
    run = "ssd." + uuid4().hex
    previous: dict[str, tuple[Fraction, Detection]] = {}
    entities: list[Entity] = []
    observations: list[SubjectAnnotation] = []
    count = 0
    origin = Provenance(
        source=ProvenanceSource.LOCAL_MODEL,
        generated_at=start,
        generator=GeneratorInfo(name="MobileNet-SSD", version="VOC", model=model),
    )
    for t, items in samples:
        remaining = doc.media.duration.fraction - t
        if remaining <= 0:
            break
        count += 1
        previous = {
            key: pair
            for key, pair in previous.items()
            if float(t - pair[0]) <= max(1.0, 2.1 / rate)
        }
        used: set[str] = set()
        for item in sorted(items, key=lambda i: -i.score):
            match, key = max(
                (
                    (similarity(item, last), k)
                    for k, (_, last) in previous.items()
                    if k not in used
                ),
                default=(0.0, ""),
            )
            if match < 0.62:
                key = f"{run}.{len(entities)}"
                kind = (
                    EntityType.PERSON
                    if item.label == "person"
                    else EntityType.VEHICLE
                    if item.label in {"car", "bus", "bicycle", "train", "motorbike"}
                    else EntityType.OBJECT
                )
                entities.append(Entity(id=key, label=item.label, type=kind))
            used.add(key)
            previous[key] = (t, item)
            observations.append(
                SubjectAnnotation(
                    id=f"hit.{run}.{len(observations)}",
                    time_range=TimeRange(
                        start=exact(t),
                        duration=exact(min(remaining, Fraction(1, 1000000))),
                    ),
                    confidence=item.score,
                    spatial_region=item.region,
                    status=AnnotationStatus.MACHINE_GENERATED,
                    provenance=(origin,),
                    value=SubjectInfo(type="visual", label=item.label, entity_id=key),
                )
            )
    if not count:
        raise ValueError("no frames decoded")
    now = datetime.now(UTC)
    record = AnalysisRun(
        id=run,
        started_at=start,
        completed_at=now,
        analyzer="MobileNet-SSD",
        analyzer_version="VOC",
        annotation_ids=tuple(o.id for o in observations),
        parameters={"samples": count, "rate": rate, "model": model},
    )
    return SemanticVideoDocument.model_validate(
        doc.model_dump()
        | {
            "generated_at": now,
            "analysis_runs": (*doc.analysis_runs, record),
            "entities": (*doc.entities, *entities),
            "annotations": (*doc.annotations, *observations),
        }
    )


def track_video(
    doc: SemanticVideoDocument,
    config: Path,
    weights: Path,
    rate: float,
    threshold: float,
) -> SemanticVideoDocument:
    source = Path(doc.media.uri)
    if not source.is_file():
        raise ValueError("expected a local video")
    if doc.media.checksum:
        relink(doc, source)
    return associate(
        doc,
        detect(source, config, weights, rate, threshold),
        fingerprint(weights),
        rate,
    )
