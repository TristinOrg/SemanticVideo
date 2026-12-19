"""Measure motion while streaming small grayscale previews from FFmpeg."""

import math
import subprocess
from collections.abc import Generator, Iterable, Iterator
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryFile
from threading import Timer

from PIL import Image, ImageChops

from semanticvideo.errors import FFmpegExecutionError, FFmpegNotFoundError
from semanticvideo.schema import RationalTime, TimeRange

_PREVIEW_SIZE = (64, 36)


def preview_frames(
    path: Path, executable: str, timeout: float, fps: int
) -> Iterator[Image.Image]:
    """Retain only the current raw frame. Scores are much smaller than previews."""
    command = [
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
        f"fps={fps},scale=64:36",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "-",
    ]
    return _stream(command, timeout)


def _stream(command: list[str], timeout: float) -> Generator[Image.Image]:
    size = math.prod(_PREVIEW_SIZE)
    # Spool diagnostics separately so a full stderr pipe cannot block the decoder.
    with TemporaryFile() as errors:
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors
            )
        except FileNotFoundError as error:
            raise FFmpegNotFoundError(
                f"ffmpeg executable was not found: {command[0]!r}"
            ) from error
        timed_out = False

        def stop() -> None:
            nonlocal timed_out
            if process.poll() is None:
                timed_out = True
                process.kill()

        with process:
            timer = Timer(timeout, stop)
            timer.start()
            try:
                assert process.stdout is not None
                while data := process.stdout.read(size):
                    if len(data) < size:
                        break
                    yield Image.frombytes("L", _PREVIEW_SIZE, data)
                code = process.wait()
            finally:
                timer.cancel()
                timer.join()
                if process.poll() is None:
                    process.kill()
            if timed_out:
                raise FFmpegExecutionError(
                    "motion scan", -1, f"timed out after {timeout:g} seconds"
                )
            if code:
                errors.seek(max(0, errors.tell() - 4096))
                raise FFmpegExecutionError(
                    "motion scan", code, errors.read(4096).decode("utf8", "replace")
                )
            if data:
                raise FFmpegExecutionError("motion scan", 0, "incomplete thumbnail")


def translations(raw: bytes) -> list[tuple[int, int, float]]:
    size = math.prod(_PREVIEW_SIZE)
    return _translations(
        Image.frombytes("L", _PREVIEW_SIZE, raw[i : i + size])
        for i in range(0, len(raw) - size + 1, size)
    )


def _translations(frames: Iterable[Image.Image]) -> list[tuple[int, int, float]]:
    samples = []
    for previous, frame in pairwise(frames):
        region = previous.crop((3, 3, 61, 33))

        def error(
            x: int, y: int, image: Image.Image = frame, ref: Image.Image = region
        ) -> float:
            delta = ImageChops.difference(
                ref, image.crop((3 + x, 3 + y, 61 + x, 33 + y))
            )
            # At 58x30, summing the grayscale bytes avoids building 49 histograms.
            return sum(delta.tobytes()) / (58 * 30)

        base = error(0, 0)
        x = y = 0
        if base > 2:
            best, x, y = min(
                (error(a, b), a, b) for a in range(-3, 4) for b in range(-3, 4)
            )
            if best > base * 0.72:
                x = y = 0
        samples.append((x, y, min(1.0, base / 28)))
    return samples


def scan_motion(
    path: Path, executable: str, timeout: float
) -> list[tuple[int, int, float]]:
    return _translations(preview_frames(path, executable, timeout, 5))


def movement(
    samples: list[tuple[int, int, float]], span: TimeRange
) -> tuple[float, float | None, str | None]:
    # Sample i describes the transition between centers (i+.5)/5 and (i+1.5)/5.
    first = max(0, math.ceil(span.start_fraction * 5 - Fraction(1, 2)))
    stop = min(len(samples), math.ceil(span.end_fraction * 5 - Fraction(3, 2)))
    count = stop - first
    if count <= 0:
        return 0.0, None, None

    dx = dy = 0
    motion = changes = 0.0
    for i in range(first, stop):
        x, y, change = samples[i]
        dx += x
        dy += y
        motion += change
        if i > first:
            a, b, _ = samples[i - 1]
            changes += math.hypot(x - a, y - b)
    motion = round(motion / count, 4)
    if count < 2:
        return motion, None, None
    stability = round(1 / (1 + changes / (count - 1)), 4)
    direction = None
    if stability < 0.45:
        direction = "irregular translation"
    elif max(abs(dx), abs(dy)) / count > 0.55:
        direction = "horizontal pan" if abs(dx) > abs(dy) else "vertical tilt"
    elif motion < 0.1:
        direction = "static"
    elif changes == 0 and dx == dy == 0:
        return motion, None, None
    return motion, stability, direction


def active_frame(
    span: TimeRange, samples: list[tuple[int, int, float]]
) -> RationalTime:
    """Prefer sustained activity in long windows."""

    if span.duration_fraction <= 3:
        return span.start
    first = max(0, math.ceil(5 * span.start_fraction))
    stop = min(len(samples), math.floor(5 * span.end_fraction) - 2)

    def score(i: int) -> float:
        return sum(
            min(0.5, samples[j][2]) for j in range(max(first, i - 1), min(i + 2, stop))
        )

    best = max(range(first, stop), key=score, default=None)
    if best is None or score(best) < 0.12:
        return span.start
    return RationalTime(value=2 * best + 3, rate=10)
