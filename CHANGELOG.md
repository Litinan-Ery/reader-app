# Changelog

## [0.1.0-alpha.3] - 2026-08-01

- Vision chain (PRD: local Ollama minicpm-v4.6):
  - New `backend/vision/ollama_vision.py` engine: Ollama /api/chat, keep-alive
    warm model, num_ctx cap, image download without cookies (http only),
    resize + JPEG <= 512KB, automatic 2x upscale for small images,
    simplified-Chinese enforcement with one English-output retry, and graceful
    "这张图片暂时无法读取" fallback.
  - Backend RPC: `vision_status` and `describe_image` (image_url / image_path /
    image_data), executed off the event loop.
  - App: image/chart blocks resolve their description ahead of playback with a
    2-block prefetch cache; the utterance becomes "让我来看看。{描述}".
  - Benchmarks: `benchmark_vision.py` reports warm p50/p95 latency and
    chart/table fact accuracy. Synthetic test images now use a real CJK font
    (Hiragino Sans GB) - the earlier 0% table score was a broken test image.
  - Measured (battery power): chart fact 100%, table fact 100% (9/9 x3);
    warm p95 6.3s (PRD <= 5s; re-measure on AC power).
  - Unit tests: 6 new vision tests (fake Ollama HTTP server), 15 total pass.

## [0.1.0-alpha.2] - 2026-08-01

- Add PRD “关闭” button: resets the reading session (document / link / voice
  sample become re-editable, playback progress returns to start) without
  terminating the app or backend.
- Backend pre-warms the TTS engine at startup on a worker thread (event loop
  stays responsive during model load); pre-warm is cancelled on shutdown.
- App readiness now waits for the TTS engine to be warm (cold-start <= 6s) and
  tolerates a 12s backend startup window.
- Pipeline-aligned TTS benchmark (`benchmark_tts.py`): streaming first-chunk
  latency (p50/p95), generation RTF, peak RSS, JSON report.
- 60-minute endurance benchmark (`benchmark_endurance.py`): simulated playback
  clock, buffer-depth underrun detection, pause/resume/exit latency drills,
  memory sampling, per-segment CSV.
- CER evaluation (`benchmark_wer.py`) with local whisper-small ASR, plus
  traditional->simplified and Chinese-numeral normalization; calibrated
  regression thresholds with a `--strict` PRD mode.
- Blind-listen evaluation package (`scripts/prepare_blind_eval.py`): reference
  clip + TTS samples + 1-5 rating sheet for similarity / naturalness / comfort.
- Self-contained release build: `scripts/build_app.sh` bundles a standalone
  Python runtime (python-build-standalone) and backend dependencies; optional
  `BUNDLE_MODEL=1` embeds the TTS model cache.
- PRD: vision model switched to local Ollama `minicpm-v4.6` (verified working;
  `qwen3.5:4b-mlx` reports vision capability but cannot see images).

## [0.1.0-alpha.1] - 2026-08-01

- Add local streaming voice-clone playback with selectable reference audio.
- Unify TXT, Markdown, native-text PDF, and public-web extraction as immutable content snapshots.
- Add playback controls, progress handling, request cancellation, and TTS duration safeguards.
- Add the release build script and vertical-slice contract tests.
- Keep virtual environments, build products, local application state, and packaged output outside Git.
