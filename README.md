# Reader App

> 让长文从“看”变成“听”。

[![Status](https://img.shields.io/badge/status-0.1.0--alpha.18-e0af68)](./CHANGELOG.md)
![macOS](https://img.shields.io/badge/macOS-14%2B-000000?logo=apple&logoColor=white)
![Apple Silicon](https://img.shields.io/badge/Apple%20Silicon-MLX-7aa2f7)
![Swift](https://img.shields.io/badge/Swift-5.9-f05138?logo=swift&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white)

Reader App 是一款面向 macOS 的本地优先长文克隆语音朗读器。它把 TXT、Markdown、
原生文本 PDF、公开网页，以及由 Chrome 扩展主动发送的网页内容，转换为可以暂停、
续读和定位的语音。默认链路在 Apple Silicon 上运行本地 MLX Qwen3-TTS，并使用你
提供且有权使用的参考音频驱动朗读音色。

它不只是“粘贴文字再播放”：Reader App 会先锁定内容快照，再让解析、语音生成、
图片理解和音频播放组成一条有界流水线。你可以在首段生成后立即开始收听，不必等待
整篇文档处理完成。

> [!IMPORTANT]
> 当前版本是 `0.1.0-alpha.18` 开发者预览，尚无 GitHub Release，需要从源码构建。
> 本地核心链路已经可运行；EPUB、完整声音建档、扫描 PDF OCR、部分真实云端/网页
> 场景和正式 60 分钟耐久验收仍在开发或验证中。

## 产品预览

![Reader App V9 主界面设计终稿](./READER_MAIN_V9_CLOUD_VOICE_UI_v1.0.0_20260802-124853.png)

<p align="center"><sub>V9 主界面设计终稿。当前 SwiftUI 实现已按这一视觉系统完成验收；图片不是运行截图。</sub></p>

## 核心体验

- **文档和网页都能听**：支持 TXT、Markdown、原生文本 PDF 与公开网页；Chrome
  扩展可发送当前页或选中文字。
- **声音由你决定**：选择一段有权使用的参考音频，本地 Qwen3-TTS 会用同一音色朗读
  正文、图片提示和图片描述，不回退到 macOS 系统语音。
- **边生成边播放**：文本按 40–120 个汉字左右切分，默认预生成后续 3 节，并维持
  约 15 秒音频缓冲。
- **位置可控**：支持暂停、恢复、上一节、下一节、语速、音量、重试、关闭，以及从
  进度拖点向前或向后定位；松开后取消旧队列，并按当前朗读节恢复。
- **图片也进入朗读流**：信息型图片和图表可交给本地 Ollama MiniCPM 模型生成中文
  描述，再由当前会话的同一音色读出。
- **本地优先，云端可选**：本地模型准备完成后，文档解析、TTS 和视觉推理可以留在
  设备内；云端 TTS 只有在你明确选择并配置后才会启用。
- **原生 macOS 界面**：SwiftUI + City Pop × Tokyo Night 设计系统，紧凑单窗覆盖
  空闲、播放、完成和错误状态。

## 当前功能状态

这里的“已实现”以当前代码、自动化测试和实机记录为准，不等同于 PRD 中的目标范围。

| 能力 | 状态 | 当前边界 |
|---|---|---|
| TXT / Markdown / 原生文本 PDF | ✅ 已实现 | 扫描 PDF 暂无 OCR；DOCX、PPT 不支持 |
| 公开网页 | ✅ 已实现 | WKWebView + Readability；拒绝本机、局域网和非 HTTP(S) 地址 |
| Chrome 选中文字 | ✅ 已实现并实测 | 使用 `activeTab` + Native Messaging |
| Chrome 当前页 / 快捷键 / 飞书登录页 | 🧪 已编码，待扩展实测 | 仍需更多真实页面与时延验收 |
| 本地 Qwen3-TTS | ✅ 已实现 | 默认 `Qwen3-TTS-12Hz-0.6B-Base`，面向 Apple Silicon |
| 阿里云 Qwen3-TTS-VC-Realtime | 🧪 已接入 | 设置、Voice ID 与音色生成链路已编码；真实凭证、限流和长文仍待人工验收 |
| 火山引擎豆包语音 V3 | 🧪 实验性后端 | 流式适配器和连接验证已实现；用户侧克隆音色配置链路尚未闭合 |
| 可拖动进度与断点续读 | ✅ 已实现 | 当前按朗读节索引定位；稳定句级锚点仍在演进 |
| 本地图片描述 | ✅ 已实现 | MiniCPM 本地描述已接入；Vision OCR 与复杂图表正式验收未完成 |
| 单参考音频 | ✅ 已实现 | 支持选择本地音频；30–60 分钟完整声音档案 UI 尚未完成 |
| EPUB 2 / 3 | 🗓️ 规划中 | 当前文件选择器和后端均明确拒绝 `.epub` |
| 60 分钟不丢位置耐久 | 🗓️ 待验收 | 现有短时冒烟不能替代正式长时报告 |

## 播放、定位与断点续读

Reader App 将一次阅读锁定为不可变内容快照。拖动过程中只更新百分比和目标节预览，
不会反复生成语音；松开后才会取消旧生成任务、清空旧音频队列、保存新位置，并从
目标朗读节重新开始。暂停状态下拖动会保持暂停。

![Reader App 进度拖动交互设计终稿](./READING_PROGRESS_SEEK_UI_v1.0.0_20260802-095504.png)

<p align="center"><sub>进度拖动交互设计终稿；当前实现采用朗读节索引，稳定句级锚点仍在路线图中。</sub></p>

## 隐私与可信边界

“本地优先”在这个项目中是一组明确约束：

- 本地模式不会把文档、网页快照、图片或参考音频上传到 TTS 服务；模型首次下载和
  公开网页读取本身仍需要网络。
- 只有在你主动选择云端 TTS 或生成云端音色时，应用才会向对应服务发送完成该操作
  所需的当前文本、音色标识或经处理的授权音频片段。
- API Key、Access Token 和云端音色标识只存 macOS Keychain；日志与错误信息经过
  脱敏处理。
- 播放开始后会话锁定 TTS 引擎。设置修改只影响下一次会话，失败不会静默切换引擎。
- Chrome 扩展只在用户主动操作后获得当前标签页的临时权限，只传结构化文本快照，
  不传可执行 HTML 或 Cookie。
- 项目不绕过付费墙、验证码、DRM 或网站权限。请只使用你有权访问的内容和声音素材。

## 技术架构

```mermaid
flowchart LR
    FILE["TXT / Markdown / 文本 PDF"] --> APP["SwiftUI Reader App"]
    WEB["公开网页"] --> WK["隔离 WKWebView + Readability"] --> APP
    CHROME["Chrome 已授权标签页"] --> EXT["MV3 扩展 + Native Host"] --> APP

    APP <-->|"Unix Socket · JSON-RPC 2.0"| PY["Python 3.12 Backend"]
    PY --> PARSER["解析与语义切段"]
    PY --> LOCAL["MLX Qwen3-TTS"]
    PY --> VISION["Ollama MiniCPM Vision"]
    PY --> CLOUD["可选云端 TTS 适配器"]

    APP --> AUDIO["AVAudioEngine"] --> USER["连续收听"]
    APP --> KEYCHAIN["macOS Keychain"]
    APP --> PROGRESS["内容指纹与阅读进度"]
```

- **SwiftUI 前端**：窗口、内容来源、播放状态、设置、Keychain、进度与
  `AVAudioEngine`。
- **Python 后端**：文档解析、文本切段、本地 MLX TTS、云端适配器、视觉理解与资源
  调度。
- **本地 IPC**：长度前缀 JSON-RPC 2.0，通过权限为 `0600` 的 Unix Socket 通信。
- **Chrome Bridge**：Manifest V3 扩展经 Native Messaging 交付经过校验的结构化快照。

更完整的现状、目标架构与安全边界见[技术架构文档](./TECHNICAL_ARCHITECTURE.md)。

## 系统要求

- Apple Silicon Mac；当前主要在 M4 Max 上开发和验证，其他芯片尚未完成同等级验收。
- macOS 14 或更高版本；验证环境为 macOS 15。
- Xcode 16+，包含 Swift 工具链。
- Python 3.12。
- 建议 16GB 以上内存；本地 0.6B TTS 实测进程 RSS 约 2.7GB。
- 首次使用需要下载 Python 依赖和本地模型；模型准备完成后可离线运行本地朗读链路。

## 快速开始

当前没有预构建 Release。开发者可从源码启动：

```bash
git clone https://github.com/Litinan-Ery/reader-app.git
cd reader-app

python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt

swift run
```

App 启动后：

1. 在“声音样本”区域选择一段你有权使用的参考音频。
2. 选择 TXT、Markdown 或原生文本 PDF，或粘贴公开网页链接。
3. 保持默认本地 Qwen3，点击播放。

本地模型默认使用 `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16`，首次加载时会从
Hugging Face 自动下载。图片描述是可选能力，需要本机另行运行 Ollama 与
`minicpm-v4.6:q8_0`。

### 构建 `.app`

```bash
./scripts/build_app.sh
```

产物位于 `dist/Reader App.app`。默认构建会内嵌 arm64 Python 运行时和依赖；如需同时
打包本地 TTS 模型缓存：

```bash
BUNDLE_MODEL=1 ./scripts/build_app.sh
```

不内嵌模型的当前自包含包约 661MB。构建脚本执行 ad-hoc 签名，适合本地开发与验证，
不是 notarized 公共发行包。

## Chrome 扩展

扩展支持工具栏“朗读当前页”、右键“朗读选中文字”和快捷键入口。安装步骤见
[Chrome 扩展说明](./extension/README.md)。

当前已实测选中文字链路；当前页、快捷键和飞书等登录页面仍需更多真实环境验收。

## 测试与性能

`0.1.0-alpha.18` 当前验证快照：

| 项目 | 结果 | 范围 |
|---|---:|---|
| Python 自动化 | 118 passed | 解析、TTS 配置、云端 mock、音色生成、seek、进度 RPC、Chrome Native Host、视觉等 |
| Swift Debug 构建 | 通过 | 当前 `origin/main` 源码 |
| 自包含 App | 661MB，严格签名校验通过 | 内嵌 Python runtime 与依赖，不含模型 |
| V9 交互验收 | 100 / 100 PASS | 真实 Keychain 授权用例按要求跳过；见[报告](./tests/INTERACTION_TEST_REPORT_20260802.md) |

M4 Max、交流电下的本地 Qwen3 基准记录：模型冷加载约 1.1–1.7 秒，热首块 p95
约 196–305 毫秒，典型 RTF 约 0.50–0.58。它们是参考机数据，不代表所有 Apple
Silicon 设备，也不替代尚未完成的 60 分钟连续播放验收。

运行当前自动化检查：

```bash
.venv/bin/python3 -m pytest -q
swift build
```

## 路线图

- 安全支持无 DRM、可重排的 EPUB 2 / 3，按 OPF spine 顺序朗读并保存章节位置。
- 完成 30–60 分钟声音素材质检、候选片段试听确认与声音档案管理。
- 为火山引擎补齐用户侧 Voice ID 配置与端到端播放链路。
- 接入 macOS Vision OCR，改善扫描 PDF、表格和图表中的确定性文字提取。
- 完成 Chrome 当前页、快捷键、飞书登录文档和两家云端 TTS 的真实环境验收。
- 在交流电下完成正式 60 分钟连续播放、前后拖动和暂停态拖动的不丢位置验收。
- 评估 1.7B 高品质本地模式与更多主题。

详细需求与版本边界见[产品实施规格](./PLAN.md)。

## 项目文档

- [产品实施规格 / PRD](./PLAN.md)：目标用户、交互、范围与验收门。
- [技术架构](./TECHNICAL_ARCHITECTURE.md)：当前/目标差距、进程模型、状态机与安全边界。
- [完整交接](./HANDOFF.md)：当前实现基线、验证记录、已知限制与接手方式。
- [Changelog](./CHANGELOG.md)：Alpha 版本演进。
- [云端 TTS 与进度测试用例](./TEST_CASES_CLOUD_API_AND_SEEK.md)。

## 许可证与第三方组件

仓库目前尚未添加项目级 `LICENSE`。公开可见的源代码不自动授予复制、修改或分发
许可；在许可证补充前请勿将本项目视为已采用开源许可证。

网页正文提取使用 Mozilla Readability，第三方许可与声明见
[Resources/Web/LICENSE.md](./Resources/Web/LICENSE.md) 与
[Resources/Web/NOTICE.md](./Resources/Web/NOTICE.md)。
