"""TTS Engine registry.

Manages multiple TTS engine instances and provides engine selection
based on availability and user preference.

P0-A 扩展：三引擎目录（`tts_list_engines`）、会话级引擎锁定
（`tts_begin_session` / `tts_end_session`）。会话锁定是 PRD 硬约束——
播放开始写入 ReaderSession 并锁定，途中不得静默切换引擎；后端生成请求
通过 `session_id` 解析引擎，不再依赖全局 active 引擎。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Optional

from .engine_base import TTSEngineStatus, TTSEngineBase
from .engine_config import (
    ALL_ENGINE_IDS,
    ERROR_ENGINE_NOT_CONFIGURED,
    ERROR_ENGINE_UNAVAILABLE,
    ERROR_SESSION_NOT_FOUND,
    ERROR_VOICE_ID_MISSING,
    credential_store,
    get_catalog_entry,
)
from .mlx_qwen3_tts import MLXQwen3TTSEngine

logger = logging.getLogger("reader.tts.registry")


class TTSEngineRegistry:
    """Registry of available TTS engines with lazy initialization."""

    def __init__(self):
        self._engines: dict[str, TTSEngineBase] = {}
        self._statuses: dict[str, TTSEngineStatus] = {}
        self._active_engine: str = None
        # session_id -> {engine_id, provider_voice_id}（会话级引擎锁定）
        self._sessions: dict[str, dict] = {}
        # 云端引擎惰性实例（按 engine_id 缓存，不随会话结束销毁）
        self._cloud_engines: dict[str, TTSEngineBase] = {}

    # ------------------------------------------------------------------
    # Registration / status
    # ------------------------------------------------------------------
    async def register_default_engines(self) -> dict[str, TTSEngineStatus]:
        """Register all locally available engines and return statuses."""
        # Phase 1: Local MLX engine
        local_engine = MLXQwen3TTSEngine()
        status = await local_engine.initialize()
        self._engines[status.engine_id] = local_engine
        self._statuses[status.engine_id] = status

        if status.is_ready:
            self._active_engine = status.engine_id

        return self._statuses

    async def select_engine(self, engine_id: str) -> bool:
        """Select the active TTS engine by ID.

        Returns True if engine is available and ready.
        """
        if engine_id not in self._engines:
            return False

        status = self._statuses.get(engine_id)
        if status and status.is_ready:
            self._active_engine = engine_id
            return True
        return False

    def get_active_engine(self) -> TTSEngineBase:
        """Get the currently active TTS engine."""
        if self._active_engine:
            return self._engines.get(self._active_engine)
        return None

    def get_status(self, engine_id: str = None) -> TTSEngineStatus:
        """Get status for a specific engine or the active one."""
        eid = engine_id or self._active_engine
        if eid:
            return self._statuses.get(eid)
        return None

    def list_engines(self) -> list[TTSEngineStatus]:
        """List all registered engines and their statuses."""
        return list(self._statuses.values())

    async def shutdown_all(self) -> None:
        """Shutdown all engines."""
        for engine in self._engines.values():
            await engine.shutdown()
        self._engines.clear()
        self._statuses.clear()
        self._active_engine = None
        self._sessions.clear()
        for engine in self._cloud_engines.values():
            try:
                await engine.shutdown()
            except Exception:  # noqa: BLE001
                logger.exception("cloud engine shutdown failed")
        self._cloud_engines.clear()

    # ------------------------------------------------------------------
    # 三引擎目录（RPC tts_list_engines）
    # ------------------------------------------------------------------
    def list_catalog(self) -> List[dict]:
        """Stable three-engine catalog for the settings module.

        Only the local engine reflects runtime readiness; cloud engines are
        catalog entries (adapters land in P0-C) whose availability depends on
        credentials + provider voice ID, evaluated Swift-side.
        """
        entries = []
        for engine_id in ALL_ENGINE_IDS:
            entry = get_catalog_entry(engine_id)
            if entry is None:
                continue
            local_status = None
            if entry.local_internal_id:
                status = self._statuses.get(entry.local_internal_id)
                if status is not None:
                    local_status = {
                        "ready": status.is_ready,
                        "error": status.error,
                        "warm_latency_ms": status.warm_latency_ms,
                    }
            entries.append({
                "engine_id": entry.engine_id,
                "provider": entry.provider,
                "name": entry.name,
                "model_id": entry.model_id,
                "requires_credential": entry.requires_credential,
                "requires_cloud_voice_id": entry.requires_cloud_voice_id,
                "endpoint": entry.endpoint,
                "credential_configured": credential_store.has_credentials(engine_id),
                "local": local_status,
            })
        return entries

    # ------------------------------------------------------------------
    # 会话级引擎锁定（PRD：播放开始锁定，途中不静默切换）
    # ------------------------------------------------------------------
    def begin_session(
        self, session_id: str, engine_id: str, provider_voice_id: str = ""
    ) -> dict:
        """Lock an engine for a playback session.

        - 本地引擎：无需音色 ID，直接锁定。
        - 云端引擎（P0-C）：适配器已实现，但必须携带 VoiceProfile 中
          已授权的云端克隆音色 ID（PRD 硬约束）；缺失 → VOICE_ID_MISSING。
        """
        entry = get_catalog_entry(engine_id)
        if entry is None:
            return {"ok": False, "error_code": ERROR_ENGINE_NOT_CONFIGURED,
                    "message": "未知引擎: %s" % engine_id}
        if entry.local_internal_id is None and not provider_voice_id:
            return {"ok": False, "error_code": ERROR_VOICE_ID_MISSING,
                    "message": "云端引擎必须使用 VoiceProfile 中已授权的"
                               "克隆音色 ID，当前缺失"}
        # 防御：异常路径可能泄漏会话，限制总数并淘汰最旧
        if len(self._sessions) >= 64:
            oldest = next(iter(self._sessions))
            self._sessions.pop(oldest)
        self._sessions[session_id] = {
            "engine_id": engine_id,
            "provider_voice_id": provider_voice_id,
        }
        return {"ok": True, "session_id": session_id, "engine_id": engine_id}

    def end_session(self, session_id: str) -> bool:
        session = self._sessions.pop(session_id, None)
        if session is None:
            return False
        # 结束会话时取消该引擎未完成的活动请求
        entry = get_catalog_entry(session["engine_id"])
        if entry and entry.local_internal_id is None:
            engine = self._cloud_engines.get(session["engine_id"])
            if engine is not None:
                try:
                    asyncio.get_running_loop().create_task(engine.cancel())
                except RuntimeError:
                    pass
        return True

    def get_session(self, session_id: str) -> Optional[dict]:
        return self._sessions.get(session_id)

    def resolve_engine_for_session(self, session_id: Optional[str]) -> TTSEngineBase:
        """Resolve the engine instance for a generation request.

        - 有 session_id：按会话锁定引擎解析（PRD 强制路径）；云端引擎
          惰性实例化并缓存。
        - 无 session_id：回退到全局 active 引擎（旧接口兼容，测试用）。
        """
        if session_id:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionError(ERROR_SESSION_NOT_FOUND, "会话不存在或已结束")
            engine_id = session["engine_id"]
            entry = get_catalog_entry(engine_id)
            if entry is None:
                raise SessionError(ERROR_ENGINE_NOT_CONFIGURED, "未知引擎: %s" % engine_id)
            if entry.local_internal_id is not None:
                engine = self._engines.get(entry.local_internal_id)
                if engine is None:
                    raise SessionError(
                        ERROR_ENGINE_UNAVAILABLE, "会话锁定的引擎不可用: %s" % engine_id
                    )
                return engine
            return self.get_cloud_engine(engine_id)
        engine = self.get_active_engine()
        if engine is None:
            raise SessionError(ERROR_ENGINE_NOT_CONFIGURED, "没有可用 TTS 引擎")
        return engine

    def get_cloud_engine(self, engine_id: str) -> TTSEngineBase:
        """惰性实例化云端适配器（连接在 generate_stream 时建立）。"""
        if engine_id in self._cloud_engines:
            return self._cloud_engines[engine_id]
        if engine_id == "aliyun.qwen_tts_vc_realtime":
            from .aliyun_qwen_tts_vc_realtime import AliyunQwenTTSVCRealtimeEngine
            engine = AliyunQwenTTSVCRealtimeEngine()
        elif engine_id == "volcengine.doubao_voice_v3":
            from .volcengine_doubao_voice import VolcengineDoubaoVoiceEngine
            engine = VolcengineDoubaoVoiceEngine()
        else:
            raise SessionError(ERROR_ENGINE_UNAVAILABLE, "未知云端引擎: %s" % engine_id)
        self._cloud_engines[engine_id] = engine
        return engine


class SessionError(RuntimeError):
    """Stable business error for session/engine conflicts."""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
