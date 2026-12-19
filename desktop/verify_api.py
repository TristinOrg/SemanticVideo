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
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), body))
            if body["model"] == "reject":
                self.send_error(401)
                return
            message = {"message": {"content": "测试画面"}}
            self.send_response(200)
            self.end_headers()
            if self.path != "/api/chat":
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
            items = json.loads(manifest)["annotations"]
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
        server.shutdown()


if __name__ == "__main__":
    verify(*(Path(arg) for arg in sys.argv[1:]))
