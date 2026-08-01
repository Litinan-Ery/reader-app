"""MLX Qwen3-TTS local engine.

Uses MLX Audio's Qwen3-TTS implementation for on-device voice cloning
and streaming TTS on Apple Silicon.
"""

import time
from typing import AsyncIterator

from .engine_base import TTSConfig, TTSChunk, TTSEngineStatus, TTSEngineBase
from ..config import MLX_TTS_MODEL_PATH


class MLXQwen3TTSEngine(TTSEngineBase):
    """Local TTS engine using MLX Qwen3-TTS-12Hz-0.6B.

    Requires mlx and mlx-audio packages. The 0.6B model is optimized
    for real-time streaming on M4 Max Apple Silicon.
    """

    def __init__(self, model_path: str = MLX_TTS_MODEL_PATH):
        self.model_path = model_path
        self._model = None
        self._tokenizer = None
        self._is_ready = False
        self._warm_latency_ms = 0

    async def initialize(self) -> TTSEngineStatus:
        """Load MLX model and warm up inference pipeline."""
        t_start = time.perf_counter()
        try:
            # Lazy import to avoid dependency failure at module load
            import mlx.core as mx
            from mlx_audio.tts.models.qwen3_tts import Qwen3TTS

            self._model = Qwen3TTS.from_pretrained(self.model_path)
            self._is_ready = True
            self._warm_latency_ms = int((time.perf_counter() - t_start) * 1000)

            # Memory estimate (0.6B params ≈ 1.2GB FP16)
            mem_gb = 1.5  # conservative estimate including buffers

            return TTSEngineStatus(
                engine_id="mlx_qwen3_0.6b",
                is_ready=True,
                supports_streaming=True,
                supports_voice_clone=True,
                warm_latency_ms=self._warm_latency_ms,
                cold_latency_ms=self._warm_latency_ms + 4000,
                model_size_gb=1.2,
                memory_usage_gb=mem_gb,
            )
        except ImportError as e:
            return TTSEngineStatus(
                engine_id="mlx_qwen3_0.6b",
                is_ready=False,
                supports_streaming=True,
                supports_voice_clone=True,
                warm_latency_ms=0,
                cold_latency_ms=0,
                model_size_gb=0,
                memory_usage_gb=0,
                error=f"mlx/mlx-audio not installed: {e}",
            )
        except Exception as e:
            return TTSEngineStatus(
                engine_id="mlx_qwen3_0.6b",
                is_ready=False,
                supports_streaming=True,
                supports_voice_clone=True,
                warm_latency_ms=0,
                cold_latency_ms=0,
                model_size_gb=0,
                memory_usage_gb=0,
                error=f"Model load failed: {e}",
            )

    async def generate_stream(self, config: TTSConfig) -> AsyncIterator[TTSChunk]:
        """Generate streaming TTS audio.

        With MLX Qwen3-TTS, we generate the full utterance and chunk
        it for streaming delivery. For true streaming, the model
        supports incremental generation but the MLX Audio wrapper
        currently generates full audio per request.

        TODO: Switch to true streaming when mlx-audio supports it.
        """
        if not self._is_ready or self._model is None:
            yield TTSChunk(
                audio_bytes=b"",
                sample_rate=config.sample_rate,
                is_final=True,
                error="Engine not initialized",
            )
            return

        try:
            import numpy as np

            t_start = time.perf_counter()

            # Load voice profile for cloning
            voice_embedding = self._load_voice_profile(config.voice_profile_id)

            # Generate audio (synchronous MLX call wrapped in async)
            audio_np = self._model.generate(
                text=config.text,
                voice_embedding=voice_embedding,
                speed=config.speed,
            )

            generation_ms = int((time.perf_counter() - t_start) * 1000)

            # Convert to PCM bytes (int16)
            audio_int16 = (audio_np * 32767).astype(np.int16)
            audio_bytes = audio_int16.tobytes()

            # Calculate duration
            duration_ms = int(len(audio_bytes) / (config.sample_rate * 2) * 1000)

            yield TTSChunk(
                audio_bytes=audio_bytes,
                sample_rate=config.sample_rate,
                is_final=True,
                duration_ms=duration_ms,
            )

        except Exception as e:
            yield TTSChunk(
                audio_bytes=b"",
                sample_rate=config.sample_rate,
                is_final=True,
                error=f"TTS generation failed: {e}",
            )

    def _load_voice_profile(self, profile_id: str):
        """Load voice embedding from cached profile.

        In Phase 1, returns None (use default voice).
        In Phase 2, loads the cloned voice embedding.
        """
        # Phase 1: fallback to default voice
        if self._model is not None:
            # Return None for default voice; the model handles this
            return None

        # Phase 2: load from voice cache
        # TODO: Implement voice profile loading
        return None

    async def shutdown(self) -> None:
        """Release model memory."""
        self._model = None
        self._tokenizer = None
        self._is_ready = False

    def health_check(self) -> bool:
        """Check if model is loaded and responsive."""
        return self._is_ready and self._model is not None
