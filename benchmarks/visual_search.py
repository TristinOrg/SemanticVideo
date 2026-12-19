"""Optional real local retrieval smoke test on the five Intel clips."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from semanticvideo.analysis.pipeline import analyze_video
from semanticvideo.providers.local import Offline
from semanticvideo.vectors import LocalEncoder, embed_frames, nearest

cases = {
    "bottle-detection": "water bottles on a table",
    "car-detection": "a car in a parking lot",
    "classroom": "students sitting in a classroom",
    "fruit-and-vegetable-detection": "pineapple on a conveyor belt",
    "person-bicycle-car-detection": "a car in a parking lot",
}


def benchmark(base: Path, model: Path) -> None:
    encoder = LocalEncoder(model)
    rows = []
    timings = []
    with TemporaryDirectory() as d:
        for name in cases:
            folder = Path(d) / name
            doc = analyze_video(
                base / f"{name}.mp4",
                describer=Offline(),
                motion_frames=True,
                evidence_directory=folder,
            )
            start = perf_counter()
            rows.extend(embed_frames(doc, folder, encoder.name, encoder.encode))
            timings.append(perf_counter() - start)
        rankings = {}
        for text in dict.fromkeys(cases.values()):
            hits = nearest(rows, encoder.encode(text), encoder.name)
            rankings[text] = [Path(h.record.media_uri).stem for h in hits[:3]]
        print(
            json.dumps(
                {
                    "frames": len(rows),
                    "embedding_s": timings,
                    "top3": rankings,
                    "top1_correct": sum(
                        cases[order[0]] == text
                        for text, order in rankings.items()
                        if order
                    ),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    benchmark(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
