"""Offline measurements and optional loopback vision inference."""

from pathlib import Path

from semanticvideo.analysis.signals import analyze_representative_frames
from semanticvideo.analysis.types import ShotDescription
from semanticvideo.schema import AnnotationStatus, ProvenanceSource


class Offline:
    name = "offline-signals"
    version = "1"
    model: str | None = None
    provider: str | None = "local"
    source = ProvenanceSource.SIGNAL_ANALYSIS
    status = AnnotationStatus.MACHINE_GENERATED

    def describe(
        self, shot_id: str, frames: tuple[Path, ...], *, language: str
    ) -> ShotDescription:
        s = analyze_representative_frames(frames)
        return ShotDescription(
            summary=f"{shot_id} · exposure {s.exposure_score:.2f} · "
            f"sharpness {s.sharpness_score:.2f} · visual change {s.motion_score:.2f}"
        )
