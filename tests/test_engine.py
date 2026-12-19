from pathlib import Path

from semanticvideo.analysis.cache import ShotCache
from semanticvideo.analysis.types import ShotDescription


def test_cache(tmp_path: Path) -> None:
    source = tmp_path / "clip"
    source.write_bytes(b"clip")
    cache = ShotCache(tmp_path / "cache.db", source)
    assert cache.read("missing") is None
    result = ShotDescription(summary="train")
    cache.write("shot", result)
    assert cache.read("shot") == result
