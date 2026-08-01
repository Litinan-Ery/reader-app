"""Text segmentation for streaming TTS.

Splits text into semantic chunks of 40-120 Chinese characters,
respecting sentence boundaries, punctuation, and code blocks.
"""

import re
from dataclasses import dataclass, field
from ..config import TEXT_SEGMENT_MIN_CHARS, TEXT_SEGMENT_MAX_CHARS


@dataclass
class Segment:
    """A single text segment ready for TTS."""
    text: str
    index: int
    block_index: int  # parent ContentBlock index
    is_sentence_end: bool = False


@dataclass
class SegmentationResult:
    segments: list[Segment] = field(default_factory=list)
    total_chars: int = 0
    segment_count: int = 0


# Sentence-ending punctuation patterns for Chinese and English
SENTENCE_END_RE = re.compile(r'[。！？.!?\n](?=\s|$)')
CLAUSE_PAUSE_RE = re.compile(r'[，、；：,;:](?=\s|$)')
# Natural break points within a long sentence
SOFT_BREAK_RE = re.compile(r'[）\)」』】》"\'”’](?=\s|$)')


def segment_text(
    text: str,
    block_index: int,
    min_chars: int = TEXT_SEGMENT_MIN_CHARS,
    max_chars: int = TEXT_SEGMENT_MAX_CHARS,
) -> list[Segment]:
    """Split text into TTS-ready segments.

    Strategy (in priority order):
    1. Split at sentence endings (。！？.!?\n)
    2. If still too long, split at clause pauses (，、；：,;:)
    3. If still too long, split at soft breaks (」』）" etc.)
    4. Last resort: hard split at max_chars boundary

    Short segments (< min_chars) are merged with the previous segment
    unless that would exceed max_chars.
    """
    if not text.strip():
        return []

    # Step 1: Split at sentence endings
    sentences = _split_by_pattern(text, SENTENCE_END_RE, keep_delimiter=True)

    # Step 2: Split long sentences at clause pauses
    clauses = []
    for sent in sentences:
        if len(sent) > max_chars:
            clauses.extend(_split_by_pattern(sent, CLAUSE_PAUSE_RE, keep_delimiter=True))
        else:
            clauses.append(sent)

    # Step 3: Split still-long clauses at soft breaks
    chunks = []
    for clause in clauses:
        if len(clause) > max_chars:
            chunks.extend(_split_by_pattern(clause, SOFT_BREAK_RE, keep_delimiter=True))
        else:
            chunks.append(clause)

    # Step 4: Hard split any remaining overlong chunks
    final_chunks = []
    for chunk in chunks:
        while len(chunk) > max_chars:
            # Try to find a space or word boundary near max_chars
            split_at = _find_split_point(chunk, max_chars)
            final_chunks.append(chunk[:split_at])
            chunk = chunk[split_at:].lstrip()
        if chunk.strip():
            final_chunks.append(chunk)

    # Step 5: Merge short segments with previous
    merged = _merge_short_segments(final_chunks, min_chars, max_chars)

    # Build Segment objects
    segments = []
    for i, text in enumerate(merged):
        is_end = bool(SENTENCE_END_RE.search(text.strip()[-1:])) if text.strip() else False
        segments.append(Segment(
            text=text.strip(),
            index=i,
            block_index=block_index,
            is_sentence_end=is_end,
        ))

    return segments


def _split_by_pattern(text: str, pattern: re.Pattern, keep_delimiter: bool = True) -> list[str]:
    """Split text by regex pattern, optionally keeping the delimiter."""
    parts = pattern.split(text)
    if not keep_delimiter:
        return [p.strip() for p in parts if p.strip()]

    # Reconstruct: interleave parts with their delimiters
    result = []
    delimiters = pattern.findall(text)
    for i, part in enumerate(parts):
        if part.strip():
            if i < len(delimiters):
                result.append(part + delimiters[i])
            else:
                result.append(part)
    return [r for r in result if r.strip()]


def _find_split_point(text: str, max_chars: int) -> int:
    """Find the best split point near max_chars."""
    # Try to split at space near max_chars
    search_start = max(0, max_chars - 20)
    for i in range(max_chars - 1, search_start, -1):
        if text[i] in (' ', '\t', '\n'):
            return i + 1
    # Fallback: hard split
    return max_chars


def _merge_short_segments(segments: list[str], min_chars: int, max_chars: int) -> list[str]:
    """Merge segments shorter than min_chars with the previous segment."""
    if not segments:
        return []

    merged = [segments[0]]
    for seg in segments[1:]:
        if len(seg) < min_chars and merged:
            # Can we merge with previous without exceeding max_chars?
            combined = merged[-1] + seg
            if len(combined) <= max_chars:
                merged[-1] = combined
            else:
                merged.append(seg)
        else:
            merged.append(seg)
    return merged


def segment_blocks(blocks: list, block_texts: dict[int, str]) -> SegmentationResult:
    """Segment all text blocks in a ContentSnapshot.

    Args:
        blocks: List of ContentBlock dicts (from parser).
        block_texts: Map of block_index → extracted text.

    Returns:
        SegmentationResult with ordered segments.
    """
    result = SegmentationResult()
    segment_index = 0

    for block in blocks:
        block_idx = block.get("index", 0)
        block_type = block.get("type", "text")

        if block_type in ("heading", "text", "list_item"):
            text = block_texts.get(block_idx, block.get("content", ""))
            if text:
                segs = segment_text(text, block_idx)
                for seg in segs:
                    seg.index = segment_index
                    segment_index += 1
                result.segments.extend(segs)
                result.total_chars += sum(len(s.text) for s in segs)
        elif block_type == "table":
            # Tables are pre-formatted as text by the parser
            text = block_texts.get(block_idx, block.get("content", ""))
            if text:
                seg = Segment(
                    text=f"表格内容：{text}",
                    index=segment_index,
                    block_index=block_idx,
                    is_sentence_end=True,
                )
                result.segments.append(seg)
                segment_index += 1
                result.total_chars += len(seg.text)

    result.segment_count = len(result.segments)
    return result
