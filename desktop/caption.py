"""Persistent image captions using the bundled, offline llama.cpp executable."""

import base64
import ctypes
import http.client
import json
import os
import queue
import re
import secrets
import subprocess
import threading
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


def environment():
    # Ignore model paths, endpoints and device overrides inherited from the shell.
    return {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("LLAMA_", "GGML_", "HF_", "MTMD_"))
    }


def choose_gpu(output):
    devices = []
    for device, name, free in re.findall(
        r"^\s*(Vulkan\d+): (.+?) \(\d+ MiB, (\d+) MiB free\)", output, re.M
    ):
        if int(free) < 1536 or re.search("llvmpipe|swiftshader|lavapipe", name, re.I):
            continue
        discrete = bool(
            re.search(r"GeForce|RTX|GTX|Quadro|Radeon.*\bRX|Arc.*\b[AB]\d", name, re.I)
        )
        devices.append((discrete, int(free), device, name))
    return max(devices)[2:] if devices else None


def gpu():
    try:
        result = subprocess.run(
            [ENGINE / "vulkan/llama-server.exe", "--list-devices"],
            cwd=ENGINE,
            env=environment(),
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=10,
            check=True,
        )
        return choose_gpu(result.stdout.decode("utf8", "replace"))
    except (OSError, subprocess.SubprocessError):
        return None


def watch(stream, ready):
    # Read the OS-assigned port from our child and keep draining its diagnostics.
    with stream:
        for line in stream:
            match = re.search(rb"listening on http://127\.0\.0\.1:(\d+)", line)
            if match:
                ready.put(int(match[1]))
    ready.put(None)


class Session:
    """One authenticated, loopback-only llama.cpp instance for the worker lifetime."""

    def __init__(self, cpu_only=False):
        self.cpu_only = cpu_only
        self.process = None
        self.backend = ""
        self.loads = 0

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
            self.process = None

    def start(self, device):
        self.close()
        backend = "vulkan" if device else "cpu"
        self.backend = "GPU · " + device[1] if device else "CPU"
        self.key = secrets.token_hex(32)
        env = environment()
        env["LLAMA_API_KEY"] = self.key
        threads = str(min(6, os.cpu_count() or 1))
        command = [
            ENGINE / backend / "llama-server.exe",
            "-m",
            MODEL + ".gguf",
            "--mmproj",
            "mmproj-F16.gguf",
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--offline",
            "--no-webui",
            "--no-warmup",
            "--reasoning",
            "off",
            "--cache-ram",
            "0",
            "--alias",
            MODEL,
            "-c",
            "2048",
            "-np",
            "1",
            "-t",
            threads,
            "-tb",
            threads,
        ]
        if device:
            env["MTMD_BACKEND_DEVICE"] = device[0]
            command.extend(["--device", device[0], "-ngl", "all"])
        else:
            command.extend(["--device", "none", "--no-mmproj-offload"])
        self.process = subprocess.Popen(
            command,
            cwd=ENGINE,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        ready = queue.SimpleQueue()
        threading.Thread(
            target=watch, args=(self.process.stdout, ready), daemon=True
        ).start()
        self.port = ready.get(timeout=90)
        if not self.port or self.process.poll() is not None:
            raise OSError("inference startup failed")
        self.loads += 1

    def generate(self, jpeg):
        if self.process.poll() is not None:
            raise OSError("inference stopped")
        from semanticvideo.analysis.structured import PROMPT, SCENE_SCHEMA

        content = [
            {"type": "text", "text": PROMPT},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + jpeg},
            },
        ]
        payload = {
            "model": MODEL,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0,
            "max_tokens": 256,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "scene", "schema": SCENE_SCHEMA},
            },
            "cache_prompt": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        try:
            conn.request(
                "POST",
                "/v1/chat/completions",
                json.dumps(payload),
                {
                    "Authorization": "Bearer " + self.key,
                    "Content-Type": "application/json",
                },
            )
            response = conn.getresponse()
            if response.status != 200:
                raise OSError("inference failed")
            result = json.loads(response.read(1048576))
            text = result["choices"][0]["message"]["content"]
            if not isinstance(text, str) or not text.strip() or "<think>" in text:
                raise ValueError("empty caption")
            return text.strip()
        finally:
            conn.close()

    def caption(self, cv, image):
        h, w = image.shape[:2]
        scale = min(1, 384 / max(w, h))
        thumb = cv.resize(
            image,
            (max(1, round(w * scale)), max(1, round(h * scale))),
            interpolation=cv.INTER_AREA,
        )
        jpeg = base64.b64encode(
            cv.imencode(".jpg", thumb, [cv.IMWRITE_JPEG_QUALITY, 90])[1]
        ).decode("ascii")
        while True:
            try:
                if self.process is None:
                    self.start(None if self.cpu_only else gpu())
                return self.generate(jpeg)
            except (
                OSError,
                http.client.HTTPException,
                ValueError,
                KeyError,
                IndexError,
                TypeError,
                queue.Empty,
                subprocess.SubprocessError,
            ) as exc:
                self.close()
                if self.backend.startswith("GPU"):
                    self.cpu_only = True
                    continue
                raise ProviderError("本地推理失败。请检查程序文件和可用内存") from exc
