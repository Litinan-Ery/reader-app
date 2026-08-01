"""TTS Engine registry.

Manages multiple TTS engine instances and provides engine selection
based on availability and user preference.
"""

from .engine_base import TTSConfig, TTSChunk, TTSEngineStatus, TTSEngineBase
from .mlx_qwen3_tts import MLXQwen3TTSEngine


class TTSEngineRegistry:
    """Registry of available TTS engines with lazy initialization."""

    def __init__(self):
        self._engines: dict[str, TTSEngineBase] = {}
        self._statuses: dict[str, TTSEngineStatus] = {}
        self._active_engine: str = None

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
