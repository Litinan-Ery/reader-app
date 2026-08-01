#!/usr/bin/env python3
"""Vision benchmark for the local Ollama vision model (minicpm-v4.6).

Measures warm-state latency (p50/p95, PRD target p95 <= 5s) and chart-fact
accuracy (PRD target >= 95%) on a small synthetic standard image set.

Usage:
    .venv/bin/python3 benchmark_vision.py --out-dir .build/vision
"""

import argparse
import io
import json
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from backend.vision.ollama_vision import OllamaVisionEngine  # noqa: E402


def _load_cjk_fonts():
    """Load a real CJK font so synthetic images are legible to vision models."""
    from PIL import ImageFont

    candidates = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Songti.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    for path in candidates:
        try:
            big = ImageFont.truetype(path, 22)
            small = ImageFont.truetype(path, 18)
            return big, small
        except Exception:
            continue
    raise RuntimeError("未找到可用的中文字体（合成测试图需要）")


def make_chart_image() -> bytes:
    """Bar chart with labeled axes and a readable data story."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(img)
    font, small = _load_cjk_fonts()

    draw.text((40, 20), "公司季度收入（万元）", fill="black", font=font)
    values = [120, 150, 135, 180]
    labels = ["Q1", "Q2", "Q3", "Q4"]
    x0, y0, bar_w, gap = 80, 80, 100, 40
    max_v = max(values)
    for i, (v, lab) in enumerate(zip(values, labels)):
        h = int(v / max_v * 220)
        x = x0 + i * (bar_w + gap)
        draw.rectangle([x, y0 + 220 - h, x + bar_w, y0 + 220], fill=(70, 130, 220))
        draw.text((x + 30, y0 + 220 - h - 28), str(v), fill="black", font=small)
        draw.text((x + 35, y0 + 228), lab, fill="black", font=small)
    draw.line([(60, y0 + 220), (620, y0 + 220)], fill="black")
    draw.text((60, 330), "最高收入出现在第四季度，达到180万元。",
              fill="black", font=small)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_table_image() -> bytes:
    """Table with header + three rows."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (560, 260), "white")
    draw = ImageDraw.Draw(img)
    font, _ = _load_cjk_fonts()
    rows = [
        ["城市", "人口(万)", "GDP(亿)"],
        ["北京", "2184", "43761"],
        ["上海", "2487", "47219"],
        ["广州", "1881", "28839"],
    ]
    y = 20
    for r in rows:
        x = 30
        for cell in r:
            draw.text((x, y), cell, fill="black", font=font)
            x += 150
        y += 50
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def percentile(values, pct):
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(pct / 100.0 * len(ordered))) - 1))
    return ordered[idx]


def main() -> int:
    args = parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    engine = OllamaVisionEngine()
    print(f"model={engine.model} base={engine.base_url}")
    if not engine.health_check():
        print("ERROR: Ollama unavailable or model missing.", file=sys.stderr)
        return 2

    images = {
        "chart": make_chart_image(),
        "table": make_table_image(),
    }
    import base64
    sources = {k: {"image_data": base64.b64encode(v).decode()} for k, v in images.items()}

    # --- Warm-up (first call loads the model) ---
    print("warming up ...")
    t0 = time.perf_counter()
    result = engine.describe_image(sources["chart"], context="图表事实核对")
    print(f"warmup: {result['latency_ms']}ms ok={result['error'] is None}")

    # --- Warm latency (5 runs per image) ---
    latencies = {}
    for name, source in sources.items():
        latencies[name] = []
        for i in range(args.iterations):
            result = engine.describe_image(source)
            latencies[name].append(result["latency_ms"])
            print(f"  {name} run={i+1}: {result['latency_ms']}ms "
                  f"err={'无' if result['error'] is None else result['error'][:60]}")
        time.sleep(1)

    all_lat = [v for vals in latencies.values() for v in vals]
    report = {
        "model": engine.model,
        "iterations": args.iterations,
        "warm_latency_ms": {
            "p50": round(percentile(all_lat, 50), 1),
            "p95": round(percentile(all_lat, 95), 1),
            "max": round(max(all_lat), 1),
        },
        "per_image": {k: {"p50": round(percentile(v, 50), 1),
                          "p95": round(percentile(v, 95), 1),
                          "max": round(max(v), 1)} for k, v in latencies.items()},
        "fact_accuracy": {},
    }

    # --- Fact accuracy: chart values + table contents ---
    # Semantic equivalence: Q4 / 第四 / 第四季度 count as the same fact.
    chart_check = engine.describe_image(
        sources["chart"], context="请逐一说出每个季度的收入数值"
    )
    chart_text = chart_check.get("description") or ""
    chart_facts = [
        ("Q1=120", ["120"]),
        ("Q2=150", ["150"]),
        ("Q3=135", ["135"]),
        ("Q4=180", ["180"]),
        ("最高季度=Q4", ["第四", "Q4"]),
    ]
    chart_found = sum(
        1 for _, tokens in chart_facts if any(t in chart_text for t in tokens)
    )
    report["fact_accuracy"]["chart"] = {
        "facts": [f for f, _ in chart_facts],
        "description": chart_text,
        "found": chart_found,
        "score": round(chart_found / len(chart_facts), 3),
    }
    table_check = engine.describe_image(sources["table"], context="请读出表格全部数据")
    table_text = table_check.get("description") or ""
    table_facts = [
        ("北京", ["北京"]),
        ("上海", ["上海"]),
        ("广州", ["广州"]),
        ("北京人口2184", ["2184"]),
        ("上海人口2487", ["2487"]),
        ("广州人口1881", ["1881"]),
        ("北京GDP43761", ["43761"]),
        ("上海GDP47219", ["47219"]),
        ("广州GDP28839", ["28839"]),
    ]
    table_found = sum(
        1 for _, tokens in table_facts if any(t in table_text for t in tokens)
    )
    report["fact_accuracy"]["table"] = {
        "facts": [f for f, _ in table_facts],
        "description": table_text,
        "found": table_found,
        "score": round(table_found / len(table_facts), 3),
    }

    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n==== VISION REPORT ====")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Vision benchmark")
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--out-dir", type=str, default=".build/vision")
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(main())
