"""Deterministic FFmpeg shot detection and representative-frame extraction."""

from __future__ import annotations

import math
import re
import subprocess
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

from semanticvideo.errors import FFmpegExecutionError, FFmpegNotFoundError
from semanticvideo.schema import RationalTime, TimeRange

_PTS_TIME = re.compile(r"pts_time:(?P<seconds>[0-9]+(?:\.[0-9]+)?)")


def detect_shot_boundaries(
    path: Path,
    *,
    executable: str = "ffmpeg",
    threshold: float = 0.3,
    timeout_seconds: float = 300,
) -> tuple[Fraction, ...]:
    """Return FFmpeg scene-change timestamps, excluding media start and end."""

    if not 0 < threshold < 1:
        raise ValueError("scene threshold must be between zero and one")
    command = [
        executable,
        "-nostdin",
        "-hide_banner",
        "-v",
        "info",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(path),
        "-an",
        "-vf",
        f"select='gt(scene,{threshold:g})',showinfo",
        "-f",
        "null",
        "-",
    ]
    completed = _run_ffmpeg(command, "shot detection", timeout_seconds)
    boundaries = {
        Fraction(match.group("seconds"))
        for match in _PTS_TIME.finditer(completed.stderr)
    }
    return tuple(sorted(boundary for boundary in boundaries if boundary > 0))


def build_shot_ranges(
    duration: RationalTime,
    boundaries: tuple[Fraction, ...],
    *,
    minimum_duration: float = 0.5,
) -> tuple[TimeRange, ...]:
    """Convert noisy scene changes into contiguous, minimum-length shot ranges."""

    if minimum_duration <= 0:
        raise ValueError("minimum shot duration must be greater than zero")
    end = duration.fraction
    minimum = Fraction(str(minimum_duration))
    cuts = [Fraction(0)]
    for boundary in boundaries:
        if boundary >= end or boundary - cuts[-1] < minimum:
            continue
        cuts.append(boundary)
    if len(cuts) > 1 and end - cuts[-1] < minimum:
        cuts.pop()
    cuts.append(end)
    return tuple(
        TimeRange(start=_time(start), duration=_time(stop - start))
        for start, stop in pairwise(cuts)
    )


def representative_time(time_range: TimeRange) -> RationalTime:
    """Choose the temporal midpoint as a stable representative frame."""

    return _time(time_range.start_fraction + time_range.duration_fraction / 2)


def representative_times(
    time_range: TimeRange, *, count: int = 3
) -> tuple[RationalTime, ...]:
    """Sample evenly inside a shot so models can observe temporal change."""

    if not 1 <= count <= 9:
        raise ValueError("representative frame count must be between 1 and 9")
    return tuple(
        _time(
            time_range.start_fraction
            + time_range.duration_fraction * Fraction(index, count + 1)
        )
        for index in range(1, count + 1)
    )


def adaptive_representative_times(
    time_range: TimeRange,
    *,
    minimum_count: int = 3,
    maximum_count: int = 9,
    maximum_interval_seconds: float = 8.0,
) -> tuple[RationalTime, ...]:
    """Scale evidence density with shot duration while keeping a hard bound."""

    if not 1 <= minimum_count <= maximum_count <= 9:
        raise ValueError("adaptive frame counts must satisfy 1 <= min <= max <= 9")
    if maximum_interval_seconds <= 0:
        raise ValueError("maximum frame interval must be greater than zero")
    desired = math.ceil(float(time_range.duration_fraction) / maximum_interval_seconds)
    count = max(minimum_count, min(maximum_count, desired))
    return representative_times(time_range, count=count)


def extract_frame(
    path: Path,
    timestamp: RationalTime,
    output: Path,
    *,
    executable: str = "ffmpeg",
    timeout_seconds: float = 60,
) -> None:
    """Extract one JPEG frame without invoking a shell."""

    seconds = f"{timestamp.seconds:.6f}"
    command = [
        executable,
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-y",
        "-ss",
        seconds,
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(path),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(output),
    ]
    _run_ffmpeg(command, "frame extraction", timeout_seconds)
    if not output.is_file() or output.stat().st_size == 0:
        raise FFmpegExecutionError("frame extraction", 0, "no frame was written")


def _run_ffmpeg(
    command: list[str], operation: str, timeout_seconds: float
) -> subprocess.CompletedProcess[str]:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            check=False,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
    except FileNotFoundError as error:
        raise FFmpegNotFoundError(
            f"ffmpeg executable was not found: {command[0]!r}"
        ) from error
    except subprocess.TimeoutExpired as error:
        raise FFmpegExecutionError(
            operation, -1, f"timed out after {timeout_seconds:g} seconds"
        ) from error
    if completed.returncode != 0:
        raise FFmpegExecutionError(operation, completed.returncode, completed.stderr)
    return completed


def _time(value: Fraction) -> RationalTime:
    return RationalTime(value=value.numerator, rate=value.denominator)


def extract_batch(
    path: Path,
    times: tuple[RationalTime, ...],
    outputs: tuple[Path, ...],
    *,
    executable: str = "ffmpeg",
    timeout_seconds: float = 60,
) -> None:
    """Decode a contiguous group once and select each first frame at or after t."""
    if not times or len(times) != len(outputs) or len(times) > 32:
        raise ValueError("expected 1 to 32 frame targets")
    start = min(t.fraction for t in times)
    n = len(times)
    graph = f"[0:v:0]split={n}" + "".join(f"[v{i}]" for i in range(n))
    for i, t in enumerate(times):
        graph += (
            f";[v{i}]trim=start={float(t.fraction - start):.9f}"
            f",setpts=PTS-STARTPTS[o{i}]"
        )
    cmd = [
        executable,
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-ss",
        f"{float(start):.9f}",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(path),
        "-filter_complex",
        graph,
    ]
    for i, target in enumerate(outputs):
        cmd.extend(["-map", f"[o{i}]", "-frames:v", "1", "-q:v", "2", str(target)])
    _run_ffmpeg(cmd, "batch extraction", timeout_seconds)
    if any(not p.is_file() or not p.stat().st_size for p in outputs):
        raise FFmpegExecutionError("batch extraction", 0, "missing frames")


def change_samples(
    span: TimeRange,
    base: tuple[RationalTime, ...],
    changes: tuple[Fraction, ...],
    limit: int = 9,
) -> tuple[RationalTime, ...]:
    """Prioritize the least represented change points within a fixed budget."""
    chosen = {t.fraction for t in base}
    candidates = {
        c for c in changes if span.start_fraction < c < span.end_fraction
    } - chosen
    while len(chosen) < limit and candidates:
        point = max(candidates, key=lambda c: (min(abs(c - t) for t in chosen), -c))
        candidates.remove(point)
        chosen.add(point)
    return tuple(_time(t) for t in sorted(chosen))


def motion_scores(
    path: Path, executable: str = "ffmpeg", timeout: float = 300
) -> list[int]:
    """Two thumbnail samples per second. Index i represents the bin center."""
    command = [
        executable,
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(path),
        "-an",
        "-vf",
        "fps=2,scale=64:36",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "-",
    ]
    try:
        output = subprocess.run(
            command, timeout=timeout, check=True, capture_output=True
        ).stdout
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        raise FFmpegExecutionError("motion scan", -1, str(exc)) from exc
    return differences(output, 64 * 36)


def differences(data: bytes, width: int) -> list[int]:
    from PIL import Image, ImageChops

    scores = []
    last = None
    for offset in range(0, len(data) - width + 1, width):
        frame = Image.frombytes("L", (width, 1), data[offset : offset + width])
        score = 0
        if last is not None:
            hist = ImageChops.difference(last, frame).histogram()
            score = sum(n * (v - 12) for v, n in enumerate(hist) if v > 12)
        scores.append(score)
        last = frame
    return scores


def motion_samples(
    span: TimeRange, base: tuple[RationalTime, ...], scores: list[int]
) -> tuple[RationalTime, ...]:
    """Keep the original budget. Select the strongest change in each time bin."""
    if not scores:
        return base
    selected = []
    width = span.duration_fraction / len(base)
    for i, t in enumerate(base):
        a = span.start_fraction + i * width
        b = a + width
        candidates = range(
            max(0, math.ceil(2 * a - Fraction(1, 2))),
            min(len(scores), math.ceil(2 * b - Fraction(1, 2))),
        )
        peak = max(candidates, key=lambda j: scores[j], default=None)
        if peak is not None and scores[peak] > 250:
            selected.append(_time(Fraction(2 * peak + 1, 4)))
        else:
            selected.append(t if a <= t.fraction < b else _time((a + b) / 2))
    return tuple(selected)


def interval_ranges(
    duration: RationalTime,
    cuts: tuple[Fraction, ...],
    interval: float,
    limit: int | None = None,
) -> tuple[TimeRange, ...]:
    """Preserve hard cuts, subdivide long takes and spread a remote frame cap."""
    if not 0.5 <= interval <= 300 or (limit is not None and limit < 1):
        raise ValueError("invalid interval or sample limit")
    step = Fraction(str(interval))
    end = duration.fraction
    starts = []
    for a, b in pairwise((Fraction(0), *cuts, end)):
        t = a
        while t < b:
            starts.append(t)
            t += step
            if b - t < Fraction(1, 5):
                break
    if limit and len(starts) > limit:
        starts = [starts[i * len(starts) // limit] for i in range(limit)]
    return tuple(
        TimeRange(start=_time(a), duration=_time(b - a))
        for a, b in pairwise([*starts, end])
    )
