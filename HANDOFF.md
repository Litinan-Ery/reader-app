# Reader App — 完整交接文档

> 生成时间：2026-08-01
> Git 状态：使用 `git status --short --branch` 获取当前分支和工作树状态

## 0. 2026-08-02 当前实际状态（以此节优先）

本文件其余章节记录早期骨架阶段，部分结论已过时。当前基线为
0.1.0-alpha.11（含未提交的 UI 修复，见 git status），功能与验证进展如下。

### 功能完成情况（对照 PRD）

- **本地朗读核心**：TXT/Markdown/原生文本 PDF 解析 → `ContentSnapshot`
  块流水线；流式切段（40–120 字）+ 3 段预取 + 安全时长上限；公开网页
  （WKWebView + Readability，拒绝本机/局域网）；克隆音色可换样本
  （WAV/FLAC/AIFF/M4A/AAC/MP3），不回落系统语音。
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

- 30/30 Python 单测通过；用例文档 `tests/TEST_CASES.md` + 可勾选清单
  `tests/TEST_CASES_checklist.csv`（65 条：41 PASS / 1 FAIL 已修复 /
  23 需人工）+ 问题记录 `tests/TEST_CASES_issues.md`（两条已修复：
  parse_file 白名单、孤儿后端）。
- 冒烟（播放/导航+关闭/网页提取/视觉）全部通过；真实窗口截图在
  `/Users/hna/Documents/本地TTS/Reader-App-设计稿/screenshots/swiftui-*.png`。

### 未完成 / 待办

- Chrome 实机验收：朗读当前页、快捷键、飞书登录文档（延迟 1s/1.5s 目标）。
- 交流电复测：视觉暖 p95≤5s、60 分钟耐久、占空比。
- 声音档案创建流程（30–60 分钟录音建档 UI）、macOS Vision OCR、
  Fish Audio 云端 TTS + Keychain、1.7B 高品质模式、双主题（黄昏/深夜）、
  剩余时间/用时已实现（ETA 基于进度外推，长文精度待验证）。

---
## 1. 项目概述

- **项目名称**: Reader App — macOS 本地文档/网页克隆语音朗读器
- **目标平台**: macOS (MacBook Pro M4 Max 128GB)
- **核心功能**: 本地文档解析 + MLX TTS 语音合成 + 网页内容克隆朗读
- **完整 PRD**: `/Users/hna/Downloads/PLAN.md`
- **架构风格**: 双进程 (SwiftUI App + Python Backend)，JSON-RPC 2.0 over Unix Domain Socket
- **开发阶段**: Phase 1-3 核心框架已完成，Phase 4-6 待开发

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

## 4. 文件清单 (30 files, 4326 lines)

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
| `ARCHITECTURE.md` | 架构设计文档 |

---

## 5. 架构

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

### 5.3 RPC 方法 (11 个)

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

## 6. 已验证项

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

## 7. 未验证项 (需要本地 GPU)

以下项目因 sandbox 环境无 Metal GPU 支持而无法验证：

| 项目 | 阻塞原因 |
|------|----------|
| MLX TTS 实际语音生成 | sandbox 无 Metal 设备 |
| Vision Model (Gemma4) | 需 GPU + 模型下载 |
| Swift 完整构建 | sandbox-exec 拒绝 |
| Chrome Extension | 尚未构建 (Phase 4) |

---

## 8. 已知问题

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

## 9. 下一步 (按优先级)

### 优先级 1: HuggingFace 认证 + TTS 基准测试

```
# Step 1: 登录 HuggingFace
.venv/bin/huggingface-cli login

# Step 2: 运行基准测试 (首次会自动下载模型 ~1.2GB)
.venv/bin/python3 benchmark_tts.py --text "你好世界，这是一个测试。"
```

### 优先级 2: Phase 4 - Chrome 扩展

- 实现网页内容捕获与克隆
- 与 Python 后端通过 WebSocket 通信
- 支持选中文本朗读

### 优先级 3: Phase 5 - Fish Audio 云端引擎

- 集成 Fish Audio API 作为可选 TTS 引擎
- 实现 `engine_base.py` 的 Fish Audio 子类
- 注册到 `registry.py`

### 优先级 4: Phase 6 - 视觉模型

- 完善 `gemma4_vision.py` 实现
- 图片内容识别与朗读
- OCR 集成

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

## 附录 A: 项目目录结构

```
reader-app/
  Sources/
    Reader/
      main.swift
      ContentBlock.swift
      RPCMessages.swift
      PythonRPCClient.swift
      AudioBuffer.swift
      PlaybackEngine.swift
      SessionManager.swift
  backend/
    __init__.py
    server.py
    config.py
    resource_scheduler.py
    mlx_qwen3_tts.py
    engine_base.py
    registry.py
    parsers/
      __init__.py
      txt_parser.py
      markdown_parser.py
      text_segmenter.py
      pdf_parser.py
    audio/
      __init__.py
      audio_analyzer.py
      segment_selector.py
      voice_cache.py
    vision/
      __init__.py
      image_preprocessor.py
  Package.swift
  requirements.txt
  Makefile
  benchmark_tts.py
  gemma4_vision.py
  README.md
  ARCHITECTURE.md
  HANDOFF.md
```

## 附录 B: 版本履历

| 日期 | 提交 | 变更 |
|------|------|------|
| 2026-08-01 | `4c9b599` | 初始交接文档，Phase 1-3 完成 |
| 2026-08-01 | - | 修正模型仓库 ID 至正确路径 |
| 2026-08-01 | - | 导入验证全部通过 (16/16 modules) |
| 2026-08-01 | - | JSON-RPC e2e 测试 4/4 通过 |
