"""Drop a local video onto Review.cmd or launch the offline demo."""

import shutil
import sys
import tempfile
import webbrowser
from pathlib import Path

from semanticvideo.cli.main import main


def review() -> int:
    report = Path(__file__).resolve().parents[1] / "Studio.html"
    if len(sys.argv) > 1:
        source = Path(sys.argv[1]).resolve(strict=True)
        if source.suffix.lower() == ".json":
            manifest = source
        else:
            if not all(shutil.which(app) for app in ("ffmpeg", "ffprobe")):
                print("Install FFmpeg with ffprobe on PATH to analyze videos.")
                return 1
            destination = Path(
                tempfile.mkdtemp(prefix="SemanticVideo-", dir=source.parent)
            )
            manifest = destination / "clip.semantic.json"
            if main(
                [
                    "analyze",
                    str(source),
                    "--provider",
                    "offline",
                    "--include",
                    "checksum",
                    "--motion-frames",
                    "-o",
                    str(manifest),
                ]
            ):
                return 1
        report = manifest.with_suffix(".html")
        if main(["studio", str(manifest), "-o", str(report)]):
            return 1
    print(report)
    webbrowser.open(report.as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(review())
