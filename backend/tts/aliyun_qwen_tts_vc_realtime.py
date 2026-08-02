"""阿里云百炼 · Qwen3-TTS-VC-Realtime 流式 TTS 适配器（P0-C）。

模型：`qwen3-tts-vc-realtime-2026-01-15`（千问3-TTS-Flash 声音复刻实时语音合成，
官方文档核对日期 2026-08；协议为 Qwen-TTS Realtime，与旧的 Qwen-Audio-Realtime
对话式协议不兼容，切勿回退调用 `conversation.item.create`/`response.create`）。

协议（官方 WebSocket API 参考）：

- 端点：`wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-vc-realtime-2026-01-15`
  （华北2 北京；模型必须经 URL 查询参数 `model` 指定）
- 鉴权：`Authorization: Bearer <API Key>`，握手阶段校验（无效 → HTTP 401/403）。
- 流程（server_commit 模式 + 主动 commit 立即合成）：
  1. 连接 → 收 `session.created`
  2. `session.update`：`voice=<云端克隆音色 ID>`、`mode="server_commit"`、
     `language_type="Auto"`（中英混排）、`response_format="pcm"`、`sample_rate=24000`
  3. `input_text_buffer.append`：`{"text": ...}` 追加文本
  4. `input_text_buffer.commit`：立即合成当前缓冲（server_commit 模式下合法，
     语义为“不再缓存文本，立即合成”，后续仍维持 server_commit）
  5. 流式收 `response.created` → `response.audio.delta`（Base64 PCM 24kHz 16bit
     单声道）→ `response.audio.done` → `response.done`
  6. 发 `session.finish` → 收 `session.finished`（或服务端关闭连接）
- `error` 事件：客户端/服务端错误均由此返回；一律失败返回，避免挂死等待。

音色一致性（PRD 硬约束）：`provider_voice_id` 缺失时拒绝生成并返回
VOICE_ID_MISSING，绝不使用提供商预设音色。克隆音色必须经 `qwen-voice-enrollment`
以 `target_model=qwen3-tts-vc-realtime-2026-01-15` 复刻（音色不能跨模型使用）。
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
import uuid
from typing import AsyncIterator, Optional

from .engine_base import (
    TTSChunk,
    TTSConfig,
    TTSEngineBase,
    TTSEngineStatus,
)
from .engine_config import (
    ALIYUN_WS_URL,
    ALIYUN_MODEL_ID,
    ERROR_CREDENTIALS_INVALID,
    ERROR_ENGINE_UNAVAILABLE,
    ERROR_VOICE_ID_MISSING,
    mask_error_message,
)
from .ws_client import (
    OP_CLOSE,
    OP_TEXT,
    WebSocketClient,
    WebSocketError,
    WebSocketHandshakeError,
)

# Qwen-TTS Realtime 协议（官方 WebSocket API 参考）：
# - 客户端事件：session.update / input_text_buffer.append / input_text_buffer.commit
#   / session.finish（均要求 event_id，单次连接内唯一，建议 UUID）
# - 服务端事件：session.created / session.updated / input_text_buffer.committed /
#   response.created / response.audio.delta / response.audio.done / response.done /
#   session.finished / error
EVENT_SESSION_UPDATE = "session.update"
EVENT_INPUT_APPEND = "input_text_buffer.append"
EVENT_INPUT_COMMIT = "input_text_buffer.commit"
EVENT_SESSION_FINISH = "session.finish"
EVENT_SESSION_CREATED = "session.created"
EVENT_RESPONSE_CREATED = "response.created"
EVENT_AUDIO_DELTA = "response.audio.delta"
EVENT_AUDIO_DONE = "response.audio.done"
EVENT_RESPONSE_DONE = "response.done"
EVENT_SESSION_FINISHED = "session.finished"
EVENT_ERROR = "error"

# 音频输出格式：PCM 24kHz 16bit 单声道（与播放管线一致，勿改）
AUDIO_SAMPLE_RATE = 24000

# 会话就绪 / 合成完成后的收尾等待上限（秒）；超时按服务不可用处理
SESSION_READY_TIMEOUT_SEC = 15.0
RECV_IDLE_TIMEOUT_SEC = 60.0


class AliyunQwenTTSVCRealtimeEngine(TTSEngineBase):
    """Cloud TTS engine: Aliyun Bailian Qwen3-TTS-VC-Realtime (streaming)."""

    engine_id = "aliyun.qwen_tts_vc_realtime"

    def __init__(self, ws_url: str = ALIYUN_WS_URL):
        self.ws_url = ws_url
        self._active_client: Optional[WebSocketClient] = None
        self._cancel_requested = False

    # ------------------------------------------------------------------
    # TTSEngineBase
    # ------------------------------------------------------------------
    async def initialize(self) -> TTSEngineStatus:
        """轻量初始化：不发起网络连接（按需由 generate_stream 建立）。"""
        return TTSEngineStatus(
            engine_id=self.engine_id,
            is_ready=True,
            supports_streaming=True,
            supports_voice_clone=True,
            warm_latency_ms=0,
            cold_latency_ms=2000,
            model_size_gb=0.0,
            memory_usage_gb=0.0,
        )

    async def validate_connection(self, api_key: str) -> dict:
        """最小鉴权检查（供 RPC tts_validate_config 复用）。"""
        from .validators import validate_aliyun
        status, message, error_code = validate_aliyun(api_key)
        return {"status": status, "message": message, "error_code": error_code}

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
        api_key = creds.get("api_key", "")
        if not api_key:
            yield TTSChunk(
                audio_bytes=b"",
                sample_rate=config.sample_rate,
                is_final=True,
                error="CREDENTIALS_MISSING: 未配置 DashScope API Key",
            )
            return

        self._cancel_requested = False
        client = WebSocketClient(
            self.ws_url,
            headers={"Authorization": "Bearer " + api_key.strip()},
            timeout=30.0,
        )
        self._active_client = client
        try:
            await client.connect()
        except WebSocketHandshakeError as exc:
            if exc.status in (401, 403):
                yield self._error_chunk(
                    config, "API Key 无效（HTTP %d）" % exc.status,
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
        synthesis_done = False  # response.done 已收（含全部音频）
        try:
            # 1) 等待 session.created（官方流程：连接 → session.created → session.update）
            if not await self._await_session_created(client):
                if self._cancel_requested:
                    yield self._cancelled_chunk(config)
                else:
                    yield self._error_chunk(
                        config, "ENGINE_UNAVAILABLE: 会话未就绪或服务端拒绝",
                        ERROR_ENGINE_UNAVAILABLE,
                    )
                return

            # 2) session.update：锁定克隆音色 + 输出格式 + server_commit 模式
            await client.send_text(json.dumps({
                "event_id": self._new_event_id(),
                "type": EVENT_SESSION_UPDATE,
                "session": {
                    "voice": config.provider_voice_id,
                    "mode": "server_commit",
                    # Auto：文本含多种语言时自动匹配发音（PRD 中英混排）
                    "language_type": "Auto",
                    "response_format": "pcm",
                    "sample_rate": AUDIO_SAMPLE_RATE,
                },
            }, ensure_ascii=False))

            # 3) 追加文本
            await client.send_text(json.dumps({
                "event_id": self._new_event_id(),
                "type": EVENT_INPUT_APPEND,
                "text": config.text,
            }, ensure_ascii=False))

            # 4) 主动 commit：立即合成当前缓冲（server_commit 模式下合法）
            await client.send_text(json.dumps({
                "event_id": self._new_event_id(),
                "type": EVENT_INPUT_COMMIT,
            }, ensure_ascii=False))

            # 5) 流式收音频；response.done 后发 session.finish 收尾
            while not self._cancel_requested:
                opcode, payload = await self._recv(client)
                if opcode == OP_CLOSE:
                    break
                if opcode != OP_TEXT:
                    continue
                try:
                    event = json.loads(payload.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                event_type = event.get("type", "")

                if event_type == EVENT_AUDIO_DELTA:
                    encoded = event.get("delta", "")
                    audio = base64.b64decode(encoded) if encoded else b""
                    if not audio:
                        continue
                    if first_audio_ms is None:
                        first_audio_ms = int((time.perf_counter() - started) * 1000)
                    duration_ms = int(len(audio) / (AUDIO_SAMPLE_RATE * 2) * 1000)
                    yield TTSChunk(
                        audio_bytes=audio,
                        sample_rate=AUDIO_SAMPLE_RATE,
                        is_final=False,
                        duration_ms=duration_ms,
                    )
                elif event_type == EVENT_RESPONSE_DONE:
                    # 本次响应（含全部音频）已生成完成
                    synthesis_done = True
                    await client.send_text(json.dumps({
                        "event_id": self._new_event_id(),
                        "type": EVENT_SESSION_FINISH,
                    }, ensure_ascii=False))
                    # 等待 session.finished 或服务端关闭；其余事件忽略
                    while not self._cancel_requested:
                        op, pl = await self._recv(client)
                        if op == OP_CLOSE:
                            return
                        if op != OP_TEXT:
                            continue
                        try:
                            ev = json.loads(pl.decode("utf-8"))
                        except (json.JSONDecodeError, UnicodeDecodeError):
                            continue
                        if ev.get("type") == EVENT_SESSION_FINISHED:
                            return
                        if ev.get("type") == EVENT_ERROR:
                            yield self._error_chunk(
                                config,
                                "收尾被拒绝: %s"
                                % mask_error_message(str(ev.get("error") or {})),
                                ERROR_ENGINE_UNAVAILABLE,
                            )
                            return
                elif event_type == EVENT_ERROR:
                    err = event.get("error") or {}
                    code = err.get("code", "")
                    message = err.get("message", "")
                    yield self._error_chunk(
                        config,
                        "请求被拒绝: %s %s" % (code, mask_error_message(message)),
                        ERROR_ENGINE_UNAVAILABLE,
                    )
                    return
                # 其余事件（session.updated / input_text_buffer.committed /
                # response.created / response.audio.done 等）忽略

            if self._cancel_requested:
                yield self._cancelled_chunk(config)
            elif not synthesis_done:
                # 服务端在合成完成前关闭连接
                yield self._error_chunk(
                    config, "ENGINE_UNAVAILABLE: 会话在合成完成前关闭",
                    ERROR_ENGINE_UNAVAILABLE,
                )
        except asyncio.TimeoutError:
            if self._cancel_requested:
                yield self._cancelled_chunk(config)
            else:
                yield self._error_chunk(
                    config, "ENGINE_UNAVAILABLE: 等待服务端响应超时",
                    ERROR_ENGINE_UNAVAILABLE,
                )
        except (WebSocketError, OSError) as exc:
            if self._cancel_requested:
                # 取消优先：网络错误是取消的副作用，不是失败原因
                yield self._cancelled_chunk(config)
            else:
                yield self._error_chunk(
                    config, "ENGINE_UNAVAILABLE: %s" % mask_error_message(str(exc)),
                    ERROR_ENGINE_UNAVAILABLE,
                )
        finally:
            await client.close()
            if self._active_client is client:
                self._active_client = None

    async def cancel(self) -> None:
        """取消当前生成：关连接让 recv 立即返回。"""
        self._cancel_requested = True
        client = self._active_client
        if client is not None:
            await client.close()

    async def shutdown(self) -> None:
        await self.cancel()

    def health_check(self) -> bool:
        return True

    # ------------------------------------------------------------------
    # 协议辅助
    # ------------------------------------------------------------------
    @staticmethod
    def _new_event_id() -> str:
        """客户端事件 event_id（官方要求必选、单连接内唯一，建议 UUID）。"""
        return "event_" + uuid.uuid4().hex

    async def _await_session_created(self, client: WebSocketClient) -> bool:
        """等待服务端 session.created（会话就绪）或显式 error。

        超时（SESSION_READY_TIMEOUT_SEC）、连接关闭或收到 error 视为未就绪。
        """
        while not self._cancel_requested:
            opcode, payload = await asyncio.wait_for(
                client.recv(), timeout=SESSION_READY_TIMEOUT_SEC
            )
            if opcode == OP_CLOSE:
                return False
            if opcode != OP_TEXT:
                continue
            try:
                event = json.loads(payload.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            event_type = event.get("type", "")
            if event_type == EVENT_SESSION_CREATED:
                return True
            if event_type == EVENT_ERROR:
                return False
            # session.updated 等其余事件忽略
        return False

    async def _recv(self, client: WebSocketClient):
        """带空闲超时的 recv（RECV_IDLE_TIMEOUT_SEC），超时抛 asyncio.TimeoutError。"""
        return await asyncio.wait_for(client.recv(), timeout=RECV_IDLE_TIMEOUT_SEC)

    def _cancelled_chunk(self, config: TTSConfig) -> TTSChunk:
        return TTSChunk(
            audio_bytes=b"", sample_rate=config.sample_rate,
            is_final=True, error="REQUEST_CANCELLED",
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
    provider = "aliyun"
    model_id = ALIYUN_MODEL_ID
