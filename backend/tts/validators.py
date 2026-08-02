"""云端 TTS 连接验证（P0-A，基于 ws_client 的握手探针）。

仅做鉴权与最小连接检查（PRD：不发送正文、图片、完整文档或参考录音）：

- 阿里云百炼 Qwen3-TTS-VC-Realtime：WebSocket 握手 + 等待 `session.created`，
  官方文档确认 Authorization 在握手阶段校验（无效 Key → HTTP 401/403）；
  不发送 `session.update`（无 voice 的最小探测即可，避免依赖克隆音色 ID）。
- 火山引擎豆包语音 V3：WebSocket 单向流式端点，凭证经请求头
  `X-Api-App-Id` / `X-Api-Access-Key` 在连接阶段校验。

P0-C 之后验证逻辑与生成适配器共用同一 `WebSocketClient` 实现。
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from typing import Dict, Optional, Tuple

from .engine_config import (
    ALIYUN_WS_URL,
    VOLCENGINE_WS_URL,
    VOLCENGINE_RESOURCE_ID,
    ERROR_CREDENTIALS_INVALID,
    ERROR_CREDENTIALS_MISSING,
    ERROR_ENGINE_UNAVAILABLE,
    STATUS_CONNECTED,
    STATUS_INVALID,
    STATUS_UNCONFIGURED,
    STATUS_UNAVAILABLE,
    mask_error_message,
)
from .ws_client import (
    WebSocketHandshakeError,
    WebSocketError,
    classify_connect_error,
    ws_probe,
)

# 探针窗口：首包 TLS + CDN 路由可能超过 8 秒，放宽到 15 秒减少瞬态误报
PROBE_TIMEOUT_SEC = float(os.environ.get("READER_VALIDATE_TIMEOUT_SEC", "15"))
# 非鉴权失败（网络/超时）自动重试次数（间隔 1 秒），瞬态抖动自愈
PROBE_RETRIES = int(os.environ.get("READER_VALIDATE_RETRIES", "1"))
PROBE_RETRY_DELAY_SEC = 1.0


class ProbeResult:
    __slots__ = ("handshake_status", "handshake_ok", "frame_received", "detail")

    def __init__(self, handshake_status: int, handshake_ok: bool,
                 frame_received: bool = False, detail: str = ""):
        self.handshake_status = handshake_status
        self.handshake_ok = handshake_ok
        self.frame_received = frame_received
        self.detail = detail

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return (f"ProbeResult(status={self.handshake_status}, ok={self.handshake_ok}, "
                f"frame={self.frame_received}, detail={self.detail!r})")


def probe_websocket(
    url: str,
    headers: Dict[str, str],
    timeout: float = PROBE_TIMEOUT_SEC,
    payload: Optional[Dict] = None,
    retries: int = PROBE_RETRIES,
) -> ProbeResult:
    """Synchronous wrapper around the async ws_probe (for RPC thread use).

    非鉴权失败（网络/超时）自动重试 retries 次（间隔 1 秒），瞬态抖动自愈；
    鉴权失败（401/403）不重试——Key 错误重试无意义。
    """
    last: Optional[ProbeResult] = None
    for attempt in range(retries + 1):
        try:
            ok, status, detail = asyncio.run(
                ws_probe(url, headers, timeout=timeout, payload=payload)
            )
        except WebSocketHandshakeError as exc:
            # 鉴权失败：立即返回，绝不重试
            return ProbeResult(exc.status or 0, False, detail=exc.detail)
        except WebSocketError as exc:
            last = ProbeResult(0, False, detail=classify_connect_error(exc, timeout))
        except Exception as exc:  # noqa: BLE001 - probe must never crash the server
            last = ProbeResult(0, False, detail=classify_connect_error(exc, timeout))
        else:
            last = ProbeResult(status or 0, ok, detail=detail)
        # 成功或鉴权失败：立即返回（重试只针对网络类瞬态失败）
        if last.handshake_ok or last.handshake_status in (401, 403):
            return last
        if attempt < retries:
            time.sleep(PROBE_RETRY_DELAY_SEC)
    return last


# ---------------------------------------------------------------------------
# 提供商验证器
# ---------------------------------------------------------------------------
def validate_aliyun(api_key: str) -> Tuple[str, str, str]:
    """Validate a DashScope API key via the Qwen-TTS Realtime handshake.

    Qwen-TTS Realtime 协议：连接建立后服务端主动下发 `session.created`。
    鉴权在握手阶段完成，因此最小验证 = 握手成功 + 收到 `session.created`；
    不发送正文、session.update 或克隆音色（PRD：仅鉴权与最小连接检查）。

    Returns (status, masked_message, error_code).
    """
    if not api_key:
        return STATUS_UNCONFIGURED, "未配置 API Key", ERROR_CREDENTIALS_MISSING
    headers = {"Authorization": "Bearer " + api_key.strip()}
    result = probe_websocket(ALIYUN_WS_URL, headers)
    if result.handshake_status in (401, 403):
        return STATUS_INVALID, "API Key 无效（401/403）", ERROR_CREDENTIALS_INVALID
    if result.handshake_ok:
        return STATUS_CONNECTED, "已连接", ""
    return STATUS_UNAVAILABLE, mask_error_message(result.detail), ERROR_ENGINE_UNAVAILABLE


def validate_volcengine(app_id: str, access_token: str) -> Tuple[str, str, str]:
    """Validate Volcengine App ID + Access Token via the V3 WS handshake.

    Returns (status, masked_message, error_code).
    """
    if not app_id or not access_token:
        return STATUS_UNCONFIGURED, "未配置 App ID 或 Access Token", ERROR_CREDENTIALS_MISSING
    headers = {
        # 文档对大小写不一致（X-Api-App-Id / X-Api-App-Key），两个都带
        "X-Api-App-Id": app_id.strip(),
        "X-Api-App-Key": app_id.strip(),
        "X-Api-Access-Key": access_token.strip(),
        "X-Api-Resource-Id": VOLCENGINE_RESOURCE_ID,
        "X-Api-Request-Id": str(uuid.uuid4()),
    }
    result = probe_websocket(VOLCENGINE_WS_URL, headers)
    if result.handshake_status in (401, 403):
        return STATUS_INVALID, "鉴权失败，请检查 App ID 与 Access Token", ERROR_CREDENTIALS_INVALID
    if result.handshake_ok:
        return STATUS_CONNECTED, "已连接", ""
    return STATUS_UNAVAILABLE, mask_error_message(result.detail), ERROR_ENGINE_UNAVAILABLE
