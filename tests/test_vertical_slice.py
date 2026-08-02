import unittest
from pathlib import Path

from backend.parser.text_segmenter import segment_text
from backend.parser.pdf_parser import parse_pdf_content
from backend.server import INVALID_PARAMS, RPCHandler
from backend.tts.engine_base import TTSChunk
from backend.tts.mlx_qwen3_tts import (
    MLXQwen3TTSEngine,
    TTS_REPETITION_PENALTY,
)


VOICE_REFERENCE = "/Users/hna/content/voice/spk_1781260470.wav"


class _FakeEngine:
    async def generate_stream(self, config):
        self.config = config
        yield TTSChunk(
            audio_bytes=b"\x00\x00" * 2400,
            sample_rate=24000,
            duration_ms=100,
        )
        yield TTSChunk(
            audio_bytes=b"\x00\x00" * 4800,
            sample_rate=24000,
            duration_ms=200,
        )


class _FakeCappedEngine:
    async def generate_stream(self, config):
        self.config = config
        yield TTSChunk(
            audio_bytes=b"\x00\x00" * 2400,
            sample_rate=24000,
            duration_ms=100,
        )
        yield TTSChunk(
            audio_bytes=b"",
            sample_rate=24000,
            is_final=True,
            error=(
                "TTS generation exceeded the safe duration for this text; "
                "please retry the sentence"
            ),
        )


class _FakeRegistry:
    def __init__(self, engine=None):
        self.engine = engine or _FakeEngine()

    def get_active_engine(self):
        return self.engine

    def resolve_engine_for_session(self, session_id=None):
        # P0-A: 无 session_id 时回退全局 active 引擎（与真实注册表一致）
        return self.get_active_engine()


class TextAndVoiceContractTests(unittest.TestCase):
    def test_chinese_sentences_split_without_spaces(self):
        segments = segment_text(
            "这是第一句。这是第二句！这是第三句？",
            block_index=0,
            min_chars=1,
            max_chars=120,
        )
        self.assertEqual(
            [segment.text for segment in segments],
            ["这是第一句。", "这是第二句！", "这是第三句？"],
        )

    def test_selected_reference_audio_is_accepted(self):
        engine = MLXQwen3TTSEngine()
        self.assertEqual(engine._resolve_ref_audio(VOICE_REFERENCE), VOICE_REFERENCE)

    def test_default_voice_is_rejected(self):
        engine = MLXQwen3TTSEngine()
        with self.assertRaisesRegex(ValueError, "reference audio"):
            engine._resolve_ref_audio("default")

    def test_tts_generation_has_a_text_length_safety_cap(self):
        short_cap = MLXQwen3TTSEngine._max_tokens_for_text("短句。")
        long_cap = MLXQwen3TTSEngine._max_tokens_for_text("这是一段较长正文。" * 100)
        self.assertGreaterEqual(short_cap, 100)
        self.assertLessEqual(short_cap, 150)
        self.assertEqual(long_cap, 500)

    def test_voice_clone_uses_validated_repetition_penalty(self):
        self.assertEqual(TTS_REPETITION_PENALTY, 1.8)

    def test_native_text_pdf_preserves_readable_blocks(self):
        import fitz

        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "Native PDF paragraph for Reader App.")
        blocks = parse_pdf_content(document.tobytes(), "fixture.pdf")
        document.close()

        self.assertTrue(blocks)
        self.assertIn("Native PDF paragraph", " ".join(
            block.get("content", "") for block in blocks
        ))


class WebExtractionContractTests(unittest.TestCase):
    def test_virtualized_web_documents_are_scanned_to_a_stable_end(self):
        source = Path(
            "Sources/ReaderApp/Web/WebPageExtractor.swift"
        ).read_text(encoding="utf-8")

        self.assertIn("callAsyncJavaScript", source)
        self.assertIn("width: 1200, height: 12000", source)
        self.assertIn("[data-block-type][data-record-id]", source)
        self.assertIn("stableEndPasses", source)
        self.assertIn("reverseSteps", source)
        self.assertIn("reconciliationComplete", source)
        self.assertIn("scanIncomplete", source)
        self.assertNotIn(
            "webView.evaluateJavaScript(Self.extractionJavaScript)",
            source,
        )


class StreamingContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_non_stream_request_rejects_missing_voice_before_model_load(self):
        response = await RPCHandler()._tts_generate({"text": "测试"}, req_id=7)
        self.assertEqual(response["error"]["code"], INVALID_PARAMS)

    async def test_stream_emits_multiple_chunks_and_summary(self):
        handler = RPCHandler()
        handler._registry = _FakeRegistry()
        handler._registry_ready = True

        chunks = [
            chunk
            async for chunk in handler.stream_tts({
                "text": "这是流式测试。",
                "voice_profile_id": VOICE_REFERENCE,
            })
        ]

        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0]["chunk_index"], 0)
        self.assertIsNotNone(chunks[0]["first_audio_ms"])
        self.assertEqual(chunks[1]["chunk_index"], 1)
        self.assertIsNone(chunks[1]["first_audio_ms"])
        self.assertEqual(handler._last_stream_summary["duration_ms"], 300)
        self.assertEqual(
            handler._registry.engine.config.voice_profile_id,
            VOICE_REFERENCE,
        )

    async def test_safe_duration_cap_truncates_one_segment_without_aborting(self):
        handler = RPCHandler()
        handler._registry = _FakeRegistry(_FakeCappedEngine())
        handler._registry_ready = True

        chunks = [
            chunk
            async for chunk in handler.stream_tts({
                "text": "这是一段会触发安全上限的测试。",
                "voice_profile_id": VOICE_REFERENCE,
            })
        ]

        self.assertEqual(len(chunks), 1)
        self.assertEqual(handler._last_stream_summary["chunk_count"], 1)
        self.assertTrue(handler._last_stream_summary["truncated"])
        self.assertIn(
            "safe duration",
            handler._last_stream_summary["warning"],
        )


if __name__ == "__main__":
    unittest.main()
