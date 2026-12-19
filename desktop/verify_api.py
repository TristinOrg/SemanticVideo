"""Exercise the packaged worker against loopback fixtures without API credentials."""

import base64
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def verify(runtime, clip, base):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            if self.path == "/api/tags":
                data = {"models": [{"name": "fixture"}]}
            elif self.headers.get("x-goog-api-key"):
                data = {"models": [{"name": "models/fixture"}]}
            else:
                assert self.path == "/v1/models"
                data = {"data": [{"id": "fixture"}]}
            self.wfile.write(json.dumps(data).encode())

        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/v1/audio/transcriptions":
                assert b'filename="audio.mp3"' in data and b"whisper-1" in data
                assert b"private-test" not in data
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"segments":[{"text":"hello","start":0,"end":1}]}')
                return
            body = json.loads(data)
            requests.append((self.path, self.headers.get("Authorization"), body))
            if body.get("model") == "reject":
                self.send_error(401)
                return
            message = {"message": {"content": "测试画面"}}
            self.send_response(200)
            self.end_headers()
            if self.path == "/v1/messages":
                assert self.headers["x-api-key"] == "fixture-secret"
                assert body["messages"][0]["content"][0]["source"]["data"]
                message = {"content": [{"type": "text", "text": "测试画面"}]}
            elif self.path == "/v1/models/fixture:generateContent":
                assert self.headers["x-goog-api-key"] == "fixture-secret"
                assert body["contents"][0]["parts"][1]["inline_data"]["data"]
                message = {
                    "candidates": [{"content": {"parts": [{"text": "测试画面"}]}}]
                }
            elif self.path == "/v1/responses":
                assert body["input"][0]["content"][1]["image_url"]
                message = {
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "测试画面"}],
                        }
                    ]
                }
            elif self.path != "/api/chat":
                message = {"choices": [message]}
            self.wfile.write(json.dumps(message).encode())

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}"
        for case in ("ollama", "compatible", "reject", "openai"):
            folder = base / case
            config = {
                "url": address if case == "ollama" else address + "/v1",
                "provider": "compatible" if case == "reject" else case,
                "model": case,
                "limit": 2,
                "noCache": True,
                "key": "fixture-secret",
            }
            result = subprocess.run(
                [
                    runtime / "python.exe",
                    "-I",
                    "-B",
                    "-m",
                    "worker",
                    clip,
                    folder,
                    "--settings",
                ],
                input=json.dumps(config).encode(),
                capture_output=True,
                timeout=120,
            )
            if case in ("reject", "openai"):
                assert result.returncode and b'"error"' in result.stdout
                if case == "reject":
                    assert b"401" in result.stdout and len(requests) == 1
                    requests.clear()
                else:
                    assert not requests
                continue
            assert result.returncode == 0, result.stderr
            manifest = (folder / "video.semantic.json").read_text(encoding="utf8")
            assert config["key"] not in manifest and address not in manifest
            assert not json.loads(manifest)["analysis_runs"][0]["parameters"][
                "cache_enabled"
            ]
            assert not (base / ".semanticvideo.sqlite").exists()
            items = [
                a
                for a in json.loads(manifest)["annotations"]
                if a["id"].startswith("annotation.scene.")
            ]
            assert 1 <= len(requests) == len(items) <= 2
            assert items[0]["value"]["summary"] == "测试画面"
            assert (folder / "Studio.html").exists()
            for path, token, body in requests:
                assert token == "Bearer fixture-secret"
                msg = body["messages"][0]
                if case == "ollama":
                    assert path == "/api/chat"
                    image = msg["images"][0]
                else:
                    assert path == "/v1/chat/completions"
                    image = msg["content"][1]["image_url"]["url"].split(",")[1]
                assert base64.b64decode(image).startswith(b"\xff\xd8")
            requests.clear()
        for kind in (
            "compatible",
            "responses",
            "anthropic",
            "gemini",
            "ollama",
            "azure",
        ):
            config.update(
                provider=kind,
                model="fixture",
                url=address if kind == "ollama" else address + "/v1",
            )
            for action in ("list", "test"):
                reply = json.loads(
                    subprocess.check_output(
                        [runtime / "python.exe", "-I", "-B", "-m", "vision", action],
                        input=json.dumps(config).encode(),
                        timeout=30,
                    )
                )
                assert reply == (
                    {"models": ["fixture"]}
                    if action == "list"
                    else {"text": "测试画面"}
                ), reply
        audio = base / "private-test.mp3"
        audio.write_bytes(b"fixture")
        config.update(provider="compatible", url=address + "/v1")
        subprocess.run(
            [
                runtime / "python.exe",
                "-I",
                "-B",
                "-c",
                "from vision import SpeechEndpoint;import sys,json,pathlib;"
                "p=SpeechEndpoint(json.load(sys.stdin));"
                "r=p.transcribe(pathlib.Path(sys.argv[1]));"
                "assert r.segments[0].text=='hello'",
                audio,
            ],
            input=json.dumps(config).encode(),
            check=True,
            timeout=30,
        )
        server.shutdown()


if __name__ == "__main__":
    verify(*(Path(arg) for arg in sys.argv[1:]))
