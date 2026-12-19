import json
from pathlib import Path

import pytest
from test_fields import fixture

from semanticvideo.cli.main import main
from semanticvideo.lifecycle import correct, stale_ids, undo
from semanticvideo.retrieval import index_document, search
from semanticvideo.schema import SemanticVideoDocument


def test_corrections(tmp_path: Path) -> None:
    doc = fixture()
    scene = doc.annotations[0]
    changed = correct(
        doc,
        scene.id,
        {"summary": "busy station", "subjects": ["bicycle"], "visible_text": []},
    )
    assert "derived" in stale_ids(changed)
    assert search(index_document(changed), "subject:bicycle")
    assert not search(index_document(changed), "subject:汽车")
    assert changed.annotations[0].status == "human_reviewed"
    restored = undo(changed)
    assert restored.annotations == doc.annotations
    assert not stale_ids(restored)
    for patch in ({}, {"foo": "bad"}, {"summary": ""}, {"actions": "x"}):
        with pytest.raises(ValueError):
            correct(doc, scene.id, patch)
    with pytest.raises(ValueError):
        correct(doc, "missing", {"summary": "x"})
    body = json.loads(changed.model_dump_json())
    body["annotations"][0]["value"]["summary"] = "newer change"
    with pytest.raises(ValueError, match="changed"):
        undo(SemanticVideoDocument.model_validate(body))
    path = tmp_path / "story.semantic.json"
    path.write_text(doc.model_dump_json(), encoding="utf8")
    patch_file = tmp_path / "fix.json"
    patch_file.write_text('{"summary":"human observation"}')
    assert main(["correct", str(path), scene.id, str(patch_file)]) == 0
    assert main(["undo-review", str(path)]) == 0
    assert (
        SemanticVideoDocument.model_validate_json(path.read_bytes()).annotations
        == doc.annotations
    )


def test_speech_word_alignment_is_invalidated() -> None:
    from semanticvideo.schema import (
        AnnotationStatus,
        SpeechAnnotation,
        SpeechInfo,
        SpeechWord,
    )

    doc = fixture()
    span = doc.annotations[0].time_range
    line = SpeechAnnotation(
        id="speech.fix",
        time_range=span,
        provenance=(),
        status=AnnotationStatus.HUMAN_AUTHORED,
        value=SpeechInfo(
            language="en", text="old", words=(SpeechWord(text="old", time_range=span),)
        ),
    )
    doc = doc.model_copy(update={"annotations": (*doc.annotations, line)})
    changed = correct(doc, line.id, {"text": "new"})
    speech = changed.annotations[-1]
    assert (
        isinstance(speech, SpeechAnnotation)
        and speech.value.text == "new"
        and not speech.value.words
    )
    assert undo(changed).annotations[-1] == line
