"""Extractive answers with time citations and explicit unknowns."""

import re

from pydantic import JsonValue

from semanticvideo.retrieval import index_document, search
from semanticvideo.schema import SemanticVideoDocument


def ask(
    doc: SemanticVideoDocument, question: str, limit: int = 5
) -> dict[str, JsonValue]:
    terms = re.sub(
        r"\b(?:when|where|what|show|me|is|the|in|video|does|appear|find|are|there)\b"
        r"|视频里|什么时候|几秒|有没有|出现|哪里|在哪|请找出|[\uff1f?]",
        " ",
        question,
        flags=re.I,
    ).strip()
    rows = [
        r
        for r in index_document(doc)
        if r.kind not in {"summary:video", "summary:chapter", "annotation:editorial"}
    ]
    hits = search(rows, terms, limit=limit)
    evidence: list[JsonValue] = []
    for h in hits:
        r = h.record
        if not r.time_range:
            continue
        evidence.append(
            {
                "source": r.source_id,
                "start": r.time_range.start.seconds,
                "duration": r.time_range.duration.seconds,
                "quote": r.text,
                "score": h.score,
            }
        )
    answer = None
    if evidence:
        first = hits[0].record
        answer = first.text
        if re.search(r"\bwhen\b|什么时候|几秒", question, re.I) and first.time_range:
            span = first.time_range
            stamp = f"{span.start.seconds:.3f}"
            if span.duration.seconds >= 0.001:
                stamp += f" - {float(span.end_fraction):.3f}"
            answer = f"{stamp} s · {answer}"
    return {
        "answer": answer,
        "status": "matches" if evidence else "unknown",
        "evidence": evidence,
    }
