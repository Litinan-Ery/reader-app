# Changelog

## [0.1.0-alpha.12] - 2026-08-02

- Fix (vision-model debug round): neon/sunset ThemeButton backgrounds were
  never filled (background returned .clear) - now gradient-filled with inner
  highlight; disabled neon buttons use 0.55 opacity so the idle play icon
  stays visible.
- Add session ETA/elapsed: progress row shows "百分比 · 剩余 mm:ss",
  completed shows "100% · 用时 mm:ss"; reading status text matches the
  design ("正在朗读 · 第 X / N 节 · 快照已锁定").
- Chrome incoming watcher preloads the existing snapshot stamp so a fresh
  launch no longer replays the last Chrome content (idle state reachable).
- READER_SMOKE_HOLD=1 debug aid keeps the window open after playback
  completes for state screenshots.
- PRD: 界面设计规范 updated to V9 定稿 (bright neon dual-state button,
  four states, ETA texts, no empty hero page). HANDOFF section 0 rewritten
  with full progress summary.

## [0.1.0-alpha.11] - 2026-08-02

- Play/pause button brightened (Tokyo Night): neon gradient now runs blue ->
  cyan -> near-white with a bright edge border and stronger outer glow; icon
  stays dark navy for contrast. Two states (play triangle / pause bars) each
  with hover brighten + glow + lift.
- Design v9 mockup includes a 4-state demo strip (play/pause default+hover).

## [0.1.0-alpha.10] - 2026-08-02

- Fix design/implementation inconsistencies found by local vision model
  comparison + code audit:
  - Icons on text buttons (选择文档/重试/停止/退出/读取网页) no longer overlay
    the label; ThemeButton renders custom vector icons inline via customIcon.
  - Positional wording 段 -> 节 (segmentPosition, reading status, completed
    count) to match the PRD/design.
- Vision-model verified: transport row icon order/shapes now match design v8
  (prev / pause / close / next / retry / exit).

## [0.1.0-alpha.9] - 2026-08-02

- PRD: transport button order fixed as 上一节 → 播放/暂停 → 关闭 → 下一节
  (重试/退出 move to the right side); icons specified as CSS/vector drawn.
- UI design v8: pure-CSS hand-drawn icons (play/pause/close/chevrons/retry/
  power/globe/folder/doc/waveform/speaker/check/alert), new transport order.
- SwiftUI: new ReaderIconView draws the same icons with Paths (foreground-
  tinted, stroke 1.5); ReaderView transport row reordered per PRD; SF Symbols
  removed from transport/source/voice/tuning/toast; tooltips added.

## [0.1.0-alpha.8] - 2026-08-01

- Fix: restore visible status feedback in the source group (loading / success /
  failure / idle messages are always shown; errors render in pink). Previously
  model.status was only surfaced in the error toast, so a failed web load
  appeared as "no reaction" after pasting a link.

## [0.1.0-alpha.7] - 2026-08-01

- Fix: backend parse_file extension whitelist (docx/bin no longer parsed as
  TXT; unknown extensions return INVALID_PARAMS).
- Fix: backend parent-death monitor - the server now shuts down promptly when
  its launcher (the app) dies, preventing orphaned backend processes after a
  force quit. Verified E2E (kill -9 app, backend exits <7s).
- New regression tests: tests/test_server_guard.py (6 cases); 30 total pass.

## [0.1.0-alpha.6] - 2026-08-01

- UI refinement vs v7 design:
  - Remove the empty hero state: the full layout always renders (idle tag +
    "尚未选择内容" when nothing is loaded).
  - Error state matches the design: primary neon "重试" button, extra glass
    "停止" action (new stopReading()), progress dimmed with pink tail dot.
  - Completed state: docline shows "共 N 段" instead of the current segment.
  - Voice card shows the actual reference file name (e.g. spk_1781260470.wav).

## [0.1.0-alpha.5] - 2026-08-01

- Final UI (PRD: 界面设计规范 v7 · City Pop × Tokyo Night):
  - Compact fixed 648x351 window with hidden title bar and custom chrome row.
  - New Sources/ReaderApp/Theme.swift design system: Tokyo Night palette,
    sunset/neon gradients, GlassPanel (translucent + blur + 45° highlight),
    film-grain NoiseOverlay, ThemeButton (neon/sunset/glass/ghost/danger/icon),
    custom SunsetSlider and SunsetProgressBar with tail-light dot, SunsetSun
    empty-state hero, TagBadge/BookmarkBar/StatusDot.
  - ReaderView rebuilt: source group (title status + equal-width URL group and
    select-document group), progress row, transport cluster, voice/tuning
    glass cards, footer telemetry; empty / playing / completed / error states
    with error toast.

## [0.1.0-alpha.4] - 2026-08-01

- Chrome extension (MV3) + native messaging host (P2):
  - `extension/manifest.json`: activeTab / scripting / contextMenus /
    nativeMessaging only; toolbar action, right-click "朗读选中文字",
    Alt+Shift+R (page) / Alt+Shift+E (selection) shortcuts.
  - `extension/content_extract.js`: self-contained text-only snapshot
    extraction (headings/text/lists/tables/images with URL+alt; noise
    filtering; virtualized-document fallback); no HTML ever leaves the page.
  - `extension/background.js`: service worker wiring commands -> extraction ->
    native messaging.
  - `extension/native_host/reader_native_host.py`: stdlib-only host; validates
    schema + length limits (blocks <= 2000, block <= 12k chars, total <= 1M,
    http(s) images only), atomic write to ~/.reader/incoming/snapshot.json.
  - `scripts/install_chrome_host.sh <extension-id>` registers the host with
    Chrome.
  - App: polls ~/.reader/incoming/snapshot.json and auto-starts reading when
    idle (source chromeTab / selection; "让我来看看" vision chain applies to
    incoming image blocks).
  - Tests: 9 new native-host tests (frame protocol, schema, limits,
    malicious URL); 24 total pass. End-to-end smoke: host -> snapshot file ->
    app auto-read -> playback completed.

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
