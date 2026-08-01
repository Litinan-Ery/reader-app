"""Reader App Backend Configuration."""

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Python runtime
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(
    os.environ.get(
        "READER_PROJECT_ROOT",
        Path(__file__).resolve().parents[1],
    )
)


def _resolve_python_executable(root: Path) -> str:
    """Locate the Python runtime, preferring the bundled app layout.

    Bundled layout (Resources/):
      python/bin/python3.12            standalone runtime (macOS arm64)
      backend/venv/bin/python3         legacy bundled venv
    Development layout:
      .venv/bin/python3
    """
    candidates = [
        root / "python" / "bin" / "python3.12",
        root / "backend" / "venv" / "bin" / "python3",
        root / ".venv" / "bin" / "python3",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(root / ".venv" / "bin" / "python3")


PYTHON_EXECUTABLE = _resolve_python_executable(PROJECT_ROOT)

# Socket
BASE_DIR = Path(os.environ.get("READER_BACKEND_DIR", Path.home() / ".reader"))
SOCKET_PATH = str(BASE_DIR / "backend.sock")

# ---------------------------------------------------------------------------
# Model paths (defaults, overridable via env)
# ---------------------------------------------------------------------------
# HuggingFace cache is the standard location for mlx-audio models.
_HF_CACHE = Path(
    os.environ.get(
        "HF_HOME",
        os.path.join(os.environ.get("HOME", str(Path.home())), ".cache", "huggingface"),
    )
)
_HF_HUB_CACHE = _HF_CACHE / "hub"

MLX_TTS_MODEL_PATH = os.environ.get(
    "READER_TTS_MODEL",
    "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16",  # HF repo ID; mlx-audio auto-downloads
)
MLX_TTS_HQ_MODEL_PATH = os.environ.get(
    "READER_TTS_HQ_MODEL",
    "mlx-community/Qwen3-TTS-24Hz-1.7B",  # HF repo ID; 1.7B high-quality variant
)
GEMMA4_MODEL_PATH = os.environ.get(
    "READER_VISION_MODEL",
    str(Path.home() / ".cache/reader/models/gemma4-vision"),
)

# Voice profile storage
VOICE_CACHE_DIR = str(BASE_DIR / "voice_profiles")

# Performance budgets
WARM_START_TTS_TIMEOUT_MS = 800
COLD_START_TTS_TIMEOUT_MS = 6000
VISION_WARM_TIMEOUT_SEC = 5
VISION_MAX_TIMEOUT_SEC = 10
AUDIO_BUFFER_SECONDS = 15
PRE_GENERATE_SEGMENTS = 3
PRE_FETCH_IMAGE_BLOCKS = 2

# Content
TEXT_SEGMENT_MIN_CHARS = 40
TEXT_SEGMENT_MAX_CHARS = 120
MAX_CONTENT_BLOCK_BYTES = 524288  # 512KB for image chunks
