"""Markdown file parser.

Converts MD files into ordered ContentBlock lists,
preserving headings, text, lists, tables, and image references.
"""

import re
from pathlib import Path
from typing import Any


# Regex patterns for Markdown elements
HEADING_RE = re.compile(r'^(#{1,6})\s+(.+)$', re.MULTILINE)
UNORDERED_LIST_RE = re.compile(r'^[\s]*[-*+]\s+(.+)$', re.MULTILINE)
ORDERED_LIST_RE = re.compile(r'^[\s]*\d+\.\s+(.+)$', re.MULTILINE)
IMAGE_RE = re.compile(r'!\[([^\]]*)\]\(([^)]+)\)')
TABLE_SEP_RE = re.compile(r'^\|[\s\-:|]+\|$')


def parse_markdown(file_path: str) -> list[dict[str, Any]]:
    """Parse a Markdown file into ContentBlock list.

    Args:
        file_path: Absolute path to .md file.

    Returns:
        List of ContentBlock dicts.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    raw_text = path.read_text(encoding="utf-8")
    return _parse_markdown_content(raw_text, str(path))


def parse_markdown_content(content: str, source_name: str = "markdown") -> list[dict[str, Any]]:
    """Parse Markdown content string into ContentBlock list."""
    return _parse_markdown_content(content, source_name)


def _parse_markdown_content(text: str, source_name: str) -> list[dict[str, Any]]:
    """Core Markdown-to-blocks parser using line-by-line state machine."""
    blocks: list[dict[str, Any]] = []
    block_index = 0
    lines = text.split("\n")

    # State for multi-line accumulation
    current_list_items: list[str] = []
    current_list_type = None  # "unordered" | "ordered"
    current_text_lines: list[str] = []
    current_table_rows: list[list[str]] = []
    in_table = False

    def flush_text():
        nonlocal block_index
        if current_text_lines:
            content = " ".join(current_text_lines).strip()
            if content:
                blocks.append({
                    "type": "text",
                    "index": block_index,
                    "content": content,
                    "source": source_name,
                })
                block_index += 1
            current_text_lines.clear()

    def flush_list():
        nonlocal block_index
        if current_list_items:
            blocks.append({
                "type": "list",
                "index": block_index,
                "items": list(current_list_items),
                "ordered": current_list_type == "ordered",
                "source": source_name,
            })
            block_index += 1
            current_list_items.clear()

    def flush_table():
        nonlocal block_index
        if current_table_rows:
            headers = current_table_rows[0] if current_table_rows else []
            data_rows = current_table_rows[1:] if len(current_table_rows) > 1 else []
            blocks.append({
                "type": "table",
                "index": block_index,
                "headers": headers,
                "rows": data_rows,
                "source": source_name,
            })
            block_index += 1
            current_table_rows.clear()

    for line in lines:
        stripped = line.strip()

        # Empty line: flush accumulated content
        if not stripped:
            flush_text()
            flush_list()
            if in_table:
                flush_table()
                in_table = False
            continue

        # Heading
        heading_match = HEADING_RE.match(line)
        if heading_match and not in_table:
            flush_text()
            flush_list()
            blocks.append({
                "type": "heading",
                "index": block_index,
                "content": heading_match.group(2).strip(),
                "level": len(heading_match.group(1)),
                "source": source_name,
            })
            block_index += 1
            continue

        # Table separator row
        if TABLE_SEP_RE.match(stripped):
            in_table = True
            continue

        # Table data row
        if in_table and stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped[1:-1].split("|")]
            current_table_rows.append(cells)
            continue

        # Image (standalone line)
        img_match = IMAGE_RE.match(stripped)
        if img_match and not in_table:
            flush_text()
            flush_list()
            alt_text = img_match.group(1) or ""
            img_url = img_match.group(2)
            blocks.append({
                "type": "image",
                "index": block_index,
                "alt": alt_text,
                "url": img_url,
                "source": source_name,
            })
            block_index += 1
            continue

        # Inline image in text: extract and note
        inline_images = IMAGE_RE.findall(stripped)
        if inline_images:
            clean_line = IMAGE_RE.sub(r'[图片：\1]', stripped)
            current_text_lines.append(clean_line)
            continue

        # Unordered list item
        unordered_match = UNORDERED_LIST_RE.match(stripped)
        if unordered_match and not in_table:
            flush_text()
            if current_list_type and current_list_type != "unordered":
                flush_list()
            current_list_type = "unordered"
            current_list_items.append(unordered_match.group(1).strip())
            continue

        # Ordered list item
        ordered_match = ORDERED_LIST_RE.match(stripped)
        if ordered_match and not in_table:
            flush_text()
            if current_list_type and current_list_type != "ordered":
                flush_list()
            current_list_type = "ordered"
            current_list_items.append(ordered_match.group(1).strip())
            continue

        # Code block (skip for now, treat as text)
        if stripped.startswith("```"):
            flush_text()
            flush_list()
            current_text_lines.append("[代码块]")
            flush_text()
            continue

        # Regular text line
        flush_list()
        current_text_lines.append(stripped)

    # Flush remaining content
    flush_text()
    flush_list()
    if in_table:
        flush_table()

    return blocks


def _format_table_for_tts(headers: list[str], rows: list[list[str]]) -> str:
    """Format a table into a text representation suitable for TTS reading."""
    if not headers:
        return ""

    parts = [f"表头：{'，'.join(h for h in headers if h)}"]

    for i, row in enumerate(rows, 1):
        if row:
            parts.append(f"第{i}行：{'，'.join(str(c) for c in row if c)}")

    return "。".join(parts)
