import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOST = str(Path(__file__).resolve().parents[1] / "extension" / "native_host" / "reader_native_host.py")


def _run_host(frames, incoming_dir):
    payload = b""
    for frame in frames:
        raw = json.dumps(frame, ensure_ascii=False).encode("utf-8")
        payload += struct.pack("=I", len(raw)) + raw
    env = dict(os.environ)
    # incoming_dir = <tmp>/.reader/incoming  ->  HOME = <tmp>
    env["HOME"] = str(Path(incoming_dir).parents[1])
    proc = subprocess.run(
        [sys.executable, HOST],
        input=payload,
        capture_output=True,
        timeout=30,
        env=env,
    )
    replies = []
    out = proc.stdout
    while len(out) >= 4:
        (length,) = struct.unpack("=I", out[:4])
        replies.append(json.loads(out[4:4 + length].decode("utf-8")))
        out = out[4 + length:]
    return proc, replies


def _snapshot(source="chromeTab", blocks=None):
    return {
        "type": "snapshot",
        "version": 1,
        "source": source,
        "snapshot": {
            "title": "测试页面",
            "url": "https://example.com/doc",
            "language": "zh-CN",
            "capturedAt": "2026-08-01T12:00:00Z",
            "blocks": blocks or [
                {"type": "heading", "index": 0, "content": "标题", "level": 1},
                {"type": "text", "index": 1, "content": "正文内容。"},
            ],
        },
    }


class NativeHostTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.incoming = Path(self._tmp.name) / ".reader" / "incoming"

    def tearDown(self):
        self._tmp.cleanup()

    def _snapshot_path(self):
        return self.incoming / "snapshot.json"

    def test_valid_snapshot_written_and_acknowledged(self):
        proc, replies = _run_host([_snapshot()], self.incoming)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(replies, [{"ok": True, "received": True, "blocks": 2}])
        written = json.loads(self._snapshot_path().read_text(encoding="utf-8"))
        self.assertEqual(written["source"], "chromeTab")
        self.assertEqual(written["blocks"][0]["content"], "标题")
        self.assertEqual(written["blocks"][1]["type"], "text")

    def test_selection_source_accepted(self):
        _, replies = _run_host(
            [_snapshot(source="selection", blocks=[{"type": "text", "index": 0, "content": "选中内容。"}])],
            self.incoming,
        )
        self.assertTrue(replies[0]["ok"])
        written = json.loads(self._snapshot_path().read_text(encoding="utf-8"))
        self.assertEqual(written["source"], "selection")

    def test_unknown_source_rejected(self):
        _, replies = _run_host([_snapshot(source="evil")], self.incoming)
        self.assertFalse(replies[0]["ok"])
        self.assertFalse(self._snapshot_path().exists())

    def test_oversized_block_is_truncated(self):
        blocks = [{"type": "text", "index": 0, "content": "x" * 20000}]
        _, replies = _run_host([_snapshot(blocks=blocks)], self.incoming)
        self.assertTrue(replies[0]["ok"])
        written = json.loads(self._snapshot_path().read_text(encoding="utf-8"))
        self.assertEqual(len(written["blocks"][0]["content"]), 12000)

    def test_total_characters_cap_rejected(self):
        blocks = [
            {"type": "text", "index": i, "content": "x" * 12000}
            for i in range(100)
        ]
        _, replies = _run_host([_snapshot(blocks=blocks)], self.incoming)
        self.assertFalse(replies[0]["ok"])
        self.assertIn("总字符数", replies[0]["error"])

    def test_illegal_block_type_rejected(self):
        blocks = [{"type": "script", "index": 0, "content": "<script>alert(1)</script>"}]
        _, replies = _run_host([_snapshot(blocks=blocks)], self.incoming)
        self.assertFalse(replies[0]["ok"])
        self.assertFalse(self._snapshot_path().exists())

    def test_malicious_url_rejected(self):
        blocks = [{"type": "image", "index": 0, "url": "file:///etc/passwd", "alt": "x"}]
        _, replies = _run_host([_snapshot(blocks=blocks)], self.incoming)
        self.assertFalse(replies[0]["ok"])

    def test_multiple_frames_processed(self):
        _, replies = _run_host([_snapshot(), _snapshot()], self.incoming)
        self.assertEqual(len(replies), 2)
        self.assertTrue(all(r["ok"] for r in replies))

    def test_script_tag_in_text_is_kept_as_plain_text(self):
        blocks = [{"type": "text", "index": 0, "content": "正常文本 <script>alert(1)</script> 结尾"}]
        _, replies = _run_host([_snapshot(blocks=blocks)], self.incoming)
        self.assertTrue(replies[0]["ok"])
        written = json.loads(self._snapshot_path().read_text(encoding="utf-8"))
        self.assertIn("<script>", written["blocks"][0]["content"])  # text-only, no HTML execution


if __name__ == "__main__":
    unittest.main()
