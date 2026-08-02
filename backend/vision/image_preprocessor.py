"""Image preprocessing for vision pipeline.

Resizes and compresses images for the Gemma 4 vision model, handling
RGBA→RGB conversion, dimension limits, and JPEG compression targeting
under 512 KB. Also provides image validation and decorative-image
detection.
"""

import io
import os
from typing import Any, Dict, Optional, Tuple


def _open_image(source, max_dim=2048):
    """Open an image from a file path or bytes, resize if needed.

    Args:
        source: File path (str) or bytes.
        max_dim: Maximum dimension (width or height) in pixels.

    Returns:
        (PIL.Image, original_format_str) tuple.
    """
    from PIL import Image

    img = Image.open(source)
    fmt = (img.format or "UNKNOWN").upper()

    # Convert RGBA / P modes to RGB
    if img.mode in ("RGBA", "LA", "PA"):
        background = Image.new("RGB", img.size, (255, 255, 255))
        if img.mode == "PA":
            img = img.convert("RGBA")
        background.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
        img = background
    elif img.mode == "P":
        img = img.convert("RGBA")
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.split()[-1])
        img = background
    elif img.mode not in ("RGB", "L", "1"):
        img = img.convert("RGB")

    # Convert L / 1 to RGB for consistency
    if img.mode in ("L", "1"):
        img = img.convert("RGB")

    # Resize if any dimension exceeds max_dim
    if max_dim > 0:
        w, h = img.size
        if w > max_dim or h > max_dim:
            ratio = min(max_dim / w, max_dim / h)
            new_w = max(1, int(w * ratio))
            new_h = max(1, int(h * ratio))
            img = img.resize((new_w, new_h), Image.LANCZOS)

    return img, fmt


def _compress_to_jpeg(img, max_bytes=512 * 1024):
    """Compress a PIL image to JPEG, targeting a maximum byte size.

    Uses binary search over quality levels (10..95) to approach the
    target. Returns raw JPEG bytes.
    """
    import io

    # Try high quality first
    quality = 85
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    data = buf.getvalue()

    if len(data) <= max_bytes:
        return data

    # Binary search for quality
    lo, hi = 10, 85
    best = data
    for _ in range(10):  # max 10 iterations
        mid = (lo + hi) // 2
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=mid, optimize=True)
        data = buf.getvalue()
        if len(data) <= max_bytes:
            best = data
            lo = mid + 1  # try higher quality
        else:
            hi = mid - 1  # must go lower
        if lo > hi:
            break

    return best


def preprocess_image(path, max_dim=2048):
    """Preprocess an image file for the vision pipeline.

    Opens an image from disk, converts RGBA→RGB, resizes to fit within
    max_dim, and compresses to JPEG under 512 KB.

    Args:
        path: Path to an image file (PNG, JPEG, WebP, etc.).
        max_dim: Maximum dimension (width or height) in pixels.

    Returns:
        bytes of the processed JPEG image.
    """
    img, fmt = _open_image(path, max_dim=max_dim)
    return _compress_to_jpeg(img)


def preprocess_image_bytes(data, max_dim=2048):
    """Preprocess image bytes for the vision pipeline.

    Same as preprocess_image but accepts raw image bytes instead of a
    file path.

    Args:
        data: Raw image bytes.
        max_dim: Maximum dimension in pixels.

    Returns:
        bytes of the processed JPEG image.
    """
    img, fmt = _open_image(io.BytesIO(data), max_dim=max_dim)
    return _compress_to_jpeg(img)


def validate_image(path):
    """Validate an image file and return its properties.

    Args:
        path: Path to an image file.

    Returns:
        dict with keys:
        - valid: bool
        - format: str (e.g. "PNG", "JPEG")
        - width: int
        - height: int
        - file_size_bytes: int
        - mode: str (e.g. "RGB", "RGBA")
        - error: str or None
    """
    try:
        from PIL import Image

        if not os.path.isfile(path):
            return {
                "valid": False,
                "format": None,
                "width": 0,
                "height": 0,
                "file_size_bytes": 0,
                "mode": None,
                "error": "File not found: %s" % path,
            }

        file_size = os.path.getsize(path)
        if file_size == 0:
            return {
                "valid": False,
                "format": None,
                "width": 0,
                "height": 0,
                "file_size_bytes": 0,
                "mode": None,
                "error": "File is empty",
            }

        img = Image.open(path)
        w, h = img.size
        fmt = (img.format or "UNKNOWN").upper()
        mode = img.mode

        return {
            "valid": True,
            "format": fmt,
            "width": w,
            "height": h,
            "file_size_bytes": file_size,
            "mode": mode,
            "error": None,
        }
    except Exception as exc:
        return {
            "valid": False,
            "format": None,
            "width": 0,
            "height": 0,
            "file_size_bytes": 0,
            "mode": None,
            "error": str(exc),
        }


def is_decorative(info):
    """Determine if an image is likely decorative (not content-bearing).

    Heuristics:
    - Icons: width < 64 and height < 64
    - Dividers: aspect ratio > 10:1 or < 1:10
    - Tiny files: file_size_bytes < 2048 (2 KB)
    - Single-color: mode is "1" (bilevel/line-art)

    Args:
        info: dict as returned by validate_image.

    Returns:
        True if the image is likely decorative.
    """
    if not info.get("valid"):
        return True  # invalid images treated as decorative

    width = info.get("width", 0)
    height = info.get("height", 0)
    file_size = info.get("file_size_bytes", 0)
    mode = info.get("mode", "")

    # Icon check
    if width < 64 and height < 64:
        return True

    # Divider check (extreme aspect ratio)
    if width > 0 and height > 0:
        ratio = max(width, height) / min(width, height)
        if ratio > 10.0:
            return True

    # Tiny file check
    if file_size < 2048:
        return True

    # Bilevel (1-bit) images are typically decorative line art
    if mode == "1":
        return True

    return False
