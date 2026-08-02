"""火山引擎 · 豆包语音 V3 流式 TTS 适配器（P0-C）。

协议（官方“WebSocket 单向流式-V3”文档 6561/1719100，字节级布局经
社区 SDK 交叉核对）：

- 端点：`wss://openspeech.bytedance.com/api/v3/tts/unidirectional/stream`
- 鉴权（旧版控制台，PRD 的 App ID + Access Token）：
  `X-Api-App-Id` / `X-Api-Access-Key`（+ `X-Api-Resource-Id`）
- 复刻音色资源：`X-Api-Resource-Id: seed-icl-2.0`（声音复刻 ICL 2.0）。
  PRD 硬约束：必须使用 VoiceProfile 云端克隆音色，绝不使用预设音色。
- 请求帧（SendText）：`0x11 0x10 0x10 0x00` + uint32 负载长度 + JSON：
  `{"user":{"uid":...},"req_params":{"text":...,"speaker":<克隆音色 ID>,
   "audio_params":{"format":"pcm","sample_rate":24000}}}`
- 响应帧：4B header（byte1 高4位=消息类型 0x9 JSON/0xB 音频/0xF 错误，
  低4位=flags 0x4 带事件号）+ int32 事件号 + [LP session_id] + LP 负载
  （LP = uint32 长度 + 内容）；事件：350 句首 / 352 音频 / 351 句尾 /
  152 会话完成 / 153 会话失败。
- 结束后发送 FinishConnection 帧（0x11 0x14 0x10 0x00 + event=2 + "{}"）。
"""

from __future__ import annotations

import json
import struct
import time
import uuid
from typing import AsyncIterator, Optional, Tuple

from .engine_base import (
    TTSChunk,
    TTSConfig,
    TTSEngineBase,
    TTSEngineStatus,
)
from .engine_config import (
    ERROR_CREDENTIALS_INVALID,
    ERROR_ENGINE_UNAVAILABLE,
    ERROR_VOICE_ID_MISSING,
    VOLCENGINE_RESOURCE_ID,
    VOLCENGINE_WS_URL,
    mask_error_message,
)
from .ws_client import (
    OP_BINARY,
    OP_CLOSE,
    OP_TEXT,
    WebSocketClient,
    WebSocketError,
    WebSocketHandshakeError,
)

# 帧 header 常量（v1 / 4-byte header）
HEADER_V1_4B = 0x11
FRAME_FULL_CLIENT_NO_EVENT = 0x10   # SendText
FRAME_FULL_CLIENT_WITH_EVENT = 0x14  # FinishConnection
SERIAL_JSON = 0x10
MSG_FULL_SERVER_RESPONSE = 0x94      # JSON payload（服务端）
MSG_AUDIO_ONLY_RESPONSE = 0xB4       # 二进制音频（服务端）
MSG_ERROR = 0xF0                     # 错误帧

# 事件号
EVENT_FINISH_CONNECTION = 2
EVENT_CONNECTION_FINISHED = 52
EVENT_SESSION_FINISHED = 152
EVENT_SESSION_FAILED = 153
EVENT_TTS_SENTENCE_START = 350
EVENT_TTS_SENTENCE_END = 351
EVENT_TTS_RESPONSE = 352


def _lp_bytes(data: bytes, offset: int) -> Tuple[Optional[bytes], int]:
    """读取 length-prefixed 字段（uint32 BE 长度 + 内容）。"""
    if offset + 4 > len(data):
        return None, offset
    size = struct.unpack(">I", data[offset:offset + 4])[0]
    offset += 4
    if offset + size > len(data):
        return None, offset
    return data[offset:offset + size], offset + size


def parse_server_packet(data: bytes) -> dict:
    """解析 V3 服务端响应帧 → {msg_type, event, session_id, payload, audio, error_code}。"""
    result = {
        "msg_type": 0, "event": 0, "session_id": "",
        "payload": None, "audio": b"", "error_code": 0,
    }
    if len(data) < 4:
        return result
    msg_type = data[1]
    result["msg_type"] = msg_type
    offset = 4

    if msg_type == MSG_ERROR:
        if offset + 4 > len(data):
            return result
        result["error_code"] = struct.unpack(">i", data[offset:offset + 4])[0]
        offset += 4
        payload, _ = _lp_bytes(data, offset)
        result["payload"] = _decode_payload(payload)
        return result

    if offset + 4 > len(data):
        return result
    result["event"] = struct.unpack(">i", data[offset:offset + 4])[0]
    offset += 4

    if result["event"] == EVENT_CONNECTION_FINISHED:
        conn_id, offset = _lp_bytes(data, offset)
        payload, _ = _lp_bytes(data, offset)
        result["payload"] = _decode_payload(payload)
        return result

    session_id, offset = _lp_bytes(data, offset)
    if session_id is not None:
        result["session_id"] = session_id.decode("utf-8", errors="replace")

    if msg_type == MSG_AUDIO_ONLY_RESPONSE:
        audio, _ = _lp_bytes(data, offset)
        result["audio"] = audio or b""
        return result

    payload, _ = _lp_bytes(data, offset)
    result["payload"] = _decode_payload(payload)
    return result


def _decode_payload(payload: Optional[bytes]):
    if not payload:
        return None
    try:
        return json.loads(payload.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


class VolcengineDoubaoVoiceEngine(TTSEngineBase):
    """Cloud TTS engine: Volcengine Doubao speech synthesis V3 (unidirectional)."""

    engine_id = "volcengine.doubao_voice_v3"

    def __init__(self, ws_url: str = VOLCENGINE_WS_URL):
        self.ws_url = ws_url
        self._active_client: Optional[WebSocketClient] = None
        self._cancel_requested = False

    # ------------------------------------------------------------------
    # TTSEngineBase
    # ------------------------------------------------------------------
    async def initialize(self) -> TTSEngineStatus:
        return TTSEngineStatus(
            engine_id=self.engine_id,
            is_ready=True,
            supports_streaming=True,
            supports_voice_clone=True,
            warm_latency_ms=0,
            cold_latency_ms=1500,
            model_size_gb=0.0,
            memory_usage_gb=0.0,
        )

    async def generate_stream(self, config: TTSConfig) -> AsyncIterator[TTSChunk]:
        if not config.provider_voice_id:
            yield TTSChunk(
                audio_bytes=b"",
                sample_rate=config.sample_rate,
                is_final=True,
                error=(
                    "VOICE_ID_MISSING: 云端引擎必须使用 VoiceProfile 中"
                    "已授权的克隆音色 ID，当前缺失"
                ),
            )
            return

        from ..tts.engine_config import credential_store

        creds = credential_store.get_credentials(self.engine_id)
        app_id = creds.get("app_id", "")
        access_token = creds.get("access_token", "")
        if not app_id or not access_token:
            yield TTSChunk(
                audio_bytes=b"",
                sample_rate=config.sample_rate,
                is_final=True,
                error="CREDENTIALS_MISSING: 未配置 App ID / Access Token",
            )
            return

        self._cancel_requested = False
        client = WebSocketClient(
            self.ws_url,
            headers={
                # 文档对大小写不一致，两个都带
                "X-Api-App-Id": app_id.strip(),
                "X-Api-App-Key": app_id.strip(),
                "X-Api-Access-Key": access_token.strip(),
                # 复刻音色资源（声音复刻 ICL 2.0）；PRD 只用克隆音色
                "X-Api-Resource-Id": VOLCENGINE_RESOURCE_ID,
                "X-Api-Request-Id": str(uuid.uuid4()),
                "X-Api-Connect-Id": str(uuid.uuid4()),
                "X-Control-Require-Usage-Tokens-Return": "*",
            },
            timeout=30.0,
        )
        self._active_client = client
        try:
            await client.connect()
        except WebSocketHandshakeError as exc:
            if exc.status in (401, 403):
                yield self._error_chunk(
                    config, "鉴权失败（HTTP %d）" % exc.status,
                    ERROR_CREDENTIALS_INVALID,
                )
            else:
                yield self._error_chunk(
                    config, "ENGINE_UNAVAILABLE: 连接失败（HTTP %d）" % exc.status,
                    ERROR_ENGINE_UNAVAILABLE,
                )
            return
        except WebSocketError as exc:
            yield self._error_chunk(
                config, "ENGINE_UNAVAILABLE: %s" % mask_error_message(str(exc)),
                ERROR_ENGINE_UNAVAILABLE,
            )
            return

        started = time.perf_counter()
        first_audio_ms: Optional[int] = None
        try:
            await client.send_binary(self._build_send_text(config))

            got_finish = False
            while not got_finish and not self._cancel_requested:
                opcode, payload = await client.recv()
                if opcode == OP_CLOSE:
                    break
                if opcode == OP_TEXT:
                    # 非二进制帧（服务端异常/关闭帧），容错继续或结束
                    continue
                if opcode != OP_BINARY or not payload:
                    continue
                msg = parse_server_packet(payload)

                if msg["msg_type"] == MSG_ERROR:
                    yield self._error_chunk(
                        config,
                        "ENGINE_UNAVAILABLE: 服务端错误 code=%s"
                        % msg["error_code"],
                        ERROR_ENGINE_UNAVAILABLE,
                    )
                    return
                if msg["event"] == EVENT_SESSION_FAILED:
                    yield self._error_chunk(
                        config,
                        "ENGINE_UNAVAILABLE: SessionFailed %s"
                        % mask_error_message(json.dumps(
                            msg["payload"], ensure_ascii=False
                        ) if msg["payload"] else ""),
                        ERROR_ENGINE_UNAVAILABLE,
                    )
                    return
                if msg["event"] == EVENT_TTS_RESPONSE and msg["audio"]:
                    audio = msg["audio"]
                    if first_audio_ms is None:
                        first_audio_ms = int((time.perf_counter() - started) * 1000)
                    duration_ms = int(len(audio) / (24000 * 2) * 1000)
                    yield TTSChunk(
                        audio_bytes=audio,
                        sample_rate=24000,
                        is_final=False,
                        duration_ms=duration_ms,
                    )
                elif msg["event"] == EVENT_SESSION_FINISHED:
                    got_finish = True
                # 350/351 句首句尾事件忽略（无字幕需求）

            if self._cancel_requested:
                yield TTSChunk(
                    audio_bytes=b"", sample_rate=config.sample_rate,
                    is_final=True, error="REQUEST_CANCELLED",
                )
            elif not got_finish:
                yield self._error_chunk(
                    config,
                    "ENGINE_UNAVAILABLE: 连接在会话完成前关闭",
                    ERROR_ENGINE_UNAVAILABLE,
                )
        except (WebSocketError, OSError) as exc:
            if self._cancel_requested:
                yield TTSChunk(
                    audio_bytes=b"", sample_rate=config.sample_rate,
                    is_final=True, error="REQUEST_CANCELLED",
                )
            else:
                yield self._error_chunk(
                    config, "ENGINE_UNAVAILABLE: %s" % mask_error_message(str(exc)),
                    ERROR_ENGINE_UNAVAILABLE,
                )
        finally:
            # FinishConnection（best-effort）+ 关闭
            try:
                await client.send_binary(self._build_finish_connection())
            except WebSocketError:
                pass
            await client.close()
            if self._active_client is client:
                self._active_client = None

    async def cancel(self) -> None:
        self._cancel_requested = True
        client = self._active_client
        if client is not None:
            await client.close()

    async def shutdown(self) -> None:
        await self.cancel()

    def health_check(self) -> bool:
        return True

    # ------------------------------------------------------------------
    # 帧构造
    # ------------------------------------------------------------------
    def _build_send_text(self, config: TTSConfig) -> bytes:
        req_params: dict = {
            "text": config.text,
            "speaker": config.provider_voice_id,
            "audio_params": {
                "format": "pcm",
                "sample_rate": 24000,
            },
        }
        # 声音复刻 2.0（saturn_ 前缀音色）需要 model 参数
        if config.provider_voice_id.startswith("saturn_"):
            req_params["model"] = "seed-tts-2.0-standard"
        payload = json.dumps({
            "user": {"uid": "reader-app"},
            "req_params": req_params,
        }, ensure_ascii=False).encode("utf-8")
        return (
            bytes([HEADER_V1_4B, FRAME_FULL_CLIENT_NO_EVENT, SERIAL_JSON, 0x00])
            + struct.pack(">I", len(payload))
            + payload
        )

    @staticmethod
    def _build_finish_connection() -> bytes:
        payload = b"{}"
        return (
            bytes([HEADER_V1_4B, FRAME_FULL_CLIENT_WITH_EVENT, SERIAL_JSON, 0x00])
            + struct.pack(">i", EVENT_FINISH_CONNECTION)
            + struct.pack(">I", len(payload))
            + payload
        )

    @staticmethod
    def _error_chunk(config: TTSConfig, message: str, error_code: str) -> TTSChunk:
        return TTSChunk(
            audio_bytes=b"",
            sample_rate=config.sample_rate,
            is_final=True,
            error="%s: %s" % (error_code, message),
        )

    # 供 server._tts_validate_config 识别提供商
    provider = "volcengine"
