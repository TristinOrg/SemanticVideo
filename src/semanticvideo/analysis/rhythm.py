"""Estimate a steady musical pulse from a bounded local mono preview."""

import math
import subprocess
from pathlib import Path
from statistics import median


def tempo(energy: list[float], hz: int = 100) -> float:
    """Normalized onset autocorrelation over 60-180 BPM."""
    if len(energy) < hz * 4:
        raise ValueError("at least four seconds of music required")
    rises = [max(0.0, x - y) for x, y in zip(energy[1:], energy[:-1], strict=True)]
    floor = median(rises)
    rises = [max(0.0, r - floor) for r in rises]

    def strength(lag: int) -> float:
        left, right = rises[:-lag], rises[lag:]
        denom = math.sqrt(sum(x * x for x in left) * sum(y * y for y in right))
        if denom == 0:
            return 0.0
        return sum(x * y for x, y in zip(left, right, strict=True)) / denom

    candidates = range(math.ceil(hz / 3), hz + 1)
    lag = max(candidates, key=strength)
    if strength(lag) < 0.12:
        raise ValueError("no reliable tempo found")
    return round(60 * hz / lag, 3)


def estimate_bpm(music: Path, executable: str = "ffmpeg") -> float:
    if not music.is_file():
        raise ValueError("music source must be local")
    result = subprocess.run(
        [
            executable,
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(music),
            "-t",
            "120",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "u8",
            "-",
        ],
        capture_output=True,
        timeout=180,
    )
    if result.returncode:
        raise ValueError("unable to decode music")
    raw = result.stdout
    return tempo(
        [
            math.log1p(sum((v - 128) ** 2 for v in raw[i : i + 80]))
            for i in range(0, len(raw) - 79, 80)
        ]
    )
