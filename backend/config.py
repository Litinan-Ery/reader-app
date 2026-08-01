"""Reader App Backend Configuration."""

import os
from pathlib import Path

# Socket
BASE_DIR = Path(os.environ.get("READER_BACKEND_DIR", Path.home() / ".reader"))
SOCKET_PATH = str(BASE_DIR / "backend.sock")

# Model paths (defaults, overridable via env)
MLX_TTS_MODEL_PATH = os.environ.get(
    "READER_TTS_MODEL",
    str(Path.home() / ".cache/reader/models/qwen3-tts-0.6b")
)
MLX_TTS_HQ_MODEL_PATH = os.environ.get(
    "READER_TTS_HQ_MODEL",
    str(Path.home() / ".cache/reader/models/qwen3-tts-1.7b")
)
GEMMA4_MODEL_PATH = os.environ.get(
    "READER_VISION_MODEL",
    str(Path.home() / ".cache/reader/models/gemma4-vision")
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
