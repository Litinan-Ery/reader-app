#!/usr/bin/env python3
"""MLX Qwen3-TTS benchmark aligned with the Reader App playback pipeline.

Measures:
  * cold model load time
  * warm streaming time-to-first-audio-chunk (p50/p95/max across runs)
  * full generation time and real-time factor (RTF, <1.0 means faster than
    real-time; PRD requires generation >= 1.3x playback speed, i.e. RTF <= 0.77)
  * process peak RSS delta attributable to TTS
  * output audio duration

Usage:
    .venv/bin/python3 benchmark_tts.py \
        --ref /path/to/ref.wav \
        --text "你好世界，这是一个本地语音克隆朗读的基准测试。" \
        --iterations 5 \
        --output-dir .build/benchmark
"""

import argparse
import json
import os
import resource
import statistics
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from backend.tts.mlx_qwen3_tts import TTS_REPETITION_PENALTY  # noqa: E402

SAMPLE_RATE = 24000


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MLX Qwen3-TTS benchmark (pipeline-aligned)")
    parser.add_argument("--ref", type=str, default=None,
                        help="Path to reference audio file for voice cloning")
    parser.add_argument("--text", type=str, default="测试文本",
                        help="Text to synthesize (default: '测试文本')")
    parser.add_argument("--texts", type=str, default=None,
                        help="JSON file with a list of texts to benchmark (overrides --text)")
    parser.add_argument("--model", type=str, default=None,
                        help="Path or HuggingFace repo for the TTS model")
    parser.add_argument("--output-dir", type=str, default=".build/benchmark",
                        help="Directory for WAV outputs and JSON report")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="Speech speed factor (default: 1.0)")
    parser.add_argument("--iterations", type=int, default=5,
                        help="Warm-run iterations per text (default: 5)")
    parser.add_argument("--save-wav", action="store_true", default=False,
                        help="Write generated audio to WAV files")
    parser.add_argument("--max-tokens", type=int, default=None,
                        help="Override max generation tokens (default: engine-derived)")
    return parser.parse_args()


def _import_model_class():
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


def _percentile(values, pct):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(pct / 100.0 * len(ordered))) - 1))
    return ordered[idx]


def _peak_rss_bytes() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def _max_tokens_for_text(text: str) -> int:
    """Mirror backend/tts/mlx_qwen3_tts.py:MLXQwen3TTSEngine._max_tokens_for_text."""
    cjk_count = sum(
        1 for ch in text
        if ("\u3400" <= ch <= "\u4dbf") or ("\u4e00" <= ch <= "\u9fff")
    )
    other_count = sum(1 for ch in text if not ch.isspace()) - cjk_count
    expected_seconds = (cjk_count / 4.0) + (max(0, other_count) / 12.0)
    maximum_seconds = min(40.0, max(4.0, expected_seconds * 2.2 + 2.0))
    return max(100, int(maximum_seconds * 12.5))


def load_model(ModelCls, model_path):
    t0 = time.perf_counter()
    model = ModelCls.from_pretrained(model_path)
    load_s = time.perf_counter() - t0
    return model, load_s


def run_once(model, text, ref, speed, max_tokens):
    """Stream one utterance exactly like the backend engine.

    Returns (first_chunk_s, gen_s, audio_duration_s, n_chunks).
    """
    import numpy as np
    gen = model.generate(
        text=text,
        ref_audio=ref,
        speed=speed,
        lang_code="auto",
        temperature=0.7,
        split_pattern="",
        stream=True,
        streaming_interval=0.32,
        max_tokens=max_tokens,
        repetition_penalty=TTS_REPETITION_PENALTY,
    )
    t_start = time.perf_counter()
    first_ts = None
    total_samples = 0
    n_chunks = 0
    for result in gen:
        audio_np = np.asarray(result.audio, dtype=np.float32).reshape(-1)
        if audio_np.size == 0:
            continue
        if first_ts is None:
            first_ts = time.perf_counter() - t_start
        total_samples += int(audio_np.size)
        n_chunks += 1
    gen_s = time.perf_counter() - t_start
    duration_s = total_samples / SAMPLE_RATE
    return first_ts, gen_s, duration_s, n_chunks


def main() -> None:
    args = parse_args()

    if args.model:
        model_path = args.model
    else:
        try:
            from backend.config import MLX_TTS_MODEL_PATH
            model_path = MLX_TTS_MODEL_PATH
        except ImportError:
            model_path = (
                "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16"
            )

    if args.texts:
        texts = json.loads(Path(args.texts).read_text(encoding="utf-8"))
        if not isinstance(texts, list) or not texts:
            print("ERROR: --texts must reference a JSON list of strings.", file=sys.stderr)
            sys.exit(2)
    else:
        texts = [args.text]

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Model : {model_path}")
    print(f"Ref   : {args.ref or '(none)'}")
    print(f"Speed : {args.speed}")
    print(f"Texts : {len(texts)} (iterations={args.iterations} each)")

    os.environ.setdefault("MLX_AUDIO_QUIET", "1")

    ModelCls = _import_model_class()
    if ModelCls is None:
        print("ERROR: Cannot import Qwen3TTS Model from mlx-audio.", file=sys.stderr)
        sys.exit(1)

    # --- Cold load ---
    t0 = time.perf_counter()
    model, load_s = load_model(ModelCls, model_path)
    cold_load_ms = int(load_s * 1000)
    rss_after_load = _peak_rss_bytes()
    print(f"COLD_MODEL_LOAD_MS: {cold_load_ms}")
    print(f"RSS_AFTER_LOAD_GB: {rss_after_load / 1e9:.2f}")

    report = {
        "model": model_path,
        "ref": args.ref,
        "speed": args.speed,
        "cold_model_load_ms": cold_load_ms,
        "rss_after_load_bytes": rss_after_load,
        "texts": {},
    }

    # --- Warm runs per text ---
    for text in texts:
        max_tokens = args.max_tokens or _max_tokens_for_text(text)
        first_chunks, gens, durations, rtf = [], [], [], []
        chunk_counts = []
        rss_before = _peak_rss_bytes()
        for i in range(args.iterations):
            fc, gs, dur, nch = run_once(model, text, args.ref, args.speed, max_tokens)
            first_chunks.append(fc)
            gens.append(gs)
            durations.append(dur)
            rtf.append(gs / dur if dur > 0 else float("inf"))
            chunk_counts.append(nch)
            print(
                f"  run={i + 1}/{args.iterations} "
                f"first_chunk={fc * 1000:6.0f}ms gen={gs * 1000:6.0f}ms "
                f"audio={dur:5.2f}s rtf={gs / dur:.2f} chunks={nch}"
            )
        rss_peak_delta = max(0, _peak_rss_bytes() - rss_before)
        text_report = {
            "max_tokens": max_tokens,
            "first_chunk_ms": {
                "p50": _percentile(first_chunks, 50) * 1000,
                "p95": _percentile(first_chunks, 95) * 1000,
                "max": max(first_chunks) * 1000,
            },
            "generation_ms": {
                "p50": _percentile(gens, 50) * 1000,
                "p95": _percentile(gens, 95) * 1000,
                "max": max(gens) * 1000,
            },
            "audio_duration_s": {
                "p50": _percentile(durations, 50),
                "p95": _percentile(durations, 95),
            },
            "rtf": {
                "p50": _percentile(rtf, 50),
                "p95": _percentile(rtf, 95),
                "max": max(rtf),
            },
            "chunk_count": max(chunk_counts),
            "rss_delta_gb": rss_peak_delta / 1e9,
        }
        report["texts"][text[:40]] = text_report
        print(
            f"RESULT[{text[:24]!r}] "
            f"first_p50={text_report['first_chunk_ms']['p50']:.0f}ms "
            f"first_p95={text_report['first_chunk_ms']['p95']:.0f}ms "
            f"rtf_p95={text_report['rtf']['p95']:.2f} "
            f"rss_delta={text_report['rss_delta_gb']:.2f}GB"
        )

    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"REPORT: {report_path}")

    if args.save_wav:
        import numpy as np
        import soundfile as sf
        for text in texts:
            gen = model.generate(
                text=text,
                ref_audio=args.ref,
                speed=args.speed,
                lang_code="auto",
                temperature=0.7,
                split_pattern="",
                stream=False,
                max_tokens=args.max_tokens or _max_tokens_for_text(text),
                repetition_penalty=TTS_REPETITION_PENALTY,
            )
            import mlx.core as mx
            chunks = [r.audio for r in gen]
            audio = mx.concatenate(chunks, axis=0) if len(chunks) > 1 else chunks[0]
            out_wav = out_dir / f"sample_{abs(hash(text))}.wav"
            sf.write(str(out_wav), np.array(audio, dtype=np.float32), SAMPLE_RATE)
            print(f"WAV: {out_wav}")


if __name__ == "__main__":
    main()
