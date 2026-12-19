"""Time the same local video across desktop workers and verify frame parity."""

import argparse
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path


def measure(runtime, video, output, mode, interval):
    runtime = runtime.resolve()
    env = dict(
        os.environ,
        PATH=str(runtime)
        + os.pathsep
        + str(Path(os.environ["SYSTEMROOT"]) / "System32"),
    )
    command = [runtime / "python.exe", "-I", "-B", "-m", "worker"]
    if mode == "baseline":
        command.extend([video, output / "baseline", "--settings"])
    else:
        command.append("--session")
        if mode == "cpu":
            command.append("--cpu")
    start = time.perf_counter()
    with subprocess.Popen(
        command, cwd=runtime, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as worker:
        try:
            for run in (
                ["baseline"]
                if mode == "baseline"
                else [mode + "-first", mode + "-repeat"]
            ):
                folder = output / mode / run
                config = {
                    "interval": interval,
                    "provider": "bundled",
                    "folder": str(folder),
                    "source": str(video),
                }
                worker.stdin.write((json.dumps(config) + "\n").encode())
                worker.stdin.flush()
                for line in worker.stdout:
                    item = json.loads(line)
                    if "error" in item:
                        raise RuntimeError(item["error"])
                    if "cards" in item:
                        break
                else:
                    raise RuntimeError("worker stopped without reporting captions")
                elapsed = time.perf_counter() - start
                if mode != "baseline" and item["loads"] != 1:
                    raise ValueError("unexpected model reload")
                doc = json.loads(
                    (folder / "video.semantic.json").read_text(encoding="utf8")
                )
                frames = []
                scenes = [a for a in doc["annotations"] if a["kind"] == "scene"]
                for a, card in zip(scenes, item["cards"], strict=True):
                    if (
                        not card["labels"].strip()
                        or card["labels"] != a["value"]["summary"]
                    ):
                        raise ValueError("missing caption")
                    digest = hashlib.sha256(
                        (folder / card["image"]).read_bytes()
                    ).hexdigest()
                    frames.append((card["time"], digest))
                if not frames or not (folder / "Studio.html").exists():
                    raise ValueError("incomplete report")
                row = dict(
                    run=run,
                    backend=item.get("backend", "CPU"),
                    seconds=round(elapsed, 2),
                    frames=len(frames),
                    cache_hits=doc["analysis_runs"][0]["parameters"].get(
                        "cache_hits", 0
                    ),
                    entities=len(doc.get("entities", [])),
                    highlights=len(doc.get("moments", [])),
                    clips=sum(len(p["clips"]) for p in doc.get("edit_plans", [])),
                    loads=item.get("loads", len(frames)),
                )
                print(row, flush=True)
                yield row, frames
                start = time.perf_counter()
        finally:
            worker.stdin.close()
            try:
                worker.wait(timeout=15)
            except subprocess.TimeoutExpired:
                worker.kill()


def compare(runtime, video, output, baseline, interval):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    results = []
    reference = None
    modes = [("auto", runtime), ("cpu", runtime)]
    if baseline:
        modes.insert(0, ("baseline", baseline))
    for mode, folder in modes:
        for row, frames in measure(folder, video.resolve(), output, mode, interval):
            if reference is not None and frames != reference:
                raise ValueError("sample timestamps or preview bytes changed")
            results.append(row)
            reference = frames
    metadata = dict(video=video.name, interval_seconds=interval, results=results)
    (output / "measurements.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--interval", type=float, default=2)
    compare(**vars(parser.parse_args()))
