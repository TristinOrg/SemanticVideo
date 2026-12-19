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


class Ollama(Offline):
    name = "ollama-vision"
    source = ProvenanceSource.LOCAL_MODEL
    provider = "ollama"

    def __init__(self, model: str):
        self.model = model

    def describe(
        self, shot_id: str, frames: tuple[Path, ...], *, language: str
    ) -> ShotDescription:
        import base64
        import json
        from urllib.request import Request, urlopen

        from semanticvideo.providers.openai import _prompt

        payload = {
            "model": self.model,
            "format": ShotDescription.model_json_schema(),
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": _prompt(shot_id, language),
                    "images": [
                        base64.b64encode(p.read_bytes()).decode() for p in frames
                    ],
                }
            ],
        }
        request = Request(
            "http://127.0.0.1:11434/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=300) as response:
            data = json.load(response)
        if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
            raise ValueError("invalid Ollama response")
        return ShotDescription.model_validate_json(data["message"].get("content") or "")


def route_local(model: str) -> Offline:
    """Select a loaded local installation or offline measurements, never remote."""
    import json
    from urllib.request import urlopen

    try:
        with urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as response:
            names = {m["name"] for m in json.load(response)["models"]}
    except (ValueError, OSError, KeyError, TypeError):
        return Offline()
    return Ollama(model) if model in names or model + ":latest" in names else Offline()
