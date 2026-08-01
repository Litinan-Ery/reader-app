#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
PROJECT_ROOT=${SCRIPT_DIR:h}
APP_DIR="$PROJECT_ROOT/dist/Reader App.app"
CONTENTS_DIR="$APP_DIR/Contents"

cd "$PROJECT_ROOT"
swift build -c release

mkdir -p "$CONTENTS_DIR/MacOS" "$CONTENTS_DIR/Resources"
cp "$PROJECT_ROOT/.build/release/reader-app" "$CONTENTS_DIR/MacOS/ReaderApp"
cp "$PROJECT_ROOT/Resources/Info.plist" "$CONTENTS_DIR/Info.plist"
cp "$PROJECT_ROOT/Resources/Web/Readability.js" "$CONTENTS_DIR/Resources/Readability.js"
cp "$PROJECT_ROOT/Resources/Web/LICENSE.md" "$CONTENTS_DIR/Resources/Readability-LICENSE.md"
chmod 755 "$CONTENTS_DIR/MacOS/ReaderApp"
codesign --force --deep --sign - "$APP_DIR"
codesign --verify --deep --strict "$APP_DIR"

echo "$APP_DIR"
