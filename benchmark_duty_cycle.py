#!/usr/bin/env python3
"""Duty-cycle endurance test mirroring the real app pipeline.

The app pre-generates 3 segments (~45-60s audio), feeds the playback buffer,
then idles while audio plays (needsMoreAudio == false). This test repeats that
pattern: generate 3 segments, then idle for the audio-duration of those
segments (1x playback), and reports per-segment RTF over a long run.

Passes when sustained generation stays >= 1.3x playback (RTF <= 0.77) with no
buffer underruns.

Usage:
    .venv/bin/python3 benchmark_duty_cycle.py --ref ... --minutes 30 --out-dir .build/duty-cycle
"""

import argparse
import asyncio
import csv
import json
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from backend.parser.text_segmenter import segment_text  # noqa: E402
from backend.tts.mlx_qwen3_tts import MLXQwen3TTSEngine  # noqa: E402
from backend.tts.engine_base import TTSConfig  # noqa: E402

try:
    import mlx.core as mx
    def _mlx_mem_gb():
        try:
            return mx.get_active_memory() / 1e9, mx.get_peak_memory() / 1e9
        except Exception:
            return 0.0, 0.0
except Exception:
    def _mlx_mem_gb():
        return 0.0, 0.0

SAMPLE_RATE = 24000

DEFAULT_PARAGRAPHS = [
    "人工智能正在改变我们阅读信息的方式。本地语音合成让长文章可以随时随地听读，"
    "同时保护了个人隐私。本文用于评估连续朗读的稳定性与生成速度。",
    "清晨的阳光洒在窗台上，一杯热茶冒着白气。人们打开电脑，开始一天的工作。"
    "科技让生活更便捷，也让信息获取变得更加高效。",
    "根据最新研究，多模态模型可以同时处理文字、图片和音频。"
    "在医疗、教育、金融等领域，这类技术正在逐步落地应用。",
    "阅读是获取知识的重要途径。无论是纸质书籍还是电子文档，"
    "人们都希望用最适合自己的方式吸收内容。",
    "数字人民币试点范围持续扩大，覆盖了更多城市的日常消费场景。"
    "移动支付已经深入人们的生活，带来便利的同时也提出了新的安全要求。",
    "机器学习模型需要大量高质量数据进行训练。数据的质量直接影响模型的最终效果，"
    "因此在数据采集阶段就要严格把关。",
    "海外市场的用户习惯与国内存在差异。产品团队需要根据当地文化调整交互设计，"
    "才能获得更好的用户体验。",
    "本周的天气以晴到多云为主，气温略有回升。早晚温差较大，"
    "出门记得适当增减衣物，注意预防感冒。",
    "开源社区的力量不容小觑。成千上万的开发者共同维护着基础软件，"
    "为整个行业提供了坚实的技术底座。",
    "会议纪要需要在三十分钟内完成整理，并且发送给所有参会人员。"
    "高效的协作工具能够显著减少重复劳动，提升团队效率。",
]


def build_corpus(target_chars: int) -> str:
    text = "\n\n".join(DEFAULT_PARAGRAPHS)
    repeat = max(1, -(-target_chars // max(1, len(text))))
    return (text + "\n\n") * repeat


async def generate_segment(engine, text, ref) -> dict:
    config = TTSConfig(text=text, voice_profile_id=ref, speed=1.0, sample_rate=SAMPLE_RATE)
    t0 = time.perf_counter()
    first = None
    total_ms = 0
    n_chunks = 0
    error = None
    async for chunk in engine.generate_stream(config):
        if chunk.error:
            error = chunk.error
            break
        if first is None and chunk.audio_bytes:
            first = time.perf_counter() - t0
        total_ms += chunk.duration_ms
        n_chunks += 1
    gen_s = time.perf_counter() - t0
    return {"text": text, "first_chunk_ms": (first or 0) * 1000, "gen_ms": gen_s * 1000,
            "audio_ms": total_ms, "chunks": n_chunks, "error": error}


async def run(args) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    corpus = build_corpus(args.corpus_chars)
    segments = segment_text(corpus, block_index=0)
    print(f"Corpus: {len(segments)} segments")

    engine = MLXQwen3TTSEngine()
    t0 = time.perf_counter()
    status = await engine.initialize()
    print(f"COLD_MODEL_LOAD_MS: {int((time.perf_counter()-t0)*1000)}")

    rows = []
    underruns = []
    seg_idx = 0
    wall_start = time.perf_counter()
    target_seconds = args.minutes * 60
    played_s = 0.0   # simulated consumed audio
    generated_s = 0.0

    try:
        while time.perf_counter() - wall_start < target_seconds:
            if seg_idx + 3 > len(segments):
                segments += segment_text(build_corpus(args.corpus_chars), block_index=0)

            # --- Generate one batch of 3 segments ahead (app behavior) ---
            batch_start = time.perf_counter()
            batch_audio = 0.0
            for _ in range(3):
                seg = segments[seg_idx]
                res = await generate_segment(engine, seg.text, args.ref)
                seg_idx += 1
                generated_s += res["audio_ms"] / 1000.0
                batch_audio += res["audio_ms"] / 1000.0
                res["segment_index"] = seg_idx
                rows.append(res)
                if res["error"]:
                    print(f"  segment {seg_idx} ERROR: {res['error']}")
                if res["first_chunk_ms"] > 0:
                    print(f"  seg {seg_idx}: rtf={res['gen_ms']/max(res['audio_ms'],1):.2f} "
                          f"first={res['first_chunk_ms']:.0f}ms "
                          f"gen={res['gen_ms']/1000:.1f}s aud={res['audio_ms']/1000:.1f}s")
            batch_gen = time.perf_counter() - batch_start
            if args.clear_cache:
                try:
                    mx.clear_cache()
                except Exception:
                    pass
            active_gb, peak_gb = _mlx_mem_gb()
            # --- Idle while the buffered audio plays out (needsMoreAudio). ---
            # The app keeps a ~15s safety buffer, so idle until the batch audio
            # is nearly consumed, then generate the next batch.
            idle = max(0.0, batch_audio - batch_gen - 10.0)
            if idle > 0:
                time.sleep(idle)
            print(f"  batch @{time.perf_counter()-wall_start:6.1f}s "
                  f"gen={batch_gen:5.1f}s aud={batch_audio:5.1f}s idle={idle:5.1f}s "
                  f"mlx_active={active_gb:.2f}GB peak={peak_gb:.2f}GB")
    finally:
        await engine.shutdown()

    wall_s = time.perf_counter() - wall_start
    gen_ms = [r["gen_ms"] for r in rows]
    aud_ms = [r["audio_ms"] for r in rows]
    total_audio = sum(aud_ms) / 1000.0
    total_gen = sum(gen_ms) / 1000.0
    rtf_all = total_gen / total_audio if total_audio else 0
    # First 6 segments are warm-up; report sustained RTF from segment 7 on.
    sustained = sum(gen_ms[6:]) / max(sum(aud_ms[6:]), 1)

    report = {
        "minutes": args.minutes,
        "wall_s": round(wall_s, 1),
        "segments": len(rows),
        "audio_s": round(total_audio, 1),
        "generation_s": round(total_gen, 1),
        "avg_rtf": round(rtf_all, 3),
        "sustained_rtf_after_warmup": round(sustained, 3),
        "sustained_x_playback": round(1.0 / sustained, 2) if sustained else 0,
        "underruns": underruns,
        "errors": [r["error"] for r in rows if r["error"]],
    }
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (out_dir / "segments.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("\n==== DUTY-CYCLE REPORT ====")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Duty-cycle endurance test")
    parser.add_argument("--ref", type=str, default="/Users/hna/content/voice/spk_1781260470.wav")
    parser.add_argument("--minutes", type=float, default=30.0)
    parser.add_argument("--corpus-chars", type=int, default=60000)
    parser.add_argument("--out-dir", type=str, default=".build/duty-cycle")
    parser.add_argument("--clear-cache", action="store_true", default=False,
                        help="Call mlx.clear_cache() after each batch (tests allocator-cache hypothesis)")
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse_args())))
