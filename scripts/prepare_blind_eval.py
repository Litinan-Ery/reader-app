#!/usr/bin/env python3
"""Prepare the human blind-listen evaluation package (PRD acceptance).

Generates audio samples with the local cloned voice and writes:

  .build/blind-eval/
    README.md          instructions + rating sheet (5-point scale)
    samples/           reference clip + TTS samples
    texts.json         source texts for each sample

Rating dimensions (PRD): 音色相似度 / 自然度 / 长时间舒适度, each >= 4/5
average to pass; plus a listening-based character error check.

Usage:
    .venv/bin/python3 scripts/prepare_blind_eval.py --ref /path/ref.wav
"""

import argparse
import json
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

SAMPLE_RATE = 24000

LONG_PASSAGE = (
    "在信息过载的时代，听读正在成为比阅读更自然的内容消费方式。"
    "清晨通勤的地铁上，午休前的十分钟，夜晚临睡前的片刻，人们戴上耳机，"
    "让文字通过声音缓缓流入脑海。\n\n"
    "本地语音合成技术让这件事变得真正私人化。所有的音频都在设备上生成，"
    "不需要上传文档，也不依赖云端服务，网络断开时依然可以流畅朗读。"
    "对于需要长期阅读长文档、论文和书籍的人来说，这是一种更安静、更专注的体验。\n\n"
    "声音克隆则让这份体验多了一层温度。使用本人授权的录音作为参考，"
    "合成出来的声音在音色、语调和节奏上都更接近真人，"
    "长时间收听也不会产生明显的机械感。"
)

SHORT_SENTENCE = (
    "你好，这是一段用于试听音色相似度的简短句子。"
)

DIALOGUE = (
    "小明问：明天的会议几点开始？"
    "小红回答：下午三点，记得带上修改后的方案。"
    "小明又说：好的，那我提前十分钟到会议室准备投影。"
)

WER_ITEMS = [
    {
        "name": "wer_plain",
        "category": "字错率-普通中文",
        "text": (
            "人工智能正在改变我们阅读信息的方式。"
            "本地语音合成让长文章可以随时随地听读，同时保护了个人隐私。"
        ),
    },
    {
        "name": "wer_mixed",
        "category": "字错率-中英混排",
        "text": (
            "苹果公司于2024年发布了Apple Intelligence，"
            "支持中文与英文混合输入，例如版本号16.2和价格999元。"
        ),
    },
    {
        "name": "wer_numbers",
        "category": "字错率-数字日期",
        "text": (
            "会议定于十二月十五日下午三点举行，预算为十二万八千元，"
            "预计持续九十分钟。"
        ),
    },
]


def main() -> int:
    args = parse_args()
    out_dir = Path(args.out_dir)
    samples_dir = out_dir / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)

    import numpy as np
    import soundfile as sf
    from backend.config import MLX_TTS_MODEL_PATH
    from mlx_audio.tts.models.qwen3_tts import Model

    print(f"Loading TTS model: {MLX_TTS_MODEL_PATH}")
    t0 = time.perf_counter()
    tts = Model.from_pretrained(MLX_TTS_MODEL_PATH)
    print(f"TTS model load: {int((time.perf_counter()-t0)*1000)}ms")

    texts = {
        "reference": {"source": "授权参考录音（原始素材）", "text": ""},
        "similarity_long": {"source": LONG_PASSAGE, "text": LONG_PASSAGE},
        "similarity_short": {"source": SHORT_SENTENCE, "text": SHORT_SENTENCE},
        "naturalness_dialogue": {"source": DIALOGUE, "text": DIALOGUE},
    }
    for item in WER_ITEMS:
        texts[item["name"]] = {"source": item["text"], "text": item["text"],
                               "category": item["category"]}

    # Copy reference clip for A/B listening.
    ref_out = samples_dir / "reference.wav"
    if args.ref:
        import shutil
        shutil.copy2(args.ref, ref_out)
        print(f"reference: {ref_out}")

    for name, entry in texts.items():
        if name == "reference":
            continue
        text = entry["text"]
        wav_path = samples_dir / f"{name}.wav"
        print(f"generating {name} ...")
        t0 = time.perf_counter()
        gen = tts.generate(
            text=text,
            ref_audio=args.ref,
            speed=1.0,
            lang_code="auto",
            temperature=0.7,
            split_pattern="",
            stream=False,
        )
        import mlx.core as mx
        chunks = [r.audio for r in gen]
        audio = mx.concatenate(chunks, axis=0) if len(chunks) > 1 else chunks[0]
        sf.write(str(wav_path), np.array(audio, dtype=np.float32), SAMPLE_RATE)
        dur = sf.info(str(wav_path)).frames / SAMPLE_RATE
        print(f"  {wav_path.name} ({dur:.1f}s, {int((time.perf_counter()-t0)*1000)}ms)")

    texts_path = out_dir / "texts.json"
    texts_path.write_text(json.dumps(texts, ensure_ascii=False, indent=2), encoding="utf-8")

    readme = _render_readme(args, texts)
    (out_dir / "README.md").write_text(readme, encoding="utf-8")
    print(f"\nBlind-eval package ready: {out_dir}")
    print("Open README.md and listen to samples/ to fill the rating sheet.")
    return 0


def _render_readme(args, texts) -> str:
    rows = []
    for name, entry in texts.items():
        label = entry.get("category", name)
        rows.append(f"| {name}.wav | {label} |")
    sample_table = "\n".join(rows)

    return f"""# Reader App 克隆音色盲评（PRD 验收）

> 生成时间：{time.strftime("%Y-%m-%d %H:%M:%S")}
> 参考音色：`samples/reference.wav`（授权录音素材）

## 任务

对照参考音色 `samples/reference.wav`，用 **1–5 分**（5 最好）分别评价每个 TTS 样本的三项指标：

- **音色相似度**：与参考录音的音色接近程度
- **自然度**：语气、停顿、重音是否自然，有无机械感
- **长时间舒适度**：连续收听 60 分钟是否舒适（可重点听 `similarity_long.wav`）

PRD 通过标准：三项**平均分 ≥ 4/5**。

另外请**逐字对照** `texts.json` 中的原文试听 `wer_*.wav`，记录听错的字（字错率 ≤2% 普通中文 / ≤5% 中英混排为通过线）。

## 样本

| 文件 | 内容 |
|------|------|
{sample_table}

## 评分表

| 样本 | 音色相似度 (1-5) | 自然度 (1-5) | 长时间舒适度 (1-5) | 备注 |
|------|:---:|:---:|:---:|------|
| similarity_long |  |  |  | |
| similarity_short |  |  |  | |
| naturalness_dialogue |  |  |  | |

## 字错率试听记录

| 样本 | 听错的内容（逐字记录） | 字数 | 错误数 | 字错率 |
|------|------|:---:|:---:|:---:|
| wer_plain |  |  |  | / |
| wer_mixed |  |  |  | / |
| wer_numbers |  |  |  | / |

## 结论

- [ ] 三项盲评平均 ≥ 4/5
- [ ] 普通中文字错率 ≤ 2%
- [ ] 中英混排及数字字错率 ≤ 5%

> 若未通过，请注明哪些样本、哪些维度失分，供后续调参（参考片段选择、temperature、speed 等）。
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare blind-listen eval package")
    parser.add_argument("--ref", type=str, default="/Users/hna/content/voice/spk_1781260470.wav")
    parser.add_argument("--out-dir", type=str, default=".build/blind-eval")
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(main())
