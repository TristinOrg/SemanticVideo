"""Run the extracted desktop client against a local multimodal llama-server."""

import argparse
import json
import subprocess
import time
from pathlib import Path


def benchmark(runtime, videos, output, port, model):
    config = {
        "provider": "compatible",
        "url": f"http://127.0.0.1:{port}/v1",
        "key": "",
        "model": "",
        "limit": 6,
    }

    def run(*args):
        start = time.perf_counter()
        process = subprocess.run(
            [runtime / "python.exe", "-I", "-B", "-m", *args],
            input=json.dumps(config).encode(),
            capture_output=True,
            timeout=600,
        )
        if not process.stdout:
            process.check_returncode()
            raise RuntimeError("missing worker response")
        data = json.loads(process.stdout.splitlines()[-1])
        if "error" in data:
            raise RuntimeError(data["error"])
        process.check_returncode()
        return data, round(time.perf_counter() - start, 2)

    available, _ = run("vision", "list")
    if model not in available["models"]:
        raise ValueError(f"Choose one of {available['models']}")
    config["model"] = model
    test, elapsed = run("vision", "test")
    print("Test image", test["text"], elapsed, flush=True)
    records = []
    for name in ("car-detection", "bottle-detection"):
        directory = output / name
        directory.mkdir(exist_ok=False, parents=True)
        data, elapsed = run("worker", videos / (name + ".mp4"), directory, "--settings")
        manifest = json.loads(
            (directory / "video.semantic.json").read_text(encoding="utf8")
        )
        annotations = [a for a in manifest["annotations"] if a["kind"] == "scene"]
        cards = data["cards"]
        if not 0 < len(cards) == len(annotations) <= config["limit"]:
            raise ValueError("unexpected sample count")
        if not (directory / "Studio.html").is_file():
            raise ValueError("missing report")
        for item, card in zip(annotations, cards, strict=True):
            if (
                item["value"]["summary"] != card["labels"]
                or not (directory / card["image"]).is_file()
            ):
                raise ValueError("missing or inconsistent evidence")
        records.append(
            dict(
                video=name,
                duration=round(data["duration"], 2),
                frames=len(cards),
                seconds=elapsed,
            )
        )
        print(records[-1], flush=True)
    (output / "measurements.json").write_text(
        json.dumps(dict(model=model, clips=records), indent=2) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("videos", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=18435)
    parser.add_argument("--model", required=True)
    benchmark(**vars(parser.parse_args()))
