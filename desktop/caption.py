"""CPU-only image captions using the bundled, offline llama.cpp executable."""

import ctypes
import os
import subprocess
from pathlib import Path

from vision import ProviderError

MODEL = "Qwen3.5-0.8B-Q4_K_M"
ENGINE = Path(__file__).parent / "caption"


def bind_lifetime():
    """Windows x64 job inherited by children. Closing the worker stops inference."""
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on the packaged Win64 target.
    limits = ctypes.create_string_buffer(144)
    ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
    job = kernel.CreateJobObjectW(None, None)
    if (
        not job
        or not kernel.SetInformationJobObject(job, 9, limits, ctypes.sizeof(limits))
        or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())
    ):
        raise ProviderError("无法启动隔离的本地模型。请重新打开应用")
    # Keep the non-inheritable handle open for the entire worker lifetime.


def caption(cv, image, folder):
    h, w = image.shape[:2]
    scale = min(1, 256 / max(w, h))
    thumb = cv.resize(
        image,
        (max(1, round(w * scale)), max(1, round(h * scale))),
        interpolation=cv.INTER_AREA,
    )
    path = folder / "input.jpg"
    path.write_bytes(
        cv.imencode(".jpg", thumb, [cv.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()
    )
    # A small input caps visual tokens. Never inherit user-defined model endpoints.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("LLAMA_", "GGML_", "HF_"))
    }
    threads = str(min(4, os.cpu_count() or 1))
    command = [
        ENGINE / "llama-mtmd-cli.exe",
        "-m",
        MODEL + ".gguf",
        "--mmproj",
        "mmproj-F16.gguf",
        "--jinja",
        "--chat-template",
        "{% for m in messages %}<|im_start|>{{ m.role }}\n"
        "{{ m.content }}<|im_end|>\n{% endfor %}"
        "{% if add_generation_prompt %}<|im_start|>assistant\n"
        "<think>\n\n</think>\n\n{% endif %}",
        "--offline",
        "--device",
        "none",
        "--no-mmproj-offload",
        "--no-warmup",
        "-t",
        threads,
        "-tb",
        threads,
        "-c",
        "2048",
        "-n",
        "96",
        "--temp",
        "0",
        "--image",
        path.resolve(),
        "-p",
        "用一句简短中文描述图片中可见的场景与主要物体。如果看不清就回答画面不清晰。",
    ]
    try:
        output = subprocess.check_output(
            command,
            env=env,
            cwd=ENGINE,
            timeout=150,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProviderError(
            "本地推理失败。请检查程序是否已完整解压及内存是否充足"
        ) from exc
    finally:
        path.unlink(missing_ok=True)
    text = output.decode("utf8", errors="replace").rsplit("</think>", 1)[-1].strip()
    if not text or "<think>" in text:
        raise ProviderError("本地模型未生成有效描述。请检查画面或调整采样间隔后重试")
    return " ".join(text.split())[:500]
