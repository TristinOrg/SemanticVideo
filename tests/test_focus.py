from pathlib import Path

import pytest

from semanticvideo.analysis.registry import Analyzer, Registry


def test_registry() -> None:
    registry = Registry()
    size = Analyzer(lambda path, _: path.stat().st_size)
    registry.register("size", size)
    with pytest.raises(ValueError):
        registry.register("size", size)


def test_graph(tmp_path: Path) -> None:
    registry = Registry()
    registry.register("size", Analyzer(lambda p, _: p.stat().st_size))
    registry.register("label", Analyzer(lambda p, r: str(r["size"]), ("size",)))
    path = tmp_path / "f"
    path.write_bytes(b"abc")
    assert registry.execute(path, ("label",), 2) == {"size": 3, "label": "3"}
    registry.register("self", Analyzer(lambda p, r: None, ("self",)))
    for name in ("self", "unknown"):
        with pytest.raises(ValueError):
            registry.execute(path, (name,))


def test_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    from semanticvideo.analysis.focus import defaults

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess([], 0, b"Tokyo\n"),
    )
    assert defaults().execute(Path("frame"), ("ocr",))["ocr"] == "Tokyo"


def test_best_range() -> None:
    from semanticvideo.analysis.signals import best_range
    from semanticvideo.schema import RationalTime, TimeRange

    def t(i: int) -> RationalTime:
        return RationalTime(value=i, rate=1)

    result = best_range(
        TimeRange(start=t(0), duration=t(8)), (t(2), t(4), t(6)), (0.1, 0.9, 0.1)
    )
    assert result.start == t(3) and result.duration == t(2)


def test_visual_changes() -> None:
    from semanticvideo.analysis.events import visual_changes
    from semanticvideo.schema import RationalTime

    times = tuple(RationalTime(value=i, rate=1) for i in range(3))
    events = visual_changes("s", times, (0, 0, 2**64 - 1))
    assert len(events) == 1 and events[0].time_range.start == times[1]


def test_audio_cues() -> None:
    from semanticvideo.analysis.signals import AudioLevels, sound_events

    quiet = AudioLevels(-60, -54)
    assert sound_events(quiet, None) == ("near silence",)
    assert "level rise" in sound_events(AudioLevels(-24, 0), quiet)


def test_motion_preserves_budget() -> None:
    from semanticvideo.analysis.shots import (
        differences,
        motion_samples,
        representative_times,
    )
    from semanticvideo.schema import RationalTime, TimeRange

    span = TimeRange(
        start=RationalTime(value=0, rate=1), duration=RationalTime(value=6, rate=1)
    )
    scores = differences(bytes([0] * 8 + [255] * 40), 4)
    frames = motion_samples(span, representative_times(span), scores)
    assert len(frames) == 3 and frames[0].seconds == 1.25
    assert frames[1].seconds == 3


def test_in_process_ocr_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import MagicMock, patch

    from PIL import Image

    from semanticvideo.analysis.focus import defaults

    image = tmp_path / "frame.jpg"
    Image.new("RGB", (64, 64)).save(image)
    monkeypatch.setenv("SEMANTICVIDEO_TESSDATA", str(tmp_path))
    engine = MagicMock()
    api = engine.PyTessBaseAPI.return_value.__enter__.return_value
    api.GetUTF8Text.side_effect = ["", "STATION"]
    with patch("importlib.import_module", return_value=engine):
        result = defaults().execute(image, ("ocr",))
    assert result["ocr"] == "STATION"
    api.SetPageSegMode.assert_called_once_with(11)
