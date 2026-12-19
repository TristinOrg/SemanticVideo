"""Estimate image translation and temporal changes on small local previews."""

import subprocess
from itertools import pairwise
from pathlib import Path
from statistics import mean

from PIL import Image, ImageChops, ImageStat

from semanticvideo.schema import RationalTime, TimeRange


def translations(raw: bytes) -> list[tuple[int, int, float]]:
    size = 64 * 36
    previous = None
    samples = []
    for i in range(0, len(raw) - size + 1, size):
        frame = Image.frombytes("L", (64, 36), raw[i : i + size])
        if previous is not None:
            region = previous.crop((3, 3, 61, 33))

            def error(
                x: int, y: int, image: Image.Image = frame, ref: Image.Image = region
            ) -> float:
                delta = ImageChops.difference(
                    ref, image.crop((3 + x, 3 + y, 61 + x, 33 + y))
                )
                return float(ImageStat.Stat(delta).mean[0])

            base = error(0, 0)
            x = y = 0
            if base > 2:
                best, x, y = min(
                    (error(a, b), a, b) for a in range(-3, 4) for b in range(-3, 4)
                )
                if best > base * 0.72:
                    x = y = 0
            samples.append((x, y, min(1.0, base / 28)))
        previous = frame
    return samples


def scan_motion(
    path: Path, executable: str, timeout: float
) -> list[tuple[int, int, float]]:
    result = subprocess.run(
        [
            executable,
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(path),
            "-an",
            "-vf",
            "fps=5,scale=64:36",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=timeout,
    )
    return translations(result.stdout)


def movement(
    samples: list[tuple[int, int, float]], span: TimeRange
) -> tuple[float, float | None, str | None]:
    import math

    rows = samples[
        max(0, math.ceil(span.start_fraction * 5 - 0.5)) : max(
            0, math.ceil(span.end_fraction * 5 - 1.5)
        )
    ]
    motion = round(mean(r[2] for r in rows), 4) if rows else 0.0
    if len(rows) < 2:
        return motion, None, None
    changes = [math.hypot(x - a, y - b) for (x, y, _), (a, b, _) in pairwise(rows)]
    stability = round(1 / (1 + mean(changes)), 4)
    dx = mean(r[0] for r in rows)
    dy = mean(r[1] for r in rows)
    direction = None
    if stability < 0.45:
        direction = "irregular translation"
    elif max(abs(dx), abs(dy)) > 0.55:
        direction = "horizontal pan" if abs(dx) > abs(dy) else "vertical tilt"
    elif motion < 0.1:
        direction = "static"
    elif all(x == y == 0 for x, y, _ in rows):
        return motion, None, None
    return motion, stability, direction


def active_frame(
    span: TimeRange, samples: list[tuple[int, int, float]]
) -> RationalTime:
    """Keep the configured cadence for short windows. Seek sustained activity in long ones."""
    import math

    if span.duration_fraction <= 3:
        return span.start
    first = max(0, math.ceil(5 * span.start_fraction))
    stop = min(len(samples), math.floor(5 * span.end_fraction) - 2)

    def score(i: int) -> float:
        return sum(
            min(0.5, v) for _, _, v in samples[max(first, i - 1) : min(i + 2, stop)]
        )

    best = max(range(first, stop), key=score, default=None)
    if best is None or score(best) < 0.12:
        return span.start
    return RationalTime(value=2 * best + 3, rate=10)
