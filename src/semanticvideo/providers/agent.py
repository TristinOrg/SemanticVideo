"""Import a validated response produced by Codex or another external agent."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError

from semanticvideo.analysis.agent_task import (
    AgentResponse,
    AgentTaskBundle,
    task_digest,
)
from semanticvideo.analysis.transcription import TranscriptResult
from semanticvideo.analysis.types import ShotDescription
from semanticvideo.errors import AgentTaskError
from semanticvideo.schema import (
    AnnotationStatus,
    LocationInfo,
    ProvenanceSource,
    RationalTime,
    TimeRange,
)
from semanticvideo.storage import fingerprint


class AgentResponseProvider:
    """Use one agent response as visual, transcript, and location input."""

    name: str = "semanticvideo-agent-response"
    version: str = "1"
    provider: str | None = "external-agent"
    model: str | None = None
    source: ProvenanceSource = ProvenanceSource.IMPORT
    status: AnnotationStatus = AnnotationStatus.MACHINE_GENERATED

    def __init__(self, path: Path) -> None:
        self.base = path.parent
        try:
            self.response = AgentResponse.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except (OSError, ValidationError) as error:
            raise AgentTaskError(f"invalid agent response {path}: {error}") from error

    @property
    def transcript(self) -> TranscriptResult | None:
        return self.response.transcript

    @property
    def location(self) -> LocationInfo | None:
        return self.response.location

    def describe(
        self, shot_id: str, frames: tuple[Path, ...], *, language: str
    ) -> ShotDescription:
        del frames, language
        try:
            return self.response.shots[shot_id]
        except KeyError as error:
            raise AgentTaskError(
                f"agent response has no description for {shot_id!r}"
            ) from error

    def checked_frames(
        self,
        source: Path,
        layout: dict[str, tuple[TimeRange, tuple[RationalTime, ...]]],
        language: str,
    ) -> dict[str, tuple[Path, ...]]:
        bundle = AgentTaskBundle.model_validate_json(
            (self.base / "task.json").read_bytes()
        )
        if (
            not self.response.task_digest
            or self.response.task_digest != task_digest(bundle)
            or bundle.source_digest != fingerprint(source)
        ):
            raise AgentTaskError("response does not match task or media")
        if (
            len(bundle.shots) != len(layout)
            or any(len(s.frame_uris) != len(s.timestamps) for s in bundle.shots)
            or bundle.language != language
            or layout != {s.id: (s.time_range, s.timestamps) for s in bundle.shots}
            or self.response.shots.keys() != layout.keys()
        ):
            raise AgentTaskError("task language, shot IDs or sampling differ")
        for uri, digest in bundle.evidence.items():
            path = (self.base / uri).resolve()
            if (
                not path.is_relative_to(self.base.resolve())
                or fingerprint(path) != digest
            ):
                raise AgentTaskError("task evidence changed")
        if any(
            uri not in bundle.evidence for s in bundle.shots for uri in s.frame_uris
        ):
            raise AgentTaskError("missing evidence digest")
        if any(
            d.resolved_summary.startswith("TODO:") for d in self.response.shots.values()
        ):
            raise AgentTaskError("unfinished response template")
        return {s.id: tuple(self.base / u for u in s.frame_uris) for s in bundle.shots}
