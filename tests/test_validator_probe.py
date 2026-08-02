"""验证探针：错误分类 + 瞬态失败自动重试（零外网，mock ws_probe）。"""

import asyncio
import socket
import unittest
from unittest.mock import patch

from backend.tts.validators import (
    PROBE_RETRY_DELAY_SEC,
    PROBE_RETRIES,
    PROBE_TIMEOUT_SEC,
    ProbeResult,
    probe_websocket,
    validate_aliyun,
)
from backend.tts.ws_client import WebSocketError, classify_connect_error


class ProbeRetryTests(unittest.TestCase):
    """非鉴权失败重试 1 次；成功/鉴权失败不重试。"""

    def _patch_ws_probe(self, side_effect):
        return patch("backend.tts.validators.ws_probe", side_effect=side_effect)

    def test_transient_failure_recovers_on_retry(self):
        """第一次网络失败、第二次成功 → 返回 connected（重试自愈）。"""
        calls = []

        async def flaky_probe(url, headers, timeout=8.0, payload=None):
            calls.append(1)
            if len(calls) == 1:
                raise WebSocketError("连接失败: [Errno 61] Connection refused")
            return True, 101, "connected"

        with self._patch_ws_probe(flaky_probe):
            result = probe_websocket("ws://127.0.0.1:1/x", {})
        self.assertEqual(len(calls), 2)
        self.assertTrue(result.handshake_ok)
        self.assertEqual(result.handshake_status, 101)

    def test_persistent_failure_retries_once_then_reports(self):
        calls = []

        async def always_fail(url, headers, timeout=8.0, payload=None):
            calls.append(1)
            raise WebSocketError("连接失败: boom")

        with self._patch_ws_probe(always_fail):
            result = probe_websocket("ws://127.0.0.1:1/x", {})
        self.assertEqual(len(calls), PROBE_RETRIES + 1)
        self.assertFalse(result.handshake_ok)

    def test_auth_failure_does_not_retry(self):
        """401/403 是鉴权错误，重试无意义 → 只探 1 次。"""
        from backend.tts.ws_client import WebSocketHandshakeError

        calls = []

        async def auth_fail(url, headers, timeout=8.0, payload=None):
            calls.append(1)
            raise WebSocketHandshakeError(401, "unauthorized")

        with self._patch_ws_probe(auth_fail):
            result = probe_websocket("ws://127.0.0.1:1/x", {})
        self.assertEqual(len(calls), 1)
        self.assertEqual(result.handshake_status, 401)

    def test_validate_aliyun_uses_retrying_probe(self):
        """validate_aliyun 走同一重试探针（成功路径不受影响）。"""
        from backend.tts.validators import ProbeResult as PR

        with patch("backend.tts.validators.probe_websocket",
                   return_value=PR(101, True, frame_received=True)) as mock:
            status, message, code = validate_aliyun("sk-good")
        self.assertEqual(status, "connected")
        mock.assert_called_once()


class ErrorClassificationTests(unittest.TestCase):
    """网络错误按类型分类，避免一律“详情已脱敏”。"""

    def _ws_error_from(self, cause):
        """构造带原因链的 WebSocketError（模拟 ws_client 的 `from exc`）。"""
        err = WebSocketError("连接失败: %s" % cause)
        err.__cause__ = cause
        return err

    def test_timeout_classified(self):
        exc = self._ws_error_from(asyncio.TimeoutError())
        text = classify_connect_error(exc, 15.0)
        self.assertIn("连接超时", text)
        self.assertIn("15", text)

    def test_dns_classified(self):
        exc = self._ws_error_from(socket.gaierror(-2, "Name or service not known"))
        text = classify_connect_error(exc, 15.0)
        self.assertIn("DNS", text)

    def test_connection_refused_classified(self):
        exc = self._ws_error_from(ConnectionRefusedError(61, "Connection refused"))
        text = classify_connect_error(exc, 15.0)
        self.assertIn("拒绝连接", text)

    def test_unknown_error_keeps_message_for_caller(self):
        exc = self._ws_error_from(RuntimeError("weird"))
        text = classify_connect_error(exc, 15.0)
        self.assertIn("weird", text)

    def test_probe_result_carries_classified_detail(self):
        """probe_websocket 失败时 detail 为分类文案（可读）。"""

        async def timeout_probe(url, headers, timeout=8.0, payload=None):
            raise WebSocketError("连接失败: timeout") from asyncio.TimeoutError()

        with patch("backend.tts.validators.ws_probe", side_effect=timeout_probe):
            result = probe_websocket("ws://127.0.0.1:1/x", {}, retries=0)
        self.assertIn("连接超时", result.detail)


class TimeoutDefaultsTests(unittest.TestCase):
    def test_probe_timeout_default_is_15s(self):
        self.assertEqual(PROBE_TIMEOUT_SEC, 15.0)

    def test_retry_defaults(self):
        self.assertEqual(PROBE_RETRIES, 1)
        self.assertEqual(PROBE_RETRY_DELAY_SEC, 1.0)


if __name__ == "__main__":
    unittest.main()
