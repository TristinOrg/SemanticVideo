"""Local Windows desktop worker. One process per video, JSON lines on stdout."""

import json
import math
import os
import sys
from collections import Counter
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from semanticvideo.analysis.incremental import exact
from semanticvideo.analysis.tracking import VOC, associate, infer_frame
from semanticvideo.schema import MediaInfo, SemanticVideoDocument, VideoStream
from semanticvideo.storage import fingerprint
from semanticvideo.studio import export_studio

LABELS = dict(
    zip(
        VOC,
        [
            "背景",
            "飞机",
            "自行车",
            "鸟",
            "船",
            "瓶子",
            "公交车",
            "汽车",
            "猫",
            "椅子",
            "牛",
            "餐桌",
            "狗",
            "马",
            "摩托车",
            "人物",
            "盆栽",
            "羊",
            "沙发",
            "火车",
            "显示器",
        ],
        strict=True,
    )
)


def send(**data):
    print(json.dumps(data), flush=True)


def preview(cv, image, hits, path):
    h, w = image.shape[:2]
    scale = min(640 / w, 420 / h, 1)
    w, h = max(1, round(w * scale)), max(1, round(h * scale))
    frame = cv.resize(image, (w, h), interpolation=cv.INTER_AREA)
    for item in hits:
        r = item.region
        a, b = int(r.x * w), int(r.y * h)
        cv.rectangle(
            frame,
            (a, b),
            (int((r.x + r.width) * w), int((r.y + r.height) * h)),
            (158, 242, 76),
            2,
        )
        cv.putText(
            frame,
            f"{item.label} {item.score:.0%}",
            (a, max(b - 4, 14)),
            cv.FONT_HERSHEY_SIMPLEX,
            0.45,
            (158, 242, 76),
            1,
            cv.LINE_AA,
        )
    path.write_bytes(cv.imencode(".jpg", frame)[1].tobytes())


def analyze(source, folder, config=None):
    from vision import describe, endpoint, scenes

    started = datetime.now(UTC)
    bundled = config and config["provider"] == "bundled"
    external = config and config["provider"] not in ("offline", "bundled")
    captions = bundled or external
    if bundled:
        from caption import MODEL, bind_lifetime, caption

        bind_lifetime()
        config = {
            "provider": "bundled",
            "model": MODEL,
            "limit": min(12, max(1, config["limit"])),
        }
    if external:
        endpoint(config)
    # Restrict the bundled decoder to local video containers, including nested IO.
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
        "protocol_whitelist;file|format_whitelist;mov,matroska,avi,mpeg,mpegts,flv,asf"
        "|enable_drefs;0"
    )
    import cv2 as cv
    import numpy as np

    cv.setNumThreads(min(6, os.cpu_count() or 1))
    folder.mkdir(parents=True, exist_ok=True)
    assets = Path(__file__).parent
    weights = assets / "detector.caffemodel"
    if not captions:
        net = cv.dnn.readNetFromCaffe(
            np.frombuffer((assets / "deploy.prototxt").read_bytes(), np.uint8),
            np.frombuffer(weights.read_bytes(), np.uint8),
        )
    video = cv.VideoCapture(str(source), cv.CAP_FFMPEG)
    samples, cards = [], []
    counts = Counter()
    try:
        fps = video.get(cv.CAP_PROP_FPS)
        total = video.get(cv.CAP_PROP_FRAME_COUNT)
        if not video.isOpened() or not 0 < fps <= 1000:
            raise ValueError("invalid video")
        # Keep every observation. Limit the size of the thumbnail gallery.
        step = max(1, round(fps))
        if captions:
            step = max(round(fps * 5), math.ceil(total / config["limit"]), 1)
        stride = max(1, int(total / step / 120))
        # Track the last sampled frame separately from the last decoded frame.
        frames = 0
        last = -1
        while video.grab():
            index = frames
            frames += 1
            if captions and len(cards) >= config["limit"]:
                continue
            if index % step:
                continue
            ok, image = video.retrieve()
            if not ok:
                raise ValueError("unreadable frame")
            h, w = image.shape[:2]
            seconds = video.get(cv.CAP_PROP_POS_MSEC) / 1000
            if not seconds > last:
                seconds = max(index / fps, last + step / fps)
            last = seconds
            sampled_index = index
            hits = [] if captions else infer_frame(cv, net, image, 0.5)
            labels = sorted({item.label for item in hits})
            fresh = any(name not in counts for name in labels)
            counts.update(labels)
            if captions or fresh or (len(samples) % stride == 0 and len(cards) < 160):
                name = f"{index}.jpg"
                preview(cv, image, hits, folder / name)
                cards.append(
                    dict(
                        image=name,
                        time=seconds,
                        labels=" · ".join(LABELS[x] for x in labels),
                    )
                )
                if bundled:
                    send(
                        progress=min(98, int(frames * 100 / total))
                        if total > 0
                        else -1,
                        frames=len(samples),
                    )
                    cards[-1]["labels"] = caption(cv, image, folder)
                elif external:
                    cards[-1]["labels"] = describe(config, (folder / name).read_bytes())
            samples.append((Fraction(seconds).limit_denominator(1000000), hits))
            send(
                progress=min(98, int(frames * 100 / total)) if total > 0 else -1,
                frames=len(samples),
            )
        if not samples:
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
    result = (
        scenes(doc, cards, config, started)
        if captions
        else associate(doc, samples, fingerprint(weights), fps / step)
    )
    (folder / "video.semantic.json").write_text(
        result.model_dump_json(), encoding="utf8"
    )
    export_studio(result, folder / "Studio.html")
    send(
        progress=100,
        frames=len(samples),
        duration=duration,
        size=f"{w} x {h}",
        cards=cards,
        summary=f"{config['model']} · {len(cards)} 条画面描述"
        if captions
        else "    ".join(f"{LABELS[x]} x {n}" for x, n in counts.most_common()),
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
