"""Derived semantic retrieval tests."""

from datetime import UTC, datetime
from pathlib import Path

from semanticvideo.retrieval import index_document, load_index, search, write_index
from semanticvideo.schema import (
    MediaInfo,
    RationalTime,
    SemanticMoment,
    SemanticVideoDocument,
    TimeRange,
    VideoStream,
)


def document() -> SemanticVideoDocument:
    time_range = TimeRange(
        start=RationalTime(value=0, rate=1), duration=RationalTime(value=5, rate=1)
    )
    return SemanticVideoDocument(
        document_id="document.tokyo",
        generated_at=datetime.now(UTC),
        media=MediaInfo(
            id="asset.tokyo",
            uri="tokyo.mp4",
            duration=RationalTime(value=5, rate=1),
            streams=(
                VideoStream(
                    id="stream.video.0",
                    index=0,
                    codec="h264",
                    width=1920,
                    height=1080,
                ),
            ),
        ),
        moments=(
            SemanticMoment(
                id="moment.1",
                time_range=time_range,
                summary="Tokyo Tower observation deck",
                objects=("Conan display",),
            ),
        ),
    )


def test_index_search_and_jsonl_roundtrip(tmp_path: Path) -> None:
    records = index_document(document())
    hits = search(records, "Conan")
    assert hits[0].record.source_id == "moment.1"
    assert search(records, "aquarium") == ()
    output = tmp_path / "semantic.index.jsonl"
    assert write_index((document(),), output) == 1
    assert load_index(output) == records


def test_search_validates_limit() -> None:
    try:
        search(index_document(document()), "Tokyo", limit=0)
    except ValueError as error:
        assert "greater than zero" in str(error)
    else:
        raise AssertionError("expected invalid limit")


def test_multilingual_phrases() -> None:
    doc = document()
    moment = doc.moments[0].model_copy(
        update={"summary": "夜晚的东京塔 東京タワー ＴＯＫＹＯ"}  # noqa: RUF001
    )
    records = index_document(doc.model_copy(update={"moments": (moment,)}))
    for query in ("东京塔", "塔", "東京", "tokyo"):
        assert search(records, query)[0].score == 1
    assert not search(records, "北京")


def test_library(tmp_path: Path) -> None:
    from semanticvideo.cli.main import main
    from semanticvideo.library import Library

    manifest = tmp_path / "clip.semantic.json"
    manifest.write_bytes(document().model_dump_json().encode())
    db = tmp_path / "library.db"
    assert main(["library", str(db), str(tmp_path)]) == 0
    assert main(["search", str(db), "Tokyo"]) == 0
    catalog = Library(db)
    assert catalog.ingest(manifest) == 1
    assert len(list(catalog.records())) == 1

    copy = tmp_path / "copy"
    copy.write_bytes(manifest.read_bytes())
    assert main(["duplicates", str(copy), str(manifest)]) == 0
    from semanticvideo.library import duplicates

    assert len(duplicates([copy, manifest])) == 1


def test_vectors(tmp_path: Path) -> None:
    import pytest

    from semanticvideo.vectors import embed, load, nearest, save

    rows = embed(index_document(document()), "test", lambda text: [1.0, 0.0])
    path = tmp_path / "vectors"
    save(path, rows)
    assert nearest(load(path), [2, 0], "test")[0].score == 1
    with pytest.raises(ValueError):
        nearest(rows, [1, 0], "other")
    with pytest.raises(ValueError):
        nearest(rows, [0, 0], "test")


def test_visual_vectors(tmp_path: Path) -> None:
    from semanticvideo.schema import Artifact
    from semanticvideo.storage import fingerprint
    from semanticvideo.vectors import embed_frames

    path = tmp_path / "frame"
    path.write_bytes(b"jpeg")
    doc = document()
    frame = Artifact(
        id="a",
        type="representative_frame",
        uri="frame",
        checksum=fingerprint(path),
        time_range=doc.moments[0].time_range,
    )
    assert (
        embed_frames(
            doc.model_copy(update={"artifacts": (frame,)}), tmp_path, "m", lambda p: [1]
        )[0].record.kind
        == "image"
    )


def test_hybrid() -> None:
    from semanticvideo.vectors import embed, hybrid

    rows = embed(index_document(document()), "test", lambda text: [1.0, 0.0])
    assert hybrid(rows, "Tokyo", [1, 0], "test")[0].score == 1


def test_similar_frames(tmp_path: Path) -> None:
    from PIL import Image

    from semanticvideo.cli.main import main
    from semanticvideo.library import similar_frames
    from semanticvideo.schema import Artifact
    from semanticvideo.storage import fingerprint

    image = tmp_path / "frame.jpg"
    Image.new("RGB", (10, 10), "red").save(image)
    artifact = Artifact(
        id="a", type="representative_frame", uri=image.name, checksum=fingerprint(image)
    )
    paths = []
    for key in ("one", "two"):
        path = tmp_path / key
        doc = document().model_copy(
            update={"document_id": key, "artifacts": (artifact,)}
        )
        path.write_bytes(doc.model_dump_json().encode())
        paths.append(path)
    assert len(similar_frames(paths)) == 1
    assert main(["tracks", str(paths[0])]) == 0


def test_postings_match_scan(tmp_path: Path) -> None:
    from semanticvideo.library import Library

    db = Library(tmp_path / "test.db")
    doc = document()
    manifest = tmp_path / "video.json"
    for word in ("Tokyo", "京都市"):
        row = doc.moments[0].model_copy(update={"summary": word, "objects": ()})
        manifest.write_bytes(
            doc.model_copy(update={"moments": (row,)}).model_dump_json().encode()
        )
        db.ingest(manifest)
        for term in ("kyo", "京都", "京", "市", "absent", "Tokyo 京都"):
            assert search(db.candidates(term), term) == search(db.records(), term)
