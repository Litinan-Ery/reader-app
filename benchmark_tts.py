#!/usr/bin/env python3
"""Standalone MLX TTS benchmark script.

Usage:
    .venv/bin/python3 benchmark_tts.py --ref audio.wav --text "测试文本"

Measures model load time, first-segment generation time, real-time factor,
and saves output to benchmark_output.wav.
"""

import argparse
import sys
import time
from pathlib import Path

# Ensure the reader-app root is on sys.path so backend imports work.
_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MLX Qwen3-TTS benchmark")
    parser.add_argument(
        "--ref",
        type=str,
        default=None,
        help="Path to reference audio file for voice cloning",
    )
    parser.add_argument(
        "--text",
        type=str,
        default="测试文本",
        help="Text to synthesize (default: '测试文本')",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Path or HuggingFace repo for the TTS model",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="benchmark_output.wav",
        help="Output WAV file path (default: benchmark_output.wav)",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="Speech speed factor (default: 1.0)",
    )
    return parser.parse_args()


def _import_model_class():
    """Try multiple import paths for the Qwen3TTS Model class."""
    try:
        from mlx_audio.tts.models.qwen3_tts import Model
        return Model
    except ImportError:
        pass
    try:
        from mlx_audio.tts.models.qwen3_tts.qwen3_tts import Model
        return Model
    except ImportError:
        pass
    return None


def main() -> None:
    args = parse_args()

    # --- Resolve model path ---
    if args.model:
        model_path = args.model
    else:
        # Use backend config if available
        try:
            from backend.config import MLX_TTS_MODEL_PATH
            model_path = MLX_TTS_MODEL_PATH
        except ImportError:
            model_path = str(
                Path.home()
                / ".cache/huggingface/hub/models--mlx-community--Qwen3-TTS-12Hz-0.6B-Base-bf16/snapshots/main"
            )

    print(f"Model path: {model_path}")
    print(f"Text: {args.text}")
    print(f"Reference audio: {args.ref or '(none)'}")

    # --- Time: model load ---
    t0 = time.perf_counter()

    ModelCls = _import_model_class()
    if ModelCls is None:
        print("ERROR: Cannot import Qwen3TTS Model from mlx-audio.", file=sys.stderr)
        print(
            "Install: pip install mlx-audio==0.4.6", file=sys.stderr
        )
        sys.exit(1)

    # Suppress verbose loading output during benchmark
    import os as _os
    _os.environ.setdefault("MLX_AUDIO_QUIET", "1")

    model = ModelCls.from_pretrained(model_path)
    t_load = time.perf_counter() - t0

    # --- Time: first segment generation ---
    t1 = time.perf_counter()

    import numpy as np

    gen = model.generate(
        text=args.text,
        ref_audio=args.ref,
        speed=args.speed,
        lang_code="auto",
        temperature=0.7,
    )

    # Collect audio chunks
    audio_chunks = []
    for result in gen:
        audio_chunks.append(result.audio)

    t_gen = time.perf_counter() - t1

    import mlx.core as mx

    if len(audio_chunks) == 1:
        audio_mx = audio_chunks[0]
    elif len(audio_chunks) > 1:
        audio_mx = mx.concatenate(audio_chunks, axis=0)
    else:
        print("ERROR: Model produced no audio.", file=sys.stderr)
        sys.exit(1)

    audio_np = np.array(audio_mx, dtype=np.float32)

    # --- Save output ---
    try:
        import soundfile as sf
        sf.write(args.output, audio_np, 24000)
    except ImportError:
        # fallback: write raw PCM
        audio_int16 = (audio_np * 32767.0).clip(-32768, 32767).astype(np.int16)
        import wave
        with wave.open(args.output, "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(audio_int16.tobytes())

    # --- Metrics ---
    audio_duration_s = len(audio_np) / 24000.0
    rtf = t_gen / audio_duration_s if audio_duration_s > 0 else float("inf")

    print(
        f"MODEL_LOAD: {int(t_load * 1000)}ms | "
        f"FIRST_AUDIO: {int(t_gen * 1000)}ms | "
        f"RTF: {rtf:.1f}x | "
        f"DURATION: {audio_duration_s:.2f}s"
    )


if __name__ == "__main__":
    main()
