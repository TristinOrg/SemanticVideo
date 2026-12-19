"""Build and smoke-test the Windows desktop ZIP using Python 3.12 on Windows."""

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path

from portable import EMBED_SHA, ROOT

UI = ROOT / "desktop"
MODEL = (
    "https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/"
    "bb17b6c3eef36d80be441ae8e5339be66e8e3b7a/"
)
PYPI = "https://files.pythonhosted.org/packages/"
ASSETS = {
    "python.zip": (
        "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip",
        EMBED_SHA,
    ),
    "detector.caffemodel": (
        MODEL + "mobilenet_iter_73000.caffemodel",
        "52eed8be80522c152a17fb56740de705b79881bde1a167e0e747310523685fc7",
    ),
    "deploy.prototxt": (
        MODEL + "deploy.prototxt",
        "2d180f723b3109e21f8287f6b3c691390d07b60eed998327cd3259ffa0e50608",
    ),
    "MobileNet-LICENSE.txt": (
        MODEL + "LICENSE",
        "5de433821cfe672af2fca73c3005f48af16121c95f6a11e1031b07807ea59905",
    ),
    "numpy.whl": (
        PYPI + "2d/57/8aeaf160312f7f489dea47ab61e430b5cb051f59a98ae68b7133ce8fa06a/"
        "numpy-2.3.5-cp312-cp312-win_amd64.whl",
        "86945f2ee6d10cdfd67bcb4069c1662dd711f7e2a4343db5cecec06b87cf31aa",
    ),
    "opencv.whl": (
        PYPI + "ad/8d/db8673846ee53cbb5de4c2b4decc11cf733e203eb7d5146297869f69bd48/"
        "opencv_python_headless-4.14.0.94-cp37-abi3-win_amd64.whl",
        "cbed65415b8f6a9541c705afe3e64795840524d0ff3bc58f507826284a1dc64b",
    ),
}


def dependencies():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf8"))
    for name in (
        "pydantic",
        "pydantic-core",
        "typing-inspection",
        "typing-extensions",
        "annotated-types",
        "pillow",
    ):
        package = next(p for p in lock["package"] if p["name"] == name)
        (wheel,) = [
            item
            for item in package["wheels"]
            if item["url"].endswith(("-py3-none-any.whl", "-cp312-cp312-win_amd64.whl"))
        ]
        yield name + ".whl", (wheel["url"], wheel["hash"].removeprefix("sha256:"))


def fetch(cache, name, url, sha):
    path = cache / name
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            partial = Path(temp) / name
            with (
                urllib.request.urlopen(url, timeout=180) as response,
                partial.open("wb") as target,
            ):
                shutil.copyfileobj(response, target)
            with partial.open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() != sha:
                    raise ValueError(f"invalid download for {name}")
            partial.replace(path)
    with path.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != sha:
            raise ValueError(f"invalid cached asset {path}")
    return path


def icon(path):
    # Match the play mark in Main.xaml with a 32-bit BGRA Windows icon.
    pixels = bytearray()
    for y in range(64):
        for x in range(64):
            if 12 <= y < 52 and (10 <= x < 22 or 28 <= x <= 56 - abs(y - 32) * 1.4):
                pixels.extend((191, 228, 112, 255))
            else:
                pixels.extend((25, 20, 16, 255))
    bitmap = struct.pack("<IiiHH6I", 40, 64, 128, 1, 32, 0, len(pixels), 0, 0, 0, 0)
    bitmap += pixels + bytes(512)
    path.write_bytes(
        struct.pack("<HHHBBBBHHII", 0, 1, 1, 64, 64, 0, 0, 1, 32, len(bitmap), 22)
        + bitmap
    )


def compile_app(directory, smoke=False):
    fx = Path(os.environ["SYSTEMROOT"]) / "Microsoft.NET/Framework64/v4.0.30319"
    options = [
        fx / "csc.exe",
        "/nologo",
        "/platform:x64",
        "/optimize+",
        "/codepage:65001",
        "/r:System.Xaml.dll",
        "/r:System.Security.dll",
        "/r:System.Web.Extensions.dll",
    ]
    for lib in ("WindowsBase", "PresentationFramework", "PresentationCore"):
        options.append(f"/r:{fx / 'WPF' / lib}.dll")
    if smoke:
        options.extend(
            ["/target:exe", f"/out:{directory / 'Smoke.exe'}", UI / "Smoke.cs"]
        )
    else:
        logo = directory.parent / "mark.ico"
        icon(logo)
        options.extend(
            [
                "/target:winexe",
                f"/out:{directory / 'SemanticVideo.exe'}",
                f"/win32icon:{logo}",
                f"/resource:{UI / 'Main.xaml'},Main.xaml",
                f"/resource:{UI / 'Settings.xaml'},Settings.xaml",
                UI / "Desktop.cs",
                UI / "Profiles.cs",
                UI / "Settings.cs",
            ]
        )
    subprocess.run(options, check=True)


QWEN = (
    "https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/"
    "6ab461498e2023f6e3c1baea90a8f0fe38ab64d0/"
)
CAPTION_ASSETS = {
    "Qwen3.5-0.8B-Q4_K_M.gguf": (
        QWEN + "Qwen3.5-0.8B-Q4_K_M.gguf",
        "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517",
    ),
    "mmproj-F16.gguf": (
        QWEN + "mmproj-F16.gguf",
        "56e4c6cfe73b0c82e3e82bc518d7591997e61d81f723fc41a586f4fa69ea2453",
    ),
    "llama-cpu.zip": (
        "https://github.com/ggml-org/llama.cpp/releases/download/b10831/"
        "llama-b10831-bin-win-cpu-x64.zip",
        "f44cd1d1206c1ad247f67e63651f7aac2b6137985fd2fcf0e94923adbc94b9b7",
    ),
    "llama-LICENSE.txt": (
        "https://raw.githubusercontent.com/ggml-org/llama.cpp/b10831/LICENSE",
        "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d",
    ),
    "Qwen-LICENSE.txt": (
        "https://huggingface.co/Qwen/Qwen3.5-0.8B/raw/main/LICENSE",
        "bbedc3fda3305820b977265f01b8619d87570a6739de3a5582c3464840f1e57a",
    ),
}


def bundle_captions(cache, runtime, notices):
    local = runtime / "caption"
    local.mkdir()
    # Use the VC runtimes already shipped by the verified NumPy and CPython
    # wheels. Native launchers resolve standard DLL names beside the executable.
    (msvcp,) = (runtime / "numpy.libs").glob("msvcp140-*.dll")
    shutil.copyfile(msvcp, local / "msvcp140.dll")
    for dll in ("vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copyfile(runtime / dll, local / dll)
    for name, (url, sha) in CAPTION_ASSETS.items():
        path = fetch(cache, name, url, sha)
        notices.append(f"{name}  {sha}  {url}")
        if name == "llama-cpu.zip":
            with zipfile.ZipFile(path) as archive:
                for item in archive.namelist():
                    if item.startswith("ggml-cpu-") or item in {
                        "llama-mtmd-cli.exe",
                        "libomp.dll",
                        "LICENSE-LLVM-OpenMP",
                        "ggml-base.dll",
                        "ggml.dll",
                        "llama.dll",
                        "mtmd.dll",
                        "llama-common.dll",
                    }:
                        archive.extract(item, local)
        else:
            shutil.copyfile(path, local / name)


def assemble(cache, folder, captions=False):
    runtime = folder / "runtime"
    runtime.mkdir(parents=True)
    compile_app(folder)
    notices = []
    for name, (url, sha) in (ASSETS | dict(dependencies())).items():
        path = fetch(cache, name, url, sha)
        notices.append(f"{name}  {sha}  {url}")
        if name.endswith((".zip", ".whl")):
            with zipfile.ZipFile(path) as archive:
                archive.extractall(runtime)
        else:
            shutil.copyfile(path, runtime / name)
    if captions:
        bundle_captions(cache, runtime, notices)
        shutil.copyfile(UI / "caption.py", runtime / "caption.py")
    shutil.copytree(
        ROOT / "src/semanticvideo",
        runtime / "semanticvideo",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copyfile(UI / "vision.py", runtime / "vision.py")
    shutil.copyfile(UI / "worker.py", runtime / "worker.py")
    shutil.copy(ROOT / "LICENSE", folder)
    shutil.copy(UI / "README.md", folder)
    (folder / "SOURCES.txt").write_text("\n".join(notices), encoding="utf8")


def verify(archive, video, base):
    folder = base / "离线 测试"
    with zipfile.ZipFile(archive) as package:
        package.extractall(folder)
    compile_app(folder, True)
    env = dict(os.environ, PATH=str(Path(os.environ["SYSTEMROOT"]) / "System32"))
    clip = base / "测试 视频.mp4"
    if video:
        shutil.copyfile(video, clip)
    else:
        subprocess.run(
            [
                folder / "runtime/python.exe",
                "-I",
                "-B",
                "-c",
                "import cv2, numpy as np, sys\n"
                "v=cv2.VideoWriter(sys.argv[1],cv2.VideoWriter_fourcc(*'mp4v'),10,(320,240))\n"
                "for i in range(20): v.write(np.full((240,320,3),i*10,np.uint8))\n"
                "v.release()",
                clip,
            ],
            env=env,
            check=True,
        )
    subprocess.run(
        [folder / "Smoke.exe", clip], cwd=base, env=env, check=True, timeout=150
    )
    subprocess.run(
        [sys.executable, UI / "verify_api.py", folder / "runtime", clip, base],
        check=True,
        env=env,
    )
    if (folder / "runtime/caption").is_dir():
        report = base / "离线 结果"
        subprocess.run(
            [
                folder / "runtime/python.exe",
                "-I",
                "-B",
                "-m",
                "worker",
                clip,
                report,
                "--settings",
            ],
            input=json.dumps({"provider": "bundled", "limit": 1}).encode(),
            stdout=subprocess.PIPE,
            check=True,
            timeout=180,
            env=env,
        )
        data = json.loads((report / "video.semantic.json").read_text(encoding="utf8"))
        (annotation,) = data["annotations"]
        if (
            not annotation["value"]["summary"]
            or annotation["provenance"][0]["source"] != "local_model"
            or (report / "input.jpg").exists()
        ):
            raise ValueError("invalid bundled caption")
    (result,) = (base / "results").iterdir()
    if (
        not (result / "Studio.html").is_file()
        or not (result / "video.semantic.json").is_file()
    ):
        raise ValueError("missing output")


def build(output, cache, video, captions=False):
    output.mkdir(exist_ok=True, parents=True)
    cache.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        folder = base / "bundle"
        assemble(cache, folder, captions)
        name = (
            "SemanticVideo-Qwen-windows-x64"
            if captions
            else "SemanticVideo-Desktop-windows-x64"
        )
        archive = Path(shutil.make_archive(str(base / name), "zip", folder))
        verify(archive, video, base)
        shutil.copyfile(archive, output / archive.name)
        print(output / archive.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=ROOT / "build/desktop")
    parser.add_argument("--captions", action="store_true")
    parser.add_argument("--video", type=Path)
    build(**vars(parser.parse_args()))
