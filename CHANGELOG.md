# Changelog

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
