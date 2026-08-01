# Reader App Chrome 扩展

把当前网页正文或选中的文字交给本机 Reader App 朗读（含飞书等登录页）。

## 安装

1. 打开 `chrome://extensions`，开启「开发者模式」。
2. 「加载已解压的扩展程序」，选择本目录（`extension/`）。
3. 复制扩展 ID（形如 `abcdefghijklmnopqrstuvwxyzabcdef`）。
4. 安装 native messaging host（注册到 Chrome）：
   ```
   ./scripts/install_chrome_host.sh <扩展ID>
   ```
5. 重启 Chrome。

## 使用

- 点击工具栏图标：朗读当前页
- 选中文字后右键 →「朗读选中文字」
- 快捷键：`Alt+Shift+R` 朗读当前页；`Alt+Shift+E` 朗读选中文字

## 权限说明（PRD）

- `activeTab`：用户主动点击后才获得当前标签页的临时权限，不申请全站读取。
- `nativeMessaging`：只与本机 Reader App 通信。
- 内容脚本只生成**纯文本结构化快照**（标题/段落/列表/表格/图片 URL+alt），
  不发送可执行 HTML；host 侧做 Schema 校验与长度限制（单块 ≤12000 字、
  总字符 ≤100 万、图片 URL 仅 http(s)）。

## 架构

```
Chrome 页面
  └─ content_extract.js（executeScript 注入，纯文本提取）
       └─ background.js（service worker，拼接快照）
            └─ Native Messaging（stdin/stdout，4 字节长度前缀 JSON）
                 └─ reader_native_host.py（stdlib，校验）
                      └─ ~/.reader/incoming/snapshot.json（原子写入）
                           └─ Reader App（轮询监听，自动朗读）
```
