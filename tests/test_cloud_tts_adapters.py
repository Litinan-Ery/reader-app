"""P0-C: 云端 TTS 适配器契约测试（本地 mock WebSocket 服务器，零外网）。"""

import asyncio
import base64
import hashlib
import json
import struct
import unittest
from typing import List, Optional

from backend.tts.aliyun_qwen_tts_vc_realtime import (
    AliyunQwenTTSVCRealtimeEngine,
)
from backend.tts.engine_base import TTSConfig
from backend.tts.engine_config import (
    ERROR_CREDENTIALS_INVALID,
    ERROR_VOICE_ID_MISSING,
    credential_store,
)
from backend.tts.volcengine_doubao_voice import (
    EVENT_SESSION_FINISHED,
    MSG_AUDIO_ONLY_RESPONSE,
    MSG_ERROR,
    MSG_FULL_SERVER_RESPONSE,
    VolcengineDoubaoVoiceEngine,
    parse_server_packet,
)
from backend.tts.ws_client import WebSocketClient, WebSocketHandshakeError

PCM_BYTES = b"\x00\x01\x02\x03" * 2400  # 200ms @ 24kHz s16 mono


# ---------------------------------------------------------------------------
# Mock WebSocket server (server→client unmasked; client→server masked)
# ---------------------------------------------------------------------------
class MockWSServer:
    def __init__(self, handler, skip_handshake: bool = False):
        self.handler = handler
        self.skip_handshake = skip_handshake
        self.server = None
        self.port = 0
        self.received: List[dict] = []

    async def start(self):
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    @property
    def url(self):
        return "ws://127.0.0.1:%d/tts" % self.port

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    async def _client(self, reader, writer):
        try:
            if not self.skip_handshake:
                await self._handshake(reader, writer)
            await self.handler(self, reader, writer)
        except (ConnectionResetError, asyncio.IncompleteReadError, OSError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    async def _handshake(reader, writer):
        head = bytearray()
        while b"\r\n\r\n" not in head:
            head += await reader.read(4096)
        key = None
        for line in head.decode().split("\r\n"):
            if line.lower().startswith("sec-websocket-key:"):
                key = line.split(":", 1)[1].strip()
        accept = base64.b64encode(
            hashlib.sha1(
                (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()
            ).digest()
        ).decode()
        writer.write(
            ("HTTP/1.1 101 Switching Protocols\r\n"
             "Upgrade: websocket\r\nConnection: Upgrade\r\n"
             "Sec-WebSocket-Accept: %s\r\n\r\n" % accept).encode()
        )
        await writer.drain()

    # ---- helpers ---------------------------------------------------------
    async def send_text(self, writer, text: str):
        data = text.encode()
        length = len(data)
        if length < 126:
            header = bytes([0x81, length])
        elif length < 65536:
            header = bytes([0x81, 126]) + struct.pack(">H", length)
        else:
            header = bytes([0x81, 127]) + struct.pack(">Q", length)
        writer.write(header + data)
        await writer.drain()

    async def send_binary(self, writer, data: bytes):
        length = len(data)
        if length < 126:
            header = bytes([0x82, length])
        elif length < 65536:
            header = bytes([0x82, 126]) + struct.pack(">H", length)
        else:
            header = bytes([0x82, 127]) + struct.pack(">Q", length)
        writer.write(header + data)
        await writer.drain()

    async def recv_message(self, reader) -> bytes:
        header = await reader.readexactly(2)
        opcode = header[0] & 0x0F
        length = header[1] & 0x7F
        if length == 126:
            length = struct.unpack(">H", await reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", await reader.readexactly(8))[0]
        mask = await reader.readexactly(4)
        payload = await reader.readexactly(length)
        return bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def make_tts_config(text="测试文本", voice_id="voice-clone-001"):
    return TTSConfig(
        text=text,
        voice_profile_id="",
        speed=1.0,
        sample_rate=24000,
        provider_voice_id=voice_id,
        request_id="req-1",
    )


# ---------------------------------------------------------------------------
# 阿里云 Qwen3-TTS-VC-Realtime（Qwen-TTS Realtime 协议）
# ---------------------------------------------------------------------------
async def aliyun_happy_path(server, reader, writer):
    await server.send_text(writer, json.dumps(
        {"type": "session.created",
         "session": {"model": "qwen3-tts-vc-realtime-2026-01-15"}}
    ))
    # 等待 session.update / input_text_buffer.append / input_text_buffer.commit
    events = []
    for _ in range(3):
        payload = await server.recv_message(reader)
        events.append(json.loads(payload))
    server.received.extend(events)

    delta = base64.b64encode(PCM_BYTES).decode()
    await server.send_text(writer, json.dumps(
        {"type": "response.created", "response_id": "r1"}
    ))
    await server.send_text(writer, json.dumps(
        {"type": "response.audio.delta", "response_id": "r1", "delta": delta}
    ))
    await server.send_text(writer, json.dumps(
        {"type": "response.audio.delta", "response_id": "r1", "delta": delta}
    ))
    await server.send_text(writer, json.dumps(
        {"type": "response.audio.done", "response_id": "r1"}
    ))
    await server.send_text(writer, json.dumps(
        {"type": "response.done", "response": {"id": "r1"}}
    ))
    # 等待 session.finish 收尾，回 session.finished
    payload = await server.recv_message(reader)
    server.received.append(json.loads(payload))
    await server.send_text(writer, json.dumps({"type": "session.finished"}))


class AliyunAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def _run(self, server_handler, text="测试文本"):
        server = MockWSServer(server_handler)
        await server.start()
        credential_store.set_credentials("aliyun.qwen_tts_vc_realtime", {"api_key": "sk-test"})
        engine = AliyunQwenTTSVCRealtimeEngine(ws_url=server.url)
        try:
            chunks = [
                c async for c in engine.generate_stream(make_tts_config(text=text))
            ]
        finally:
            await server.stop()
        return chunks, server

    async def test_happy_path_streams_pcm_chunks(self):
        chunks, server = await self._run(aliyun_happy_path)
        self.assertEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertFalse(chunk.error)
            self.assertEqual(chunk.sample_rate, 24000)
            self.assertEqual(chunk.audio_bytes, PCM_BYTES)
            self.assertGreater(chunk.duration_ms, 0)
        # 请求协议断言（Qwen-TTS Realtime）：session.update 锁定克隆音色并配置
        # 输出格式；input_text_buffer.append 注入文本；commit 立即合成；
        # 收尾发 session.finish
        events = server.received
        session_update = next(e for e in events if e["type"] == "session.update")
        self.assertEqual(session_update["session"]["voice"], "voice-clone-001")
        self.assertEqual(session_update["session"]["mode"], "server_commit")
        self.assertEqual(session_update["session"]["language_type"], "Auto")
        self.assertEqual(session_update["session"]["response_format"], "pcm")
        self.assertEqual(session_update["session"]["sample_rate"], 24000)
        # 旧对话式协议字段（modalities/turn_detection）不得出现
        self.assertNotIn("modalities", session_update["session"])
        self.assertNotIn("turn_detection", session_update["session"])
        append = next(e for e in events if e["type"] == "input_text_buffer.append")
        self.assertEqual(append["text"], "测试文本")
        self.assertTrue(any(e["type"] == "input_text_buffer.commit" for e in events))
        self.assertTrue(any(e["type"] == "session.finish" for e in events))
        # 对话式协议事件不得出现（与 Qwen-Audio-Realtime 不兼容）
        self.assertFalse(any(e["type"] == "conversation.item.create" for e in events))
        self.assertFalse(any(e["type"] == "response.create" for e in events))
        # 所有客户端事件都带 event_id
        for e in events:
            self.assertIn("event_id", e)

    async def test_missing_voice_id_fails_without_connection(self):
        credential_store.set_credentials("aliyun.qwen_tts_vc_realtime", {"api_key": "sk-test"})
        engine = AliyunQwenTTSVCRealtimeEngine(ws_url="ws://127.0.0.1:1/tts")
        config = make_tts_config(voice_id="")
        chunks = [c async for c in engine.generate_stream(config)]
        self.assertTrue(chunks[0].error.startswith(ERROR_VOICE_ID_MISSING))

    async def test_error_event_rejected(self):
        async def handler(server, reader, writer):
            await server.send_text(writer, json.dumps({"type": "session.created"}))
            for _ in range(3):
                await server.recv_message(reader)
            await server.send_text(writer, json.dumps({
                "type": "error",
                "error": {"type": "invalid_request_error", "code": "invalid_value",
                          "message": "Cannot create response while another response is in progress."},
            }))
        chunks, _ = await self._run(handler)
        self.assertEqual(len(chunks), 1)
        self.assertIn("请求被拒绝", chunks[0].error)

    async def test_connection_closed_before_done_reported(self):
        async def handler(server, reader, writer):
            await server.send_text(writer, json.dumps({"type": "session.created"}))
            for _ in range(3):
                await server.recv_message(reader)
            # 发一段音频后直接关闭，不发 response.done
            delta = base64.b64encode(PCM_BYTES).decode()
            await server.send_text(writer, json.dumps({
                "type": "response.audio.delta", "delta": delta
            }))
        chunks, _ = await self._run(handler)
        self.assertEqual(len(chunks), 2)  # 1 个音频 + 1 个错误
        self.assertIn("会话在合成完成前关闭", chunks[-1].error)


    async def test_cancel_returns_request_cancelled(self):
        async def handler(server, reader, writer):
            await server.send_text(writer, json.dumps({"type": "session.created"}))
            for _ in range(3):
                await server.recv_message(reader)
            # 持续发音频，等待客户端取消后连接关闭
            delta = base64.b64encode(PCM_BYTES).decode()
            try:
                while True:
                    await server.send_text(writer, json.dumps(
                        {"type": "response.audio.delta", "delta": delta}))
                    await asyncio.sleep(0.01)
            except (ConnectionResetError, asyncio.IncompleteReadError, OSError):
                pass

        server = MockWSServer(handler)
        await server.start()
        credential_store.set_credentials("aliyun.qwen_tts_vc_realtime", {"api_key": "sk-test"})
        engine = AliyunQwenTTSVCRealtimeEngine(ws_url=server.url)
        gen = engine.generate_stream(make_tts_config())
        chunks = []
        try:
            first = await gen.__anext__()
            chunks.append(first)
            await engine.cancel()
            async for chunk in gen:
                chunks.append(chunk)
        finally:
            await server.stop()
        self.assertGreaterEqual(len(chunks), 1)
        self.assertTrue(chunks[-1].error.startswith("REQUEST_CANCELLED"))


# ---------------------------------------------------------------------------
# 火山引擎 V3 单向流式
# ---------------------------------------------------------------------------
def volc_frame(msg_type: int, event: int, payload: bytes, with_session=True) -> bytes:
    head = bytes([0x11, msg_type, 0x10, 0x00])
    body = struct.pack(">i", event)
    if with_session:
        session = b"session-1"
        body += struct.pack(">I", len(session)) + session
    body += struct.pack(">I", len(payload)) + payload
    return head + body


async def volc_happy_path(server, reader, writer):
    raw = await server.recv_message(reader)
    server.received.append(raw)
    # SendText 帧断言在测试里做；服务端依次回 350 / 352×2 / 351 / 152
    await server.send_binary(writer, volc_frame(
        MSG_FULL_SERVER_RESPONSE, 350, json.dumps({"text": "测试文本"}).encode()))
    await server.send_binary(writer, volc_frame(
        MSG_AUDIO_ONLY_RESPONSE, 352, PCM_BYTES))
    await server.send_binary(writer, volc_frame(
        MSG_AUDIO_ONLY_RESPONSE, 352, PCM_BYTES))
    await server.send_binary(writer, volc_frame(
        MSG_FULL_SERVER_RESPONSE, 351, b"{}"))
    await server.send_binary(writer, volc_frame(
        MSG_FULL_SERVER_RESPONSE, EVENT_SESSION_FINISHED,
        json.dumps({"code": 0, "message": "ok"}).encode()))
    # 等待 FinishConnection 帧（best-effort，不强制）
    try:
        await asyncio.wait_for(server.recv_message(reader), timeout=2)
    except asyncio.TimeoutError:
        pass


class VolcengineAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def _run(self, server_handler, voice_id="saturn_clone_abc", text="测试文本"):
        server = MockWSServer(server_handler)
        await server.start()
        credential_store.set_credentials(
            "volcengine.doubao_voice_v3",
            {"app_id": "123456", "access_token": "tok-secret"},
        )
        engine = VolcengineDoubaoVoiceEngine(ws_url=server.url)
        try:
            chunks = [
                c async for c in engine.generate_stream(
                    make_tts_config(text=text, voice_id=voice_id)
                )
            ]
        finally:
            await server.stop()
        return chunks, server

    def _assert_send_text(self, raw: bytes):
        # 帧头 + uint32 负载长度 + JSON
        self.assertEqual(raw[:4], bytes([0x11, 0x10, 0x10, 0x00]))
        size = struct.unpack(">I", raw[4:8])[0]
        payload = json.loads(raw[8:8 + size].decode())
        return payload

    async def test_happy_path_streams_pcm_chunks(self):
        chunks, server = await self._run(volc_happy_path)
        self.assertEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertFalse(chunk.error)
            self.assertEqual(chunk.audio_bytes, PCM_BYTES)
            self.assertEqual(chunk.sample_rate, 24000)
        payload = self._assert_send_text(server.received[0])
        self.assertEqual(payload["req_params"]["speaker"], "saturn_clone_abc")
        self.assertEqual(payload["req_params"]["audio_params"]["format"], "pcm")
        self.assertEqual(payload["req_params"]["audio_params"]["sample_rate"], 24000)
        # saturn_ 复刻音色带 model 参数
        self.assertEqual(payload["req_params"]["model"], "seed-tts-2.0-standard")

    async def test_missing_voice_id_fails_fast(self):
        credential_store.set_credentials(
            "volcengine.doubao_voice_v3",
            {"app_id": "123456", "access_token": "tok-secret"},
        )
        engine = VolcengineDoubaoVoiceEngine(ws_url="ws://127.0.0.1:1/tts")
        chunks = [c async for c in engine.generate_stream(make_tts_config(voice_id=""))]
        self.assertTrue(chunks[0].error.startswith(ERROR_VOICE_ID_MISSING))

    async def test_session_failed_reported(self):
        async def handler(server, reader, writer):
            await server.recv_message(reader)
            await server.send_binary(writer, volc_frame(
                MSG_FULL_SERVER_RESPONSE, 153,
                json.dumps({"code": 40000, "message": "resource id is mismatched"}).encode()))
        chunks, _ = await self._run(handler)
        self.assertEqual(len(chunks), 1)
        self.assertIn("SessionFailed", chunks[0].error)

    async def test_error_frame_reported(self):
        async def handler(server, reader, writer):
            await server.recv_message(reader)
            head = bytes([0x11, MSG_ERROR, 0x10, 0x00])
            payload = json.dumps({"message": "authenticate request: load grant: requested grant not found"}).encode()
            await server.send_binary(writer, head + struct.pack(">i", 40005) + struct.pack(">I", len(payload)) + payload)
        chunks, _ = await self._run(handler)
        self.assertEqual(len(chunks), 1)
        self.assertIn("服务端错误", chunks[0].error)

    async def test_connection_closed_before_finish_is_error(self):
        async def handler(server, reader, writer):
            await server.recv_message(reader)
            await server.send_binary(writer, volc_frame(
                MSG_AUDIO_ONLY_RESPONSE, 352, PCM_BYTES))
            # 不发送 152 直接关闭
        chunks, _ = await self._run(handler)
        self.assertEqual(len(chunks), 2)  # 1 个音频 + 1 个错误
        self.assertIn("会话完成前关闭", chunks[-1].error)

    async def test_cancel_returns_request_cancelled(self):
        async def handler(server, reader, writer):
            await server.recv_message(reader)
            try:
                while True:
                    await server.send_binary(writer, volc_frame(
                        MSG_AUDIO_ONLY_RESPONSE, 352, PCM_BYTES))
                    await asyncio.sleep(0.01)
            except (ConnectionResetError, asyncio.IncompleteReadError, OSError):
                pass

        server = MockWSServer(handler)
        await server.start()
        credential_store.set_credentials(
            "volcengine.doubao_voice_v3",
            {"app_id": "123456", "access_token": "tok-secret"},
        )
        engine = VolcengineDoubaoVoiceEngine(ws_url=server.url)
        gen = engine.generate_stream(make_tts_config())
        chunks = []
        try:
            first = await gen.__anext__()
            chunks.append(first)
            await engine.cancel()
            async for chunk in gen:
                chunks.append(chunk)
        finally:
            await server.stop()
        self.assertGreaterEqual(len(chunks), 1)
        self.assertTrue(chunks[-1].error.startswith("REQUEST_CANCELLED"))

    def test_parse_server_packet_layout(self):
        # 错误帧
        head = bytes([0x11, MSG_ERROR, 0x10, 0x00])
        payload = b"{}"
        msg = parse_server_packet(head + struct.pack(">i", 40005) + struct.pack(">I", 2) + payload)
        self.assertEqual(msg["msg_type"], MSG_ERROR)
        self.assertEqual(msg["error_code"], 40005)
        # 音频帧：header + event + LP session + LP audio
        session = b"sess"
        audio = b"\x00\x01"
        frame = (
            bytes([0x11, MSG_AUDIO_ONLY_RESPONSE, 0x10, 0x00])
            + struct.pack(">i", 352)
            + struct.pack(">I", len(session)) + session
            + struct.pack(">I", len(audio)) + audio
        )
        msg = parse_server_packet(frame)
        self.assertEqual(msg["event"], 352)
        self.assertEqual(msg["session_id"], "sess")
        self.assertEqual(msg["audio"], audio)
        # JSON 帧
        frame2 = (
            bytes([0x11, MSG_FULL_SERVER_RESPONSE, 0x10, 0x00])
            + struct.pack(">i", EVENT_SESSION_FINISHED)
            + struct.pack(">I", len(session)) + session
            + struct.pack(">I", 7) + b'{"a":1}'
        )
        msg = parse_server_packet(frame2)
        self.assertEqual(msg["event"], EVENT_SESSION_FINISHED)
        self.assertEqual(msg["payload"], {"a": 1})


# ---------------------------------------------------------------------------
# ws_client 基础契约
# ---------------------------------------------------------------------------
class WebSocketClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_fragmented_message_is_reassembled(self):
        async def handler(server, reader, writer):
            # 分片文本：起始帧(非FIN) + 续帧
            part1 = "hel".encode()
            part2 = "lo".encode()
            writer.write(bytes([0x01, len(part1)]) + part1)   # TEXT, FIN=0
            writer.write(bytes([0x80, len(part2)]) + part2)   # CONT, FIN=1
            await writer.drain()
            await server.recv_message(reader)  # 等客户端关闭
        server = MockWSServer(handler)
        await server.start()
        client = WebSocketClient(server.url, timeout=5)
        await client.connect()
        opcode, payload = await client.recv()
        self.assertEqual(opcode, 0x1)
        self.assertEqual(payload, b"hello")
        await client.close()
        await server.stop()

    async def test_ping_is_answered_with_pong(self):
        async def handler(server, reader, writer):
            writer.write(bytes([0x89, 0x02]) + b"hi")  # ping
            await writer.drain()
            # 客户端应回 pong；随后我们发文本
            header = await reader.readexactly(2)
            self.assertEqual(header[0] & 0x0F, 0xA)  # opcode pong
            length = header[1] & 0x7F
            mask = await reader.readexactly(4)
            await reader.readexactly(length)
            writer.write(bytes([0x81, 0x02]) + b"ok")
            await writer.drain()
        server = MockWSServer(handler)
        await server.start()
        client = WebSocketClient(server.url, timeout=5)
        await client.connect()
        opcode, payload = await client.recv()
        self.assertEqual((opcode, payload), (0x1, b"ok"))
        await client.close()
        await server.stop()

    async def test_handshake_401_raises_status(self):
        async def handler(server, reader, writer):
            writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
        server = MockWSServer(handler, skip_handshake=True)
        await server.start()
        client = WebSocketClient(server.url, timeout=5)
        with self.assertRaises(WebSocketHandshakeError) as cm:
            await client.connect()
        self.assertEqual(cm.exception.status, 401)
        await server.stop()


if __name__ == "__main__":
    unittest.main()
