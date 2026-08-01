"""Local vision engine backed by Ollama (PRD: minicpm-v4.6).

Talks to the locally running Ollama service over HTTP. Images are
downloaded (public URLs, no cookies), preprocessed (resize + JPEG
compression <= 512 KB), then described with a朗读-friendly prompt.

Failures never raise out of the public API: they return a result dict
with ``description=None`` and an ``error`` field so the app can fall back
to "这张图片暂时无法读取".
"""

import base64
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from .image_preprocessor import preprocess_image_bytes
from ..config import (
    OLLAMA_BASE_URL,
    OLLAMA_IMAGE_MAX_DIM,
    OLLAMA_KEEP_ALIVE,
    OLLAMA_NUM_CTX,
    OLLAMA_TIMEOUT_SEC,
    OLLAMA_VISION_MODEL,
    VISION_DESCRIPTION_MAX_CHARS,
)

DEFAULT_PROMPT = (
    "你是本地朗读助手的视觉模型。请始终使用简体中文回答，不要使用英文或繁体中文。"
    "用简体中文描述这张图片，内容要适合直接朗读："
    "正文照片说明主要内容；表格必须逐行读出每一列的内容，包括行标题、城市名、人名等标签，"
    "不要遗漏任何一列；流程图、统计图、示意图读出关键数字与事实。"
    "不确定的信息必须明确说“不确定”，禁止编造。控制在 200 字以内。"
)

# 1x1 transparent PNG used to force a model load during warmup.
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

_MARKDOWN_RE = re.compile(r"[*_`#>\[\]()]+")
_WS_RE = re.compile(r"\s+")


def _looks_english(text: str) -> bool:
    """Heuristic: description mostly composed of ASCII letters."""
    non_space = [c for c in text if not c.isspace()]
    if not non_space:
        return False
    ascii_letters = sum(1 for c in non_space if c.isascii() and c.isalpha())
    return ascii_letters / len(non_space) > 0.4


def _clean_description(text: str, max_chars: int) -> str:
    text = _MARKDOWN_RE.sub("", text or "")
    text = _WS_RE.sub(" ", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "。"
    return text


class OllamaVisionEngine:
    """HTTP client for a locally hosted Ollama vision model."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        num_ctx: Optional[int] = None,
        keep_alive: Optional[str] = None,
        timeout: Optional[float] = None,
        image_max_dim: Optional[int] = None,
        description_max_chars: Optional[int] = None,
    ):
        self.base_url = (base_url or OLLAMA_BASE_URL).rstrip("/")
        self.model = model or OLLAMA_VISION_MODEL
        self.num_ctx = num_ctx or OLLAMA_NUM_CTX
        self.keep_alive = keep_alive or OLLAMA_KEEP_ALIVE
        self.timeout = timeout or OLLAMA_TIMEOUT_SEC
        self.image_max_dim = image_max_dim or OLLAMA_IMAGE_MAX_DIM
        self.description_max_chars = description_max_chars or VISION_DESCRIPTION_MAX_CHARS
        self._healthy = False

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------
    def _post_json(self, path: str, payload: Dict[str, Any], timeout: Optional[float] = None) -> Dict[str, Any]:
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _get_json(self, path: str, timeout: float = 5.0) -> Dict[str, Any]:
        with urllib.request.urlopen(self.base_url + path, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def health_check(self) -> bool:
        """True when Ollama is reachable and serves the configured model."""
        try:
            data = self._get_json("/api/tags", timeout=5.0)
            names = [m.get("name", "") for m in data.get("models", [])]
            want = self.model.split(":")[0]
            self._healthy = any(n.split(":")[0] == want for n in names)
            if not self._healthy:
                self._healthy = any(want in n for n in names)
            return self._healthy
        except Exception:
            self._healthy = False
            return False

    def status(self) -> Dict[str, Any]:
        ok = self.health_check()
        return {
            "available": ok,
            "model": self.model,
            "base_url": self.base_url,
            "error": None if ok else (
                "Ollama 未运行或未安装模型 %s" % self.model
            ),
        }

    def warmup(self) -> Dict[str, Any]:
        """Force the model into memory (keep_alive keeps it resident)."""
        t0 = time.perf_counter()
        try:
            self._chat(content="ok", images=[_TINY_PNG], keep_alive=self.keep_alive)
            return {"ok": True, "latency_ms": int((time.perf_counter() - t0) * 1000)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def free_memory(self) -> None:
        """Ask Ollama to unload the model (keep_alive=0)."""
        try:
            self._post_json(
                "/api/generate",
                {"model": self.model, "keep_alive": 0},
                timeout=10.0,
            )
        except Exception:
            pass

    def describe_image(
        self,
        source: Dict[str, Any],
        alt: str = "",
        context: str = "",
    ) -> Dict[str, Any]:
        """Describe one image.

        ``source`` must contain exactly one of:
          image_url  - http(s) URL (fetched without cookies)
          image_path - local file path
          image_data - base64-encoded image bytes

        Returns {"description": str|None, "latency_ms": int, "error": str|None}.
        """
        t0 = time.perf_counter()
        try:
            raw = self._load_image_bytes(source)
            raw = self._upscale_small_image(raw)
            jpeg = preprocess_image_bytes(raw, max_dim=self.image_max_dim)
            b64 = base64.b64encode(jpeg).decode("ascii")
            content = DEFAULT_PROMPT
            if alt and alt.strip():
                content += "\n图片说明（仅供参考，需核实）：%s" % alt.strip()[:500]
            if context and context.strip():
                content += "\n上下文：%s" % context.strip()[:500]
            reply = self._chat(content=content, images=[b64], keep_alive=self.keep_alive)
            message = (reply.get("message") or {}).get("content", "") or ""
            description = _clean_description(message, self.description_max_chars)
            if description and _looks_english(description):
                # Model occasionally ignores the language instruction; retry once.
                retry = self._chat(
                    content="请用简体中文重新描述这张图片，不要使用任何英文。\n" + content,
                    images=[b64],
                    keep_alive=self.keep_alive,
                )
                retry_text = (retry.get("message") or {}).get("content", "") or ""
                retry_desc = _clean_description(retry_text, self.description_max_chars)
                if retry_desc and not _looks_english(retry_desc):
                    description = retry_desc
            if not description:
                return {
                    "description": None,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "error": "视觉模型返回了空描述",
                }
            return {
                "description": description,
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "error": None,
            }
        except Exception as exc:
            return {
                "description": None,
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "error": str(exc),
            }

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _chat(self, content: str, images: list, keep_alive: str) -> Dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": content,
                    "images": images,
                }
            ],
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "num_ctx": self.num_ctx,
                "temperature": 0.1,
            },
        }
        return self._post_json("/api/chat", payload)

    def _upscale_small_image(self, raw: bytes) -> bytes:
        """Upscale small images so small text stays legible to the model."""
        try:
            from PIL import Image
            import io

            img = Image.open(io.BytesIO(raw))
            w, h = img.size
            largest = max(w, h)
            if largest >= 1024:
                return raw
            scale = min(2.0, self.image_max_dim / largest)
            if scale < 1.2:
                return raw
            img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        except Exception:
            return raw

    def _load_image_bytes(self, source: Dict[str, Any]) -> bytes:
        if source.get("image_path"):
            with open(source["image_path"], "rb") as fh:
                return fh.read()
        if source.get("image_data"):
            return base64.b64decode(source["image_data"])
        if source.get("image_url"):
            return self._download(source["image_url"])
        raise ValueError("describe_image 需要 image_url / image_path / image_data 之一")

    def _download(self, url: str, max_bytes: int = 10 * 1024 * 1024) -> bytes:
        if not url.startswith(("http://", "https://")):
            raise ValueError("仅支持 http(s) 图片地址")
        import httpx

        with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
            with client.stream("GET", url, headers={"User-Agent": "ReaderApp/0.1"}) as resp:
                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "")
                if not content_type.startswith("image/"):
                    raise ValueError("非图片响应: %s" % content_type)
                chunks = []
                size = 0
                for chunk in resp.iter_bytes(65536):
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError("图片超过大小上限")
                return b"".join(chunks)


def create_engine() -> OllamaVisionEngine:
    return OllamaVisionEngine()
