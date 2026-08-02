"""P1: 云端音色生成（voice_enroll）契约测试（mock HTTP，零外网）。"""

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from backend.tts.engine_config import (
    ALIYUN_ENROLL_ENDPOINT,
    ALIYUN_ENROLL_MODEL,
    ALIYUN_MODEL_ID,
    ERROR_CREDENTIALS_INVALID,
    ERROR_ENROLL_AUDIO_INVALID,
    ERROR_ENGINE_UNAVAILABLE,
)
from backend.voice_profile.cloud_enroll import enroll_voice

SR = 24000


def _write_tone(path, seconds, sr=SR, freq=220.0, amplitude=0.5, silence_ratio=0.0):
    """写一段拟语音 WAV：1.5s AM 调制正弦 + 0.3s 间隙循环。

    间隙帧保证 estimate_noise_level（帧 RMS 第 10 百分位）落在低能量区，
    避免纯正弦被误判为底噪；silence_ratio>0 时改写为“语音+尾部静音”
    （用于质量闸门拒绝测试）。
    """
    import soundfile as sf

    n_total = int(seconds * sr)
    if silence_ratio > 0:
        speech_n = int(n_total * (1 - silence_ratio))
        t = np.arange(n_total) / sr
        x = np.zeros(n_total, dtype=np.float32)
        x[:speech_n] = (
            amplitude * np.sin(2 * np.pi * freq * t[:speech_n])
        ).astype(np.float32)
    else:
        speech_n, gap_n = int(1.5 * sr), int(0.3 * sr)
        blocks = []
        produced = 0
        while produced < n_total:
            t = np.arange(speech_n) / sr
            am = 0.5 + 0.5 * np.sin(2 * np.pi * 4.0 * t)  # 4Hz 幅度调制
            blocks.append(
                (amplitude * am * np.sin(2 * np.pi * freq * t)).astype(np.float32)
            )
            blocks.append(np.zeros(gap_n, dtype=np.float32))
            produced += speech_n + gap_n
        x = np.concatenate(blocks)[:n_total]
        if len(x) < n_total:
            x = np.pad(x, (0, n_total - len(x)))
    sf.write(path, x, sr, subtype="PCM_16")
    return path


class FakeResponse:
    def __init__(self, status, body: bytes):
        self.status = status
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def _http_error(code: int, body: bytes):
    """构造真实 urllib.error.HTTPError（可被 urlopen 的 except 捕获）。"""
    import urllib.error

    return urllib.error.HTTPError(
        ALIYUN_ENROLL_ENDPOINT, code, "err", {}, io.BytesIO(body)
    )


def _ok_response(voice_id="qwen3-tts-vc-realtime-2026-01-15-myvoice-abc123"):
    return FakeResponse(
        200,
        json.dumps(
            {"output": {"voice": voice_id, "target_model": ALIYUN_MODEL_ID}}
        ).encode(),
    )


class EnrollHappyPathTests(unittest.TestCase):
    """成功路径：请求体契约 + 返回 voice_id + 临时文件清理。"""

    def _run_success(self, seconds=12.0):
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["headers"] = {k: v for k, v in request.header_items()}
            captured["url"] = request.full_url
            captured["timeout"] = timeout
            return _ok_response()

        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "voice.wav"), seconds)
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                side_effect=fake_urlopen,
            ) as mock:
                result = enroll_voice("sk-test", tone, tmp_dir=tmp)
        return result, captured, mock

    def test_success_returns_voice_id(self):
        result, captured, _ = self._run_success()
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["voice_id"].endswith("abc123"))
        self.assertEqual(result["target_model"], ALIYUN_MODEL_ID)
        self.assertFalse(result["error_code"])
        # 消息只含脱敏值（末四位）
        self.assertIn("c123", result["message"])
        self.assertNotIn("myvoice-", result["message"])

    def test_request_contract(self):
        _, captured, _ = self._run_success()
        body = captured["body"]
        self.assertEqual(body["model"], ALIYUN_ENROLL_MODEL)
        self.assertEqual(body["input"]["action"], "create")
        self.assertEqual(body["input"]["target_model"], ALIYUN_MODEL_ID)
        self.assertEqual(body["input"]["preferred_name"], "readerapp")
        data_uri = body["input"]["audio"]["data"]
        self.assertTrue(data_uri.startswith("data:audio/wav;base64,"))
        # 上传内容必须是可解码的 WAV
        wav_bytes = base64.b64decode(data_uri.split(",", 1)[1])
        import soundfile as sf

        info = sf.info(io.BytesIO(wav_bytes))
        self.assertEqual(info.samplerate, SR)
        self.assertEqual(info.channels, 1)
        # 端点与鉴权头
        self.assertEqual(captured["url"], ALIYUN_ENROLL_ENDPOINT)
        headers = {k.lower(): v for k, v in captured["headers"].items()}
        self.assertEqual(headers.get("authorization"), "Bearer sk-test")
        self.assertEqual(headers.get("content-type"), "application/json")

    def test_preferred_name_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            captured = {}

            def fake_urlopen(request, timeout=None):
                captured["body"] = json.loads(request.data.decode("utf-8"))
                return _ok_response()

            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                side_effect=fake_urlopen,
            ):
                enroll_voice("sk-test", tone, preferred_name="mysound", tmp_dir=tmp)
        self.assertEqual(captured["body"]["input"]["preferred_name"], "mysound")

    def test_long_recording_is_segmented_below_60s(self):
        """>60 秒素材必须切段：上传内容不超过 60 秒。"""
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _ok_response()

        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "long.wav"), 90.0)
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                side_effect=fake_urlopen,
            ):
                result = enroll_voice("sk-test", tone, tmp_dir=tmp)
        self.assertEqual(result["status"], "ok")
        data_uri = captured["body"]["input"]["audio"]["data"]
        wav_bytes = base64.b64decode(data_uri.split(",", 1)[1])
        import soundfile as sf

        info = sf.info(io.BytesIO(wav_bytes))
        self.assertLessEqual(info.frames / info.samplerate, 60.0)
        self.assertGreaterEqual(info.frames / info.samplerate, 8.0)

    def test_temp_wav_is_cleaned(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            before = set(Path(tmp).iterdir())
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                return_value=_ok_response(),
            ):
                enroll_voice("sk-test", tone, tmp_dir=tmp)
            after = set(Path(tmp).iterdir())
        self.assertEqual(before, after)  # 临时文件已删除


class EnrollFailureTests(unittest.TestCase):
    """错误映射与本地闸门。"""

    def _run(self, tone_path, api_key="sk-test"):
        with tempfile.TemporaryDirectory() as tmp:
            return enroll_voice(api_key, tone_path, tmp_dir=tmp)

    def test_missing_api_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            result = enroll_voice("", tone, tmp_dir=tmp)
        self.assertEqual(result["error_code"], ERROR_CREDENTIALS_INVALID)

    def test_missing_file(self):
        result = self._run("/nonexistent/voice.wav")
        self.assertEqual(result["error_code"], ERROR_ENROLL_AUDIO_INVALID)

    def test_unsupported_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "voice.zip"
            p.write_bytes(b"nope")
            result = self._run(str(p))
        self.assertEqual(result["error_code"], ERROR_ENROLL_AUDIO_INVALID)

    def test_too_short(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 3.0)
            result = self._run(tone)
        self.assertEqual(result["error_code"], ERROR_ENROLL_AUDIO_INVALID)

    def test_silent_recording_rejected_by_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0, silence_ratio=0.9)
            result = self._run(tone)
        self.assertEqual(result["error_code"], ERROR_ENROLL_AUDIO_INVALID)
        self.assertIn("静音", result["message"])

    def test_http_401_maps_to_credentials_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                side_effect=_http_error(401, b'{"message":"InvalidApiKey"}'),
            ):
                result = enroll_voice("sk-bad", tone, tmp_dir=tmp)
        self.assertEqual(result["error_code"], ERROR_CREDENTIALS_INVALID)
        self.assertIn("401", result["message"])

    def test_http_400_maps_to_enroll_audio_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                side_effect=_http_error(
                    400, b'{"code":"InvalidParameter","message":"audio too noisy"}'
                ),
            ):
                result = enroll_voice("sk-test", tone, tmp_dir=tmp)
        self.assertEqual(result["error_code"], ERROR_ENROLL_AUDIO_INVALID)

    def test_http_500_maps_to_engine_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                side_effect=_http_error(500, b"oops"),
            ):
                result = enroll_voice("sk-test", tone, tmp_dir=tmp)
        self.assertEqual(result["error_code"], ERROR_ENGINE_UNAVAILABLE)

    def test_network_error_maps_to_engine_unavailable(self):
        import urllib.error

        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                side_effect=urllib.error.URLError("connection refused"),
            ):
                result = enroll_voice("sk-test", tone, tmp_dir=tmp)
        self.assertEqual(result["error_code"], ERROR_ENGINE_UNAVAILABLE)

    def test_server_response_without_voice_id_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                return_value=FakeResponse(200, b'{"output":{}}'),
            ):
                result = enroll_voice("sk-test", tone, tmp_dir=tmp)
        self.assertEqual(result["error_code"], ERROR_ENGINE_UNAVAILABLE)

    def test_garbage_response_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tone = _write_tone(str(Path(tmp) / "v.wav"), 12.0)
            with patch(
                "backend.voice_profile.cloud_enroll.urllib.request.urlopen",
                return_value=FakeResponse(200, b"<html>gateway</html>"),
            ):
                result = enroll_voice("sk-test", tone, tmp_dir=tmp)
        self.assertEqual(result["error_code"], ERROR_ENGINE_UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
