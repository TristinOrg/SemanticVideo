"""Compare a released Windows SDK with the checkout using one FFmpeg build."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter


def run(runtime: Path, clip: Path, checkout: bool, interval: float) -> None:
    if checkout:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from semanticvideo.analysis.pipeline import analyze_video
    from semanticvideo.providers.local import Offline
    from semanticvideo.storage import verify

    count = 0

    def audit(event, args):
        nonlocal count
        if event != "subprocess.Popen":
            return
        # Windows supplies a single quoted command line when executable is None.
        binary = runtime / "media-tools/ffmpeg.exe"
        if args[0] == str(binary) or str(args[1]).startswith(
            subprocess.list2cmdline([str(binary)]) + " "
        ):
            count += 1

    sys.addaudithook(audit)
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)
        runs = []
        for _ in range(2):
            count = 0
            start = perf_counter()
            doc = analyze_video(
                clip,
                describer=Offline(),
                interval_seconds=interval,
                ffmpeg_executable=str(runtime / "media-tools/ffmpeg.exe"),
                ffprobe_executable=str(runtime / "media-tools/ffprobe.exe"),
                include={"technical", "checksum"},
                evidence_directory=dest,
                artifact_uri_base=dest,
                cache_path=dest / "cache.sqlite",
            )
            elapsed = perf_counter() - start
            if verify(doc, dest):
                raise ValueError("evidence verification failed")
            evidence = [(x.time_range.start.seconds, x.checksum) for x in doc.artifacts]
            runs.append(
                dict(
                    seconds=round(elapsed, 3),
                    frames=len(evidence),
                    ffmpeg=count,
                    hits=doc.analysis_runs[0].parameters["cache_hits"],
                    digest=hashlib.sha256(json.dumps(evidence).encode()).hexdigest(),
                )
            )
        print(json.dumps(runs), flush=True)


def compare(runtime: Path, clip: Path, interval: float, repeats: int) -> None:
    expected = None
    for n in range(repeats):
        for label in ["release", "checkout"] if n % 2 == 0 else ["checkout", "release"]:
            args = [
                runtime / "python.exe",
                "-I",
                "-B",
                Path(__file__).resolve(),
                runtime,
                clip,
                "--measure",
                label,
                "--interval",
                str(interval),
            ]
            measurements = json.loads(subprocess.check_output(args))
            for row in measurements:
                expected = expected or row["digest"]
                if row["digest"] != expected:
                    raise ValueError("evidence timestamps or bytes changed")
            print(
                json.dumps(
                    {
                        "sample": n + 1,
                        "sdk": label,
                        "cold": measurements[0],
                        "cached": measurements[1],
                    }
                ),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("clip", type=Path)
    parser.add_argument("--interval", type=float, default=2)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument(
        "--measure", choices=["release", "checkout"], help=argparse.SUPPRESS
    )
    options = parser.parse_args()
    if options.measure:
        run(
            options.runtime,
            options.clip,
            options.measure == "checkout",
            options.interval,
        )
    else:
        compare(
            options.runtime.resolve(),
            options.clip.resolve(),
            options.interval,
            options.repeats,
        )
