"""Optional YAMNet inference over bounded local audio chunks."""

import csv
import subprocess
from collections.abc import Iterator
from datetime import UTC, datetime
from fractions import Fraction
from importlib import import_module
from pathlib import Path

from semanticvideo.analysis.incremental import exact
from semanticvideo.schema import (
    AnnotationStatus,
    AudioAnnotation,
    AudioContentType,
    AudioInfo,
    GeneratorInfo,
    Provenance,
    ProvenanceSource,
    TimeRange,
)
from semanticvideo.storage import fingerprint


def classify(
    source: Path,
    model: Path,
    labels: Path,
    duration: Fraction,
    executable: str,
    timeout: float,
) -> Iterator[AudioAnnotation]:
    try:
        ort = import_module("onnxruntime")
        np = import_module("numpy")
    except ImportError as exc:
        raise ValueError("install numpy and onnxruntime for YAMNet") from exc
    with labels.open(encoding="utf-8-sig") as handle:
        names = {
            int(row["index"]): row["display_name"] for row in csv.DictReader(handle)
        }
    if set(names) != set(range(521)):
        raise ValueError("expected 521 YAMNet class names")
    session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    origin = Provenance(
        source=ProvenanceSource.LOCAL_MODEL,
        generated_at=datetime.now(UTC),
        generator=GeneratorInfo(name="YAMNet", version="1", model=fingerprint(model)),
    )
    for offset in range(0, int(duration) + 1, 30):
        if offset >= duration:
            break
        cmd = [
            executable,
            "-nostdin",
            "-v",
            "error",
            "-ss",
            str(offset),
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(source),
            "-t",
            "30",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "f32le",
            "-",
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if result.returncode:
            raise ValueError("no decodable audio for YAMNet")
        waveform = np.frombuffer(result.stdout, dtype="<f4")
        if not len(waveform):
            continue
        scores = session.run(
            [session.get_outputs()[0].name], {session.get_inputs()[0].name: waveform}
        )[0]
        if scores.ndim != 2 or scores.shape[1] != 521:
            raise ValueError("unexpected YAMNet output")
        for i, row in enumerate(scores):
            start = offset + Fraction(i * 48, 100)
            end = min(
                duration,
                start + Fraction(96, 100),
                offset + Fraction(len(waveform), 16000),
            )
            k = int(row.argmax())
            if end <= start or row[k] < 0.35:
                continue
            label = names[k]
            kind = {
                "Music": AudioContentType.MUSIC,
                "Speech": AudioContentType.SPEECH,
                "Silence": AudioContentType.SILENCE,
            }.get(label, AudioContentType.MIXED)
            yield AudioAnnotation(
                id=f"yamnet.{offset}.{i}",
                status=AnnotationStatus.MACHINE_GENERATED,
                time_range=TimeRange(start=exact(start), duration=exact(end - start)),
                confidence=float(row[k]),
                provenance=(origin,),
                value=AudioInfo(type=kind, sound_events=(label,), summary=label),
            )
