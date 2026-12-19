"""Windows desktop worker with reusable local inference and JSON lines IPC."""

import json
import sys
from pathlib import Path

from semanticvideo.schema import (
    AnnotationStatus,
    ProvenanceSource,
    SceneAnnotation,
    VideoStream,
)
from semanticvideo.studio import export_studio


def interval(config):
    default = 2 if config["provider"] == "bundled" else 5
    value = float(config.get("interval") or default)
    if not 0.5 <= value <= 300:
        raise ValueError("invalid sampling interval")
    return value


def send(**data):
    print(json.dumps(data), flush=True)


class DesktopDescriber:
    name = "semanticvideo-vision"
    version = "4"
    status = AnnotationStatus.MACHINE_GENERATED
    frame_only = True

    def __init__(self, config, session):
        import hashlib

        self.config = config
        self.session = session
        self.provider = config["provider"]
        self.model = config["model"]
        self.cache_namespace = hashlib.sha256(
            config.get("url", "").encode()
        ).hexdigest()
        self.source = (
            ProvenanceSource.LOCAL_MODEL
            if self.provider == "bundled"
            else ProvenanceSource.REMOTE_MODEL
        )

    def describe(self, shot_id, frames, *, language):
        import cv2 as cv
        import numpy as np
        from vision import ProviderError, describe

        from semanticvideo.analysis.structured import parse_scene

        image = cv.imdecode(
            np.frombuffer(frames[0].read_bytes(), np.uint8), cv.IMREAD_COLOR
        )
        if self.provider == "bundled":
            text = self.session.caption(cv, image)
        else:
            h, w = image.shape[:2]
            scale = min(1, 768 / max(h, w))
            frame = cv.resize(
                image,
                (max(1, round(w * scale)), max(1, round(h * scale))),
                interpolation=cv.INTER_AREA,
            )
            text = describe(self.config, cv.imencode(".jpg", frame)[1].tobytes())
        try:
            return parse_scene(text)
        except ValueError as e:
            raise ProviderError("模型返回了不完整的 JSON。请检查模型或输出限制") from e


def analyze(source, folder, config, session):
    from caption import MODEL
    from vision import endpoint

    from semanticvideo.analysis.pipeline import analyze_video

    if not config or config["provider"] == "offline":
        config = {"provider": "bundled"}
    bundled = config["provider"] == "bundled"
    spacing = interval(config)
    if bundled:
        config = dict(config, model=MODEL)
    else:
        endpoint(config)
    tools = Path(__file__).parent / "media-tools"
    folder.mkdir(parents=True, exist_ok=True)

    def progress(n, total):
        send(
            progress=int(95 * n / total),
            frames=n,
            backend=session.backend if bundled else "",
        )

    from vision import SpeechEndpoint

    subtitles = next(
        (
            p
            for ext in (".srt", ".vtt")
            if not (p := source.with_suffix(ext)).is_symlink() and p.is_file()
        ),
        None,
    )
    cache = folder.parent / ".semanticvideo.sqlite"
    result = analyze_video(
        source,
        describer=DesktopDescriber(config, session),
        language="zh",
        local_containers_only=True,
        subtitles=subtitles,
        transcriber=SpeechEndpoint(config)
        if config.get("speech") and not subtitles
        else None,
        interval_seconds=spacing,
        rough_cut_seconds=15,
        sample_limit=None if bundled else config["limit"],
        include={"technical", "checksum"},
        evidence_directory=folder,
        artifact_uri_base=folder,
        ffprobe_executable=str(tools / "ffprobe.exe"),
        ffmpeg_executable=str(tools / "ffmpeg.exe"),
        cache_path=None if config.get("noCache") or cache.is_symlink() else cache,
        progress=progress,
    )
    if result.edit_plans:
        from semanticvideo.editing.interchange import export_fcpxml, export_otio

        for render, name in (
            (export_otio, "rough-cut.otio"),
            (export_fcpxml, "rough-cut.fcpxml"),
        ):
            try:
                render(result, result.edit_plans[0], folder / name)
            except (ImportError, ValueError, RuntimeError) as exc:
                result.extensions["org.semanticvideo.skipped." + name] = str(exc)
    stream = next(x for x in result.media.streams if isinstance(x, VideoStream))
    scenes = [a for a in result.annotations if isinstance(a, SceneAnnotation)]
    cards = [
        dict(
            image=artifact.uri,
            time=artifact.time_range.start.seconds,
            labels=a.value.summary,
        )
        for a, artifact in zip(scenes, result.artifacts, strict=True)
    ]
    run = result.analysis_runs[0]
    backend = (
        (session.backend if run.parameters["description_calls"] else "缓存")
        if bundled
        else ""
    )
    run.parameters["backend"] = backend
    run.parameters["cache_enabled"] = not (
        config.get("noCache", False) or cache.is_symlink()
    )
    (folder / "video.semantic.json").write_text(
        result.model_dump_json(exclude_none=True), encoding="utf8"
    )
    export_studio(result, folder / "Studio.html")
    send(
        progress=100,
        backend=backend,
        loads=session.loads if bundled else 0,
        frames=len(cards),
        duration=result.media.duration.seconds,
        size=f"{stream.width} x {stream.height}",
        cards=cards,
        summary=f"{config['model']} · {len(cards)} 个片段"
        f" · 缓存命中 {run.parameters['cache_hits']}",
    )


def main():
    from caption import Session, bind_lifetime
    from vision import ProviderError

    session = Session(cpu_only="--cpu" in sys.argv)
    if "--session" in sys.argv:
        bind_lifetime()
        for line in sys.stdin.buffer:
            try:
                job = json.loads(line)
                analyze(
                    Path(job["source"]).resolve(strict=True),
                    Path(job["folder"]),
                    {
                        "provider": "bundled",
                        "interval": job["interval"],
                        "noCache": job.get("noCache", False),
                    },
                    session,
                )
            except ProviderError as exc:
                send(error=str(exc))
            except Exception:
                send(error="请检查视频是否可播放和磁盘空间是否充足")
        session.close()
        return
    settings = (
        json.loads(sys.stdin.buffer.readline()) if "--settings" in sys.argv else None
    )
    try:
        if not settings or settings["provider"] in ("offline", "bundled"):
            bind_lifetime()
        analyze(
            Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]), settings, session
        )
    except ProviderError as exc:
        send(error=str(exc))
        sys.exit(1)
    finally:
        session.close()


if __name__ == "__main__":
    main()
