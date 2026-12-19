import pytest

from semanticvideo.analysis.registry import Analyzer, Registry


def test_registry() -> None:
    registry = Registry()
    size = Analyzer(lambda path, _: path.stat().st_size)
    registry.register("size", size)
    with pytest.raises(ValueError):
        registry.register("size", size)
