"""Plain text file parser.

Converts TXT files into ordered ContentBlock lists.
"""

from pathlib import Path
from typing import Any


def parse_txt(file_path: str) -> list[dict[str, Any]]:
    """Parse a plain text file into ContentBlock list.

    Strategy:
    - Split by blank lines into paragraphs
    - Each paragraph becomes a text block
    - Lines that look like headings (# prefix, all caps short lines)
      become heading blocks.

    Args:
        file_path: Absolute path to .txt file.

    Returns:
        List of ContentBlock dicts with keys: type, index, content, level?.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    raw_text = path.read_text(encoding="utf-8")
    return _parse_text_content(raw_text, str(path.name))


def parse_txt_content(content: str, source_name: str = "text") -> list[dict[str, Any]]:
    """Parse text content string into ContentBlock list (for Chrome/web content)."""
    return _parse_text_content(content, source_name)


def _parse_text_content(text: str, source_name: str) -> list[dict[str, Any]]:
    """Core text-to-blocks parser."""
    blocks: list[dict[str, Any]] = []
    block_index = 0

    paragraphs = text.split("\n\n")

    for para in paragraphs:
        stripped = para.strip()
        if not stripped:
            continue

        # Detect heading patterns
        lines = stripped.split("\n")
        is_heading = _detect_heading(lines)

        if is_heading:
            blocks.append({
                "type": "heading",
                "index": block_index,
                "content": stripped.lstrip("#").strip(),
                "level": is_heading,
                "source": source_name,
            })
        else:
            # Collapse multi-line paragraphs into single text block
            content = " ".join(line.strip() for line in lines if line.strip())
            blocks.append({
                "type": "text",
                "index": block_index,
                "content": content,
                "source": source_name,
            })

        block_index += 1

    return blocks


def _detect_heading(lines):
    """Detect if lines represent a heading. Returns heading level or None."""
    if not lines:
        return None

    first = lines[0].strip()

    # Markdown-style heading
    if first.startswith("#"):
        level = len(first) - len(first.lstrip("#"))
        return min(level, 6) if 1 <= level <= 6 else None

    # Single short line in ALL CAPS or with colon ending
    if len(lines) == 1 and len(first) <= 60:
        if first.isupper() or first.endswith("：") or first.endswith(":"):
            return 1

        # Title-like: short, no sentence-ending punctuation
        if len(first) <= 40 and not any(first.endswith(p) for p in ".。!！?？"):
            return 2

    return None
