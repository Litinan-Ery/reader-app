# Reader App V9 — 100 条交互验收报告

- 执行时间：2026-08-02 13:13–14:09 CST
- 结果：**100 / 100 PASS**
- 人工 Keychain 用例：按用户要求不执行；未触发授权/解锁，不写入、不修改、不输出真实凭据。
- 自动回归：Python `unittest` **110 / 110 PASS**（3.314s）；Swift Debug/Release 构建通过；发布包 661MB；`codesign --verify --deep --strict` 通过。
- 本地实机：首段音频 239–248ms；暂停 7–8ms；恢复 4–10ms；多节上一节/下一节/关闭复位通过；播放中 seek、暂停中 seek、100% 完成态及持久化恢复通过。
- 非失败噪声：测试进程退出后，`test_ollama_vision` 自建 HTTPServer 的测试夹具会输出一条 `unclosed socket` ResourceWarning；110 项结果仍为 `OK`，产品 App/后端退出后无残留进程。本轮未为消除测试噪声改写既有测试。

## 证据索引

- `AUT-110`：最终 Python 110 项逐项 verbose 执行，全部 `ok`。
- `LOCAL-SEEK`：最终多节本地 seek smoke；日志含 `playing-seek moved=true`、`paused-seek keepPaused=true`、`end-state completed=true`。
- `LOCAL-NAV`：多节 Markdown 实机导航；日志含 `previous segment`、`next segment`、`close reset OK`。
- `UI-AX`：通过真实签名 App 的 macOS 可访问性树逐项点击、切换、关闭、重启和调整进度。
- `UI-VIS`：真实窗口截图与 V9 HTML、TTS 覆层、进度拖动和云端音色按钮稿逐项比对。
- `BUILD`：Debug/Release 构建、打包、可执行文件和签名验证。
- `SRC`：对 PRD 对应状态机、会话锁、16px 热区、3px 轨道、7→11px 拖点、脱敏和凭据重注入路径的代码核验。

## 逐项结果

| ID | 结果 | 实际证据 |
|---|---|---|
| TC-001 | PASS | 冷启动实测 3061ms；修复后复跑 3271ms，均 < 6s（UI-AX） |
| TC-002 | PASS | CoreGraphics 窗口 bounds = 648×351；Retina 内容图 1296×702（UI-VIS） |
| TC-003 | PASS | 顶栏/来源/播放/底卡保持上下结构，未改 V9 主结构（UI-VIS） |
| TC-004 | PASS | 修复过亮系统材质后，深色 Tokyo Night 面板与 V9 HTML 匹配（UI-VIS） |
| TC-005 | PASS | 顶栏左侧显示 READER（UI-AX/UI-VIS） |
| TC-006 | PASS | 三色窗口灯位置、大小、颜色与 HTML 一致（UI-VIS） |
| TC-007 | PASS | 22×22 齿轮可点击，AX 名称“TTS 模型设置”（UI-AX） |
| TC-008 | PASS | 空闲态文件、网页、声音样本、语速音量区域完整（UI-VIS） |
| TC-009 | PASS | 进度、状态、控制簇、底栏均在 648×351 内（UI-VIS） |
| TC-010 | PASS | 上一节/开始/关闭/下一节/重试/退出均有中文 AX 名称（UI-AX） |
| TC-011 | PASS | “选择文档…”打开原生 NSOpenPanel，取消后返回主窗口（UI-AX） |
| TC-012 | PASS | TXT 解析覆盖（AUT-110） |
| TC-013 | PASS | Markdown 多节夹具解析并生成 6 节（LOCAL-NAV） |
| TC-014 | PASS | 原生文本 PDF 保留可读块（AUT-110） |
| TC-015 | PASS | DOCX 白名单拒绝（AUT-110） |
| TC-016 | PASS | 无扩展名拒绝（AUT-110） |
| TC-017 | PASS | 未知显式格式拒绝（AUT-110） |
| TC-018 | PASS | 中文无空格句切分（AUT-110） |
| TC-019 | PASS | 单段安全时长截断后继续（AUT-110） |
| TC-020 | PASS | URL 文本栏可聚焦、读取按钮空值时禁用（UI-AX） |
| TC-021 | PASS | 合法 Native Host 快照写入并确认（AUT-110） |
| TC-022 | PASS | 恶意 URL 被拒绝（AUT-110） |
| TC-023 | PASS | 声音样本卡图标、文案、更换按钮与 V9 一致（UI-VIS） |
| TC-024 | PASS | 缺声音样本在模型加载前拒绝（AUT-110） |
| TC-025 | PASS | 合法参考音频接受（AUT-110） |
| TC-026 | PASS | 默认占位声音拒绝（AUT-110） |
| TC-027 | PASS | 阿里云选择下显示“生成云端音色”（UI-AX/UI-VIS） |
| TC-028 | PASS | 本地选择下主界面不显示云端音色按钮（UI-AX） |
| TC-029 | PASS | 按钮显示条件严格限定 `.aliyun`（SRC）；豆包单选交互通过（UI-AX） |
| TC-030 | PASS | 主界面仅显示“云端音色已配置”，未显示完整 voice ID（UI-AX） |
| TC-031 | PASS | 模拟 enrollment 成功返回 voice ID（AUT-110） |
| TC-032 | PASS | 临时 WAV 请求后清理（AUT-110） |
| TC-033 | PASS | 齿轮点击打开内嵌覆层；交互响应正常（UI-AX） |
| TC-034 | PASS | 覆层 frame = 528×288（源码几何 + UI-VIS） |
| TC-035 | PASS | 45% 深色遮罩 + 居中覆层，无新窗口（UI-VIS） |
| TC-036 | PASS | 覆层打开后背景从 AX 树隐藏且不可点击（UI-AX） |
| TC-037 | PASS | 点击遮罩后覆层仍保持打开（UI-AX） |
| TC-038 | PASS | Esc 自动保存并关闭；主页面恢复（UI-AX） |
| TC-039 | PASS | “× 关闭”按钮自动保存并关闭；补齐遗漏文字后复测（UI-AX/UI-VIS） |
| TC-040 | PASS | 恰好三个稳定引擎 ID / 三张单选卡（AUT-110/UI-AX） |
| TC-041 | PASS | 本地项显示模型路径、参考音色、无需 Key（UI-AX） |
| TC-042 | PASS | 阿里云项显示 DashScope API Key 入口（UI-AX，未读取真实值） |
| TC-043 | PASS | 豆包项显示 App ID + Access Token 入口（UI-AX，未输入值） |
| TC-044 | PASS | 三项连续切换始终只有一项选中（UI-AX） |
| TC-045 | PASS | 关闭后重开保留选择（UI-AX） |
| TC-046 | PASS | 退出重启后阿里云选择保持，云端音色按钮恢复（UI-AX） |
| TC-047 | PASS | 主要设置控件均进入 AX 树；Esc/关闭/单选可操作（UI-AX） |
| TC-048 | PASS | 圆角、描边、左右栏、选中蓝青边、底部自动保存文案与稿一致（UI-VIS） |
| TC-049 | PASS | 本地引擎不要求凭据或云端音色（AUT-110） |
| TC-050 | PASS | 阿里云规则要求 API Key + 对应 voice ID（AUT-110） |
| TC-051 | PASS | 豆包规则要求 App ID + Access Token（AUT-110） |
| TC-052 | PASS | 阿里云缺 Key 映射未配置（AUT-110） |
| TC-053 | PASS | 豆包凭据不完整保持未配置（AUT-110） |
| TC-054 | PASS | 掩码仅保留末四位（AUT-110） |
| TC-055 | PASS | 空凭据掩码安全（AUT-110） |
| TC-056 | PASS | 未知错误文本统一脱敏（AUT-110） |
| TC-057 | PASS | 探测 Header/错误路径不回显 Key（AUT-110） |
| TC-058 | PASS | 内存模拟清除后变为未配置（AUT-110） |
| TC-059 | PASS | 阿里云 101 → connected（AUT-110） |
| TC-060 | PASS | 阿里云 401 → invalid 且不重试（AUT-110） |
| TC-061 | PASS | 阿里云网络失败 → unavailable + 脱敏（AUT-110） |
| TC-062 | PASS | 豆包 101 → connected（AUT-110） |
| TC-063 | PASS | 豆包 401 → invalid（AUT-110） |
| TC-064 | PASS | 瞬时失败一次重试后恢复（AUT-110） |
| TC-065 | PASS | 持续失败重试一次后明确返回（AUT-110） |
| TC-066 | PASS | WebSocket 分片重组（AUT-110） |
| TC-067 | PASS | Ping 自动 Pong（AUT-110） |
| TC-068 | PASS | 阿里云 PCM 多块顺序输出（AUT-110） |
| TC-069 | PASS | 豆包 PCM 多块顺序输出（AUT-110） |
| TC-070 | PASS | 新后端会话前重新 `ttsSetCredentials`，只用内存/Keychain 抽象且无日志输出（SRC） |
| TC-071 | PASS | 本地 Qwen3 实际产生音频；首段 239–248ms（LOCAL-SEEK/LOCAL-NAV） |
| TC-072 | PASS | 暂停 7–8ms，位置和缓冲保留（LOCAL-SEEK/UI-AX） |
| TC-073 | PASS | 恢复 4–10ms，从缓冲连续播放（LOCAL-SEEK） |
| TC-074 | PASS | 多节夹具打印 `previous segment` 并重建会话（LOCAL-NAV） |
| TC-075 | PASS | 多节夹具打印 `next segment` 并重建会话（LOCAL-NAV） |
| TC-076 | PASS | 关闭后 `hasContent=false, progress=0`，`close reset OK`（LOCAL-NAV） |
| TC-077 | PASS | 错误态主按钮为重试；有内容重试路径结束旧会话并重新建会话（UI-AX/SRC） |
| TC-078 | PASS | 错误态退出关闭 App 与后端；无残留进程（UI-AX/BUILD） |
| TC-079 | PASS | `guard !isRunning` + runID 取消保护防止重复会话（SRC） |
| TC-080 | PASS | 当前会话锁定 active engine（AUT-110/SRC） |
| TC-081 | PASS | end session 释放锁，新会话采用新引擎（AUT-110） |
| TC-082 | PASS | 控制顺序为上一节→主按钮→关闭→下一节，停止/退出在右侧（UI-VIS/UI-AX） |
| TC-083 | PASS | 可见轨道 3px，独立透明捕获层 16px；修复 GeometryReader 命中缺口（SRC/UI-VIS） |
| TC-084 | PASS | 默认拖点 7px（SRC + 完成态截图） |
| TC-085 | PASS | hover/拖动/聚焦 11px + 蓝青圆环；关闭系统整条蓝色焦点框（SRC/UI-VIS） |
| TC-086 | PASS | 播放中 50% seek：`moved=true`、目标节持久化并重新出声（LOCAL-SEEK） |
| TC-087 | PASS | 暂停中 70% seek：`keepPaused=true, running=true`（LOCAL-SEEK） |
| TC-088 | PASS | fraction clamp 与 0% 映射第 1 节（SRC） |
| TC-089 | PASS | 100% seek：`end-state completed=true`（LOCAL-SEEK） |
| TC-090 | PASS | 完成态 Decrement 后恢复第 5/6 节、显示 67% 并重新播放（UI-AX） |
| TC-091 | PASS | error 状态 commit seek 会取消旧 run、清错并重建完整句会话（SRC） |
| TC-092 | PASS | 同指纹覆盖恢复、不同文档隔离、损坏文件自愈（AUT-110/UI-AX） |
| TC-093 | PASS | 播放态 50%、第 4/6 节、暂停主按钮与 V9 HTML 一致（UI-VIS） |
| TC-094 | PASS | 暂停态文案、继续按钮、位置保持与配色正确（UI-AX/UI-VIS） |
| TC-095 | PASS | 完成标签、100% 绿金轨道、重新播放、完成底栏符合稿件（UI-VIS） |
| TC-096 | PASS | 错误标签、重试主按钮、停止/退出和右下 toast 符合稿件（UI-VIS） |
| TC-097 | PASS | 空闲/播放/暂停/完成/错误/设置覆层截图均无裁切或横向溢出（UI-VIS） |
| TC-098 | PASS | Release 打包成功，内嵌运行时，产物 661MB 且主程序可执行（BUILD） |
| TC-099 | PASS | `codesign --verify --deep --strict` 返回 0（BUILD） |
| TC-100 | PASS | Python 110/110、Swift Debug/Release、签名、本地 seek/nav 与本表复核全部通过 |

## 本轮发现并闭环的缺陷

1. 设置覆层 Esc 在无边框窗口中不关闭 → 增加 AppKit Escape 监视器，复测通过。
2. 覆层背景仍可被点击/读取 → 遮罩吞点击，主界面 hit-testing 与 AX 隐藏，复测通过。
3. 核心播放按钮/进度无中文无障碍名称 → 补齐 label/value/hint/adjustable action，复测通过。
4. 主线程同步读取 Keychain 导致启动/设置卡顿 → 改为非敏感缓存 + 后台刷新，冷启动 3.1–3.3s。
5. 新后端会话未重新注入云端凭据 → 播放前显式注入，且不记录明文。
6. V9 玻璃面板被系统材质提亮为灰白 → 移除过亮材质，恢复深色面板。
7. 设置右上角遗漏“关闭”文字 → 修复为“× 关闭”。
8. seek/上一节/下一节提交后进度短暂回 0 → 立即设置目标节百分比；持久化续读同样修复。
9. `GeometryReader` 缺少稳定拖动命中面 → 增加独立透明 16px 捕获层。
10. 进度获得焦点时出现整条系统蓝框 → 禁用系统 focus effect，保留拖点蓝青环。
11. 进度设计稿中的百分比/节号/预计时间锚点气泡缺失 → 补齐随 preview 移动的浮层。
