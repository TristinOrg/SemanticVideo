"""Run from checkout with python benchmarks/real_video.py MEDIA_DIR > result.json."""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
from pathlib import Path
from time import perf_counter

from semanticvideo.analysis.pipeline import analyze_video
from semanticvideo.library import Library
from semanticvideo.providers.local import Offline
from semanticvideo.retrieval import search
from semanticvideo.schema import SemanticVideoDocument
from semanticvideo.storage import fingerprint

# Manually labeled one-second bins, inspecting the frame at each bin center.
# Half-open intervals mark visible cars and pineapples, respectively.
LABELS = {
    "car-detection": [(5, 9), (14, 19), (25, 28)],
    "person-bicycle-car-detection": [(14, 19), (44, 49)],
    "fruit-and-vegetable-detection": [(5, 7), (20, 22), (23, 27), (56, 59)],
}
NAMES = [
    "bottle-detection",
    "car-detection",
    "classroom",
    "fruit-and-vegetable-detection",
    "person-bicycle-car-detection",
]


def covered(name: str, doc: SemanticVideoDocument) -> int:
    times = [t.seconds for s in doc.segments for t in s.representative_times]
    return sum(any(a <= t < b for t in times) for a, b in LABELS.get(name, []))


def measure(source: Path, out: Path) -> dict[str, object]:
    runs: dict[str, list[float]] = {"cold": [], "warm": [], "motion": [], "batch": []}
    counts = {}
    hits = {}
    duration = 0.0
    for i in range(3):
        for mode in runs:
            db = out / f"{source.stem}-{i}.db" if mode in {"cold", "warm"} else None
            start = perf_counter()
            doc = analyze_video(
                source,
                describer=Offline(),
                cache_path=db,
                motion_frames=mode == "motion",
                batch_frames=mode == "batch",
                scene_threshold=0.3,
                frames_per_shot=3,
            )
            runs[mode].append(round(perf_counter() - start, 4))
            duration = doc.media.duration.seconds
            counts[mode] = sum(len(s.representative_times) for s in doc.segments)
            hits[mode] = covered(source.stem, doc)
            if mode == "warm":
                assert doc.analysis_runs[0].parameters["description_calls"] == 0
        print(source.name, i + 1, file=sys.stderr, flush=True)
    return {
        "duration_s": duration,
        "sha256": fingerprint(source),
        "timings_s": runs,
        "median_s": {k: statistics.median(v) for k, v in runs.items()},
        "frames": counts,
        "event_hits": hits,
        "events": len(LABELS.get(source.stem, [])),
    }


def retrieval(out: Path) -> dict[str, object]:
    import tracemalloc

    doc = SemanticVideoDocument.model_validate_json(
        (
            Path(__file__).resolve().parents[1]
            / "examples/japan-trip/GX010231.semantic.json"
        ).read_bytes()
    )
    from semanticvideo.schema import SemanticMoment

    db = Library(out / "library.sqlite")
    file = out / "retrieval.json"
    rows = tuple(
        SemanticMoment(
            id=f"m{i}",
            summary=f"Shibuya walk take {i:05d}",
            time_range=doc.segments[0].time_range,
        )
        for i in range(10000)
    )
    file.write_bytes(
        doc.model_copy(update={"moments": rows}).model_dump_json().encode()
    )
    n = db.ingest(file)
    results: dict[str, object] = {"records": n}
    for key in ("scan", "indexed"):
        times = []
        for i in range(11):
            query = f"{i * 911:05d}"
            start = perf_counter()
            hits = search(
                db.records() if key == "scan" else db.candidates(query), query
            )
            times.append((perf_counter() - start) * 1000)
            assert hits[0].record.source_id == f"m{i * 911}"
        tracemalloc.start()
        search(db.records() if key == "scan" else db.candidates("05273"), "05273")
        results[key] = {
            "median_ms": round(statistics.median(times[1:]), 3),
            "peak_python_bytes": tracemalloc.get_traced_memory()[1],
        }
        tracemalloc.stop()
    return results


if __name__ == "__main__":
    base = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp)
        report = {name: measure(base / (name + ".mp4"), output) for name in NAMES}
        print(json.dumps({"video": report, "search": retrieval(output)}, indent=2))
