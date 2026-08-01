#!/bin/zsh
# Install the Reader App Chrome native messaging host.
#
# Usage:
#   ./scripts/install_chrome_host.sh <extension-id>
#
# The extension id is shown on chrome://extensions after loading the
# unpacked extension from extension/ (e.g. "abcdefghijklmnop..."). 
set -euo pipefail

SCRIPT_DIR=${0:A:h}
PROJECT_ROOT=${SCRIPT_DIR:h}
HOST_PY="$PROJECT_ROOT/extension/native_host/reader_native_host.py"
HOST_DIR="$HOME/Library/Application Support/Google/Chrome/NativeMessagingHosts"
TEMPLATE="$PROJECT_ROOT/extension/native_host/com.readerapp.native.json"

if [[ $# -ne 1 ]]; then
  echo "用法: $0 <extension-id>" >&2
  echo "在 chrome://extensions 加载 extension/ 后复制其 ID。" >&2
  exit 1
fi
EXTENSION_ID="$1"

if [[ ! -x "$HOST_PY" ]]; then
  chmod +x "$HOST_PY"
fi

mkdir -p "$HOST_DIR"
TARGET="$HOST_DIR/com.readerapp.native.json"
sed -e "s|__HOST_PATH__|$HOST_PY|" -e "s|__EXTENSION_ID__|$EXTENSION_ID|" \
  "$TEMPLATE" > "$TARGET"

echo "已安装 native messaging host:"
echo "  $TARGET"
cat "$TARGET"
echo
echo "接下来："
echo "  1. 在 chrome://extensions 开启“开发者模式”→“加载已解压的扩展程序”，选择 $PROJECT_ROOT/extension"
echo "  2. 确认扩展 ID 与上面填入的一致（不一致请重跑本脚本）"
echo "  3. 重启 Chrome"
