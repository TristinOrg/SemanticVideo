"""Local Windows desktop worker. One process per video, JSON lines on stdout."""

import json
import os
import sys
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from semanticvideo.analysis.incremental import exact
from semanticvideo.schema import MediaInfo, SemanticVideoDocument, VideoStream
from semanticvideo.studio import export_studio


def interval(config):
    default = 2 if config["provider"] == "bundled" else 5
    value = float(config.get("interval") or default)
    if not 0.5 <= value <= 300:
        raise ValueError("invalid sampling interval")
    return value


def send(**data):
    print(json.dumps(data), flush=True)


def preview(cv, image, path):
    h, w = image.shape[:2]
    scale = min(640 / w, 420 / h, 1)
    w, h = max(1, round(w * scale)), max(1, round(h * scale))
    frame = cv.resize(image, (w, h), interpolation=cv.INTER_AREA)
    path.write_bytes(cv.imencode(".jpg", frame)[1].tobytes())


def analyze(source, folder, config=None):
    from vision import describe, endpoint, scenes

    started = datetime.now(UTC)
    if not config or config["provider"] == "offline":
        config = {"provider": "bundled"}
    bundled = config["provider"] == "bundled"
    spacing = interval(config)
    if bundled:
        from caption import MODEL, bind_lifetime, caption

        bind_lifetime()
        config = {"provider": "bundled", "model": MODEL, "interval": spacing}
    else:
        endpoint(config)
    # Restrict the bundled decoder to local video containers, including nested IO.
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
        "protocol_whitelist;file|format_whitelist;mov,matroska,avi,mpeg,mpegts,flv,asf"
        "|enable_drefs;0"
    )
    import cv2 as cv

    cv.setNumThreads(min(6, os.cpu_count() or 1))
    folder.mkdir(parents=True, exist_ok=True)
    video = cv.VideoCapture(str(source), cv.CAP_FFMPEG)
    cards = []
    try:
        fps = video.get(cv.CAP_PROP_FPS)
        total = video.get(cv.CAP_PROP_FRAME_COUNT)
        if not video.isOpened() or not 0 < fps <= 1000:
            raise ValueError("invalid video")
        if not bundled and total > 0:
            spacing = max(spacing, total / fps / config["limit"])
        frames = 0
        last = -1
        due = 0
        previous = -1
        while video.grab():
            index = frames
            frames += 1
            if not bundled and len(cards) >= config["limit"]:
                continue
            # Absolute timestamps avoid accumulating rounding error at fractional FPS.
            seconds = video.get(cv.CAP_PROP_POS_MSEC) / 1000
            if not seconds > previous:
                seconds = max(index / fps, previous + 1 / fps)
            previous = seconds
            if seconds + 1e-6 < due:
                continue
            due = (int((seconds + 1e-6) / spacing) + 1) * spacing
            ok, image = video.retrieve()
            if not ok:
                raise ValueError("unreadable frame")
            h, w = image.shape[:2]
            last = seconds
            sampled_index = index
            name = f"{index}.jpg"
            preview(cv, image, folder / name)
            progress = min(98, int(frames * 100 / total)) if total > 0 else -1
            send(progress=progress, frames=len(cards))
            text = (
                caption(cv, image, folder)
                if bundled
                else describe(config, (folder / name).read_bytes())
            )
            cards.append(dict(image=name, time=seconds, labels=text))
            send(progress=progress, frames=len(cards))
        if not cards:
            raise ValueError("no samples")
        duration = max(frames / fps, last + (frames - sampled_index) / fps)
        fourcc = int(video.get(cv.CAP_PROP_FOURCC))
        codec = "".join(chr((fourcc >> i) & 255) for i in range(0, 32, 8))
    finally:
        video.release()
    doc = SemanticVideoDocument(
        document_id=uuid4().hex,
        generated_at=datetime.now(UTC),
        media=MediaInfo(
            id="source",
            uri=str(source),
            file_size=source.stat().st_size,
            duration=exact(Fraction(duration).limit_denominator(1000000)),
            streams=(
                VideoStream(
                    id="video",
                    index=0,
                    width=w,
                    height=h,
                    codec=codec if codec.isprintable() else "unknown",
                ),
            ),
        ),
    )
    result = scenes(doc, cards, config | {"interval": spacing}, started)
    (folder / "video.semantic.json").write_text(
        result.model_dump_json(), encoding="utf8"
    )
    export_studio(result, folder / "Studio.html")
    send(
        progress=100,
        frames=len(cards),
        duration=duration,
        size=f"{w} x {h}",
        cards=cards,
        summary=f"{config['model']} · {len(cards)} 条画面描述",
    )


if __name__ == "__main__":
    from vision import ProviderError

    settings = (
        json.loads(sys.stdin.buffer.readline()) if "--settings" in sys.argv else None
    )
    try:
        analyze(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]), settings)
    except ProviderError as exc:
        send(error=str(exc))
        sys.exit(1)
