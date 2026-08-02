"""MLX Qwen3-TTS local engine.

Uses MLX Audio's Qwen3-TTS implementation for on-device voice cloning
and streaming TTS on Apple Silicon. Requires mlx >= 0.32.0 and
mlx-audio >= 0.4.6 with a real Metal GPU (macOS only).
"""

import time
import os
from pathlib import Path
from typing import AsyncIterator, Optional

from .engine_base import TTSConfig, TTSChunk, TTSEngineStatus, TTSEngineBase
from ..config import MLX_TTS_MODEL_PATH

# Qwen3-TTS Base voice cloning internally raises lower values to 1.5. The
# 1.5 setting still entered stochastic codec-token loops during long-form
# playback, causing valid text to hit the safety cap and lose its tail. A 1.8
# penalty completed the high-risk book-front-matter corpus without a cap while
# preserving sampled (non-greedy) generation.
TTS_REPETITION_PENALTY = 1.8

# ---------------------------------------------------------------------------
# Default HuggingFace model for mlx-audio Qwen3-TTS (0.6B, 24kHz)
# ---------------------------------------------------------------------------
_HF_QWEN3_TTS_REPO = "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16"


class MLXQwen3TTSEngine(TTSEngineBase):
    """Local TTS engine using MLX Qwen3-TTS via mlx-audio 0.4.6.

    Voice cloning is supported by passing a reference audio file path.
    Output is 24 kHz mono PCM (numpy float32, range [-1, 1]).
    """

    def __init__(self, model_path: str = MLX_TTS_MODEL_PATH):
        self.model_path = model_path
        self._model = None
        self._is_ready = False
        self._warm_latency_ms = 0
        self._sample_rate = 24000

    # ------------------------------------------------------------------
    # Lazy imports -- try multiple mlx-audio access patterns
    # ------------------------------------------------------------------
    @staticmethod
    def _try_imports() -> tuple[bool, Optional[str], Optional[object]]:
        """Attempt to import the mlx-audio Qwen3TTS model class.

        Returns (ok, error_message, Model_class_or_None).
        """
        # Path A: mlx_audio.tts.models.qwen3_tts (canonical 0.4.6)
        try:
            from mlx_audio.tts.models.qwen3_tts import Model  # noqa: F401
            return True, None, Model
        except ImportError:
            pass

        # Path B: older layout
        try:
            from mlx_audio.tts.models.qwen3_tts.qwen3_tts import Model  # noqa: F401
            return True, None, Model
        except ImportError:
            pass

        # Path C: generate module as escape hatch
        try:
            from mlx_audio.tts.generate import generate_audio  # noqa: F401
            return True, None, None  # fallback code path
        except ImportError:
            pass

        return (
            False,
            "mlx-audio >= 0.4.6 not installed (run: pip install mlx-audio>=0.4.6)",
            None,
        )

    # ------------------------------------------------------------------
    # Initialization
    # ------------------------------------------------------------------
    async def initialize(self) -> TTSEngineStatus:
        """Load MLX model, warm up, and return status."""
        t_start = time.perf_counter()

        ok, err_msg, ModelCls = self._try_imports()
        if not ok:
            return TTSEngineStatus(
                engine_id="mlx_qwen3_0.6b",
                is_ready=False,
                supports_streaming=True,
                supports_voice_clone=True,
                warm_latency_ms=0,
                cold_latency_ms=0,
                model_size_gb=0.0,
                memory_usage_gb=0.0,
                error=err_msg,
            )

        try:
            import mlx.core as mx  # noqa: F401

            if ModelCls is not None:
                self._model = ModelCls.from_pretrained(self.model_path)
            else:
                # Fallback: generate_audio path, not an instantiable engine
                return TTSEngineStatus(
                    engine_id="mlx_qwen3_0.6b",
                    is_ready=False,
                    supports_streaming=True,
                    supports_voice_clone=True,
                    warm_latency_ms=0,
                    cold_latency_ms=0,
                    model_size_gb=0.0,
                    memory_usage_gb=0.0,
                    error="mlx-audio found but Qwen3TTS Model class unavailable",
                )

            self._is_ready = True
            self._warm_latency_ms = int((time.perf_counter() - t_start) * 1000)

            return TTSEngineStatus(
                engine_id="mlx_qwen3_0.6b",
                is_ready=True,
                supports_streaming=True,
                supports_voice_clone=True,
                warm_latency_ms=self._warm_latency_ms,
                cold_latency_ms=self._warm_latency_ms + 4000,
                model_size_gb=1.2,
                memory_usage_gb=1.5,
            )
        except FileNotFoundError:
            return TTSEngineStatus(
                engine_id="mlx_qwen3_0.6b",
                is_ready=False,
                supports_streaming=True,
                supports_voice_clone=True,
                warm_latency_ms=0,
                cold_latency_ms=0,
                model_size_gb=0.0,
                memory_usage_gb=0.0,
                error=(
                    f"Model not found at {self.model_path}. "
                    f"Download via huggingface-cli or set READER_TTS_MODEL env var."
                ),
            )
        except Exception as exc:
            return TTSEngineStatus(
                engine_id="mlx_qwen3_0.6b",
                is_ready=False,
                supports_streaming=True,
                supports_voice_clone=True,
                warm_latency_ms=0,
                cold_latency_ms=0,
                model_size_gb=0.0,
                memory_usage_gb=0.0,
                error=f"Model load failed: {exc}",
            )

    # ------------------------------------------------------------------
    # TTS generation
    # ------------------------------------------------------------------
    async def generate_stream(self, config: TTSConfig) -> AsyncIterator[TTSChunk]:
        """Generate cloned speech as small PCM chunks.

        Voice cloning is fail-closed: every request must provide a readable
        reference file.  ``mlx-audio`` performs incremental codec decoding
        when ``stream=True`` so the first chunk can be played before the
        complete utterance exists.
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

            # Resolve reference audio file for voice cloning. This raises for
            # missing/invalid profiles rather than silently using a stock voice.
            ref_audio_path = self._resolve_ref_audio(config.voice_profile_id)

            # Generate small, independent chunks. The empty split pattern is
            # intentional: upstream segmentation already provides one semantic
            # utterance per request.
            max_tokens = self._max_tokens_for_text(config.text)
            gen = self._model.generate(
                text=config.text,
                ref_audio=ref_audio_path,
                speed=config.speed,
                lang_code="auto",
                temperature=0.7,
                split_pattern="",
                stream=True,
                streaming_interval=0.32,
                max_tokens=max_tokens,
                repetition_penalty=TTS_REPETITION_PENALTY,
            )

            generated_tokens = 0
            for result in gen:
                generated_tokens += int(getattr(result, "token_count", 0))
                audio_np = np.asarray(result.audio, dtype=np.float32).reshape(-1)
                if audio_np.size == 0:
                    continue
                audio_int16 = (
                    (audio_np * 32767.0)
                    .clip(-32768, 32767)
                    .astype("<i2", copy=False)
                )
                audio_bytes = audio_int16.tobytes()
                sample_rate = int(getattr(result, "sample_rate", self._sample_rate))
                duration_ms = int(len(audio_bytes) / (sample_rate * 2) * 1000)
                yield TTSChunk(
                    audio_bytes=audio_bytes,
                    sample_rate=sample_rate,
                    is_final=False,
                    duration_ms=duration_ms,
                )

            if generated_tokens >= max_tokens:
                yield TTSChunk(
                    audio_bytes=b"",
                    sample_rate=config.sample_rate,
                    is_final=True,
                    error=(
                        "TTS generation exceeded the safe duration for this text; "
                        "please retry the sentence"
                    ),
                )

        except Exception as exc:
            yield TTSChunk(
                audio_bytes=b"",
                sample_rate=config.sample_rate,
                is_final=True,
                error=f"TTS generation failed: {exc}",
            )

    # ------------------------------------------------------------------
    # Voice profile helpers
    # ------------------------------------------------------------------
    def _resolve_ref_audio(self, profile_id: str) -> Optional[str]:
        """Map a voice profile id to a reference audio file path.

        The first vertical slice accepts an explicit reference file path. A
        later voice-profile service can resolve stable profile IDs to files,
        but it must preserve the same fail-closed behaviour.
        """
        if not profile_id or profile_id == "default":
            raise ValueError("A cloned-voice reference audio file is required")
        path = Path(profile_id)
        if path.is_file():
            return str(path.resolve())
        raise ValueError("Voice reference audio not found: %s" % profile_id)

    @staticmethod
    def _max_tokens_for_text(text: str) -> int:
        """Bound generation duration so a degenerate sample cannot run forever.

        Qwen3-TTS emits roughly 12.5 codec tokens per second.  The estimate is
        deliberately generous (more than twice normal speaking time), capped at
        40 seconds because upstream segmentation keeps requests short.
        """
        cjk_count = sum(
            1 for char in text
            if ("\u3400" <= char <= "\u4dbf") or ("\u4e00" <= char <= "\u9fff")
        )
        other_count = sum(1 for char in text if not char.isspace()) - cjk_count
        expected_seconds = (cjk_count / 4.0) + (max(0, other_count) / 12.0)
        maximum_seconds = min(40.0, max(4.0, expected_seconds * 2.2 + 2.0))
        return max(100, int(maximum_seconds * 12.5))

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def shutdown(self) -> None:
        """Release model memory."""
        self._model = None
        self._is_ready = False

    def health_check(self) -> bool:
        """Check if model is loaded and responsive."""
        return self._is_ready and self._model is not None
