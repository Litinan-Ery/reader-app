#!/usr/bin/env python3
"""Reader App native messaging host (stdlib only).

Protocol (Chrome Native Messaging):
  stdin/stdout carry length-prefixed JSON messages: 4-byte native-endian
  length + UTF-8 JSON.

Messages from the extension:
  {"type": "snapshot", "version": 1, "source": "chromeTab|selection",
   "snapshot": {title, url, language, capturedAt, blocks:[...]}}

The snapshot is validated (schema + size limits), then written atomically to
  ~/.reader/incoming/snapshot.json
so the Reader App can pick it up and start reading. A JSON reply is sent back
to the extension.
"""

import json
import os
import re
import struct
import sys
import tempfile
from pathlib import Path

INCOMING_DIR = Path.home() / ".reader" / "incoming"
SNAPSHOT_PATH = INCOMING_DIR / "snapshot.json"

MAX_MESSAGE_BYTES = 4 * 1024 * 1024        # 4 MB per frame
MAX_BLOCKS = 2000
MAX_TOTAL_CHARS = 1_000_000
MAX_BLOCK_CHARS = 12_000
MAX_CELL_CHARS = 2000
MAX_SELECTION_CHARS = 5000
ALLOWED_SOURCES = {"chromeTab", "selection"}
ALLOWED_TYPES = {"heading", "text", "list", "table", "image", "chart"}
SAFE_URL_RE = re.compile(r"^(https?://|/|\.{0,2}/)[^\x00-\x1f]{0,4096}$")


def _read_frame() -> bytes:
    """Read one native-messaging frame from stdin."""
    header = sys.stdin.buffer.read(4)
    if not header:
        return b""
    if len(header) < 4:
        raise ValueError("frame header truncated")
    (length,) = struct.unpack("=I", header)
    if length > MAX_MESSAGE_BYTES:
        raise ValueError("frame exceeds 4MB limit")
    payload = sys.stdin.buffer.read(length)
    if len(payload) < length:
        raise ValueError("frame payload truncated")
    return payload


def _write_frame(obj) -> None:
    payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("=I", len(payload)))
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()


def _clean_text(value: str, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()[:limit]


def validate_snapshot(source: str, snapshot) -> dict:
    """Validate and normalize a snapshot; returns (ok, error, clean)."""
    if source not in ALLOWED_SOURCES:
        return False, "未知来源: %s" % source, None
    if not isinstance(snapshot, dict):
        return False, "快照必须是对象", None

    blocks = snapshot.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        return False, "快照缺少内容块", None
    if len(blocks) > MAX_BLOCKS:
        return False, "内容块超过 %d 个" % MAX_BLOCKS, None

    clean_blocks = []
    total_chars = 0
    for i, block in enumerate(blocks):
        if not isinstance(block, dict):
            return False, "第 %d 个内容块不是对象" % i, None
        btype = block.get("type")
        if btype not in ALLOWED_TYPES:
            return False, "第 %d 个内容块类型非法: %r" % (i, btype)
        entry = {"type": btype, "index": i}
        if btype in ("heading", "text"):
            content = _clean_text(block.get("content") or "", MAX_BLOCK_CHARS)
            if not content:
                continue
            entry["content"] = content
            if btype == "heading":
                try:
                    entry["level"] = max(1, min(6, int(block.get("level") or 1)))
                except (TypeError, ValueError):
                    entry["level"] = 1
        elif btype == "list":
            items = block.get("items")
            if not isinstance(items, list):
                return False, "第 %d 个列表块缺少 items" % i
            entry["items"] = [
                _clean_text(item, MAX_BLOCK_CHARS) for item in items
                if _clean_text(item, MAX_BLOCK_CHARS)
            ][:200]
            entry["ordered"] = bool(block.get("ordered"))
            if not entry["items"]:
                continue
        elif btype == "table":
            headers = block.get("headers") or []
            rows = block.get("rows") or []
            entry["headers"] = [
                _clean_text(h, MAX_CELL_CHARS) for h in headers if _clean_text(h, MAX_CELL_CHARS)
            ][:50]
            entry["rows"] = [
                [_clean_text(c, MAX_CELL_CHARS) for c in row][:50]
                for row in rows[:200]
                if any(_clean_text(c, MAX_CELL_CHARS) for c in row)
            ]
            if not entry["rows"]:
                continue
        else:  # image / chart
            url = _clean_text(block.get("url") or "", 4096)
            if url and not SAFE_URL_RE.match(url):
                return False, "第 %d 个图片地址非法" % i
            entry["url"] = url
            alt = _clean_text(block.get("alt") or "", 2000)
            if alt:
                entry["alt"] = alt
            if not url and not alt:
                continue

        key = entry.get("content") or entry.get("alt") or "".join(
            entry.get("items") or [])
        total_chars += len(key)
        if total_chars > MAX_TOTAL_CHARS:
            return False, "快照总字符数超过上限", None
        clean_blocks.append(entry)

    if not clean_blocks:
        return False, "快照没有可朗读内容", None

    title = _clean_text(snapshot.get("title") or "", 500)
    url = _clean_text(snapshot.get("url") or "", 4096)
    language = _clean_text(snapshot.get("language") or "", 50)
    captured_at = _clean_text(snapshot.get("capturedAt") or "", 100)
    clean_snapshot = {
        "source": source,
        "title": title,
        "url": url,
        "language": language,
        "capturedAt": captured_at,
        "blocks": clean_blocks,
    }
    return True, None, clean_snapshot


def write_snapshot(clean_snapshot) -> None:
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=".snapshot-", suffix=".json", dir=str(INCOMING_DIR)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(clean_snapshot, fh, ensure_ascii=False)
        os.replace(tmp_path, str(SNAPSHOT_PATH))
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def handle_message(message) -> dict:
    if not isinstance(message, dict):
        return {"ok": False, "error": "消息必须是对象"}
    if message.get("type") != "snapshot":
        return {"ok": False, "error": "未知消息类型: %r" % message.get("type")}
    if message.get("version") != 1:
        return {"ok": False, "error": "不支持的协议版本"}
    ok, error, clean = validate_snapshot(
        message.get("source") or "", message.get("snapshot") or {}
    )
    if not ok:
        return {"ok": False, "error": error}
    try:
        write_snapshot(clean)
    except OSError as exc:
        return {"ok": False, "error": "写入快照失败: %s" % exc}
    return {"ok": True, "received": True, "blocks": len(clean["blocks"])}


def main() -> int:
    try:
        while True:
            payload = _read_frame()
            if not payload:
                break  # stdin closed
            try:
                message = json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                _write_frame({"ok": False, "error": "JSON 解析失败: %s" % exc})
                continue
            _write_frame(handle_message(message))
    except Exception as exc:
        # Errors must not crash the process while Chrome still expects a reply.
        try:
            _write_frame({"ok": False, "error": "host 异常: %s" % exc})
        except Exception:
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
