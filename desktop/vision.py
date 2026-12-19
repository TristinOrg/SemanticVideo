"""Explicit desktop vision endpoints. No SDK, redirects or automatic retries."""

import base64
import http.client
import ipaddress
import json
from urllib.parse import quote, urlencode, urlsplit


class ProviderError(Exception):
    pass


def endpoint(config):
    kind = config["provider"]
    if kind not in (
        "openai",
        "compatible",
        "ollama",
        "gemini",
        "anthropic",
        "responses",
        "azure",
    ):
        raise ProviderError("未知模型服务")
    url = config["url"].rstrip("/")
    if kind == "openai" and (url != "https://api.openai.com/v1" or not config["key"]):
        raise ProviderError("请填写 OpenAI API Key")
    parsed = urlsplit(url)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
        or "\\" in url
        or not url.isascii()
        or any(char.isspace() for char in url)
    ):
        raise ProviderError("请检查服务地址。不能包含凭据或查询参数")
    loopback = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    lan = False
    try:
        ip = ipaddress.ip_address(parsed.hostname)
        lan = any(
            ip in ipaddress.ip_network(net)
            for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        )
    except ValueError:
        pass
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and (loopback or (lan and not config["key"]))
    ):
        raise ProviderError("请使用 HTTPS。本机或无密钥的私有局域网 IP 可使用 HTTP")
    if not config["model"].strip() or not 1 <= config["limit"] <= 60:
        raise ProviderError("请填写视觉模型名称。采样上限为 1 到 60 帧")
    return parsed


def request(config, path, payload=None, content_type="application/json"):
    parsed = endpoint(config)
    kind = config["provider"]
    headers = {"Content-Type": content_type}
    key = config["key"]
    if kind == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
        if key:
            headers["x-api-key"] = key
    elif kind == "gemini" and key:
        headers["x-goog-api-key"] = key
    elif kind == "azure" and key:
        headers["api-key"] = key
    elif key:
        headers["Authorization"] = "Bearer " + key
    transport = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    conn = transport(parsed.hostname, parsed.port, timeout=90 if payload else 12)
    try:
        conn.request(
            "POST" if payload else "GET",
            parsed.path + path,
            payload
            if isinstance(payload, bytes)
            else json.dumps(payload)
            if payload
            else None,
            headers,
        )
        response = conn.getresponse()
        if response.status != 200:
            reason = {
                401: "请检查密钥",
                403: "请检查访问权限",
                404: "请检查地址和模型名",
                429: "请检查额度或稍后重试",
            }.get(response.status, "请检查服务及模型的图片支持")
            raise ProviderError(f"HTTP {response.status} · {reason}")
        body = response.read(16_777_217)
        if len(body) > 16_777_216:
            raise ProviderError("响应太大。请手动填写模型")
        return json.loads(body)
    except (OSError, http.client.HTTPException) as exc:
        raise ProviderError("连接失败或超时。请检查服务、证书和地址") from exc
    except ValueError as exc:
        raise ProviderError("响应格式异常。请检查基础地址") from exc
    finally:
        conn.close()


def payload_for(config, jpeg):
    kind = config["provider"]
    model = config["model"]
    image = base64.b64encode(jpeg).decode("ascii")
    url = "data:image/jpeg;base64," + image
    from semanticvideo.analysis.structured import PROMPT, SCENE_SCHEMA

    prompt = PROMPT + " JSON Schema: " + json.dumps(SCENE_SCHEMA, ensure_ascii=False)
    message = {"role": "user"}
    if kind == "anthropic":
        message["content"] = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": image},
            },
            {"type": "text", "text": prompt},
        ]
        return "/messages", dict(model=model, messages=[message], max_tokens=256)
    if kind == "gemini":
        parts = [
            {"text": prompt},
            {"inline_data": {"mime_type": "image/jpeg", "data": image}},
        ]
        return "/models/" + quote(
            model.removeprefix("models/"), safe=""
        ) + ":generateContent", {"contents": [{"parts": parts}]}
    if kind == "responses":
        message["content"] = [
            {"type": "input_text", "text": prompt},
            {"type": "input_image", "image_url": url},
        ]
        return "/responses", dict(model=model, input=[message], store=False)
    if kind == "ollama":
        message.update(content=prompt, images=[image])
    else:
        message.update(
            content=[
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": url}},
            ]
        )
    payload = dict(model=model, messages=[message], stream=False)
    if kind == "ollama":
        payload["format"] = SCENE_SCHEMA
    if kind == "openai":
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "scene", "schema": SCENE_SCHEMA, "strict": True},
        }
        payload["store"] = False
    return "/api/chat" if kind == "ollama" else "/chat/completions", payload


def describe(config, jpeg):
    endpoint(config)
    kind = config["provider"]
    data = request(config, *payload_for(config, jpeg))
    try:
        if kind == "anthropic":
            value = " ".join(p["text"] for p in data["content"] if p["type"] == "text")
        elif kind == "gemini":
            value = " ".join(
                p["text"]
                for p in data["candidates"][0]["content"]["parts"]
                if "text" in p and not p.get("thought")
            )
        elif kind == "responses":
            value = " ".join(
                p["text"]
                for item in data["output"]
                if item["type"] == "message"
                for p in item["content"]
                if p["type"] == "output_text"
            )
        else:
            value = (data if kind == "ollama" else data["choices"][0])["message"][
                "content"
            ]
        if not isinstance(value, str) or not value.strip():
            raise ValueError
        return value.strip()[:8192]
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise ProviderError("模型未返回画面描述。请检查视觉模型和接口格式") from exc


def models(config):
    kind = config["provider"]
    config = dict(config, model="discovery")
    path = "/api/tags" if kind == "ollama" else "/models"
    result = set()
    query = ""
    for _ in range(20):
        data = request(config, path + query)
        named = kind in ("ollama", "gemini")
        for item in data["models" if named else "data"]:
            name = item["name" if named else "id"]
            if kind == "gemini":
                name = name.removeprefix("models/")
                if "generateContent" not in item.get(
                    "supportedGenerationMethods", ["generateContent"]
                ):
                    continue
            if (
                isinstance(name, str)
                and name.strip()
                and len(name) <= 256
                and name.isprintable()
            ):
                result.add(name)
        if kind == "gemini" and data.get("nextPageToken"):
            query = "?" + urlencode({"pageToken": data["nextPageToken"]})
        elif kind == "anthropic" and data.get("has_more") and data.get("last_id"):
            query = "?" + urlencode({"after_id": data["last_id"]})
        else:
            break
    if not result:
        raise ProviderError("服务未列出模型。可手动填写模型 ID")
    return sorted(result)[:3000]


class SpeechEndpoint:
    """Explicit opt-in only. The source name never goes into a multipart body."""

    name = "semanticvideo-audio"
    model = "whisper-1"
    version = "1"
    skip_missing_audio = True

    def __init__(self, config):
        import hashlib

        from semanticvideo.schema import AnnotationStatus, ProvenanceSource

        self.provider = config["provider"]
        if self.provider not in {"openai", "compatible", "responses"}:
            raise ProviderError("此协议不支持音频转写")
        self.status = AnnotationStatus.MACHINE_GENERATED
        self.source = ProvenanceSource.REMOTE_MODEL
        self.config = config
        self.cache_namespace = hashlib.sha256(config["url"].encode()).hexdigest()

    def transcribe(self, path):
        import secrets

        from semanticvideo.analysis.transcription import (
            TranscriptResult,
            TranscriptSegmentResult,
        )

        if path.stat().st_size > 24000000:
            raise ProviderError("音频超过 24 MB。请提供同名字幕或关闭转写")
        boundary = secrets.token_hex(24)
        body = b""
        for key, value in {
            "model": self.model,
            "response_format": "verbose_json",
        }.items():
            body += (
                f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{key}"\r\n\r\n{value}\r\n'
            ).encode()
        body += (
            (
                f"--{boundary}\r\nContent-Disposition: form-data; "
                'name="file"; filename="audio.mp3"\r\n'
                "Content-Type: audio/mpeg\r\n\r\n"
            ).encode()
            + path.read_bytes()
            + f"\r\n--{boundary}--\r\n".encode()
        )
        data = request(
            self.config,
            "/audio/transcriptions",
            body,
            "multipart/form-data; boundary=" + boundary,
        )
        try:
            return TranscriptResult(
                language=data.get("language") or "und",
                segments=tuple(
                    TranscriptSegmentResult(
                        text=s["text"].strip(),
                        start_seconds=s["start"],
                        end_seconds=s["end"],
                    )
                    for s in data["segments"]
                    if s["text"].strip()
                ),
            )
        except (AttributeError, KeyError, ValueError, TypeError) as exc:
            raise ProviderError("转写服务没有返回有效时间段") from exc


def probe(config, action):
    if action == "list":
        return {"models": models(config)}
    if action != "test":
        raise ProviderError("无效操作")
    from io import BytesIO

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (192, 192), "white")
    ImageDraw.Draw(image).ellipse((32, 32, 160, 160), fill="red")
    buf = BytesIO()
    image.save(buf, format="JPEG")
    return {"text": describe(config, buf.getvalue())[:120]}


if __name__ == "__main__":
    import sys

    try:
        reply = probe(json.loads(sys.stdin.buffer.readline()), sys.argv[1])
    except ProviderError as exc:
        reply = {"error": str(exc)}
    except Exception:
        reply = {"error": "请检查地址、认证和接口格式。也可手动填写模型 ID"}
    print(json.dumps(reply))
