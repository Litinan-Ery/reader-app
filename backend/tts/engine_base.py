"""Abstract TTS engine interface.

All TTS engines (local MLX, Fish Audio cloud, etc.) implement this base.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import AsyncIterator


@dataclass
class TTSConfig:
    """Configuration for a TTS generation request."""
    text: str
    voice_profile_id: str
    speed: float = 1.0       # 0.5 - 2.0
    sample_rate: int = 24000  # Qwen3-TTS native rate
    engine: str = "mlx_qwen3_0.6b"  # mlx_qwen3_0.6b | mlx_qwen3_1.7b | fish_audio_s2
    # P0-C: 云端引擎必填——VoiceProfile 中已授权的云端克隆音色 ID（PRD 硬约束）
    provider_voice_id: str = ""
    # P0-C: 请求级标识，供 tts_cancel 精确定位
    request_id: str = ""


@dataclass
class TTSChunk:
    """A chunk of generated audio data."""
    audio_bytes: bytes
    sample_rate: int
    is_final: bool = False
    duration_ms: int = 0
    error: str = None


@dataclass
class TTSEngineStatus:
    """Engine capability and readiness report."""
    engine_id: str
    is_ready: bool
    supports_streaming: bool
    supports_voice_clone: bool
    warm_latency_ms: int
    cold_latency_ms: int
    model_size_gb: float
    memory_usage_gb: float
    error: str = None


class TTSEngineBase(ABC):
    """Abstract base for all TTS engines."""

    @abstractmethod
    async def initialize(self) -> TTSEngineStatus:
        """Load model, warm up, return status. Called once on startup."""
        ...

    @abstractmethod
    async def generate_stream(self, config: TTSConfig) -> AsyncIterator[TTSChunk]:
        """Generate audio stream for text segment.

        Yields TTSChunk objects as audio becomes available.
        The stream is finite; is_final=True on the last chunk.

        Args:
            config: TTS generation configuration.

        Yields:
            TTSChunk with audio_bytes and metadata.
        """
        ...

    @abstractmethod
    async def shutdown(self) -> None:
        """Release resources, unload model."""
        ...

    @abstractmethod
    def health_check(self) -> bool:
        """Quick check if engine is responsive."""
        ...
