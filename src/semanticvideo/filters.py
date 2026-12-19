"""Small shared query grammar for semantic sidecars and catalog lookups."""

import math
import re
import unicodedata
from dataclasses import dataclass

from semanticvideo.schema import TimeRange

ALIASES = {
    "主体": "subjects",
    "subject": "subjects",
    "物体": "objects",
    "object": "objects",
    "动作": "actions",
    "action": "actions",
    "文字": "visible_text",
    "ocr": "visible_text",
    "场景": "environment",
    "运镜": "camera_movement",
    "景别": "shot_type",
    "地点": "location_hint",
    "角色": "editorial_role",
    "语音": "text",
    "speech": "text",
    "视频": "video",
    "类型": "kind",
    "状态": "status",
    "标签": "tag",
}
FILTERS = {*ALIASES.values(), "after", "before", "summary"}
QUESTION = re.compile(
    r"\b(?:when|where|what|show|me|is|the|in|video|does|appear|find|are|there)\b"
    r"|视频里|什么时候|几秒|有没有|出现|哪里|在哪|请找出|[?]",
    re.I,
)


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold().strip()


@dataclass(frozen=True)
class Criteria:
    text: str
    filters: tuple[tuple[str, str], ...]

    def accepts(
        self,
        kind: str,
        key: str,
        uri: str,
        span: TimeRange | None,
        fields: dict[str, tuple[str, ...]],
    ) -> bool:
        for field, value in self.filters:
            if field == "kind":
                if value not in (kind, kind.split(":")[-1]) and not (
                    value == "highlight" and key.startswith("highlight.")
                ):
                    return False
            elif field == "video":
                if value not in normalize(uri.replace("\\", "/").split("/")[-1]):
                    return False
            elif field == "after":
                if not span or float(span.end_fraction) <= float(value):
                    return False
            elif field == "before":
                if not span or span.start.seconds >= float(value):
                    return False
            elif not any(value in normalize(v) for v in fields.get(field, ())):
                return False
        return True


def parse_query(value: str) -> Criteria:
    """Keep field values literal, including quoted multiword labels."""
    filters = []

    def field(match: re.Match[str]) -> str:
        key = match[1]
        key = ALIASES.get(key, key)
        if key not in FILTERS:
            return match[0]
        term = (match[2] or match[3] or "").strip()
        if not term:
            raise ValueError(f"missing value for {key}")
        if key in ("before", "after") and (
            not math.isfinite(float(term)) or float(term) < 0
        ):
            raise ValueError(f"invalid time for {key}")
        filters.append((key, term))
        return " "

    plain = re.sub(r'(?<!\S)(\w+):(?:"([^"]*)"|(\S*))', field, normalize(value))
    times = dict(filters)
    if (
        "after" in times
        and "before" in times
        and float(times["after"]) >= float(times["before"])
    ):
        raise ValueError("after must precede before")
    stripped = " ".join(QUESTION.sub(" ", plain).split())
    return Criteria(stripped or plain.strip(), tuple(filters))
