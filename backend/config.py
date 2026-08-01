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
# Local Ollama vision service (PRD: minicpm-v4.6 via Ollama; qwen3.5-mlx
# was evaluated but cannot actually see images, so it is not used).
OLLAMA_BASE_URL = os.environ.get("READER_OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_VISION_MODEL = os.environ.get("READER_VISION_MODEL", "minicpm-v4.6:q8_0")
OLLAMA_NUM_CTX = int(os.environ.get("READER_OLLAMA_NUM_CTX", "8192"))
OLLAMA_KEEP_ALIVE = os.environ.get("READER_OLLAMA_KEEP_ALIVE", "30m")
OLLAMA_TIMEOUT_SEC = float(os.environ.get("READER_OLLAMA_TIMEOUT_SEC", "30"))
OLLAMA_IMAGE_MAX_DIM = int(os.environ.get("READER_OLLAMA_IMAGE_MAX_DIM", "1280"))
VISION_DESCRIPTION_MAX_CHARS = int(os.environ.get("READER_VISION_DESC_MAX_CHARS", "300"))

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
