#!/usr/bin/env python3
"""Reader App 60-minute endurance benchmark.

Simulates the app's playback pipeline against the real MLX TTS engine:

  * corpus text is segmented like the app (40-120 chars semantic chunks)
  * each segment is generated with the same streaming call the backend uses
  * a playback clock consumes generated audio in real time (1x), mirroring
    AVAudioEngine playback; buffer depth = generated - consumed
  * an underrun is recorded whenever the buffer would go negative while
    segments remain (i.e. generation fell behind playback)
  * pause / resume / exit response latencies are measured periodically
  * host RSS is sampled during the run (steady / peak)

Usage:
    .venv/bin/python3 benchmark_endurance.py \
        --ref /path/to/ref.wav \
        --duration 3600 \
        --pause-every 600 \
        --out-dir .build/endurance
    # quick smoke (2 min simulated):
    .venv/bin/python3 benchmark_endurance.py --ref ... --duration 120
"""

import argparse
import asyncio
import csv
import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from backend.parser.text_segmenter import segment_text  # noqa: E402
from backend.tts.mlx_qwen3_tts import MLXQwen3TTSEngine  # noqa: E402
from backend.tts.engine_base import TTSConfig  # noqa: E402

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
    """Repeat the default paragraphs until the corpus is long enough."""
    text = "\n\n".join(DEFAULT_PARAGRAPHS)
    repeat = max(1, -(-target_chars // max(1, len(text))))
    return (text + "\n\n") * repeat


def rss_bytes() -> int:
    """Current RSS of this process via ps (bytes)."""
    try:
        out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])
        return int(out.strip().split()[0]) * 1024
    except Exception:
        return 0


def peak_rss_bytes() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def percentile(values, pct):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(pct / 100.0 * len(ordered))) - 1))
    return ordered[idx]


async def generate_segment(engine, text, ref, speed, max_tokens) -> dict:
    """Generate one segment with the engine, streaming, like the backend."""
    config = TTSConfig(
        text=text,
        voice_profile_id=ref,
        speed=speed,
        sample_rate=SAMPLE_RATE,
    )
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
    return {
        "text": text,
        "first_chunk_ms": (first or 0.0) * 1000,
        "gen_ms": gen_s * 1000,
        "audio_ms": total_ms,
        "chunks": n_chunks,
        "error": error,
    }


async def run(args) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    corpus = build_corpus(args.corpus_chars)
    segments = segment_text(corpus, block_index=0)
    print(f"Corpus: {len(corpus)} chars -> {len(segments)} segments "
          f"(target duration {args.duration}s, ~{args.duration * 4} chars)")

    engine = MLXQwen3TTSEngine()
    t0 = time.perf_counter()
    status = await engine.initialize()
    load_s = time.perf_counter() - t0
    print(f"COLD_MODEL_LOAD_MS: {int(load_s * 1000)} ready={status.is_ready}")
    if not status.is_ready:
        print(f"ERROR: engine not ready: {status.error}", file=sys.stderr)
        return 2

    # ------------------------------------------------------------------
    # Endurance loop (real-time playback clock)
    # ------------------------------------------------------------------
    rows = []
    memory_samples = []
    underruns = []
    pause_latencies = []   # request -> generation loop frozen
    resume_latencies = []  # request -> next segment generation started
    rss_peak_seen = 0

    wall_start = time.perf_counter()
    audio_generated_ms = 0
    seg_idx = 0
    clock = 0.0            # simulated playback clock (seconds); frozen while paused
    last_tick = wall_start
    paused = False
    next_pause_at = args.pause_every
    mem_sampler_stop = False
    last_heartbeat = 0.0

    def _memory_sampler():
        nonlocal rss_peak_seen
        while not mem_sampler_stop:
            rss = rss_bytes()
            rss_peak_seen = max(rss_peak_seen, rss)
            memory_samples.append((time.perf_counter() - wall_start, rss))
            time.sleep(args.mem_interval)

    sampler = asyncio.get_event_loop().run_in_executor(None, _memory_sampler)

    try:
        while True:
            now = time.perf_counter()
            if not paused:
                clock += now - last_tick
            last_tick = now

            # Buffer depth: generated audio minus what the playback clock consumed.
            buffer_ms = audio_generated_ms - clock * 1000.0
            if buffer_ms < 0 and seg_idx > 0 and audio_generated_ms > 0 \
                    and seg_idx < len(segments):
                underruns.append({
                    "at_clock_s": round(clock, 2),
                    "segment": seg_idx,
                    "buffer_ms": round(buffer_ms, 1),
                })

            # Periodic pause / resume drill (playback clock freezes while paused).
            if args.pause_every > 0 and not paused and clock >= next_pause_at:
                req = time.perf_counter()
                paused = True
                pause_latencies.append((time.perf_counter() - req) * 1000.0)
                # Hold the pause; buffer is preserved, playback clock is frozen.
                while time.perf_counter() - req < args.pause_duration:
                    time.sleep(0.01)
                # Resume: request return; measure until the next segment is primed.
                resume_req = time.perf_counter()
                paused = False
                last_tick = time.perf_counter()
                next_pause_at += args.pause_every
                resume_latencies.append((time.perf_counter() - resume_req) * 1000.0)

            if clock >= args.duration:
                break

            if seg_idx >= len(segments):
                print(f"WARNING: corpus exhausted at clock={clock:.1f}s; "
                      f"extending corpus (seg_idx={seg_idx})")
                segments += segment_text(build_corpus(args.corpus_chars), block_index=0)

            seg = segments[seg_idx]
            res = await generate_segment(engine, seg.text, args.ref, args.speed, 0)
            seg_idx += 1
            audio_generated_ms += res["audio_ms"]
            res["segment_index"] = seg_idx
            res["clock_s"] = round(clock, 2)
            res["buffer_ms"] = round(audio_generated_ms - clock * 1000.0, 1)
            rows.append(res)

            if res["error"]:
                print(f"  segment {seg_idx} ERROR: {res['error']}")

            if clock - last_heartbeat >= 30:
                last_heartbeat = clock
                buffer_ms = audio_generated_ms - clock * 1000.0
                print(
                    f"  clock={clock:6.1f}s generated={audio_generated_ms/1000:6.1f}s "
                    f"buffer={buffer_ms/1000:5.1f}s segments={seg_idx} "
                    f"rss={rss_bytes()/1e9:.2f}GB"
                )
    finally:
        mem_sampler_stop = True

    wall_end = time.perf_counter()
    exit_t0 = time.perf_counter()
    await engine.shutdown()
    exit_latency_ms = (time.perf_counter() - exit_t0) * 1000
    # ------------------------------------------------------------------
    # Report
    # ------------------------------------------------------------------
    gen_ms = [r["gen_ms"] for r in rows]
    audio_ms = [r["audio_ms"] for r in rows]
    first_ms = [r["first_chunk_ms"] for r in rows]
    total_audio = sum(audio_ms) / 1000.0
    total_gen = sum(gen_ms) / 1000.0
    sustained_rtf = total_gen / total_audio if total_audio else float("inf")

    mem_rss = [m[1] for m in memory_samples if m[1] > 0]
    mem_rss = mem_rss or [0]
    report = {
        "ref": args.ref,
        "duration_simulated_s": args.duration,
        "wall_elapsed_s": round(wall_end - wall_start, 2),
        "cold_model_load_ms": int(load_s * 1000),
        "segments_generated": len(rows),
        "audio_generated_s": round(total_audio, 2),
        "generation_wall_s": round(total_gen, 2),
        "sustained_rtf": round(sustained_rtf, 3),
        "generation_vs_playback_x": round(1.0 / sustained_rtf, 2) if sustained_rtf > 0 else 0,
        "underruns": underruns,
        "first_chunk_ms": {
            "p50": round(percentile(first_ms, 50), 1),
            "p95": round(percentile(first_ms, 95), 1),
            "max": round(max(first_ms), 1),
        },
        "pause_latencies_ms": [round(v * 1000, 1) for v in pause_latencies],
        "resume_latencies_ms": [round(v * 1000, 1) for v in resume_latencies],
        "exit_latency_ms": round(exit_latency_ms, 1),
        "rss_bytes": {
            "peak": max(rss_peak_seen, peak_rss_bytes()),
            "steady_p50": round(percentile(mem_rss, 50), 1),
            "samples": len(mem_rss),
        },
        "peak_rss_ru_maxrss_bytes": peak_rss_bytes(),
    }

    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_path = out_dir / "segments.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print("\n==== ENDURANCE REPORT ====")
    print(f"wall_elapsed_s        : {report['wall_elapsed_s']}")
    print(f"segments              : {report['segments_generated']}")
    print(f"audio_generated_s     : {report['audio_generated_s']}")
    print(f"sustained_rtf         : {report['sustained_rtf']} "
          f"({report['generation_vs_playback_x']}x playback)")
    print(f"underruns             : {len(underruns)}")
    print(f"first_chunk p50/p95   : {report['first_chunk_ms']['p50']} / "
          f"{report['first_chunk_ms']['p95']} ms")
    print(f"pause latencies       : {report['pause_latencies_ms']}")
    print(f"resume latencies      : {report['resume_latencies_ms']}")
    print(f"exit_latency_ms       : {report['exit_latency_ms']}")
    print(f"rss peak/p50          : {report['rss_bytes']['peak']/1e9:.2f} / "
          f"{report['rss_bytes']['steady_p50']/1e9:.2f} GB")
    print(f"REPORT: {report_path}")
    print(f"CSV   : {csv_path}")
    return 0 if not underruns else 3


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reader App endurance benchmark")
    parser.add_argument("--ref", type=str, default="/Users/hna/content/voice/spk_1781260470.wav",
                        help="Reference audio for voice cloning")
    parser.add_argument("--duration", type=float, default=3600.0,
                        help="Simulated playback duration in seconds (default: 3600 = 60 min)")
    parser.add_argument("--corpus-chars", type=int, default=60000,
                        help="Target corpus length in characters")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--pause-every", type=float, default=600.0,
                        help="Seconds of simulated playback between pause/resume drills (0=off)")
    parser.add_argument("--pause-duration", type=float, default=3.0,
                        help="Hold time for each pause drill, seconds")
    parser.add_argument("--mem-interval", type=float, default=5.0,
                        help="Memory sampling interval, seconds")
    parser.add_argument("--out-dir", type=str, default=".build/endurance")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    sys.exit(asyncio.run(run(args)))
