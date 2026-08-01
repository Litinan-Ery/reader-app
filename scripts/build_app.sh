#!/bin/zsh
# Build the Reader App .app bundle.
#
#   ./scripts/build_app.sh                 # dev-style app (uses .venv)
#   BUNDLE_RUNTIME=1 ./scripts/build_app.sh  # self-contained Python runtime
#   BUNDLE_MODEL=1  ./scripts/build_app.sh  # also embed the TTS model cache
#
# Output: dist/Reader App.app
set -euo pipefail

SCRIPT_DIR=${0:A:h}
PROJECT_ROOT=${SCRIPT_DIR:h}
APP_DIR="$PROJECT_ROOT/dist/Reader App.app"
CONTENTS_DIR="$APP_DIR/Contents"
RESOURCES_DIR="$CONTENTS_DIR/Resources"
BUILD_DIR="$PROJECT_ROOT/.build"

# python-build-standalone release (macOS arm64, Python 3.12)
PYTHON_TAG="${PYTHON_TAG:-20260728}"
PYTHON_DIST="cpython-3.12.13+${PYTHON_TAG}-aarch64-apple-darwin-install_only.tar.gz"
PYTHON_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PYTHON_TAG}/${PYTHON_DIST}"
BUNDLE_RUNTIME="${BUNDLE_RUNTIME:-1}"
BUNDLE_MODEL="${BUNDLE_MODEL:-0}"
MODEL_REPO="models--mlx-community--Qwen3-TTS-12Hz-0.6B-Base-bf16"

cd "$PROJECT_ROOT"
echo "== swift build -c release =="
swift build -c release

echo "== assembling $APP_DIR =="
if [[ -d "$APP_DIR" ]]; then
  chmod -R u+w "$APP_DIR" 2>/dev/null || true
  rm -r "$APP_DIR"
fi
mkdir -p "$CONTENTS_DIR/MacOS" "$RESOURCES_DIR"

cp "$PROJECT_ROOT/.build/release/reader-app" "$CONTENTS_DIR/MacOS/ReaderApp"
cp "$PROJECT_ROOT/Resources/Info.plist" "$CONTENTS_DIR/Info.plist"
cp "$PROJECT_ROOT/Resources/Web/Readability.js" "$RESOURCES_DIR/Readability.js"
cp "$PROJECT_ROOT/Resources/Web/LICENSE.md" "$RESOURCES_DIR/Readability-LICENSE.md"
cp -R "$PROJECT_ROOT/backend" "$RESOURCES_DIR/backend"
# Keep Python bytecode out of the bundle for a clean install.
find "$RESOURCES_DIR/backend" -name "__pycache__" -type d -prune -exec rm -r {} + 2>/dev/null || true

if [[ "$BUNDLE_RUNTIME" == "1" ]]; then
  RUNTIME_DIR="$BUILD_DIR/python-runtime"
  if [[ ! -x "$RUNTIME_DIR/python/bin/python3.12" ]]; then
    echo "== downloading Python runtime ($PYTHON_DIST) =="
    mkdir -p "$RUNTIME_DIR" "$BUILD_DIR"
    curl -L --fail --retry 3 -o "$BUILD_DIR/$PYTHON_DIST" "$PYTHON_URL"
    tar -xzf "$BUILD_DIR/$PYTHON_DIST" -C "$RUNTIME_DIR"
  fi
  echo "== installing backend dependencies =="
  "$RUNTIME_DIR/python/bin/python3.12" -m pip install --quiet --no-cache-dir \
      -r "$PROJECT_ROOT/requirements.txt"
  cp -R "$RUNTIME_DIR/python" "$RESOURCES_DIR/python"
  echo "bundled runtime: $RESOURCES_DIR/python"
fi

if [[ "$BUNDLE_MODEL" == "1" ]]; then
  MODEL_SRC="$HOME/.cache/huggingface/hub/$MODEL_REPO"
  if [[ -d "$MODEL_SRC" ]]; then
    mkdir -p "$RESOURCES_DIR/models/hub"
    cp -R "$MODEL_SRC" "$RESOURCES_DIR/models/hub/"
    echo "bundled model: $RESOURCES_DIR/models/hub/$MODEL_REPO"
  else
    echo "WARNING: model cache not found at $MODEL_SRC; skipping model bundle" >&2
  fi
fi

chmod 755 "$CONTENTS_DIR/MacOS/ReaderApp"
echo "== codesign =="
codesign --force --deep --sign - "$APP_DIR"
codesign --verify --deep --strict "$APP_DIR"

echo
echo "built: $APP_DIR"
du -sh "$APP_DIR"
