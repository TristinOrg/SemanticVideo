"""Provider-neutral derived text index for semantic manifests."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from pydantic import Field

from semanticvideo.filters import parse_query
from semanticvideo.lifecycle import stale_ids
from semanticvideo.schema import RationalTime, SemanticVideoDocument, TimeRange
from semanticvideo.schema._base import SemanticModel
from semanticvideo.storage import atomic_text

_TERMS = re.compile(r"[\w\u3400-\u9fff]+", re.UNICODE)


class SearchRecord(SemanticModel):
    """One disposable index row linked to the authoritative manifest."""

    document_id: str
    media_uri: str
    source_id: str
    kind: str
    text: str = Field(min_length=1)
    time_range: TimeRange | None = None
    terms: tuple[str, ...] = ()
    fields: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    artifact_ids: tuple[str, ...] = ()
    evidence_time: RationalTime | None = None


class SearchHit(SemanticModel):
    record: SearchRecord
    score: float = Field(ge=0, le=1)


def index_document(document: SemanticVideoDocument) -> tuple[SearchRecord, ...]:
    """Derive searchable rows without changing the portable source manifest."""

    rows: list[SearchRecord] = []
    stale = stale_ids(document)
    artifacts = {a.id: a.time_range.start for a in document.artifacts if a.time_range}
    for summary in document.summaries:
        if summary.id in stale:
            continue
        rows.append(
            _record(
                document,
                summary.id,
                f"summary:{summary.level}",
                summary.text,
                summary.time_range,
                {"summary": (summary.text,)},
            )
        )
    for moment in document.moments:
        if moment.id in stale:
            continue
        text = " ".join(
            dict.fromkeys(
                (
                    moment.summary,
                    *moment.subjects,
                    *moment.actions,
                    *moment.objects,
                    *moment.visible_text,
                )
            )
        )
        rows.append(
            _record(
                document,
                moment.id,
                "moment",
                text,
                moment.time_range,
                {
                    "subjects": moment.subjects,
                    "actions": moment.actions,
                    "objects": moment.objects,
                    "visible_text": moment.visible_text,
                    "summary": (moment.summary,),
                },
            )
        )
    for annotation in document.annotations:
        if annotation.status == "rejected" or annotation.id in stale:
            continue
        value = (
            annotation.value
            if isinstance(annotation.value, dict)
            else annotation.value.model_dump(exclude_none=True)
        )
        text = " ".join(
            dict.fromkeys(
                _strings(
                    {
                        key: item
                        for key, item in value.items()
                        if not key.endswith(("_id", "_ids"))
                    }
                )
            )
        )
        fields = {
            key: tuple(_strings(item))
            for key, item in value.items()
            if not key.endswith(("_id", "_ids"))
        }
        fields["status"] = (annotation.status.value,)
        fields["tag"] = annotation.tags
        if "description" in fields:
            fields.setdefault("summary", fields["description"])
        if annotation.kind == "subject":
            fields["subjects"] = fields.get("label", ())
        ids = tuple(e.artifact_id for e in annotation.evidence if e.artifact_id)
        if text or annotation.tags:
            text = " ".join((text, *annotation.tags)).strip()
            rows.append(
                _record(
                    document,
                    annotation.id,
                    f"annotation:{annotation.kind}",
                    text,
                    annotation.time_range,
                    fields,
                    ids,
                    next((artifacts[k] for k in ids if k in artifacts), None),
                )
            )
    return tuple(rows)


def write_index(documents: Iterable[SemanticVideoDocument], output: Path) -> int:
    """Write a deterministic JSONL index that can always be rebuilt."""

    records = sorted(
        (record for document in documents for record in index_document(document)),
        key=lambda item: (item.document_id, item.source_id),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_text(
        output,
        "".join(f"{record.model_dump_json(exclude_none=True)}\n" for record in records),
    )
    return len(records)


def load_index(path: Path) -> tuple[SearchRecord, ...]:
    return tuple(
        SearchRecord.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    )


def search(
    records: Iterable[SearchRecord], query: str, *, limit: int = 20
) -> tuple[SearchHit, ...]:
    """Rank exact normalized term overlap with a small phrase-match boost."""

    if limit <= 0:
        raise ValueError("search limit must be greater than zero")
    criteria = parse_query(query)
    query_terms = set(_terms(criteria.text))
    if not query_terms and not criteria.filters:
        return ()
    normalized_query = criteria.text
    from heapq import nsmallest

    def matches() -> Iterable[SearchHit]:
        for record in records:
            if not criteria.accepts(
                record.kind,
                record.source_id,
                record.media_uri,
                record.time_range,
                record.fields,
            ):
                continue
            phrase = (
                normalized_query
                in unicodedata.normalize("NFKC", record.text).casefold()
            )
            overlap = query_terms & set(record.terms)
            if not overlap and not phrase:
                continue
            score = 1.0 if phrase else 0.85 * len(overlap) / len(query_terms)
            yield SearchHit(record=record, score=score)

    return tuple(
        nsmallest(
            limit,
            matches(),
            key=lambda item: (
                -item.score,
                item.record.document_id,
                item.record.source_id,
            ),
        )
    )


def read_documents(paths: Iterable[Path]) -> tuple[SemanticVideoDocument, ...]:
    return tuple(
        SemanticVideoDocument.model_validate_json(path.read_text(encoding="utf-8"))
        for path in paths
    )


def _record(
    document: SemanticVideoDocument,
    source_id: str,
    kind: str,
    text: str,
    time_range: TimeRange,
    fields: dict[str, tuple[str, ...]],
    artifact_ids: tuple[str, ...] = (),
    evidence_time: RationalTime | None = None,
) -> SearchRecord:
    cleaned = " ".join(text.split())
    return SearchRecord(
        document_id=document.document_id,
        media_uri=document.media.uri,
        source_id=source_id,
        kind=kind,
        text=cleaned,
        time_range=time_range,
        terms=_terms(cleaned),
        fields=fields,
        artifact_ids=artifact_ids,
        evidence_time=evidence_time,
    )


def _terms(value: str) -> tuple[str, ...]:
    tokens: list[str] = []
    for term in _TERMS.findall(unicodedata.normalize("NFKC", value).casefold()):
        for run in re.findall(
            r"[\u3400-\u9fff\u3040-\u30ff]+|[^\u3400-\u9fff\u3040-\u30ff]+", term
        ):
            if "\u3040" <= run[0] <= "\u9fff" and len(run) > 1:
                tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
            else:
                tokens.append(run)
    return tuple(dict.fromkeys(tokens))


def _strings(value: object) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)
