"""Minimal asyncio WebSocket client (stdlib only).

P0-C 云端 TTS 适配器与连接验证共用：

- RFC 6455 客户端帧（masked send / unmasked receive、分片拼装、ping/pong）。
- 不带新依赖，打包运行时（python-build-standalone）无需重新捆绑。
- 服务端升级失败时抛出 `WebSocketHandshakeError`（携带 HTTP 状态码，
  供验证器区分 401/403 无效凭证）。
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import ssl
import uuid
from typing import Dict, Optional, Tuple

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA

MAX_FRAME_PAYLOAD = 64 * 1024 * 1024  # 64 MiB 单帧上限（音频帧一般远小于此）


class WebSocketError(RuntimeError):
    pass


class WebSocketHandshakeError(WebSocketError):
    """Upgrade 失败；status 为 HTTP 状态码（401/403 → 凭证无效）。"""

    def __init__(self, status: int, detail: str = ""):
        super().__init__("WebSocket 握手失败: HTTP %d %s" % (status, detail))
        self.status = status
        self.detail = detail


class WebSocketClient:
    """Async WebSocket client with a text/binary message API."""

    def __init__(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 30.0,
    ):
        self.url = url
        self.headers = headers or {}
        self.timeout = timeout
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._closed = False

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------
    async def connect(self) -> None:
        if not self.url.startswith(("ws://", "wss://")):
            raise WebSocketError("仅支持 ws:// / wss:// 地址")
        use_tls = self.url.startswith("wss://")
        rest = self.url[len("wss://") if use_tls else len("ws://"):]
        hostport, _, path = rest.partition("/")
        path = "/" + path
        if ":" in hostport:
            host, port = hostport.rsplit(":", 1)
            port = int(port)
        else:
            host, port = hostport, (443 if use_tls else 80)

        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    host, port,
                    ssl=ssl.create_default_context() if use_tls else None,
                ),
                timeout=self.timeout,
            )
        except (OSError, asyncio.TimeoutError, ssl.SSLError) as exc:
            raise WebSocketError("连接失败: %s" % exc) from exc

        self._reader, self._writer = reader, writer
        key = base64.b64encode(uuid.uuid4().bytes).decode("ascii")
        lines = [
            "GET %s HTTP/1.1" % path,
            "Host: %s" % host,
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: %s" % key,
            "Sec-WebSocket-Version: 13",
            "User-Agent: ReaderApp/0.1",
        ]
        for name, value in self.headers.items():
            lines.append("%s: %s" % (name, value))
        try:
            writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8"))
            await writer.drain()

            # readuntil 只消费到头部结束，后续帧字节保留在流缓冲区
            head = await asyncio.wait_for(
                reader.readuntil(b"\r\n\r\n"), timeout=self.timeout
            )
        except asyncio.LimitOverrunError:
            await self.close()
            raise WebSocketError("握手响应头过大") from None
        except (asyncio.TimeoutError, OSError, asyncio.IncompleteReadError) as exc:
            await self.close()
            raise WebSocketError("握手失败: %s" % exc) from exc

        status_line = head.decode("utf-8", errors="replace").split("\r\n", 1)[0]
        parts = status_line.split(" ", 2)
        status = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        if status != 101:
            await self.close()
            raise WebSocketHandshakeError(status, parts[2] if len(parts) > 2 else "")

    # ------------------------------------------------------------------
    # Send
    # ------------------------------------------------------------------
    async def send_text(self, text: str) -> None:
        await self._send_frame(OP_TEXT, text.encode("utf-8"))

    async def send_binary(self, data: bytes) -> None:
        await self._send_frame(OP_BINARY, data)

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._writer is None or self._closed:
            raise WebSocketError("连接未建立或已关闭")
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += length.to_bytes(2, "big")
        else:
            header.append(0x80 | 127)
            header += length.to_bytes(8, "big")
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        try:
            self._writer.write(bytes(header) + mask + masked)
            await self._writer.drain()
        except (OSError, asyncio.TimeoutError) as exc:
            raise WebSocketError("发送失败: %s" % exc) from exc

    # ------------------------------------------------------------------
    # Receive (one logical message; auto ping/pong + fragmentation)
    # ------------------------------------------------------------------
    async def recv(self) -> Tuple[int, bytes]:
        """返回 (opcode, payload)。连接关闭返回 (OP_CLOSE, b'')。"""
        if self._reader is None:
            raise WebSocketError("连接未建立")
        while True:
            opcode, payload, fin = await self._read_frame()
            if opcode == OP_PING:
                await self._send_frame(OP_PONG, payload)
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_CLOSE:
                return OP_CLOSE, payload
            if opcode in (OP_TEXT, OP_BINARY):
                if not fin:
                    # 分片：拼装 continuation 帧
                    parts = [payload]
                    while True:
                        cop, cpayload, cfin = await self._read_frame()
                        if cop == OP_PING:
                            await self._send_frame(OP_PONG, cpayload)
                            continue
                        if cop == OP_PONG:
                            continue
                        if cop == OP_CLOSE:
                            return OP_CLOSE, cpayload
                        if cop == OP_CONT:
                            parts.append(cpayload)
                            if cfin:
                                break
                        else:
                            raise WebSocketError("非法分片序列")
                    return opcode, b"".join(parts)
                return opcode, payload
            if opcode == OP_CONT:
                # 无起始帧的续帧：丢弃
                continue
            raise WebSocketError("未知帧类型: %d" % opcode)

    async def _read_frame(self) -> Tuple[int, bytes, bool]:
        """读取单帧，返回 (opcode, payload, fin)。"""
        try:
            header = await self._reader.readexactly(2)
        except asyncio.IncompleteReadError:
            return OP_CLOSE, b"", True
        fin = bool(header[0] & 0x80)
        opcode = header[0] & 0x0F
        masked = bool(header[1] & 0x80)
        length = header[1] & 0x7F
        if length == 126:
            ext = await self._reader.readexactly(2)
            length = int.from_bytes(ext, "big")
        elif length == 127:
            ext = await self._reader.readexactly(8)
            length = int.from_bytes(ext, "big")
        if length < 0 or length > MAX_FRAME_PAYLOAD:
            raise WebSocketError("帧负载超限: %d" % length)
        mask_key = None
        if masked:
            mask_key = await self._reader.readexactly(4)
        payload = await self._reader.readexactly(length) if length else b""
        if mask_key:
            payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        return opcode, payload, fin

    # ------------------------------------------------------------------
    # Close
    # ------------------------------------------------------------------
    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._writer is not None:
            try:
                await self._send_frame(OP_CLOSE, b"\x03\xe8")
            except WebSocketError:
                pass
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
        self._writer = None
        self._reader = None


def classify_connect_error(exc: Exception, timeout: float) -> str:
    """把网络层异常分类为可读文案（避免一律脱敏成“详情已脱敏”）。

    WebSocketError 均带 `from exc` 原因链，按 `__cause__` 类型分类；
    无法识别的错误返回原始消息（调用方决定是否脱敏）。
    """
    cause = exc.__cause__
    if isinstance(cause, (asyncio.TimeoutError, TimeoutError)):
        return "连接超时（%.0f 秒），请检查网络后重试" % timeout
    if isinstance(cause, socket.gaierror):
        return "无法解析服务器地址（DNS 失败），请检查网络"
    if isinstance(cause, ConnectionRefusedError):
        return "服务器拒绝连接"
    if isinstance(cause, ssl.SSLError):
        return "TLS 握手失败，请检查网络环境"
    return str(exc)


async def ws_probe(
    url: str,
    headers: Dict[str, str],
    timeout: float = 8.0,
    payload: Optional[Dict] = None,
) -> Tuple[bool, Optional[int], str]:
    """Handshake probe for connection validation.

    Returns (handshake_ok, http_status_or_None, detail).
    """
    client = WebSocketClient(url, headers, timeout=timeout)
    try:
        await client.connect()
    except WebSocketHandshakeError as exc:
        return False, exc.status, exc.detail
    except WebSocketError as exc:
        return False, None, classify_connect_error(exc, timeout)
    try:
        if payload is not None:
            await client.send_text(json.dumps(payload, ensure_ascii=False))
        # 收到任一服务端帧（或超时）都视为连接可达——鉴权已在握手完成
        try:
            opcode, _ = await asyncio.wait_for(client.recv(), timeout=timeout)
            if opcode == OP_CLOSE:
                return True, 101, "connected (closed)"
            return True, 101, "connected"
        except asyncio.TimeoutError:
            return True, 101, "connected (no frame within timeout)"
    finally:
        await client.close()
