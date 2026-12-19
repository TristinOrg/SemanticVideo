"""Small end-to-end media inspection test using local FFmpeg tools."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from semanticvideo.cli.main import main
from semanticvideo.media import inspect_media


@pytest.mark.integration
def test_inspect_synthetic_video(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg tools are not installed")

    output = tmp_path / "synthetic.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x90:rate=25",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:sample_rate=48000",
            "-t",
            "0.4",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            "-shortest",
            str(output),
        ],
        check=True,
        capture_output=True,
    )

    media = inspect_media(output, executable=ffprobe)

    assert media.duration.seconds == pytest.approx(0.4, abs=0.05)
    assert [stream.kind for stream in media.streams] == ["video", "audio"]
    assert media.streams[0].kind == "video"
    assert (media.streams[0].width, media.streams[0].height) == (160, 90)

    assert main(["inspect", str(output), "--ffprobe", ffprobe, "--compact"]) == 0
    cli_result = json.loads(capsys.readouterr().out)
    assert cli_result["duration"] == {"value": 2, "rate": 5}
    assert [stream["kind"] for stream in cli_result["streams"]] == [
        "video",
        "audio",
    ]

    from datetime import UTC, datetime

    from semanticvideo.schema import SemanticVideoDocument

    doc = SemanticVideoDocument(
        document_id="d", generated_at=datetime.now(UTC), media=media
    )
    manifest = tmp_path / "clip.semantic.json"
    manifest.write_bytes(doc.model_dump_json().encode())
    assert main(["focus", str(manifest), "--start", "0", "--duration", "0.32"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 3

    offline = tmp_path / "offline.semantic.json"
    assert (
        main(
            [
                "analyze",
                str(output),
                "--provider",
                "offline",
                "--include",
                "checksum",
                "-o",
                str(offline),
            ]
        )
        == 0
    )
    assert main(["verify", str(offline)]) == 0

    second = tmp_path / "other.semantic.json"
    silent = tmp_path / "silent.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=192x108:rate=30",
            "-t",
            "0.4",
            "-c:v",
            "mpeg4",
            str(silent),
        ],
        check=True,
    )
    assert (
        main(
            [
                "analyze",
                str(silent),
                "--provider",
                "offline",
                "--include",
                "checksum",
                "-o",
                str(second),
            ]
        )
        == 0
    )
    story = tmp_path / "story.mp4"
    assert (
        main(
            [
                "story",
                str(offline),
                str(second),
                "--beat",
                "*",
                "--beat",
                "*",
                "--render",
                str(story),
            ]
        )
        == 0
    )
    assert inspect_media(story).duration.seconds == pytest.approx(0.8, abs=0.1)

    assert main(["plan", str(offline), "--minimum-clip-duration", "0.1"]) == 0
    proxy = tmp_path / "proxy.mp4"
    assert main(["render", str(offline), "--proxy", "-o", str(proxy)]) == 0
    from semanticvideo.schema import VideoStream

    stream = inspect_media(proxy).streams[0]
    assert isinstance(stream, VideoStream) and stream.height == 540

    bundle = tmp_path / "task"
    assert main(["prepare-agent", str(output), "-o", str(bundle)]) == 0
    template = json.loads((bundle / "response.template.json").read_bytes())
    for shot in template["shots"].values():
        shot["summary"] = "Synthetic color bars"
    response = bundle / "response.json"
    response.write_text(json.dumps(template))
    assert main(["analyze", str(output), "--agent-response", str(response)]) == 0
    next((bundle / "frames").glob("*.jpg")).write_bytes(b"stale")
    assert main(["analyze", str(output), "--agent-response", str(response)]) == 1

    for _ in range(2):
        assert (
            main(
                [
                    "analyze",
                    str(silent),
                    "--batch-frames",
                    "--cache",
                    str(tmp_path / "frames.db"),
                ]
            )
            == 0
        )

    for _ in range(2):
        assert (
            main(
                [
                    "analyze",
                    str(silent),
                    "--motion-frames",
                    "--cache",
                    str(tmp_path / "motion.db"),
                ]
            )
            == 0
        )
