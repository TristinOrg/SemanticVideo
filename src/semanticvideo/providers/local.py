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
    version = "2"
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

        # A frame-only prompt has no source times. Do not ask a model to
        # invent absolute ranges, even when it supports JSON-schema output.
        schema = ShotDescription.model_json_schema()
        schema["properties"].pop("moments")
        schema.pop("$defs", None)
        schema["required"] = ["summary"]
        schema["properties"]["summary"] = {"type": "string", "minLength": 1}
        single = (self.model or "").split(":")[0] == "moondream"
        if not frames:
            raise ValueError("expected at least one frame")
        if single:
            schema["properties"] = {"summary": schema["properties"]["summary"]}
        if single and len(frames) > 1:
            from io import BytesIO

            from PIL import Image

            columns = min(3, len(frames))
            sheet = Image.new(
                "RGB", (columns * 384, 256 * ((len(frames) + columns - 1) // columns))
            )
            for i, path in enumerate(frames):
                with Image.open(path) as frame:
                    frame.thumbnail((384, 256))
                    sheet.paste(frame, ((i % columns) * 384, (i // columns) * 256))
            buffer = BytesIO()
            sheet.save(buffer, format="JPEG", quality=90)
            images = [base64.b64encode(buffer.getvalue()).decode()]
        else:
            images = [base64.b64encode(p.read_bytes()).decode() for p in frames]
        payload = {
            "model": self.model,
            "format": schema,
            "options": {"temperature": 0, "num_predict": 512},
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        f"Describe the image in {language}. Give one JSON summary."
                        if single
                        else _prompt(shot_id, language)
                    ),
                    "images": images,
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
