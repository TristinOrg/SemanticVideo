"""Assemble the Windows x64 offline distribution from pinned local inputs."""

import argparse
import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path

EMBED_SHA = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
ROOT = Path(__file__).resolve().parents[1]


def build(
    runtime: Path, dependencies: Path, wheel: Path, workspace: Path, target: Path
) -> None:
    """Bundle CPython 3.12.10 and verified CPython 3.12 core wheels."""
    lock = (ROOT / "uv.lock").read_text(encoding="utf8")
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != EMBED_SHA:
        raise ValueError("expected official Python 3.12.10 embeddable amd64 ZIP")
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        app = folder / "runtime"
        with zipfile.ZipFile(runtime) as archive:
            archive.extractall(app)
        packages = set()
        for path in dependencies.glob("*.whl"):
            if hashlib.sha256(path.read_bytes()).hexdigest() not in lock:
                continue
            packages.add(path.name.split("-")[0])
            with zipfile.ZipFile(path) as archive:
                archive.extractall(app)
        if packages != {
            "pillow",
            "pydantic",
            "pydantic_core",
            "annotated_types",
            "typing_extensions",
            "typing_inspection",
        }:
            raise ValueError(f"unexpected dependency set {packages}")
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(app)
        for name in (
            "LICENSE",
            "README.md",
            "docs/quickstart.zh-CN.md",
            "docs/workflows.md",
        ):
            shutil.copyfile(ROOT / name, folder / Path(name).name)
        shutil.copyfile(workspace, folder / "Studio.html")
        shutil.copyfile(ROOT / "tools/review_local.py", app / "review_local.py")
        (folder / "SemanticVideo.cmd").write_text(
            '@echo off\n"%~dp0runtime\\python.exe" -m semanticvideo.cli.main %*\n',
            encoding="ascii",
            newline="\r\n",
        )
        (folder / "Review.cmd").write_text(
            '@echo off\n"%~dp0runtime\\python.exe" -m review_local %*\n'
            "if errorlevel 1 pause\n",
            encoding="ascii",
            newline="\r\n",
        )
        (folder / "START-HERE.txt").write_text(
            "Open Studio.html to explore the demo or open a local JSON file.\n"
            "Drop one video onto Review.cmd to create an offline report.\n"
            "Media analysis requires ffmpeg and ffprobe on PATH.\n"
            "No API key or separate Python installation is required.\n"
            "Run SemanticVideo.cmd --help from a terminal for the full CLI.\n"
            "The core package excludes optional model weights and integrations.\n"
            "CPython license and dependency notices are under runtime.\n",
            encoding="utf8",
        )
        shutil.make_archive(str(target.with_suffix("")), "zip", folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("runtime", "dependencies", "wheel", "workspace", "target"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    build(**vars(args))
