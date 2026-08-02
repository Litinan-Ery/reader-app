# Reader App 技术架构

> 文档版本：v1.4.0
> 更新时间：2026-08-02 17:34:04 CST（UTC+08:00）
> PRD 基线：`PLAN.md` v1.1.0
> 实现基线：Reader App `0.1.0-alpha.18` / Git `70bd7fd`
> 文档状态：目标架构；使用状态标记区分现有实现与待开发能力

## 1. 文档范围

本文将最新 PRD 转换为可实施、可验收的技术架构，覆盖 macOS App、Python
推理后端、Chrome 扩展、TXT/Markdown/PDF/EPUB 内容摄取、本地与云端 TTS、
视觉理解、播放与可拖动阅读进度、安全边界、持久化及测试策略。

状态标记：

- **[已实现]**：当前活跃运行链路已存在，并有代码或测试证据。
- **[部分实现]**：已有基础组件，但尚未接入当前主链路或未满足完整验收。
- **[待实现]**：本次 PRD 新增或仍未开发的目标能力。
- **[架构约束]**：实现时不可更改的产品或安全决策。

v1.4.0 将活跃 Swift 主链路从单文件拆为 `DocumentSessionController`、
`PlaybackCoordinator`、`SeekCoordinator`、`CloudVoiceCoordinator` 与 `ReaderView`，
并保持 V9 UI、TTS、拖动和云端音色行为不变。v1.3.0 新增的 EPUB 2/3 内容架构
仍是目标设计：当前后端扩展名白名单只接受 TXT/Markdown/PDF，任何 `.epub` 仍应
明确拒绝。实际交付状态以 `HANDOFF.md` 第 0 节为准。

关联交付物：

- [最新 PRD](./PLAN.md)
- [V9 主界面与云端音色终稿 v1.0.0](./READER_MAIN_V9_CLOUD_VOICE_UI_v1.0.0_20260802-124853.png)
- [TTS 模型配置覆层 UI v1.2.0](./TTS_MODEL_SETTINGS_OVERLAY_v1.2.0_20260802-095728.png)
- [朗读进度拖动 UI v1.0.0](./READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png)
- [项目交接文档](./HANDOFF.md)

## 2. 架构目标与不可变约束

1. **同一克隆音色**：正文、图片提示、描述和错误语音均使用用户授权的当前
   `VoiceProfile`；不得回退到系统语音或提供商预设音色。
2. **会话内引擎固定**：播放开始时将 TTS 引擎与音色锁入 `ReaderSession`；
   会话中不得静默切换引擎。
3. **快照不可变**：一次朗读只消费一个 `ContentSnapshot`。页面变化必须重新
   抓取并产生新指纹。
4. **边解析、边生成、边播放**：文本切段、图片预取和音频生成采用有界流水线，
   首段不等待全文音频生成。
5. **定位到完整句**：拖动只在松开时生效，目标必须对齐最近完整句；旧生成任务
   与旧音频队列必须在新位置播放前失效。
6. **本地优先与最小上传**：本地模式完全离线；云端 TTS 只上传当前规范化文本、
   必需的授权音色标识/素材，不上传完整文件、DOM、原图、Cookie 或视觉模型输入。
7. **凭证不出 Keychain**：完整 API Key/Token 只存 macOS Keychain，不进入偏好、
   RPC 参数、日志、遥测、错误信息或缓存键。
8. **失败显式可见**：不可用云端引擎阻止播放并引导配置；不得静默回退。

## 3. 当前实现与目标差距

| 能力 | 当前状态 | 目标状态 |
|---|---|---|
| SwiftUI 主界面与 V9 主题 | **[已实现]** 648×351、隐藏标题栏、四状态 UI、顶栏设置入口 | 保持 V9 结构；EPUB 不新增主界面层级 |
| 本地 TXT/MD/PDF | **[已实现]** Python 解析为有序内容块 | 保持现有接口与扩展名白名单 |
| 本地 EPUB 2/3 | **[待实现]** 文件选择器与后端白名单均不接受 `.epub` | 支持无 DRM 的标准流式 EPUB；按 spine 播放、章节续读、图片进入本地视觉 |
| 公开网页 | **[已实现]** WKWebView + Readability，限制本机/局域网地址 | 保持无持久 Cookie、不可变快照 |
| Chrome 登录页/选中文字 | **[已实现]** MV3 + Native Messaging + 原子快照 | 补齐真实页面验收与恶意输入回归 |
| 本地 Qwen3 TTS | **[已实现]** `mlx_qwen3_0.6b` 流式 PCM，已纳入会话锁定（`local.qwen3.0_6b`） | P0-C 云端适配器回归 |
| 阿里云百炼 | **[已实现]** `aliyun_qwen_tts_vc_realtime.py` 流式适配器 + 连接验证 | 真实凭证环境最小数据/断网/超时/限流验收 |
| 火山引擎豆包语音 | **[已实现]** `volcengine_doubao_voice.py` V3 单向流式适配器 + 连接验证 | 真实凭证环境验收（含 ICL 复刻音色） |
| TTS 配置模块 | **[已实现]** 顶栏齿轮 + 528×288 模态 + 三选一 + 关闭即保存 + Keychain + 验证连接 + 缺失阻断 | VoiceProfile 云端音色（P1）接入后的端到端播放 |
| 播放进度展示 | **[已实现]** 当前节进度、ETA 与 seek 预览 | 收敛到稳定 sentence/chapter anchor 驱动 |
| 进度持久化 | **[已实现]** 活跃 `DocumentSessionController` 已接入 fingerprint + segmentIndex RPC | EPUB 升级 schema v3，增加 chapterID/sentenceID |
| 进度拖动 | **[已实现]** 圆点专属热区、前后拖动、旧队列取消、暂停保持 | EPUB 复用同一交互并验证跨章节定位与缓存 |
| 本地视觉 | **[已实现]** Ollama `minicpm-v4.6:q8_0`，提前两块预取 | 增加 macOS Vision OCR，持续满足事实准确率目标 |
| 声音档案创建 | **[部分实现]** 可选择单个参考音频，后端已有分析/缓存组件 | 30–60 分钟素材质检、片段试听确认与云端音色 ID 管理 |

重要现状：当前 SwiftUI 活跃链路由 `DocumentSessionController` 驱动，视图、播放
运行态、seek 恢复态与云端音色流程已经拆入独立模块；`main.swift` 仅负责 App
启动。`Engine/SessionManager.swift` 是较早的兼容实现，不应被视为当前播放主链路。

## 4. 系统上下文

```mermaid
flowchart LR
    U["用户"] --> APP["Reader App · SwiftUI"]
    FILE["本地 TXT / MD / PDF / EPUB"] --> APP
    WEB["公开网页"] --> WK["隔离 WKWebView + Readability"] --> APP
    CHROME["Chrome 已授权标签页"] --> EXT["MV3 扩展"]
    EXT --> HOST["Native Messaging Host"] --> APP

    APP <-->|"长度前缀 JSON-RPC · Unix Socket"| PY["Python Backend"]
    PY --> PARSER["解析 / 切段"]
    PY --> LOCAL["MLX Qwen3 TTS"]
    PY --> VISION["本地 Ollama Vision"]
    PY --> ALI["阿里云百炼 TTS"]
    PY --> VOLC["火山引擎豆包 TTS"]

    APP --> AUDIO["AVAudioEngine"] --> U
    APP --> KEYCHAIN["macOS Keychain"]
    APP --> PREFS["App Preferences"]
    APP --> PROGRESS["阅读进度 / 音频缓存索引"]
```

信任边界：

- 文件系统、Keychain、MLX、Ollama 和 Unix Socket 位于本机边界。
- Chrome 页面、公开网页和两家云端 TTS 均属于外部边界。
- 扩展只传结构化净化快照；App 只向选中的云端 TTS 发送当前句级请求。
- Python 后端不得通过 RPC 请求完整凭证。Swift 侧应使用短生命周期的认证会话或
  进程内安全注入，且任何错误输出都经过脱敏。

## 5. 运行时与进程模型

### 5.1 SwiftUI App

职责：

- 窗口、来源选择、设置模态、播放状态与用户交互。
- 构造并锁定 `ContentSnapshot` 和 `ReaderSession`。
- 管理 `AVAudioEngine`、音频队列、语速、音量和可拖动进度。
- 管理 Keychain、非敏感偏好、进度持久化及缓存索引。
- 启停 Python 后端，消费 Chrome 原子快照，确保退出清理。

### 5.2 Python Backend

职责：

- TXT/Markdown/PDF 解析与语义切段。
- EPUB 容器校验、OPF/spine/nav/NCX 解析、XHTML 净化、章节锚点和内嵌资源解析。
- 统一 TTS 引擎注册、状态、验证和流式生成。
- 本地 MLX 模型预热和资源调度。
- 本地视觉描述、图片预处理和声音素材分析。
- 通过 `tts_chunk` 通知返回 PCM，不控制 App 的 UI 状态。

### 5.3 Chrome Bridge

Chrome 扩展用 `activeTab`、`scripting`、`nativeMessaging` 在用户主动触发时提取
结构化内容。Native Host 完成 Schema/长度校验后原子写入
`~/.reader/incoming/snapshot.json`，App 只消费比启动水位更新的快照。

### 5.4 生命周期

1. App 启动后拉起 Python 后端，后端绑定权限为 `0600` 的
   `~/.reader/backend.sock`。
2. 本地模型可后台预热，但不得阻塞解析、设置或状态查询。
3. “关闭”只取消当前 `ReaderSession`、清空播放队列和快照，进程继续运行。
4. “退出”取消生成、关闭播放、请求后端优雅退出；父进程死亡监控负责强杀兜底。

## 6. 核心领域模型

| 类型 | 关键字段 | 所有者 | 状态 |
|---|---|---|---|
| `SourceDescriptor` | `localFile/publicURL/chromeTab/selection`、来源标识 | Swift | **[已实现]** 类型；来源实例字段需统一 |
| `ContentSnapshot` | 标题、URL、语言、SHA-256 指纹、时间、内容块 | Swift | **[已实现]** |
| `ContentBlock` | heading/text/list/table/image/chart | Swift/Python | **[已实现]** |
| `ParsedDocument` | format、metadata、chapters、blocks | Swift/Python | **[待实现]**；替代只返回 blocks 的窄接口 |
| `EpubMetadata` | title、creator、language、identifier、version、layout、spineCount | Python→Swift | **[待实现]** |
| `ChapterAnchor` | chapterID、title、spineIndex、blockRange | Swift/Python | **[待实现]** |
| `VoiceProfile` | 授权、参考片段、本地缓存、各提供商音色 ID | Swift | **[部分实现]** |
| `TTSEngineConfig` | 引擎、provider、model、Keychain 引用、连接状态 | Swift | **[已实现]** `TTSEngineConfig.swift` + `TTSSettingsStore.swift` + `KeychainCredentialStore.swift` |
| `ReaderSession` | snapshot、voice、锁定引擎、速度、状态、位置 | Swift | **[部分实现]** 引擎锁定已接入活跃链路（runID 会话）；统一协调器待 P0-B |
| `SentenceAnchor` | 句 ID、块/节索引、字符范围、估计时长 | Swift | **[待实现]** |
| `SeekTarget` | 百分比、目标句、来源状态、拖动时间 | Swift | **[待实现]** |
| `AudioCacheKey` | 指纹、句 ID、引擎、音色、速度、格式版本 | Swift/Python | **[待实现]** |

### 6.1 身份与缓存键

- 内容身份：`sourceIdentity + contentFingerprint + parserSchemaVersion`。
- 句身份：`contentFingerprint + normalizedSentenceHash + ordinal`。
- EPUB 章节身份：优先使用 OPF package identifier + 规范化 manifest href + spineIndex；
  缺失或重复时以容器指纹派生，不直接依赖可变目录标题。
- 音频缓存键：`sentenceIdentity + engineID + modelID + voiceRevision + speed + sampleRate + schemaVersion`。
- 缓存键不得包含 Key、Token、录音路径中的私人目录结构或正文原文。

## 7. 内容摄取与索引流水线

```mermaid
flowchart LR
    S["来源"] --> N["权限与格式校验"]
    N --> P["解析为 ContentBlock"]
    P --> F["生成不可变指纹"]
    F --> I["句边界 / 节索引"]
    I --> Q["有界生成队列"]
    Q --> T["TTS 流式块"]
    T --> A["音频队列"]
    A --> O["播放与位置回写"]
    I --> VP["提前 2 个图片块分析"]
    VP --> Q
```

解析规则：

- TXT、Markdown、原生文本 PDF 和标准流式 EPUB 在 Python 侧变为标准 `ContentBlock`。
- 公开网页在隔离 WKWebView 内渲染，再经 Readability 与块级规则净化。
- Chrome 页面只接收净化后的结构化快照，不接收可执行 HTML。
- 表格先转换为听觉结构；图片/图表进入本地视觉，装饰元素跳过。
- 文本目标切段为约 40–120 汉字，但定位索引必须保留更细的完整句边界。

### 7.1 EPUB 摄取流水线

```mermaid
flowchart LR
    E[".epub 文件"] --> Z["ZIP 安全闸门"]
    Z --> C["container.xml → OPF"]
    C --> M["metadata / manifest / spine"]
    M --> N["nav.xhtml / NCX 章节标题"]
    M --> X["按 spine 读取 XHTML"]
    X --> S["净化 + 结构块映射"]
    S --> B["ParsedDocument + ChapterAnchor"]
    M --> R["按需内嵌资源解析"]
    R --> V["内容寻址缓存 → 本地视觉"]
```

1. **容器校验**：文件扩展名与 ZIP magic 同时通过；校验首个未压缩 `mimetype`
   为 `application/epub+zip`，规范化每个 entry 路径，拒绝绝对路径、`..`、空路径、
   重复冲突路径和逃逸。v1 默认上限：归档 1 GiB、20,000 个 entry、总解压 2 GiB、
   单 XHTML 16 MiB、单图片 64 MiB、单 entry 压缩比 200×；集中配置且测试覆盖边界值。
2. **包文档**：读取 `META-INF/container.xml` 定位 OPF rootfile；使用禁用外部实体的
   XML 解析，只接受容器内部 manifest 资源。解析 Dublin Core 元数据、rendition
   layout、manifest、spine 与 `linear` 属性。
3. **阅读顺序**：OPF spine 是正文唯一顺序源；EPUB 3 `nav.xhtml`、EPUB 2 NCX
   只补充标题与层级。缺 nav/NCX 但 spine 有效时仍可播放；不得按文件名排序。
   `linear="no"` 默认不进入主朗读序列，避免封面、注释和备用渲染内容重复播放。
4. **内容净化**：按 spine 流式读取 XHTML；丢弃 script/style/noscript、隐藏节点、
   重复目录与纯导航，映射 heading/text/list/table/image。blockquote 合并为文本，
   pagebreak 仅作锚点，不作为可朗读内容。
5. **结构先行**：一次 `parse_file` 事务完成容器校验、全量 spine 正文块与章节锚点，
   再发布不可变 `ContentSnapshot`；图片像素按需延迟读取。索引完成后立即启动首批
   TTS，不等待图片分析或全书音频生成，避免后台追加块改变已发布顺序与 ID。
   `server.py` 必须通过 `asyncio.to_thread` 执行容器解析，不能阻塞 TTS/状态 RPC。
6. **图片资源**：解析相对 href/fragment，限制媒体类型和大小，仅将信息型图片按需
   解压到 `~/.reader/cache/epub/<fingerprint>/resources/`；文件名使用内容哈希，
   采用临时文件 + rename，关闭会话不立即删除共享缓存，LRU 清理负责回收。
7. **不支持边界**：若加密覆盖 spine XHTML、`rendition:layout=pre-paginated`、
   OPF/spine 缺失或正文为空，返回稳定错误码，不尝试 DRM 绕过、OCR 整页或 TXT 回退。

## 8. TTS 引擎架构

### 8.1 统一接口

Python `TTSEngineBase` 继续作为统一边界，但契约需从“本地引擎抽象”扩展为：

- `initialize()`：建立运行环境，不强制加载未选中的云端引擎。
- `validate_connection()`：仅执行鉴权与最小连接检查，不发送正文或参考录音。
- `capabilities()`：流式、克隆音色、采样率、模型和连接状态。
- `generate_stream(request)`：输入句级文本、会话锁定配置和音色引用，输出统一 PCM。
- `cancel(request_id)`：允许定位、关闭、退出时显式取消。
- `shutdown()`：释放模型或网络连接。

统一流输出保持 `pcm_s16le / 24 kHz / mono`。若提供商原生格式不同，适配器在
Python 侧重采样与归一化后再发送，Swift 播放层不承担提供商差异。

### 8.2 三个单选引擎

| 引擎 ID（建议） | 模型/接口 | 凭证 | 实现状态 |
|---|---|---|---|
| `local.qwen3.0_6b` | `Qwen3-TTS-12Hz-0.6B-Base` MLX | 无 | **[已实现]**，已纳入统一目录与会话锁定 |
| `aliyun.qwen_tts_vc_realtime` | `qwen3-tts-vc-realtime-2026-01-15`，华北 2（北京） | DashScope API Key（Keychain + 进程内注入） | **[已实现]** 流式适配器（Qwen-TTS Realtime 协议）+ 连接验证 |
| `volcengine.doubao_voice_v3` | 豆包语音合成大模型 V3 流式接口（`X-Api-Resource-Id`：合成 `seed-tts-2.0` / 复刻 `seed-icl-2.0`；合成 `model` 字段 `seed-tts-2.0-standard`，可回退 1.0 系列） | App ID + Access Token（Keychain + 进程内注入） | **[已实现]** 流式适配器（seed-icl-2.0 复刻资源）+ 连接验证 |

**[架构约束]** 任意时刻配置层必须且只能选中一个引擎；首次启动默认本地 Qwen3。
云端选项可被保存为选中但不可用，真正开始播放时必须校验 `connectionStatus` 和
对应 `VoiceProfile.providerVoiceID`，失败则停在 UI，不能回退。

### 8.3 注册与选择

`TTSEngineRegistry` 目标行为：

- 列出三个稳定 ID 及能力，不通过“已成功初始化”隐式决定默认引擎。
- 本地引擎按需/预热初始化；云端适配器按当前选择延迟建立连接。
- `ReaderSession` 保存引擎配置快照；注册表接收的是会话配置而非全局可变选择。
- 设置修改只影响下一会话。错误态更换模型并重试时，结束旧会话，从当前完整句
  创建锁定新引擎的新会话。

## 9. TTS 模型配置模块

设计基线：
[TTS_MODEL_SETTINGS_OVERLAY_v1.2.0_20260802-095728.png](./TTS_MODEL_SETTINGS_OVERLAY_v1.2.0_20260802-095728.png)，
生成时间 2026-08-02 09:57:28 CST，画布 1542×1020。v1.2.0 是独立组件稿，
仅展示配置覆层本体，不包含主页面、标题栏、设置齿轮、遮罩后的底层控件或外部标注。
覆层实际叠加到 App 时，底层主界面仍严格保持 V9 的“整行来源面板 → 进度行 →
播放控制 → 声音/调节双卡 → 脚注”上下结构。

![TTS 模型配置覆层 UI v1.2.0](./TTS_MODEL_SETTINGS_OVERLAY_v1.2.0_20260802-095728.png)

### 9.1 UI 结构

- 交付图采用“阿里云百炼 · 待验证”选中态，以直接展示遮蔽 Key、显示/隐藏和
  验证入口；选择火山引擎后，同一区域切换为 App ID + Access Token，不改变布局。
- 主窗口顶栏右侧增加 22×22 px 自绘齿轮，位于“本地服务在线”之前。
- 点击后在主窗口内显示 528×288 px 居中模态；背景 45% 深色遮罩。
- 左栏为三个等高 radio 卡，右栏根据选择显示模型信息、凭证和连接状态。
- 右上“关闭”与 Esc 都执行一次性保存并关闭；点击遮罩不关闭。
- 不提供“保存/取消”按钮，底部常驻“关闭后自动保存”。
- 缺凭证、缺云端音色或验证失败时，设置齿轮显示粉色警示点。

### 9.2 UI 状态模型

```text
closed
  -> open.clean
  -> open.dirty
  -> open.validating
  -> open.valid | open.invalid
  -> close.persisting
  -> closed
```

`open.dirty` 表示表单已变更，云端状态立即降为“待验证”。关闭不强制联网验证；
选择和输入仍保存，但不可用状态会在播放前阻断。

### 9.3 持久化分层

| 数据 | 存储 | 说明 |
|---|---|---|
| 选中引擎 ID、模型 ID、端点常量 | `UserDefaults`/应用偏好 | 非敏感、可迁移、带 schema 版本 |
| DashScope API Key | macOS Keychain | 安全输入，仅显示遮蔽值与末四位 |
| 火山 App ID、Access Token | macOS Keychain | Token 必须遮蔽；App ID 仍按凭证处理 |
| 连接状态、验证时间 | 应用偏好 | 不保存服务端响应正文或凭证 |
| 提供商克隆音色 ID | `VoiceProfile` 安全元数据 | 与授权档案和 provider 绑定 |

建议 Keychain service 固定为应用 Bundle ID，account 采用
`provider/credential-kind`，应用偏好只保存不可逆的 Keychain 引用标识。

## 10. 播放、定位与进度架构

### 10.1 状态机

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> preparing: 选择来源并播放
    preparing --> buffering: 快照和句索引可用
    buffering --> playing: 首块就绪
    playing --> paused: 暂停
    paused --> playing: 恢复
    playing --> completed: 播放完毕
    preparing --> error
    buffering --> error
    playing --> error

    buffering --> seeking: 拖动
    playing --> seeking: 拖动
    paused --> seeking: 拖动
    completed --> seeking: 拖到 0–99%
    error --> seeking: 拖到 0–99%
    seeking --> buffering: 松开并定位完整句
    seeking --> completed: 松开到 100%
    buffering --> paused: 来源状态为 paused 且目标已准备
    idle --> idle: 关闭
    preparing --> idle: 关闭
    buffering --> idle: 关闭
    playing --> idle: 关闭
    paused --> idle: 关闭
    seeking --> idle: 关闭
    completed --> idle: 关闭
    error --> idle: 关闭
```

### 10.2 进度语义

现有 `progress = (已进入生成的节数 / 总节数)` 不能作为可拖动播放位置。目标实现
采用双进度：

- `playbackProgress`：最后确认已播放完整句对应的全局位置，用于持久化。
- `bufferProgress`：已生成/已缓存的范围，只用于诊断和缓冲提示。
- `previewProgress`：拖动中的临时百分比，不触发生成、不写持久化。

UI 默认显示 `playbackProgress`；拖动时显示 `previewProgress`、目标节号和时间。

交互设计基线：
[READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png](./READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png)，
生成时间 2026-08-02 09:55:04 CST，画布 1704×923。

![朗读进度拖动 UI v1.0.0](./READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png)

设计稿展示播放中拖至 64% 的 `seeking` 状态：轨道视觉高度保持 3 px，拖点扩大
并增加蓝青聚焦环；锚点浮层实时显示百分比、目标节和预计时间；状态行改为
“定位到 · 第 62 / 96 节”，右侧显示“64% · 定位预览”。松开前不改变底层播放
结构，也不在界面上增加新的永久控件。

### 10.3 松开后的定位事务

```mermaid
sequenceDiagram
    participant U as 用户
    participant UI as Progress UI
    participant S as SeekCoordinator
    participant G as GenerationCoordinator
    participant A as PlaybackEngine
    participant C as AudioCache
    participant P as ProgressStore

    U->>UI: 拖动指针
    UI->>UI: 仅更新百分比/节号/时间预览
    U->>UI: 松开
    UI->>S: commit(percent, originState)
    S->>S: 映射最近完整句 + 新 generationToken
    par 取消旧工作
        S->>G: cancel(oldToken)
        S->>A: stopAndFlush(oldToken)
    end
    S->>P: 原子保存目标句位置
    S->>C: 查询完整 AudioCacheKey
    alt 缓存命中
        C-->>S: PCM / chunks
        S->>A: enqueue(newToken)
    else 缓存未命中
        S->>G: 从目标句生成(newToken)
        G-->>A: 流式 PCM(newToken)
    end
    alt 原状态为 paused
        S->>A: 保持暂停
    else 目标为 100%
        S->>UI: completed
    else 可播放
        S->>A: play
        S->>UI: playing
    end
```

### 10.4 一致性规则

- 拖动中只做 O(log n) 句索引查找；不取消、不生成、不写盘。
- 松开生成单调递增 `generationToken`。所有 RPC chunk、缓存结果和播放回调均携带
  或闭包捕获 token；非当前 token 的结果一律丢弃。
- `PlaybackEngine` 增加原子 `stopAndFlush(token)`，先阻止继续入队，再停止
  `AVAudioPlayerNode` 并清空 pending buffer 计数。
- 取消旧 Unix Socket 请求只是释放资源的手段，正确性由 token 隔离保证，不能依赖
  网络取消一定及时完成。
- 目标句位置在松开后立即原子持久化。首次音频失败时仍停在目标句，并显示可重试错误。
- 0% 对齐首句；100% 直接进入完成态；内容索引不可用时控件禁用。
- 左右方向键按上一句/下一句移动；交互热区 ≥16 px，视觉轨道仍为 3 px。

## 11. RPC 契约

### 11.1 当前协议

- Unix Domain Socket：`~/.reader/backend.sock`，文件权限 `0600`。
- JSON-RPC 2.0；4-byte big-endian 长度前缀；单消息上限 16 MiB。
- `tts_generate_stream` 用 `tts_chunk` notification 返回 Base64 PCM，再返回总结响应。
- 当前方法包括解析、切段、进度读写、TTS 状态/生成/选择、视觉状态/描述、状态与关闭。

### 11.2 目标增量

P0-A/P0-C 已落地：`tts_list_engines`、`tts_validate_config`、`tts_begin_session`（含
`provider_voice_id`，P0-C）、`tts_end_session`、`tts_cancel`（P0-C）已实现；
`tts_set_credentials` 为进程内凭证注入（短生命周期认证上下文，不落盘、不记录
完整凭证）。`tts_generate_stream` 已支持 `session_id` + `request_id`；
`sentence_id` 随 P0-B（句级定位）落地。

| 方法 | 用途 | 是否含敏感字段 |
|---|---|---|
| `tts_list_engines` | 返回稳定 ID、能力、模型和本地可用性 | 否 |
| `tts_validate_config` | 使用 Swift 建立的短生命周期认证上下文做最小检查 | 不传完整凭证 |
| `tts_begin_session` | 锁定引擎、模型、音色版本、速度和快照指纹 | 不含正文与凭证 |
| `tts_generate_stream` | 增加 `session_id/request_id/sentence_id` | 仅当前规范化句文本 |
| `tts_cancel` | 显式取消 request/session | 否 |
| `tts_end_session` | 释放会话资源 | 否 |
| `voice_enroll` | 上传本地素材创建云端克隆音色，返回 `voice_id`（见 §11.3） | 本地素材路径；响应 `voice_id` 脱敏 |

`parse_file` 对 EPUB 仍复用现有方法名，响应向后兼容扩展为：

```json
{
  "format": "epub",
  "document": {
    "metadata": {"title": "...", "creator": "...", "language": "zh-CN"},
    "chapters": [{"chapter_id": "...", "title": "...", "spine_index": 0}]
  },
  "blocks": []
}
```

Swift 新增 `ParsedDocument` 解码入口；旧 TXT/Markdown/PDF 可以暂时返回空 metadata，
但所有格式最终收敛到同一结构。EPUB 解析错误使用稳定业务码：
`EPUB_CONTAINER_INVALID`、`EPUB_ENCRYPTED`、`EPUB_FIXED_LAYOUT_UNSUPPORTED`、
`EPUB_RESOURCE_LIMIT_EXCEEDED`、`EPUB_EMPTY_CONTENT`。

进度定位由 Swift 侧协调，不新增后端 `seek(percent)`。后端只识别句级请求和取消，
避免 Python 拥有第二套播放状态机。

错误需使用稳定业务码（已实现并返回在 `error.data.error_code`）：

- `ENGINE_NOT_CONFIGURED`
- `CREDENTIALS_MISSING`
- `CREDENTIALS_INVALID`
- `VOICE_ID_MISSING`
- `ENGINE_UNAVAILABLE`
- `REQUEST_CANCELLED`
- `AUDIO_FORMAT_UNSUPPORTED`
- `ENROLL_AUDIO_INVALID`（仅 `voice_enroll`：素材格式/时长/质量不合规）

返回消息必须脱敏且不含正文；详细调试信息只记录请求 ID、引擎 ID、阶段、耗时和错误码。

### 11.3 云端音色生成（`voice_enroll`）

目标：把主界面已选声音素材（3–120 秒参考片段）一键转为阿里云百炼云端克隆音色 ID，
自动写入 Swift 侧 `VoiceProfile`（Keychain，回显末四位），消除手动复制粘贴。

**官方接口**（千问 AI 平台 / 阿里云百炼，声音复刻 Qwen-TTS 系列）：

```text
POST https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization
Authorization: Bearer <DashScope API Key>
{
  "model": "qwen-voice-enrollment",
  "input": {
    "action": "create",
    "target_model": "qwen3-tts-vc-realtime-2026-01-15",  // 必须与合成模型一致
    "preferred_name": "readerapp",
    "audio": { "data": "data:audio/wav;base64,<...>" }
  }
}
→ 200: {"output": {"voice": "<voice_id>", "target_model": "..."}}
```

**音频要求**：WAV(16bit)/MP3/M4A；推荐 10–20 秒、最长 60 秒；≤10MB；≥16kHz；
至少 5 秒连续清晰朗读（无 BGM/噪音/他人声）。

**后端管线**（`backend/voice_profile/cloud_enroll.py`，新增；stdlib-only 风格，
与 `ws_client.py` 一致，使用 `urllib.request`）：

1. 凭证检查：`credential_store` 内存中的 aliyun `api_key`（Swift 已注入，不落盘）。
2. 读取：`soundfile` → float32 单声道。
3. 质量闸门：复用 `audio_analyzer.analyze_recording`（静音比/噪声/削波），
   不合格在本地拦截，不消耗云端额度。
4. 时长适配：≤20 秒且达标直接用；>20 秒复用 `segment_selector.select_reference_segments`
   （8–15 秒窗口）取最优段；硬上限 60 秒。
5. 归一化：numpy 线性重采样至 24kHz → 16bit PCM WAV 临时文件（`~/.reader/tmp/`，
   用完即删）→ 体积 ≤10MB 校验。
6. 上传：base64 → data URI → POST `customization`；401/403 → `CREDENTIALS_INVALID`，
   其他 4xx 音频拒绝 → `ENROLL_AUDIO_INVALID`，网络/5xx → `ENGINE_UNAVAILABLE`。
7. 返回 `voice_id`（日志一律 `mask_credential` 脱敏）。

**Swift 侧**：主界面声音样本区新增“生成云端音色”按钮（不放进 TTS 设置模块——
PRD 约束设置模块不自动上传录音）。前置条件：已选素材 ∧ 选中阿里云引擎 ∧
API Key 已配置，不满足禁用并 tooltip 说明。状态机 `idle → enrolling → done/failed`；
成功后 `VoiceProfile.setCloudVoiceID(provider: "aliyun", id:)` 写入 Keychain，
“缺云端音色”标记、播放门与下一次朗读自动联动。失败保留设置弹窗手动输入框作为
fallback（百炼控制台创建的音色仍可手填）。

**边界**：>60 秒素材必须切段；重复点击会创建多个音色（官方长期有效、可查列表）；
v1 不实现音色列表/删除（后续可加 `voice_list` / `voice_delete`）。

## 12. 音频队列、缓存与持久化

### 12.1 音频队列

- 输出规格固定 PCM Int16、24 kHz、mono；Swift 转 Float32 进入 AVAudioEngine。
- 保持约 15 秒音频缓冲、最多预生成后续 3 个文本节。
- 队列项至少携带 `sessionID/generationToken/sentenceID/durationMs`。
- 播放完成回调只推进相同会话与 token 的位置。

### 12.2 音频缓存

- 缓存以完整 `AudioCacheKey` 命中，任一引擎、模型、音色版本、语速、采样率或
  文本指纹变化均视为未命中。
- 元数据与音频文件分离；采用临时文件 + rename 原子提交。
- 设置可配置总容量/时效；删除声音档案时同步失效其缓存。
- 云端响应不得缓存鉴权头、请求体或服务端诊断正文。

### 12.3 阅读进度

进度记录建议结构：

```json
{
  "schemaVersion": 3,
  "sourceIdentity": "...",
  "contentFingerprint": "sha256...",
  "sentenceID": "...",
  "chapterID": "...",
  "spineIndex": 4,
  "segmentIndex": 12,
  "percent": 0.327,
  "updatedAt": "ISO-8601"
}
```

写入采用原子替换，按 `sourceIdentity + contentFingerprint` 读取。新网页快照指纹不同，
不得继承旧位置。点击“关闭”按 PRD 清除当前内容的位置，使下次从头开始。
EPUB 记录额外保存 `chapterID/spineIndex/sentenceID`；恢复时先匹配内容指纹和 parser
schema，再匹配章节与句锚点。任何不一致都从书籍起点开始，不进行模糊跨版本迁移。

## 13. 视觉理解架构

**[已实现]** Python 通过本地 Ollama 调用 `minicpm-v4.6:q8_0`，图片预处理包含
尺寸控制、≤512 KB JPEG、弱图放大和上下文限制；App 提前分析后续两个图片块。

目标补充：

- macOS Vision OCR 先提取确定性文字，再将 OCR、alt 和局部上下文交给视觉模型。
- 模型只输出描述文本和置信/警告信息，不生成播放指令。
- 描述进入与正文相同的 `ReaderSession` TTS 引擎和音色。
- 超时或受保护图片失败时使用固定降级文本继续；不得把原图上传到云端 TTS。

## 14. 安全与隐私

| 风险 | 控制 |
|---|---|
| 网页携带脚本或恶意结构 | DOMPurify、结构化 Schema、长度/类型限制，不传可执行 HTML |
| SSRF / 本地网络访问 | 公开链接拒绝 loopback、私网、保留地址及非 HTTP(S) scheme |
| Chrome 过度权限 | 仅用户主动触发的 `activeTab`；不导出 Cookie |
| Socket 被其他用户访问 | `0600`、固定本地路径、消息长度上限、Schema 校验 |
| 凭证泄露 | Keychain、短生命周期认证、日志/错误脱敏、禁止写入 RPC 与缓存键 |
| 未授权声音上传 | `VoiceProfile.authorizationConfirmed` 前禁止创建本地或云端音色 |
| 云端数据过量 | 仅当前句和必要音色引用；不上传完整文档、DOM、图片或视觉输入 |
| 旧任务越界播放 | 会话 ID + generation token；旧回调和 chunk 必须丢弃 |
| EPUB 路径逃逸 / ZIP bomb | entry 路径规范化、禁止落盘逃逸、条目/大小/压缩比上限、按需流式读取 |
| EPUB 主动内容 / 外部实体 | 丢弃脚本与远程资源、禁用 XML 外部实体，只读取 manifest 内允许媒体类型 |
| DRM / 固定版式误处理 | 检测加密 spine 和 rendition layout，显式阻止，不回退 OCR 或二进制文本 |

日志允许：时间、组件、请求 ID、引擎 ID、状态、耗时、字数/音频时长和错误码。
日志禁止：凭证、正文、图片描述、录音内容、Cookie、完整 URL 查询参数和用户目录。

## 15. 并发与资源调度

- Swift 使用单一 `ReaderSessionCoordinator` 作为状态写入者，UI 更新回主线程。
- 解析、网络、TTS 与视觉工作在有界后台任务中运行；取消以 token 传播。
- MLX TTS 和本地视觉共享 GPU 时由现有 `ResourceScheduler` 做优先级仲裁：当前
  句 TTS > 即将播放图片 > 远端预取。
- 图片预取窗口为 2，文本预生成窗口为 3；不得无限排队。
- EPUB 解析最多 1 个容器任务 + 2 个 XHTML 解析任务；单条目读取前检查声明与实际
  解压大小，后台索引不得挤占当前句 TTS 和即将播放图片的优先级。
- 云端 TTS 不占 MLX GPU，但仍受会话有界队列和请求取消约束。
- App 退出等待有界清理；超过 1 秒目标时终止子进程，不保留孤儿任务。

## 16. 性能与可观测性目标

| 指标 | 目标 |
|---|---|
| 本地暖首段 p95 | ≤0.8 s |
| 本地冷启动 | ≤6 s |
| Chrome 选中文字首段 p95 | ≤1 s |
| Chrome 当前页首段 p95 | ≤1.5 s |
| 公开链接首段 p95 | ≤2.5 s |
| EPUB 全书结构索引 p95（≤100MB/200 spine） | ≤5 s |
| EPUB 解析新增峰值内存 | ≤512 MB |
| 连续生成速度 | ≥播放速度 1.3× |
| 暂停 / 恢复 | ≤100 ms / ≤250 ms |
| 拖动预览更新 | ≤50 ms |
| 松开持久化 + 旧队列取消 | ≤100 ms |
| 缓存命中后出声 | ≤250 ms |
| 退出并清理 | ≤1 s |
| 稳态 / 峰值内存 | ≤24 GB / ≤36 GB |

每个会话记录：来源类型、快照指纹短前缀、锁定引擎、首音频耗时、缓存命中率、
缓冲下溢、seek 次数/取消耗时、视觉耗时、完成/错误码。禁止记录受保护内容。

## 17. 测试策略与验收门

### 17.1 单元测试

- `TTSEngineConfig` 三选一、不完整状态、默认值和 schema 迁移。
- Keychain 新增/读取/替换/删除、遮蔽展示和日志脱敏。
- 句索引、百分比映射、0%/100%、中英文标点和空块。
- seek 状态转换：播放、暂停、完成、错误四类来源状态。
- generation token 隔离和旧 chunk/回调丢弃。
- `AudioCacheKey` 全字段变化导致失效。
- 来源 + 指纹进度读写与新快照不继承。
- EPUB 2 NCX、EPUB 3 nav、无目录 fallback、spine linear/non-linear、namespace 与相对 href。
- EPUB 路径规范化、恶意 `../`、重复 entry、加密 spine、固定版式、损坏 OPF、空正文、
  单条目/总解压/压缩比上限。
- XHTML heading/paragraph/list/table/image 映射、脚本/样式/隐藏节点过滤、目录去重。

### 17.2 集成测试

- 三引擎 adapter contract 使用本地 mock server 验证流、超时、取消、鉴权失败。
- 设置关闭即保存、重启恢复、Esc 保存和遮罩不关闭。
- 缺凭证/缺云端音色阻断播放且不触发本地引擎。
- 前拖、后拖、暂停态拖动后从目标完整句继续且旧音频不再播放。
- 缓存命中 ≤250 ms；未命中遵守当前引擎首段指标。
- 长度前缀、恶意 JSON、超大消息和 Native Messaging 分片。
- `parse_file(.epub)` 元数据/章节/块契约；一次事务生成稳定全书顺序与不可变快照；
  图片资源安全落入内容寻址缓存并进入本地视觉，关闭/重开无临时文件泄漏。

### 17.3 真实验收

- 648×351 主窗口中配置模态无裁切/横向滚动，三个单选态和四种连接状态齐全。
- VoiceOver 名称、Tab 顺序、Esc、方向键 seek、聚焦环和密文显示/隐藏。
- 飞书登录页、公开长文、SPA、选中文字、20+ 图片、懒加载/跨域/断网/超时。
- 至少 3 本真实 EPUB：EPUB 2、EPUB 3、20+ 图片长书；验证目录与 spine 顺序、
  重启续读、拖动 seek、关闭从头、图片描述和损坏/加密/固定版式提示。
- 接通交流电完成 60 分钟连续播放；至少前拖、后拖、暂停态拖动各一次。
- 验收日志证明：位置不丢失、旧队列不串音、会话内引擎不切换、退出无孤儿进程。

## 18. 目标模块边界与建议文件布局

当前 Swift 活跃模块与 EPUB 目标扩展布局如下；标注“待新增”的文件尚不存在：

```text
Sources/ReaderApp/
  main.swift
  DocumentSessionController.swift
  PlaybackCoordinator.swift
  SeekCoordinator.swift
  CloudVoiceCoordinator.swift
  ReaderView.swift
  Theme.swift
  Settings/
    TTSSettingsView.swift
    TTSSettingsViewModel.swift
    TTSSettingsStore.swift
    KeychainCredentialStore.swift
  Models/
    ParsedDocument.swift      # 待新增
    EpubMetadata.swift        # 待新增
    ChapterAnchor.swift       # 待新增
    TTSEngineConfig.swift
    ReaderSession.swift       # 待新增
    SentenceAnchor.swift      # 待新增
  Engine/
    PlaybackEngine.swift
    AudioBuffer.swift
    SessionManager.swift       # 旧兼容实现，非活跃状态源
  Bridge/
    PythonRPCClient.swift
backend/
  parser/
    epub_parser.py            # 待新增
    epub_xhtml.py             # 待新增
    epub_security.py          # 待新增
  tts/
    engine_base.py
    registry.py
    mlx_qwen3_tts.py
    aliyun_qwen_tts_vc_realtime.py
    volcengine_doubao_voice.py
  voice_profile/
    audio_analyzer.py
    segment_selector.py
    voice_cache.py
    cloud_enroll.py        # 声音素材 → 云端 Voice ID（voice_enroll 管线）
```

主链路拆分已完成：`DocumentSessionController` 是唯一可观察会话状态源，三个
Coordinator 分别封装播放运行态、seek 恢复态与云端音色副作用。后续 EPUB 改造
先建立新领域模型与测试，再接入此单一状态源；同时评估移除旧 `SessionManager`
兼容职责，避免恢复为两套并行会话状态。

## 19. 实施顺序

### P0-A：配置与安全基础

1. 定义 `TTSEngineConfig`、连接状态和稳定引擎 ID。
2. 实现 Keychain/偏好分层存储与脱敏测试。
3. 按设计稿实现顶栏入口、三选一模态和关闭即保存。
4. 在播放开始处锁定引擎；先接通现有本地 Qwen3，不改变当前音频质量路径。

### P0-B：进度拖动

1. 建立句级索引、真实播放位置和进度持久化。
2. 实现 SeekCoordinator、generation token 和播放队列原子清空。
3. 实现拖动预览、完整句对齐、各状态恢复规则与键盘操作。
4. 加入音频缓存键与命中路径，完成前拖/后拖/暂停态拖动回归。

### P0-C：云端引擎

1. 扩展 engine contract 和 RPC 会话/取消接口。
2. 实现阿里云与火山适配器及本地 mock contract test。
3. 接入连接验证和 provider voice ID 阻断。
4. 在真实凭证环境完成最小数据、断网、超时、限流与取消验收。

### P1-A：EPUB 提交与播放

1. Swift 文件选择器加入 `UTType.epub`，同步主链路扩展名门控、状态文案和错误映射。
2. 实现 `epub_security.py` 与 `epub_parser.py`：容器限额、container/OPF、spine、
   nav/NCX 和固定版式/加密正文拒绝；不得依赖 ZIP 文件顺序。
3. 实现 XHTML 内容块映射、`ParsedDocument/EpubMetadata/ChapterAnchor` RPC 解码，
   接入现有切段、TTS、seek、关闭和 schema v3 断点续读。
4. 接入内嵌图片按需缓存与本地视觉，完成恶意夹具、3 本真实书、大书性能和发布包验收。

工程量：完整 v1 **7–10 人日**；文本优先 MVP **3.5–5 人日**。MVP 不包含内嵌
图片视觉，不能标记为完整 EPUB 验收通过。详细拆分见 `PLAN.md`「EPUB 改造工程量评估」。

### P1-B：声音档案与耐久

1. 完成长录音质检/片段确认 UI，生成本地声音缓存及可选云端音色。
2. 实现云端音色生成流程：`voice_enroll` RPC + `cloud_enroll.py` 管线
   （质量闸门 → 8–15 秒切段 → 24kHz 16bit WAV → data URI → customization 接口），
   与 Swift 侧“生成云端音色”按钮及 Keychain 自动写入。
3. 接入 macOS Vision OCR，并与本地视觉描述组合。
4. 交流电下完成 60 分钟不丢位置耐久验收。

## 20. 架构决策记录

| 决策 | 结论 | 理由 |
|---|---|---|
| 播放状态所有权 | Swift 单一所有 | AVAudioEngine 和交互在 App，避免双状态机 |
| seek 是否由 Python 接管 | 否 | Python 只生成句级音频，定位与恢复规则留在 Swift |
| 云端失败是否回退 | 否 | 保持用户选择、音色和隐私预期可解释 |
| 设置何时影响播放 | 下一个新会话 | 防止同一队列混用引擎/音色/缓存 |
| 凭证存储 | Keychain | 避免明文偏好、日志和 RPC 泄露 |
| 缓存复用粒度 | 完整句 + 全配置指纹 | 支持前后 seek，避免错误复用 |
| 拖动时是否发起 TTS | 否，只在松开提交 | 降低抖动、费用和竞态 |
| 旧请求取消正确性 | token 隔离优先 | 网络/模型取消可能延迟，旧结果仍不能播放 |
| EPUB 阅读顺序 | OPF spine 唯一权威 | nav/NCX 和文件名只提供标题，不能改变出版方顺序 |
| EPUB 解析位置 | Python 后端 | 复用现有解析/RPC/打包链路，Swift 只持有结构化结果与播放状态 |
| EPUB 解析依赖 | v1 使用 `zipfile` + `ElementTree` + `HTMLParser` | 避免引入 Calibre/EbookLib 和新的二进制打包依赖；遇到不规范 XHTML 显式报错并用真实夹具驱动兼容 |
| EPUB 是否整包解压 | 否，按需读取与内容寻址缓存 | 降低 Zip Slip、磁盘残留和大书峰值资源风险 |
| EPUB 定位标准 | v1 使用 chapterID + sentenceID，不实现完整 CFI | 与现有句级 seek 兼容，避免为了渲染定位引入过大范围 |
| EPUB 不支持项 | DRM、固定版式、Media Overlays 显式拒绝 | 不绕过保护，不承担排版/内置音轨播放器职责 |

---

本架构随 `PLAN.md` 变更维护。任何实现若改变三选一、会话内引擎固定、完整句定位、
Keychain 凭证边界或不静默回退原则，必须先更新 PRD 与本文件版本。
