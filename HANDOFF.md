# Reader App — 完整交接文档

> 文档版本：v2.2.0
> 首次生成：2026-08-01
> 更新时间：2026-08-02 17:34:04 CST（UTC+08:00）
> 产品版本基线：`0.1.0-alpha.18`
> Git 实现基线：`70bd7fd`（`agent/publish-reader-app`）
> Git 状态：通过安全分支 PR 合并；本地 `main` 不直接推送或改写

## 0. 2026-08-02 当前实际状态（以此节优先）

本文件 1–10 节保留早期骨架阶段的历史交接信息，其中部分文件数量、环境路径、
阶段命名和验证结论已过时，不得作为当前实现依据。当前实现基线为
`0.1.0-alpha.18` / Git `70bd7fd`；最新需求以根目录 `PLAN.md` 为准，
目标技术边界以 `TECHNICAL_ARCHITECTURE.md` 为准。

### Swift 主链路模块拆分（v2.2.0，2026-08-02 已编码）

- `main.swift` 已从 2,199 行缩减为仅负责 `AppDelegate`、窗口创建与 App 启动。
- 活跃主链路由五个命名模块组成：`DocumentSessionController`（单一可观察状态源）、
  `PlaybackCoordinator`（播放引擎、RPC、生成队列、run/session 取消边界）、
  `SeekCoordinator`（拖动映射、暂停起始状态、一次性断点恢复）、
  `CloudVoiceCoordinator`（云端音色生成与 VoiceProfile 写入）、`ReaderView`
  （V9 SwiftUI 结构与交互）。旧名 `ReaderViewModel` 不再存在。
- 配置设计中间稿 `TTS_MODEL_SETTINGS_UI_v1.0.0`、`v1.1.0` 已删除；只保留
  `READER_MAIN_V9_CLOUD_VOICE_UI`、`READING_PROGRESS_SEEK_UI` 与
  `TTS_MODEL_SETTINGS_OVERLAY` 三张终稿。
- 验证：118/118 Python 单测、Swift Debug/Release 构建、661MB 自包含包严格签名、
  包内 Python 导入与包内后端 `status` RPC 通过。因当前偏好选中阿里云引擎，完整
  App 启动会读取 Keychain；按“跳过需人工授权 Keychain 用例”约束未触发该项。

### EPUB 提交与播放规划（v2.1.0，2026-08-02，文档已更新 / 未编码）

- **目标**：主界面“选择文档”接受无 DRM 的标准流式 EPUB 2/3，按 OPF spine
  顺序转换为现有 `ContentBlock`，接入同一 TTS、暂停/恢复、上一节/下一节、
  进度拖动、关闭和断点续读链路；不改变 V9 主界面结构。
- **当前真实状态**：尚未支持。Swift `NSOpenPanel.allowedContentTypes`、
  `DocumentSessionController.loadDocument` 和 Python `ALLOWED_DOC_EXTENSIONS` 都只接受
  TXT/Markdown/PDF；后端没有 `epub_parser.py`。选择 `.epub` 必须继续显示
  “暂不支持该文档格式”，不能宣称已交付。
- **目标解析边界**：验证 ZIP/mimetype/container/OPF；spine 决定阅读顺序，
  EPUB 3 nav / EPUB 2 NCX 仅补章节标题；XHTML 映射 heading/text/list/table/image；
  进度使用容器指纹 + parser schema + chapterID + sentenceID。
- **安全与不支持项**：防 Zip Slip/ZIP bomb/外部实体/主动脚本；加密 spine、DRM、
  固定版式、Media Overlays 和损坏/空容器显式拒绝，不回退 TXT 或尝试绕过保护。
- **内嵌图片**：信息型图片按需安全解压到内容寻址缓存并进入本地视觉；封面、
  装饰图与重复 Logo 跳过，原 EPUB 和原图不得上传到云端 TTS。
- **目标文件**：`Sources/ReaderApp/DocumentSessionController.swift`、
  `Sources/ReaderApp/Bridge/PythonRPCClient.swift`、新增
  `Sources/ReaderApp/Models/ParsedDocument.swift`、`EpubMetadata.swift`、
  `ChapterAnchor.swift`，以及新增 `backend/parser/epub_parser.py`、
  `epub_xhtml.py`、`epub_security.py` 和 EPUB 测试夹具。
- **工程量**：完整 v1 约 **7–10 人日**（单人 1.5–2 周，另含约 30% 异常书籍
  风险缓冲）；文本优先 MVP 约 **3.5–5 人日**，但不含内嵌图片视觉，不能标记为
  完整 EPUB 验收通过。工程拆分见 `PLAN.md`「EPUB 改造工程量评估」。
- **文档版本**：PRD `v1.1.0`，技术架构 `v1.3.0`，HANDOFF `v2.1.0`；本次未修改
  Swift、Python、构建配置、测试或 App 包。

### 阿里云模型切换交付（v2.0.4，2026-08-02 已编码）

- 阿里云百炼模型由 `qwen-audio-3.0-realtime-plus` 切换为
  **`qwen3-tts-vc-realtime-2026-01-15`**（千问3-TTS-Flash 声音复刻实时语音合成），
  引擎 ID `aliyun.qwen_audio_realtime` → `aliyun.qwen_tts_vc_realtime`。
- **协议重写**：旧对话式协议（`conversation.item.create`/`response.create`）与新模型
  不兼容，适配器改为 Qwen-TTS Realtime 协议（`session.update(voice+response_format
  +mode=server_commit)` → `input_text_buffer.append/commit` → `response.audio.delta`
  → `session.finish`/`session.finished`），文件更名为
  `backend/tts/aliyun_qwen_tts_vc_realtime.py`；验证器改为握手 + `session.created`。
- **方案 A（已编码）**：TTS 设置弹窗阿里云右栏新增“云端克隆音色 ID”安全输入框，
  存入 Keychain（`aliyun/cloud_voice_id`）；`VoiceProfile` 由静态字典改为 Keychain
  动态读写，联动“缺云端音色”标签、播放门与齿轮警示点。
- 测试与文档同步：`test_cloud_tts_adapters` mock 协议重写、`test_tts_engine_config`
  断言更新；CHANGELOG/TECHNICAL_ARCHITECTURE/PLAN 同步；77 项单测全绿，
  `swift build` 通过。

### 云端音色生成交付（v2.0.5，2026-08-02 已编码）

- 设计目标：主界面声音素材一键转云端 Voice ID，自动写入 Keychain，免手动粘贴。
- 官方接口：`POST https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization`
  （`model=qwen-voice-enrollment`，`target_model` 固定
  `qwen3-tts-vc-realtime-2026-01-15`，`audio.data` base64 data URI）。
- RPC `voice_enroll(audio_path, preferred_name)` → `{voice_id, target_model}`；
  错误码新增 `ENROLL_AUDIO_INVALID`。
- **已编码**：`backend/voice_profile/cloud_enroll.py`（miniaudio 解码→质量闸门
  （复用 `audio_analyzer`）→8–15 秒切段（复用 `segment_selector`，上限 60 秒）
  →24kHz 16bit WAV→≤10MB→data URI 上传（`urllib`，stdlib-only））；
  `server.py` 注册 `voice_enroll`；Swift `PythonRPCClient.voiceEnroll`；主界面
  声音样本区“生成云端音色”按钮（idle/enrolling/done/failed，仅选中阿里云时
  显示），成功自动 `VoiceProfile.setCloudVoiceID`；手动输入框保留为 fallback。
- 测试：`tests/test_voice_enroll.py` 16 项（请求契约/错误映射/切段/脱敏/清理）；
  全量 93 项单测全绿；RPC 冒烟通过；`swift build` 通过。
- 完整设计见 TECHNICAL_ARCHITECTURE.md §11.3 与 PLAN.md「云端音色生成」。

### P0-C 交付（v2.0.3，2026-08-02 已编码）

- **两家云端流式适配器已实现**：
  - 阿里云百炼 Qwen3-TTS-VC-Realtime（`backend/tts/aliyun_qwen_tts_vc_realtime.py`）：
    Qwen-TTS Realtime 协议——session.update 锁定克隆音色（server_commit +
    response_format pcm/24k）→ input_text_buffer.append/commit 注入文本 →
    response.audio.delta 流式 PCM 24k → session.finish 收尾；模型
    `qwen3-tts-vc-realtime-2026-01-15`；error 事件显式回报。
  - 火山引擎豆包语音 V3（`backend/tts/volcengine_doubao_voice.py`）：单向流式
    二进制协议——SendText 帧（0x11 0x10 0x10 0x00 + JSON）+ 350/352/351/152
    事件帧解析（LP 字段布局）+ FinishConnection 收尾；`seed-icl-2.0` 复刻音色
    资源，PCM 直出。
  - 共用 `backend/tts/ws_client.py`（stdlib-only asyncio WebSocket 客户端）。
- **RPC 增量**：`tts_begin_session` 携带 `provider_voice_id`（缺音色 →
  VOICE_ID_MISSING）；`tts_generate_stream` 支持 `request_id`；新增 `tts_cancel`。
- **测试**：新增 `tests/test_cloud_tts_adapters.py`（13 例，本地 mock WS 服务器），
  全量 75/75；Swift 构建通过；本地引擎冒烟无回归（213ms 首段）。
- **真实环境验证**：dashscope / 火山 V3 端点假凭证握手 → HTTP 401 →
  CREDENTIALS_INVALID（1.1s / 0.2s）；日志脱敏确认。
- **剩余边界**：VoiceProfile 云端音色 ID（P1 声音档案流程）接入前，云端引擎
  在 App 内仍被播放门控阻断；适配器可直接经 RPC 验证。

### P0-A 交付（v2.0.2，2026-08-02 已编码）

- **TTS 配置模块已实现**（PRD 三选一 + 设计稿 v1.2.0）：顶栏齿轮入口（警示点）、
  528×288 模态、三单选卡、凭证表单（密文遮蔽/显示/隐藏）、验证连接、关闭即保存、
  Esc 保存、点击遮罩不关闭。
- **Keychain 分层存储已实现**：凭证只进 Keychain（service=bundleID，account=
  provider/credential-kind）；UserDefaults 只存选中引擎 + 连接状态（schema v1）；
  日志全程脱敏（`mask_credential` 末四位 / `mask_error_message`）。
- **会话级引擎锁定已实现**：播放开始 `tts_begin_session`，上一节/下一节保持同会话
  引擎；播放中改设置只影响下一会话；错误态换引擎重试从当前节重建会话；云端引擎
  缺凭证/缺克隆音色/验证失败时播放前阻断并自动打开设置（不静默回退）。
- **后端 RPC 增量已实现**：`tts_list_engines` / `tts_set_credentials`（进程内注入）/
  `tts_validate_config`（阿里云 dashscope WS 握手、火山 V3 WS 握手，stdlib 零新
  依赖）/ `tts_begin_session` / `tts_end_session`；稳定错误码经 `error.data.error_code`
  返回。
- **测试**：Python 59/59（新增 28 例）；Swift 构建通过；RPC 实机冒烟、设置覆层冒烟
  （门控阻断 + 警示点 + 关闭即保存）、播放会话锁定冒烟（首段 213ms）通过。
- **仍待 P0-C**：阿里云/火山流式适配器（连接验证已完成，生成未接入）；云端引擎因
  缺克隆音色（P1 建档）当前一律阻断。

### 本轮文档交付（v2.0.1，未编码）

- **PRD 已更新**：TTS 固定为本地 Qwen3、阿里云百炼
  `qwen3-tts-vc-realtime-2026-01-15`（Qwen3-TTS-VC-Realtime）、火山引擎豆包
  语音 V3 三选一；配置模块支持 Key 配置、关闭即保存、会话内引擎锁定和不可用
  状态阻断。
- **PRD 已增加可拖动进度**：支持向前/向后拖动，松开后对齐最近完整句、取消
  旧生成与旧音频队列、按播放/暂停/完成/错误来源状态决定续播，并按来源标识 +
  内容指纹持久化位置。
- **技术架构更新为 v1.0.1**：`TECHNICAL_ARCHITECTURE.md`，包含当前/目标差距、
  三引擎适配层、Keychain 安全边界、设置模块、seek 状态机、RPC 增量、缓存键、
  测试门和实施顺序。
- **配置覆层 UI 修订为 v1.2.0**：
  `TTS_MODEL_SETTINGS_OVERLAY_v1.2.0_20260802-095728.png`，删除背景主页面，
  仅展示完整配置覆层本体；实际叠加时不改变 V9 的来源、进度、播放上下结构。
- **新增进度拖动 UI v1.0.0**：
  `READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png`，展示 `seeking` 状态、
  64% 定位预览、目标节/预计时间、11 px 拖点和蓝青聚焦环。
- **范围声明**：本轮没有修改 Swift、Python、Chrome 扩展、构建配置或测试代码；
  三模型设置入口、两家云端适配器和进度拖动仍未实现。

### 功能完成情况（对照 PRD）

- **本地朗读核心**：TXT/Markdown/原生文本 PDF 解析 → `ContentSnapshot`
  块流水线；流式切段（40–120 字）+ 3 段预取 + 安全时长上限；公开网页
  （WKWebView + Readability，拒绝本机/局域网）；克隆音色可换样本
  （WAV/FLAC/AIFF/M4A/AAC/MP3），不回落系统语音。
- **EPUB**：**[待实现]**。当前文件选择器、Swift 扩展名门控和 Python 白名单均
  不接受 `.epub`；目标范围与验收门见 `PLAN.md` v1.1.0 和技术架构 §7.1。
- **播放控制**：开始/暂停/恢复/上一节/下一节/重试/语速/音量/关闭/退出，
  顺序固定为 PRD 的“上一节 → 播放/暂停 → 关闭 → 下一节”（重试/退出在
  右侧）；“关闭”复位会话；退出清理后端（正常路径无残留，强杀由父进程
  监控兜底）。
- **后端**：JSON-RPC over Unix Socket；启动即线程化预热 TTS（不阻塞事件
  循环）；优雅关闭；`parse_file` 扩展名白名单（修复：.docx 不再被当 TXT）；
  父进程存活监控（修复：App 被强杀后端 7s 内自退）。
- **视觉链路（P1）**：`backend/vision/ollama_vision.py` 调用本地 Ollama
  `minicpm-v4.6:q8_0`（keep_alive 常驻、num_ctx 限长、小图 2x 放大、
  ≤512KB JPEG、中文强制+英文重试、失败降级“这张图片暂时无法读取”）；
  RPC `vision_status`/`describe_image`；App 图片块 2 块预取 + “让我来看看。
  {描述}”。实测图表/表格事实 100%（电池模式），暖 p95 6.3s（交流电复测）。
- **Chrome 扩展（P2）**：MV3（activeTab/scripting/contextMenus/
  nativeMessaging），工具栏/右键/快捷键 Alt+Shift+R|E；纯文本快照提取；
  stdlib-only native host（Schema+长度校验、原子落盘
  `~/.reader/incoming/snapshot.json`）；App 轮询自动朗读；启动时预置已有
  快照戳，只响应新快照（修复：不再每次启动重播旧 Chrome 内容）。
  实机已验证：扩展加载（ID `cbccdlmpcfngimpnhbifbldbgdoggdhg`）、选中文字
  朗读链路；“朗读当前页”与飞书页面待用户实机验收。
- **UI（V9 定稿 · City Pop × Tokyo Night）**：648×351 固定窗口、隐藏标题栏
  自绘顶栏；`Theme.swift` 设计系统（Tokyo Night 色板、玻璃拟态、复古颗粒、
  日落/霓虹渐变、`ReaderIconView` 矢量自绘图标、自绘滑块/进度条）；
  来源组（标题状态 + 等宽网页链接组/选择文档组）+ 常驻状态行 + 进度行
  （含 ETA“剩余 mm:ss”/完成“用时 mm:ss”）+ 播放簇 + 声音/调节双卡 +
  脚注；四状态（idle/播放/完成/错误）与错误 toast；播放/暂停主按钮为
  高亮蓝→青→近白霓虹渐变 + 双状态（三角/双竖线）各自 hover 提亮光晕。
  本次调试修复：① 霓虹/粉橙按钮渐变曾未填充（background 返回 .clear），
  已改为渐变填充；② 禁用态按钮 35% 透明度几乎不可见，霓虹提升至 55%；
  ③ 状态文案“段”→“节”、补 ETA/用时；④ 本地视觉模型逐项比对确认
  四状态主按钮（三角/双竖线/重试）与设计稿一致。
- **发布包**：`dist/Reader App.app` 约 660MB，内嵌 python-build-standalone
  运行时+依赖，可迁移（/tmp 副本冒烟通过）；可选 `BUNDLE_MODEL=1`。

### 性能与验收

- 交流电下实测：模型冷加载 1.1–1.7s；热首块 p50 193–247ms / p95 196–305ms
  （PRD ≤0.8s）；RTF 0.50–0.58（≥1.3x）；RSS 2.7GB；暂停 0ms/恢复 51ms；
  冒烟首段 253–571ms；迁移冷路径 3848ms（≤6s）。
- **注意：性能验收必须接通交流电源**。电池供电时 M4 Max GPU 被限功率，
  持续生成 RTF 从 ~0.5 退化到 ~1.1–1.3；已排除内存泄漏（mlx_active
  稳定 2.58GB）与 `mx.clear_cache()`。60 分钟耐久/30 分钟占空比测试待
  交流电下重跑（`benchmark_endurance.py` / `benchmark_duty_cycle.py`）。
- 盲评包已生成（`.build/blind-eval/`），待人工试听；字错率自动化工具
  `benchmark_wer.py` 已就绪（whisper-small 受噪声限制，正式以人工为准）。

### 测试与质量

- 当前自动化基线：114/114 Python 3.12 单测通过，`swift build` 通过（2026-08-02
  下午最新复跑，早于本次纯文档 EPUB 规划）；覆盖 TTS 配置/云端适配、云端音色、
  seek、进度 RPC、文件白名单与 UI 视觉契约。本次 EPUB 规划尚无实现或测试。
- 历史用例文档 `tests/TEST_CASES.md` + 可勾选清单
  `tests/TEST_CASES_checklist.csv`（65 条：41 PASS / 1 FAIL 已修复 /
  23 需人工）+ 问题记录 `tests/TEST_CASES_issues.md`（两条已修复：
  parse_file 白名单、孤儿后端）。
- 冒烟（播放/导航+关闭/网页提取/视觉）全部通过；真实窗口截图在
  `/Users/hna/Documents/本地TTS/Reader-App-设计稿/screenshots/swiftui-*.png`。

### 未完成 / 待办

- Chrome 实机验收：朗读当前页、快捷键、飞书登录文档（延迟 1s/1.5s 目标）。
- 交流电复测：视觉暖 p95≤5s、60 分钟耐久、占空比。
- **P1-A EPUB 提交与播放**：安全容器、OPF/spine/nav/NCX、XHTML 内容块、章节
  锚点、schema v3 续读、内嵌图片本地视觉、恶意夹具与 3 本真实书验收。
- **P0-A TTS 设置 ✅**：顶栏齿轮、三选一配置模态、关闭即保存、Keychain、连接
  验证、缺凭证/缺云端音色阻断、会话内引擎锁定已交付；仍需真实凭证人工验收。
- **P0-B 可拖动进度 ✅（v2.0.6 已编码）**：SunsetSeekBar 拖拽/键盘微调、松开
  对齐最近节边界、旧队列取消、播放/暂停/完成/错误态拖动语义、进度持久化与
  断点续读（详见 §0 P0-B 交付）。
- **P0-C 云端 TTS ✅**：阿里云百炼 Qwen3-TTS-VC-Realtime（`qwen3-tts-vc-realtime-2026-01-15`）
  和火山引擎豆包语音 V3 流式适配器已交付；真实 Key/Token、音色、限流与长文
  环境验收仍待人工授权，不得静默回退本地模型。
- 声音档案创建流程（30–60 分钟录音建档 UI）、**云端音色生成 ✅（v2.0.5
  已编码）**、macOS Vision OCR、1.7B 高品质本地模式、双主题（黄昏/深夜）。
- 剩余时间/用时已实现（ETA 基于生成节进度外推）；在真实播放位置和 seek 接入后
  需重新校准并完成长文验收。

---
## 1. 项目概述

- **项目名称**: Reader App — macOS 本地文档/网页克隆语音朗读器
- **目标平台**: macOS (MacBook Pro M4 Max 128GB)
- **核心功能**: 本地文档解析 + MLX TTS 语音合成 + 网页内容克隆朗读
- **完整 PRD**: `PLAN.md`（项目根目录）
- **目标技术架构**: `TECHNICAL_ARCHITECTURE.md` v1.3.0
- **TTS 配置覆层 UI**: `TTS_MODEL_SETTINGS_OVERLAY_v1.2.0_20260802-095728.png`
- **进度拖动 UI**: `READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png`
- **架构风格**: 双进程 (SwiftUI App + Python Backend)，JSON-RPC 2.0 over Unix Domain Socket
- **开发阶段**: 本地核心、视觉、Chrome 桥接、TTS 配置/云端适配和可拖动进度
  已有活跃工作树实现；EPUB 提交与播放为下一轮 P1-A，当前未编码

---

## 2. 环境配置

### 2.1 Python 环境

| 项目 | 值 |
|------|-----|
| Python 版本 | Python 3.12 (Homebrew) |
| Python 路径 | `/opt/homebrew/bin/python3.12` |
| 虚拟环境 | `/Users/hna/Developer/personal/reader-app/.venv` |
| 激活命令 | `source .venv/bin/activate` |

### 2.2 依赖列表 (精确版本)

| 包名 | 版本 |
|------|------|
| mlx | 0.32.0 |
| mlx-audio | 0.4.6 |
| numpy | 2.5.1 |
| pymupdf | 1.28.0 |
| soundfile | 0.14.0 |
| huggingface_hub | 1.26.0 |
| transformers | 5.12.1 |

### 2.3 系统要求

- macOS 15 Sequoia (或更高)
- Xcode 16+ (含 Swift 6 工具链)
- Metal 3 GPU (M4 Max 或等效)
- 至少 16GB 可用内存 (推荐 32GB+)
- 约 2GB 磁盘空间用于 MLX 模型

---

## 3. Git 仓库

| 项目 | 值 |
|------|-----|
| 仓库路径 | `/Users/hna/Developer/personal/reader-app/.git` |
| 分支 | `main` |
| 提交数 | 运行 `git rev-list --count HEAD` 获取 |
| 远程仓库 | 无 (本地仓库) |
| 最新提交 | 运行 `git log -1 --oneline` 获取 |

### .gitignore 内容

```
__pycache__/
*.pyc
.DS_Store
*.sock
*.bin
.reader/
.build/
.venv/
```

---

## 4. 早期文件清单（历史快照）

> 本节的文件数、行数和旧目录结构只用于追溯早期骨架，不代表当前仓库。
> 当前模块边界和目标布局见 `TECHNICAL_ARCHITECTURE.md` 第 18 节；实际文件始终
> 以 `rg --files` 和 Git 工作树为准。

### 4.1 Swift 文件 (8 files, 964 lines)

| 文件 | 行数 | 说明 |
|------|------|------|
| `main.swift` | 48 | SwiftUI App 入口 |
| `ContentBlock.swift` | 78 | 内容块数据模型 |
| `RPCMessages.swift` | 82 | JSON-RPC 消息编解码 |
| `PythonRPCClient.swift` | 164 | Python RPC 客户端 |
| `AudioBuffer.swift` | 77 | 音频缓冲区管理 |
| `PlaybackEngine.swift` | 137 | AVAudioEngine 播放引擎 |
| `SessionManager.swift` | 368 | 会话状态管理 |
| `Package.swift` | 10 | Swift Package Manager 配置 |

### 4.2 Python 文件 (16 files, 3362 lines)

| 文件 | 行数 | 说明 |
|------|------|------|
| `config.py` | 55 | 全局配置 |
| `server.py` | 574 | JSON-RPC 服务器主入口 |
| `resource_scheduler.py` | 431 | GPU 资源调度器 |
| `mlx_qwen3_tts.py` | 261 | MLX Qwen3-TTS 引擎封装 |
| `engine_base.py` | 76 | TTS 引擎抽象基类 |
| `registry.py` | 69 | 引擎注册表 |
| `txt_parser.py` | 98 | 纯文本解析器 |
| `markdown_parser.py` | 211 | Markdown 解析器 |
| `text_segmenter.py` | 191 | 文本分段器 |
| `pdf_parser.py` | 204 | PDF 解析器 (PyMuPDF) |
| `audio_analyzer.py` | 243 | 音频质量分析器 |
| `segment_selector.py` | 283 | 分段选择器 |
| `voice_cache.py` | 225 | 语音缓存管理 |
| `image_preprocessor.py` | 239 | 图像预处理器 |
| `gemma4_vision.py` | 15 | Gemma4 视觉模型 (骨架) |
| `benchmark_tts.py` | 170 | TTS 性能基准测试 |

### 4.3 其他文件 (6 files)

| 文件 | 说明 |
|------|------|
| `requirements.txt` | Python 依赖声明 |
| `Makefile` | 常用命令快捷方式 |
| `.gitignore` | Git 忽略规则 |
| `README.md` | 项目说明 |
| `HANDOFF.md` | 本交接文档 |
| `TECHNICAL_ARCHITECTURE.md` | 当前目标技术架构 v1.3.0 |
| `PLAN.md` | 最新 PRD |
| `TTS_MODEL_SETTINGS_OVERLAY_v1.2.0_20260802-095728.png` | TTS 配置覆层独立组件稿 |
| `READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png` | 朗读进度拖动 UI 稿 |

---

## 5. 架构

> **当前架构入口**：请先阅读 `TECHNICAL_ARCHITECTURE.md`。本节是初始双进程
> 骨架摘要，未包含三引擎配置、Keychain、`ReaderSession` 引擎锁定、句级索引、
> `seeking` 状态、generation token 和音频缓存键等最新目标设计。

### 5.1 进程模型

```
+---------------------------------------------------+
|                   SwiftUI App                      |
|  +-------------+  +--------------+  +------------+ |
|  | Session     |  | Playback     |  | Python RPC | |
|  | Manager     |  | Engine       |  | Client     | |
|  +-------------+  +--------------+  +------+-----+ |
+---------------------------------------------+------+
                                              | Unix Domain Socket
                                              | ~/.reader/backend.sock
+---------------------------------------------+------+
|                Python Backend               |      |
|  +------------+  +------------+  +---------+---+  |
|  | Parsers    |  | Segmenter  |  | JSON-RPC    |  |
|  | (TXT/MD/   |  |            |  | Server      |  |
|  |  PDF)      |  |            |  |             |  |
|  +------------+  +------------+  +------+------+  |
|  +--------------------------------------+------+  |
|  |           Resource Scheduler                |  |
|  +-------------------+-------------------------+  |
|  +-------------------+----+  +-------------------+ |
|  | MLX Qwen3-TTS Engine    |  | Voice Cache      | |
|  +-------------------------+  +-------------------+ |
+---------------------------------------------------+
```

### 5.2 IPC 协议

- **传输层**: Unix Domain Socket at `~/.reader/backend.sock`
- **协议**: JSON-RPC 2.0
- **消息帧**: 4-byte big-endian length prefix + JSON body
- **最大消息**: 10MB
- **编码**: UTF-8

### 5.3 早期 RPC 方法快照

当前后端还包含 `vision_status`、`describe_image` 和流式
`tts_generate_stream`/`tts_chunk` 等接口。目标 RPC 增量见技术架构第 11 节。

| 方法 | 方向 | 说明 |
|------|------|------|
| `status` | Swift to Python | 获取后端状态 |
| `parse_file` | Swift to Python | 解析文件内容 |
| `parse_content` | Swift to Python | 解析文本内容 |
| `segment_text` | Swift to Python | 文本分段 |
| `parse_pdf` | Swift to Python | PDF 解析 |
| `get_progress` | Swift to Python | 获取播放进度 |
| `save_progress` | Swift to Python | 保存播放进度 |
| `tts_status` | Swift to Python | TTS 引擎状态 |
| `tts_generate` | Swift to Python | 生成语音音频 |
| `tts_select_engine` | Swift to Python | 选择 TTS 引擎 |
| `shutdown` | Swift to Python | 关闭后端服务 |

### 5.4 状态机

```
idle --> preparing --> buffering --> playing <--> paused
                                       |
                                       v
                                   completed
                                       |
                                       v
                                     error
```

### 5.5 音频规格

| 参数 | 值 |
|------|-----|
| 格式 | PCM Int16 |
| 采样率 | 24000 Hz |
| 声道 | Mono |
| 播放引擎 | AVAudioEngine + AVAudioUnitVarispeed |
| 变速范围 | 0.5x - 2.0x |

### 5.6 TTS 引擎

- **引擎**: MLX Qwen3-TTS
- **库**: mlx-audio 0.4.6 `Model.generate()`
- **模型仓库**: `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16` (已修正)
- **量化**: bf16
- **帧率**: 12Hz
- **参数**: 0.6B

---

## 6. 早期验证记录（历史快照）

> 下列记录保留初始阶段证据。当前质量基线以第 0 节的 31/31 Python 单测、
> 冒烟、视觉与性能记录为准；接手后必须重新运行真实工作树测试，不能引用本节
> 代替当前验收。

### 6.1 Python 导入验证 (全部通过)

| 模块 | 状态 |
|------|------|
| `config` | PASS |
| `server` | PASS |
| `resource_scheduler` | PASS |
| `mlx_qwen3_tts` | PASS |
| `engine_base` | PASS |
| `registry` | PASS |
| `txt_parser` | PASS |
| `markdown_parser` | PASS |
| `text_segmenter` | PASS |
| `pdf_parser` | PASS |
| `audio_analyzer` | PASS |
| `segment_selector` | PASS |
| `voice_cache` | PASS |
| `image_preprocessor` | PASS |
| `gemma4_vision` | PASS |
| `benchmark_tts` | PASS |

### 6.2 JSON-RPC 端到端测试

| 方法 | 状态 |
|------|------|
| `status` | PASS |
| `parse_content` | PASS |
| `segment_text` | PASS |
| `tts_status` | PASS |
| **通过率** | **4/4 (100%)** |

### 6.3 Swift 语法检查

| 文件 | 状态 |
|------|------|
| `main.swift` | 0 errors |
| `ContentBlock.swift` | 0 errors |
| `RPCMessages.swift` | 0 errors |
| `PythonRPCClient.swift` | 0 errors |
| `AudioBuffer.swift` | 0 errors |
| `PlaybackEngine.swift` | 0 errors |
| `SessionManager.swift` | 0 errors |
| `Package.swift` | 0 errors |

### 6.4 解析器功能测试

| 测试项 | 结果 |
|--------|------|
| TXT 解析 | 2 blocks |
| MD 解析 | 3 blocks (heading + text + list) |
| Segmenter | 1 segment |
| PDF parser (import) | import OK |
| Resource scheduler (import) | import OK |
| Voice analyzer (import) | import OK |
| Image preprocessor (import) | import OK |

---

## 7. 早期未验证项（历史快照）

以下是 2026-08-01 初始交接时的阻塞记录；其中本地 TTS、视觉、Swift 构建和
Chrome 扩展此后均已有实现/验证进展，当前状态见第 0 节：

| 项目 | 阻塞原因 |
|------|----------|
| MLX TTS 实际语音生成 | sandbox 无 Metal 设备 |
| Vision Model (Gemma4) | 需 GPU + 模型下载 |
| Swift 完整构建 | sandbox-exec 拒绝 |
| Chrome Extension | 尚未构建 (Phase 4) |

---

## 8. 早期已知问题（历史快照）

### 8.1 已修复

- **[FIXED] 模型仓库 ID 错误**: 原配置使用了错误的模型路径，现已修正为 `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16`。修正位置: `config.py` 和 `mlx_qwen3_tts.py`。

### 8.2 需要用户操作

- **[REQUIRED] HuggingFace 登录**: 首次使用前必须运行:
  ```
  .venv/bin/huggingface-cli login
  ```
  否则模型下载将失败 (401 Unauthorized)。

### 8.3 开发注意事项

- **文件写入模式**: build 环境中的文件写入工具不可靠，推荐使用 `touch` + `write` 两步模式。
- **Python 语法兼容性**: 代码需兼容 Python 3.9 语法 (`Optional[X]` 而非 `X|None`, `from typing import List` 而非 `list[str]`)。
- **Socket 清理**: 如遇 "address already in use" 错误，手动删除 `~/.reader/backend.sock`。

---

## 9. 下一步（按最新 PRD 优先级）

具体模块、接口、状态机和验收门见 `TECHNICAL_ARCHITECTURE.md` 第 17–19 节。

### P0-A：TTS 配置与安全基础

- 定义稳定的三引擎 ID、`TTSEngineConfig` 和连接状态。
- 实现偏好 + macOS Keychain 分层存储及日志脱敏测试。
- 按配置覆层 UI v1.2.0 实现顶栏设置入口、三选一模态和关闭即保存。
- 播放开始时把引擎和音色写入 `ReaderSession`；会话中不得热切换。

### P0-B：可拖动朗读进度

- 建立句级索引和真实播放位置，接通来源 + 内容指纹进度持久化。
- 增加 `seeking`、generation token、旧队列原子清空和缓存复用。
- 覆盖播放中、暂停中、完成态、错误态、0%/100% 和键盘定位。

### P0-B 交付（v2.0.6，2026-08-02 已编码）

- `SunsetSeekBar` 可拖进度条：3px 轨道 / ≥16px 热区 / 拖点 7→11px + 蓝青聚焦环；
  拖拽中仅预览（百分比/节号/“定位到 · 第 X / N 节”），松开映射最近节边界。
- 定位事务：cancelActiveRun + playbackEngine.stop 清旧队列 → 从目标节重生成；
  播放中续播、暂停中保持暂停（后台生成）、完成/错误态自动续播、100% 完成态。
- 持久化接入主链路：save/get_progress RPC + 文档就绪异步恢复（≤1.5s 等待），
  断点续读；方向键微调。
- 修复：① cancelActiveRequest 未置 fd=-1 → Broken pipe；② 指纹 JSONEncoder
  哈希序跨进程随机 → `.sortedKeys`；③ restore 重复消费覆盖 seek 目标；④ 取消路径
  不再等待流式读取持有的 `ioLock`，先断开旧 socket 再清理会话。
- 测试：`test_progress_rpc.py` 6 项；seek 冒烟三态（播放/暂停/100%）+ 恢复
  链路通过；全量 114 项单测全绿；`swift build` 通过。

### P0-B 进度条交互修复（v2.0.7，2026-08-02 已编码）

用户实测反馈三处交互缺陷，均已修复：

- **热区错位（拖动/点击无效）**：gesture/onHover 原先挂在 GeometryReader
  内部 3px 轨道的 ZStack 上，中下部区域无响应；改为交互层整体上移到
  GeometryReader 外层完整 16px 热区（`.contentShape(Rectangle())`），渲染层
  `allowsHitTesting(false)`；拖动百分比改用 `@State barWidth`（DragGesture.Value
  无 size 属性）。
- **hover 无效果**：同因（hover 热区仅 3px）；外层热区后 hover 拖点放大 +
  聚焦环正常。
- **光圈消失**：可见性条件 `progress>0 || preview!=nil` 在 seek 提交后
  （progress 归零、preview 清空）导致光圈消失直到新节生成；改为
  `progress>0 || preview!=nil || dragging || hovering || focused`，定位后
  悬停/拖动光圈始终可见。
- **定位后回零闪烁**：commitSeek 后 progress 重置 0 显示回零；改为提交时
  立即显示目标节位置（`index/N`），新节生成后自然推进。

回归：seek 冒烟三态 + 恢复链路全过；全量 110 项单测全绿；`swift build` 通过；
bundle 已重新打包部署。

### P0-C：两家云端 TTS

- 实现阿里云百炼 `qwen3-tts-vc-realtime-2026-01-15`（Qwen-TTS Realtime 协议）
  流式适配器。
- 实现火山引擎豆包语音 V3 流式适配器。
- 验证 Key/Token、provider voice ID、断网、超时、取消和不静默回退。

### P1-A：EPUB 提交与播放

- 文件选择器、Swift 扩展名门控和 Python `parse_file` 白名单加入 `.epub`，
  但必须和安全容器解析器同批交付，禁止先让二进制内容落入 TXT 解析器。
- 实现 OPF/spine/nav/NCX 和 XHTML 内容块映射；扩展 RPC 为 `ParsedDocument`，
  生成稳定章节/句锚点并接入 seek、关闭与重启续读。
- 信息型内嵌图片按需解压并复用本地视觉；限制路径、条目、大小和压缩比。
- 新增 EPUB 2/3、无目录、相对资源、损坏、加密、固定版式、Zip Slip/ZIP bomb
  夹具；用 3 本真实书完成顺序、续读、拖动和长书性能验收。

### P1-B：声音档案、OCR 与真实耐久

- 完成 30–60 分钟声音档案质检/试听确认和云端克隆音色流程：
  `voice_enroll` RPC + `cloud_enroll.py` 管线 + 主界面“生成云端音色”按钮与
  Keychain 自动写入（设计见 TECHNICAL_ARCHITECTURE.md §11.3）。
- 接入 macOS Vision OCR，并与本地视觉描述组合。
- 接通交流电完成 60 分钟连续播放和前拖/后拖/暂停态拖动验收。

---

## 10. 快速参考命令

### 启动后端服务

```
cd /Users/hna/Developer/personal/reader-app
.venv/bin/python3 -m backend.server
```

### TTS 基准测试

```
cd /Users/hna/Developer/personal/reader-app
.venv/bin/python3 benchmark_tts.py --text "测试文本"
```

### Swift 构建 (仅终端)

```
cd /Users/hna/Developer/personal/reader-app
swift build
```

### 运行 Swift App

```
cd /Users/hna/Developer/personal/reader-app
swift run
```

### 虚拟环境管理

```
# 激活
source /Users/hna/Developer/personal/reader-app/.venv/bin/activate

# 安装依赖
pip install -r requirements.txt

# 验证安装
pip list | grep -E "mlx|numpy|pymupdf|soundfile|huggingface|transformers"
```

### 调试命令

```
# 测试 JSON-RPC 连接
.venv/bin/python3 -c "
import socket, json, struct
sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sock.connect('/Users/hna/.reader/backend.sock')
msg = json.dumps({'jsonrpc':'2.0','method':'status','id':1})
sock.sendall(struct.pack('>I', len(msg)) + msg.encode())
print(sock.recv(4096).decode())
"

# 查看进程
ps aux | grep -E "Swift|backend.server"

# 清理 socket
rm -f ~/.reader/backend.sock
```

---

## 附录 A：当前主要目录（2026-08-02）

```
reader-app/
  Sources/
    ReaderApp/
      main.swift
      DocumentSessionController.swift
      PlaybackCoordinator.swift
      SeekCoordinator.swift
      CloudVoiceCoordinator.swift
      ReaderView.swift
      Theme.swift
      Bridge/
      Engine/
      Models/
      Voice/
      Web/
  backend/
    server.py
    config.py
    resource_scheduler.py
    parser/
    tts/
    vision/
    voice_profile/
  chrome-extension/
  native-host/
  Tests/
  tests/
  Package.swift
  CHANGELOG.md
  README.md
  PLAN.md
  TECHNICAL_ARCHITECTURE.md
  READER_MAIN_V9_CLOUD_VOICE_UI_v1.0.0_20260802-124853.png
  TTS_MODEL_SETTINGS_OVERLAY_v1.2.0_20260802-095728.png
  READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png
  HANDOFF.md
```

## 附录 B: 版本履历

| 日期 | 提交 | 变更 |
|------|------|------|
| 2026-08-01 | `4c9b599` | 初始交接文档，Phase 1-3 完成 |
| 2026-08-01 | - | 修正模型仓库 ID 至正确路径 |
| 2026-08-01 | - | 导入验证全部通过 (16/16 modules) |
| 2026-08-01 | - | JSON-RPC e2e 测试 4/4 通过 |
| 2026-08-02 09:49:20 CST | `HANDOFF v2.0.0` | 对齐最新 PRD；新增技术架构 v1.0.0 与 TTS 配置 UI v1.0.0；明确本轮未编码及下一轮 P0 |
| 2026-08-02 09:58:52 CST | `HANDOFF v2.0.1` | 配置覆层 UI v1.2.0 改为独立组件；新增进度拖动 UI v1.0.0；技术架构更新为 v1.0.1 |
| 2026-08-02 16:00:37 CST | `HANDOFF v2.1.0` | 新增 EPUB 2/3 提交与播放规划、技术架构 v1.3.0、工程量与安全/验收边界；仅文档，未编码 |
| 2026-08-02 17:34:04 CST | `HANDOFF v2.2.0` | Swift 主链路拆为五个命名模块；删除两张配置中间稿；同步技术架构 v1.4.0 与 alpha.18 验证证据 |
