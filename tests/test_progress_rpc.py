"""P0-B: 阅读进度持久化 RPC 契约测试（save/get，零外网）。"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.config import BASE_DIR
from backend.server import RPCHandler


def _run(coro):
    return asyncio.run(coro)


class ProgressRPCTests(unittest.TestCase):
    """save_progress 落盘 → get_progress 还原（来源标识 + 内容指纹）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake_progress = Path(self.tmp.name) / "progress.json"
        patcher = patch("backend.server.PROGRESS_FILE", self.fake_progress)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.handler = RPCHandler()

    def test_save_then_get_roundtrip(self):
        resp = _run(self.handler.dispatch("save_progress", {
            "fingerprint": "fp-doc-001",
            "segment_index": 42,
            "title": "测试文档",
            "source_url": "file:///tmp/test.md",
            "language": "zh",
            "elapsed_ms": 1234,
            "total_duration_estimate_ms": 90000,
            "updated_at": "2026-08-02T04:00:00+00:00",
        }, "req-1"))
        self.assertTrue(resp["result"]["saved"])
        self.assertTrue(self.fake_progress.exists())

        resp = _run(self.handler.dispatch("get_progress", {
            "fingerprint": "fp-doc-001",
        }, "req-2"))
        result = resp["result"]
        self.assertTrue(result["found"])
        self.assertEqual(result["segment_index"], 42)
        self.assertEqual(result["title"], "测试文档")
        self.assertEqual(result["source_url"], "file:///tmp/test.md")

    def test_get_unknown_fingerprint_returns_not_found(self):
        resp = _run(self.handler.dispatch("get_progress", {
            "fingerprint": "fp-missing",
        }, "req-1"))
        self.assertFalse(resp["result"]["found"])
        self.assertEqual(resp["result"]["position"], 0)

    def test_get_without_fingerprint_is_error(self):
        resp = _run(self.handler.dispatch("get_progress", {}, "req-1"))
        self.assertIn("error", resp)

    def test_save_overwrites_same_fingerprint(self):
        _run(self.handler.dispatch("save_progress", {
            "fingerprint": "fp-a", "segment_index": 5,
            "title": "t", "source_url": "u", "language": "zh",
        }, "r1"))
        _run(self.handler.dispatch("save_progress", {
            "fingerprint": "fp-a", "segment_index": 9,
            "title": "t", "source_url": "u", "language": "zh",
        }, "r2"))
        resp = _run(self.handler.dispatch("get_progress", {
            "fingerprint": "fp-a",
        }, "r3"))
        self.assertEqual(resp["result"]["segment_index"], 9)

    def test_multiple_documents_are_isolated(self):
        for fp, idx in [("fp-1", 3), ("fp-2", 7)]:
            _run(self.handler.dispatch("save_progress", {
                "fingerprint": fp, "segment_index": idx,
                "title": "t", "source_url": "u", "language": "zh",
            }, "r"))
        self.assertEqual(
            _run(self.handler.dispatch("get_progress", {"fingerprint": "fp-1"}, "r"))[
                "result"]["segment_index"], 3)
        self.assertEqual(
            _run(self.handler.dispatch("get_progress", {"fingerprint": "fp-2"}, "r"))[
                "result"]["segment_index"], 7)

    def test_corrupt_progress_file_recovers(self):
        self.fake_progress.write_text("{not-json", encoding="utf-8")
        resp = _run(self.handler.dispatch("get_progress", {
            "fingerprint": "fp-x",
        }, "r"))
        self.assertFalse(resp["result"]["found"])
        # 再保存应能重建文件
        resp = _run(self.handler.dispatch("save_progress", {
            "fingerprint": "fp-x", "segment_index": 1,
            "title": "t", "source_url": "u", "language": "zh",
        }, "r"))
        self.assertTrue(resp["result"]["saved"])


if __name__ == "__main__":
    unittest.main()
