# Changelog

## [0.1.0-alpha.18] - 2026-08-02

- 将原 2,199 行 Swift 入口拆成明确职责模块：`DocumentSessionController` 作为
  单一可观察会话状态源，`PlaybackCoordinator` 管理播放资源与取消令牌，
  `SeekCoordinator` 管理定位计算和一次性断点恢复，`CloudVoiceCoordinator`
  负责云端音色生成，`ReaderView` 独立承载 V9 界面；`main.swift` 仅保留 App 启动。
- 保持现有播放、拖动、云端音色与 V9 视觉行为不变，并新增模块边界契约测试；
  全量 118 项单测、Swift Debug/Release 构建、自包含 App 签名和包内后端 RPC 通过。
- 删除已被配置覆层终稿取代的 TTS 设置 `v1.0.0`、`v1.1.0` 中间设计图；保留
  主界面、进度拖动和 TTS 配置覆层三张终稿。

## [0.1.0-alpha.17] - 2026-08-02

- P0-B 可拖动进度条：
  - `SunsetSeekBar`：可见轨道 3px、交互热区 ≥16px；拖点 7px，hover/拖动 11px
    + 蓝青聚焦环；拖拽中仅更新百分比/节号预览（不触发生成/写盘），状态行
    显示“定位到 · 第 X / N 节”；方向键按上一句/下一句微调；内容索引不可用
    时禁用并 55% 透明度。
  - 松开定位事务：映射最近完整句（节边界）→ 取消旧生成任务与播放队列
    （generationToken = runID 隔离）→ 从目标句重新生成；播放中续播、暂停中
    保持暂停（音频后台生成）、完成/错误态自动续播、100% 进入完成态、0% 对齐
    首句；拖动后立即持久化目标句位置。
  - 进度持久化接入主链路：`save_progress`/`get_progress` RPC；文档/网页/Chrome
    快照就绪后异步恢复（播放管线同步等待 ≤1.5s），断点续读。
  - 修复四个真实 bug：① `cancelActiveRequest` shutdown 后未置 fd=-1 导致
    Broken pipe；② 指纹计算用 JSONEncoder 哈希序（跨进程随机）→ 强制
    `.sortedKeys` 保证跨运行稳定；③ restore 结果被重复消费覆盖 seek 目标
    → 只消费一次；④ 取消路径等待流式读取持有的 `ioLock`，导致 seek/关闭可能
    卡住 → 使用独立 socket 状态锁，先中断旧连接再清理播放会话。
  - 测试：`tests/test_progress_rpc.py` 6 项（往返/覆盖/隔离/损坏恢复）；
    全量 114 项单测全绿；seek 冒烟（播放/暂停/100% 三态 + 恢复链路）通过。

## [0.1.0-alpha.16] - 2026-08-02

- 连接验证体验改进：
  - 探针超时 8s → 15s（`READER_VALIDATE_TIMEOUT_SEC`），减少首次 TLS/CDN
    路由的瞬态误报。
  - 网络错误分类（`classify_connect_error`）：超时/DNS/连接拒绝/TLS 握手
    显示可读文案，不再一律“连接失败（详情已脱敏）”。
  - 非鉴权失败自动重试 1 次（间隔 1s），瞬态抖动自愈；401/403 鉴权错误
    不重试。
  - 测试：`tests/test_validator_probe.py` 11 项（重试/分类/默认值），
    全量 104 项单测全绿。

## [0.1.0-alpha.15] - 2026-08-02

- 云端音色生成（§11.3）：声音素材一键转阿里云百炼 Voice ID。
  - `backend/voice_profile/cloud_enroll.py`：miniaudio 解码（wav/aiff/flac/mp3/
    m4a/ogg → 24kHz 单声道）→ 质量闸门（复用 audio_analyzer 静音/噪声/削波）
    → >20 秒切段（复用 segment_selector 8–15 秒，上限 60 秒）→ 16bit PCM WAV
    → base64 data URI → `urllib` POST customization（stdlib-only）。
  - RPC `voice_enroll`：凭证复用进程内注入的 DashScope Key，不落盘；录音内容
    与完整 voice_id 一律脱敏；错误码 `ENROLL_AUDIO_INVALID` 新增。
  - Swift：主界面声音样本区“生成云端音色”按钮（仅选中阿里云时显示），
    成功自动写入 Keychain（`VoiceProfile.setCloudVoiceID`），联动
    “缺云端音色”标记与播放门；手动输入框保留为 fallback。
  - 测试：`tests/test_voice_enroll.py` 16 项（请求契约/错误映射/切段/脱敏/
    临时文件清理），全量 93 项单测全绿。

## [0.1.0-alpha.14] - 2026-08-02

- P0-C 两家云端 TTS 流式适配器（连接验证已在 P0-A 落地，本次完成流式生成）：
  - 阿里云百炼 Qwen3-TTS-VC-Realtime：`aliyun_qwen_tts_vc_realtime.py`，
    Qwen-TTS Realtime 协议（session.update 锁定克隆音色 + server_commit →
    input_text_buffer.append/commit 注入文本 → response.audio.delta 流式 PCM
    24k → session.finish 收尾）；模型 `qwen3-tts-vc-realtime-2026-01-15`；
    错误事件显式回报，不静默回退。
  - 火山引擎豆包语音 V3：`volcengine_doubao_voice.py`，单向流式二进制协议
    （SendText 帧 0x11 0x10 0x10 0x00 + JSON；350/352/351/152 事件帧解析，
    含 LP session_id/负载字段；FinishConnection 收尾）；`seed-icl-2.0`
    复刻音色资源，PCM 24k 直出无需解码。
  - 新增 `ws_client.py`：stdlib-only asyncio WebSocket 客户端（握手/掩码帧/
    分片拼装/ping-pong/ws+wss），验证器与两适配器共用；修复握手读取吞帧问题
    （readuntil 保留后续帧）。
- RPC 增量：`tts_begin_session` 支持 `provider_voice_id`（云端缺音色 →
  VOICE_ID_MISSING 阻断，PRD 音色一致性）；`tts_generate_stream` 支持
  `request_id`；新增 `tts_cancel`（按请求/会话取消云端生成）。
- 会话引擎锁定扩展：云端引擎惰性实例化缓存；会话结束自动取消未完成请求。
- 测试：新增 `tests/test_cloud_tts_adapters.py`（13 例：本地 mock WS 服务器
  覆盖两适配器 happy path/错误帧/会话失败/缺音色/断连、ws_client 分片/ping/
  401），全量 75/75 通过。
- 真实环境验证：dashscope 与火山 V3 端点实测握手鉴权（假凭证 → HTTP 401 →
  CREDENTIALS_INVALID，1.1s / 0.2s）；日志脱敏确认（仅末四位）。
- 边界：云端引擎在 VoiceProfile 提供克隆音色 ID（P1 声音档案流程）前，
  播放门控仍阻断；适配器已就绪并可通过 RPC 直接验证。

## [0.1.0-alpha.13] - 2026-08-02

- P0-A TTS 模型配置模块（PRD 三选一）：顶栏 22×22 齿轮入口（含 5px 粉色警示点：
  缺凭证/缺克隆音色/验证失败）、528×288 居中模态（左栏 176px 三单选卡：本地
  Qwen3 / 阿里云百炼 / 火山引擎豆包语音）、右栏凭证表单（密文遮蔽、显示/隐藏、
  仅存 Keychain）、验证连接（最小鉴权检查）、关闭即保存、Esc 保存、点击遮罩不关闭。
- Keychain 凭证存储：DashScope API Key / 火山 App ID / Access Token 只进 Keychain
  （service=bundleID, account=provider/credential-kind）；UserDefaults 只存选中
  引擎与连接状态（带 schema 版本）；日志/错误信息全程脱敏（末四位）。
- 会话级引擎锁定：播放开始 `tts_begin_session` 锁定引擎（本地 Qwen3 默认），
  上一节/下一节保持同会话引擎；播放中修改设置只影响下一会话；错误态更换引擎后
  重试以新引擎从当前节重建会话；不可用云端引擎播放前阻断并自动打开设置引导，
  绝不静默回退本地。
- 后端 RPC 增量：`tts_list_engines`（三引擎稳定目录）、`tts_set_credentials`
  （进程内短生命周期凭证注入，不落盘）、`tts_validate_config`（阿里云
  dashscope 握手鉴权 / 火山 V3 WS 握手鉴权，stdlib 实现零新依赖）、
  `tts_begin_session` / `tts_end_session`；稳定业务错误码（ENGINE_NOT_CONFIGURED /
  CREDENTIALS_MISSING / CREDENTIALS_INVALID / VOICE_ID_MISSING /
  ENGINE_UNAVAILABLE / SESSION_NOT_FOUND）。
- 云端流式适配器（阿里云/火山）仍为 P0-C；云端引擎因缺克隆音色（P1 建档）与
  适配器未实现，播放门控一律阻断并引导设置。
- 测试：新增 `tests/test_tts_engine_config.py`（28 例：目录/脱敏/凭证存储/会话
  锁定/验证器映射），全量 59/59 通过；Swift 构建通过；RPC 实机冒烟 + 设置覆层
  冒烟 + 播放会话锁定冒烟通过（首段 213ms）。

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
