"""PDF parser using PyMuPDF (fitz).

Extracts text from native-text PDFs and converts pages into ordered
ContentBlock lists (headings, paragraphs, detected tables).
Handles edge cases: empty pages, encrypted PDFs, image-only/scanned pages.
"""

from pathlib import Path
from typing import Any, List


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def parse_pdf(file_path: str) -> list[dict[str, Any]]:
    """Parse a PDF file into a list of ContentBlock dicts.

    Args:
        file_path: Absolute path to a .pdf file.

    Returns:
        List of ContentBlock dicts with keys: type, index, content, source, page?.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the PDF is encrypted and cannot be opened.
    """
    import fitz  # PyMuPDF

    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    doc = fitz.open(str(path))

    if doc.is_encrypted:
        doc.close()
        raise ValueError(f"PDF is encrypted and cannot be opened: {file_path}")

    blocks = _extract_blocks(doc, path.name)
    doc.close()
    return blocks


def parse_pdf_content(data: bytes, source_name: str = "pdf") -> list[dict[str, Any]]:
    """Parse PDF from in-memory bytes (for web/chrome content).

    Args:
        data: Raw PDF bytes.
        source_name: Label for the source.

    Returns:
        List of ContentBlock dicts.
    """
    import fitz  # PyMuPDF

    doc = fitz.open(stream=data, filetype="pdf")

    if doc.is_encrypted:
        doc.close()
        raise ValueError("PDF is encrypted and cannot be opened")

    blocks = _extract_blocks(doc, source_name)
    doc.close()
    return blocks


# ---------------------------------------------------------------------------
# Internal extraction
# ---------------------------------------------------------------------------
def _extract_blocks(doc, source_name: str) -> list[dict[str, Any]]:
    """Core extraction: iterate pages, detect content, produce blocks."""
    import fitz  # PyMuPDF

    blocks: list[dict[str, Any]] = []
    block_index = 0

    for page_num in range(doc.page_count):
        page = doc.load_page(page_num)

        # --- Empty page check ---
        text = page.get_text("text").strip()
        if not text:
            # Check for images
            images = page.get_images(full=True)
            if images:
                blocks.append({
                    "type": "text",
                    "index": block_index,
                    "content": "[不可读取的扫描页]",
                    "source": source_name,
                    "page": page_num,
                    "reason": "image_only",
                })
                block_index += 1
            # else: truly empty page, skip
            continue

        # --- Detect image-only / scanned pages ---
        # If text is very short and page has many images, mark as scanned
        images = page.get_images(full=True)
        if len(text) < 50 and len(images) > 0:
            blocks.append({
                "type": "text",
                "index": block_index,
                "content": "[不可读取的扫描页]",
                "source": source_name,
                "page": page_num,
                "reason": "scanned_or_image_heavy",
            })
            block_index += 1
            continue

        # --- Structured extraction using fitz text blocks ---
        text_blocks = page.get_text("blocks")  # list of (x0,y0,x1,y1, text, block_no, block_type)

        for tb in text_blocks:
            tb_text = tb[4].strip() if len(tb) > 4 else ""
            if not tb_text:
                continue

            block_type = tb[6] if len(tb) > 6 else 0  # 0=text, 1=image

            if block_type == 1:
                # Image block embedded in text
                continue

            # Detect heading vs paragraph vs table
            content_block = _classify_text_block(tb_text, block_index, source_name, page_num)
            if content_block:
                blocks.append(content_block)
                block_index += 1

    return blocks


def _classify_text_block(
    text: str,
    block_index: int,
    source_name: str,
    page_num: int,
) -> dict[str, Any] | None:
    """Classify a text block as heading, text, or table.

    Heuristics:
    - Very short lines (< 60 chars) that are all-caps or end with colon → heading
    - Lines starting with # or numbered → heading
    - Tab-separated multi-line text → possible table
    - Everything else → paragraph text
    """
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    if not lines:
        return None

    # --- Heading detection ---
    first = lines[0]
    is_heading = False
    level = 2

    if first.startswith("#"):
        level = len(first) - len(first.lstrip("#"))
        level = min(level, 6)
        is_heading = True
    elif len(lines) == 1 and len(first) <= 70:
        if first.isupper() or first.endswith(":") or first.endswith("："):
            level = 1
            is_heading = True
        elif len(first) <= 50 and not any(first.endswith(p) for p in ".。!！?？,，;；"):
            level = 2
            is_heading = True

    if is_heading:
        return {
            "type": "heading",
            "index": block_index,
            "content": first.lstrip("#").strip(),
            "level": level,
            "source": source_name,
            "page": page_num,
        }

    # --- Table detection ---
    # Simple heuristic: lines with consistent tab or pipe separators
    if len(lines) >= 2:
        tab_count = sum(1 for l in lines if "\t" in l)
        pipe_count = sum(1 for l in lines if "|" in l and len(l) > 3)
        if tab_count >= len(lines) * 0.6 or (pipe_count >= 2 and pipe_count >= len(lines) * 0.5):
            return {
                "type": "table",
                "index": block_index,
                "content": text,
                "source": source_name,
                "page": page_num,
            }

    # --- Default: text paragraph ---
    content = " ".join(lines)
    return {
        "type": "text",
        "index": block_index,
        "content": content,
        "source": source_name,
        "page": page_num,
    }
