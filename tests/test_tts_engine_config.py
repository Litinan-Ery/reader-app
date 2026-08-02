"""P0-A: TTS 三引擎目录、进程内凭证、连接验证、会话锁定（无网络依赖）。"""

import unittest
from unittest.mock import patch

from backend.tts.engine_config import (
    ALL_ENGINE_IDS,
    ENGINE_ALIYUN_REALTIME,
    ENGINE_LOCAL_QWEN3,
    ENGINE_VOLCENGINE_V3,
    ERROR_CREDENTIALS_INVALID,
    ERROR_CREDENTIALS_MISSING,
    ERROR_ENGINE_UNAVAILABLE,
    ERROR_SESSION_NOT_FOUND,
    ERROR_VOICE_ID_MISSING,
    STATUS_CONNECTED,
    STATUS_INVALID,
    STATUS_UNAVAILABLE,
    STATUS_UNCONFIGURED,
    CredentialStore,
    get_catalog_entry,
    mask_credential,
    mask_error_message,
)
from backend.tts.registry import TTSEngineRegistry, SessionError
from backend.tts.validators import validate_aliyun, validate_volcengine


class CatalogTests(unittest.TestCase):
    def test_exactly_three_stable_engine_ids(self):
        self.assertEqual(
            list(ALL_ENGINE_IDS),
            [
                "local.qwen3.0_6b",
                "aliyun.qwen_tts_vc_realtime",
                "volcengine.doubao_voice_v3",
            ],
        )

    def test_local_engine_needs_no_credential_or_cloud_voice(self):
        entry = get_catalog_entry(ENGINE_LOCAL_QWEN3)
        self.assertFalse(entry.requires_credential)
        self.assertFalse(entry.requires_cloud_voice_id)
        self.assertEqual(entry.provider, "local")

    def test_cloud_engines_require_credential_and_voice_id(self):
        for engine_id in (ENGINE_ALIYUN_REALTIME, ENGINE_VOLCENGINE_V3):
            entry = get_catalog_entry(engine_id)
            self.assertTrue(entry.requires_credential)
            self.assertTrue(entry.requires_cloud_voice_id)

    def test_aliyun_endpoint_is_fixed_beijing_legacy_domain(self):
        entry = get_catalog_entry(ENGINE_ALIYUN_REALTIME)
        self.assertEqual(entry.model_id, "qwen3-tts-vc-realtime-2026-01-15")
        self.assertIn("dashscope.aliyuncs.com", entry.endpoint)
        self.assertNotIn("{WorkspaceId}", entry.endpoint)

    def test_unknown_engine_is_rejected(self):
        self.assertIsNone(get_catalog_entry("nope.unknown"))


class MaskingTests(unittest.TestCase):
    def test_credential_mask_keeps_last_four_only(self):
        value = "sk-abcdef1234567890"
        self.assertEqual(
            mask_credential(value),
            "*" * (len(value) - 4) + value[-4:],
        )
        self.assertEqual(mask_credential("abcdefghij"), "******ghij")
        # 极短值整体掩蔽，避免泄露
        self.assertEqual(mask_credential("abc"), "****")

    def test_credential_mask_handles_empty(self):
        self.assertEqual(mask_credential(""), "<empty>")
        self.assertEqual(mask_credential(None), "<empty>")

    def test_error_mask_allows_known_safe_phrases(self):
        self.assertIn("InvalidApiKey", mask_error_message("InvalidApiKey error"))
        self.assertIn("grant not found", mask_error_message("authenticate request: load grant: requested grant not found"))

    def test_error_mask_redacts_unknown_text(self):
        self.assertEqual(mask_error_message("something weird sk-abc123"), "连接失败（详情已脱敏）")


class CredentialStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = CredentialStore()

    def test_aliyun_accepts_api_key_only(self):
        self.store.set_credentials(ENGINE_ALIYUN_REALTIME, {"api_key": "sk-secret1234"})
        self.assertTrue(self.store.has_credentials(ENGINE_ALIYUN_REALTIME))
        # 非白名单字段被丢弃
        self.store.set_credentials(
            ENGINE_ALIYUN_REALTIME, {"api_key": "sk-a1", "app_id": "junk"}
        )
        self.assertNotIn("app_id", self.store.get_credentials(ENGINE_ALIYUN_REALTIME))

    def test_volcengine_requires_app_id_and_token(self):
        self.assertFalse(self.store.has_credentials(ENGINE_VOLCENGINE_V3))
        self.store.set_credentials(
            ENGINE_VOLCENGINE_V3, {"app_id": "123456", "access_token": "tok1234"}
        )
        self.assertTrue(self.store.has_credentials(ENGINE_VOLCENGINE_V3))
        self.store.set_credentials(ENGINE_VOLCENGINE_V3, {"app_id": "123456"})
        self.assertFalse(self.store.has_credentials(ENGINE_VOLCENGINE_V3))

    def test_local_engine_always_has_credentials(self):
        self.assertTrue(self.store.has_credentials(ENGINE_LOCAL_QWEN3))

    def test_mask_summary_never_leaks_full_value(self):
        self.store.set_credentials(
            ENGINE_ALIYUN_REALTIME, {"api_key": "sk-super-secret-9999"}
        )
        summary = self.store.mask_summary(ENGINE_ALIYUN_REALTIME)
        self.assertIn("9999", summary["api_key"])
        self.assertNotIn("super-secret", summary["api_key"])

    def test_clear_removes_credentials(self):
        self.store.set_credentials(
            ENGINE_ALIYUN_REALTIME, {"api_key": "sk-xyz"}
        )
        self.store.clear(ENGINE_ALIYUN_REALTIME)
        self.assertFalse(self.store.has_credentials(ENGINE_ALIYUN_REALTIME))


class _SessionAwareRegistry(TTSEngineRegistry):
    """Registry with a stubbed local engine (no MLX model load)."""

    def __init__(self):
        super().__init__()
        self._engines["mlx_qwen3_0.6b"] = object()
        self._active_engine = "mlx_qwen3_0.6b"


class SessionLockTests(unittest.IsolatedAsyncioTestCase):
    def test_begin_session_locks_local_engine(self):
        registry = _SessionAwareRegistry()
        result = registry.begin_session("run-1", ENGINE_LOCAL_QWEN3)
        self.assertTrue(result["ok"])
        self.assertEqual(result["engine_id"], ENGINE_LOCAL_QWEN3)
        self.assertIsNotNone(registry.resolve_engine_for_session("run-1"))

    def test_cloud_engine_lock_requires_voice_id(self):
        registry = _SessionAwareRegistry()
        # 无克隆音色 ID → VOICE_ID_MISSING（PRD：不得使用预设音色）
        result = registry.begin_session("run-2", ENGINE_ALIYUN_REALTIME)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], ERROR_VOICE_ID_MISSING)
        with self.assertRaises(SessionError) as cm:
            registry.resolve_engine_for_session("run-2")
        self.assertEqual(cm.exception.error_code, ERROR_SESSION_NOT_FOUND)

    def test_cloud_engine_lock_succeeds_with_voice_id(self):
        registry = _SessionAwareRegistry()
        result = registry.begin_session(
            "run-2b", ENGINE_ALIYUN_REALTIME, provider_voice_id="voice-xyz"
        )
        self.assertTrue(result["ok"])
        engine = registry.resolve_engine_for_session("run-2b")
        self.assertEqual(engine.engine_id, "aliyun.qwen_tts_vc_realtime")
        # 惰性实例被缓存复用
        self.assertIs(engine, registry.resolve_engine_for_session("run-2b"))

    def test_unknown_engine_lock_is_rejected(self):
        registry = _SessionAwareRegistry()
        result = registry.begin_session("run-3", "nope.unknown")
        self.assertFalse(result["ok"])

    def test_volcengine_engine_resolves_to_adapter(self):
        registry = _SessionAwareRegistry()
        result = registry.begin_session(
            "run-5", ENGINE_VOLCENGINE_V3, provider_voice_id="saturn_abc"
        )
        self.assertTrue(result["ok"])
        engine = registry.resolve_engine_for_session("run-5")
        self.assertEqual(engine.engine_id, "volcengine.doubao_voice_v3")

    def test_session_carries_provider_voice_id(self):
        registry = _SessionAwareRegistry()
        registry.begin_session(
            "run-6", ENGINE_ALIYUN_REALTIME, provider_voice_id="voice-abc"
        )
        session = registry.get_session("run-6")
        self.assertEqual(session["provider_voice_id"], "voice-abc")
        self.assertEqual(session["engine_id"], ENGINE_ALIYUN_REALTIME)

    def test_end_session_releases_lock(self):
        registry = _SessionAwareRegistry()
        registry.begin_session("run-4", ENGINE_LOCAL_QWEN3)
        self.assertTrue(registry.end_session("run-4"))
        with self.assertRaises(SessionError):
            registry.resolve_engine_for_session("run-4")

    def test_sessionless_generation_falls_back_to_active_engine(self):
        registry = _SessionAwareRegistry()
        self.assertIsNotNone(registry.resolve_engine_for_session(None))

    def test_catalog_reports_credential_configured(self):
        registry = _SessionAwareRegistry()
        catalog = registry.list_catalog()
        self.assertEqual(len(catalog), 3)
        by_id = {entry["engine_id"]: entry for entry in catalog}
        self.assertIn("local", by_id[ENGINE_LOCAL_QWEN3]["provider"])
        # 未注册本地状态时 local 为 None（未加载模型）
        self.assertIsNone(by_id[ENGINE_LOCAL_QWEN3]["local"])
        self.assertEqual(by_id[ENGINE_ALIYUN_REALTIME]["model_id"], "qwen3-tts-vc-realtime-2026-01-15")


class ValidatorTests(unittest.TestCase):
    """Monkeypatch probe_websocket so tests never touch the network."""

    def _patch_probe(self, result):
        return patch("backend.tts.validators.probe_websocket", return_value=result)

    def test_aliyun_missing_key_is_unconfigured(self):
        status, message, code = validate_aliyun("")
        self.assertEqual(status, STATUS_UNCONFIGURED)
        self.assertEqual(code, ERROR_CREDENTIALS_MISSING)

    def test_aliyun_handshake_401_means_invalid_key(self):
        from backend.tts.validators import ProbeResult
        with self._patch_probe(ProbeResult(401, False)):
            status, message, code = validate_aliyun("sk-bad")
        self.assertEqual(status, STATUS_INVALID)
        self.assertEqual(code, ERROR_CREDENTIALS_INVALID)

    def test_aliyun_handshake_101_means_connected(self):
        from backend.tts.validators import ProbeResult
        with self._patch_probe(ProbeResult(101, True, frame_received=True)):
            status, message, code = validate_aliyun("sk-good")
        self.assertEqual(status, STATUS_CONNECTED)

    def test_aliyun_network_error_is_unavailable_and_masked(self):
        from backend.tts.validators import ProbeResult
        with self._patch_probe(ProbeResult(0, False, detail="connect error: [Errno -2] Name or service not known")):
            status, message, code = validate_aliyun("sk-good")
        self.assertEqual(status, STATUS_UNAVAILABLE)
        self.assertEqual(code, ERROR_ENGINE_UNAVAILABLE)
        self.assertNotIn("sk-good", message)

    def test_volcengine_missing_credentials(self):
        status, message, code = validate_volcengine("", "tok")
        self.assertEqual(status, STATUS_UNCONFIGURED)

    def test_volcengine_401_is_invalid(self):
        from backend.tts.validators import ProbeResult
        with self._patch_probe(ProbeResult(403, False)):
            status, message, code = validate_volcengine("app1", "tok1")
        self.assertEqual(status, STATUS_INVALID)
        self.assertEqual(code, ERROR_CREDENTIALS_INVALID)

    def test_volcengine_101_is_connected(self):
        from backend.tts.validators import ProbeResult
        with self._patch_probe(ProbeResult(101, True)):
            status, message, code = validate_volcengine("app1", "tok1")
        self.assertEqual(status, STATUS_CONNECTED)

    def test_probe_headers_contain_no_plaintext_key_in_error_path(self):
        """连接失败路径下，返回消息不得回显凭证。"""
        from backend.tts.validators import ProbeResult
        with self._patch_probe(
            ProbeResult(0, False, detail="unexpected server echo: Bearer sk-leaked123")
        ):
            status, message, code = validate_aliyun("sk-leaked123")
        self.assertEqual(status, STATUS_UNAVAILABLE)
        self.assertNotIn("sk-leaked123", message)
        self.assertEqual(message, "连接失败（详情已脱敏）")


if __name__ == "__main__":
    unittest.main()
