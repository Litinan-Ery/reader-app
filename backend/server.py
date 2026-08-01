"""JSON-RPC 2.0 server over Unix domain socket.

Provides the bridge between the macOS ReaderApp (Swift) and the Python
backend (parsers, TTS engines, voice profiles). Uses a length-prefixed
JSON protocol: 4-byte big-endian length header followed by JSON body.
"""

import asyncio
import base64
import json
import logging
import os
import signal
import struct
import sys
import traceback
from pathlib import Path
from typing import Any, Dict, Optional

from backend.config import PYTHON_EXECUTABLE, SOCKET_PATH, BASE_DIR

PROGRESS_FILE = BASE_DIR / "progress.json"
from backend.parser.txt_parser import parse_txt, parse_txt_content
from backend.parser.markdown_parser import parse_markdown, parse_markdown_content
from backend.parser.pdf_parser import parse_pdf, parse_pdf_content
from backend.parser.text_segmenter import segment_text, segment_blocks
from backend.tts.registry import TTSEngineRegistry
from backend.tts.engine_base import TTSConfig

logger = logging.getLogger("reader.server")

# JSON-RPC 2.0 error codes (specification)
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
RUNTIME_ERROR = -32000


def _make_response(req_id, result):
    """Build a JSON-RPC 2.0 success response."""
    return {
        "jsonrpc": "2.0",
        "result": result,
        "id": req_id,
    }


def _make_error(req_id, code, message, data=None):
    """Build a JSON-RPC 2.0 error response."""
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {
        "jsonrpc": "2.0",
        "error": err,
        "id": req_id,
    }


ALLOWED_DOC_EXTENSIONS = {".txt", ".md", ".markdown", ".mdown", ".pdf"}


def _guess_format(file_path):
    """Guess file format from extension."""
    ext = Path(file_path).suffix.lower()
    if ext in (".md", ".markdown", ".mdown"):
        return "markdown"
    if ext == ".pdf":
        return "pdf"
    return "txt"


class RPCHandler:
    """Dispatches JSON-RPC method calls to backend functions."""

    def __init__(self):
        self._registry = None
        self._registry_ready = False
        self._shutdown_requested = False
        self._registry_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Engine lazy-init (with background pre-warm)
    # ------------------------------------------------------------------
    async def _ensure_registry(self):
        """Initialize the TTS engine registry exactly once.

        Safe to call concurrently (an asyncio.Lock guards the first load).
        """
        if self._registry is not None and self._registry_ready:
            return
        async with self._registry_lock:
            if self._registry is not None and self._registry_ready:
                return
            if self._registry is None:
                self._registry = TTSEngineRegistry()
            try:
                # Model loading is blocking (from_pretrained) and can take
                # several seconds; run it off the event loop so RPC requests
                # (status, parse, etc.) stay responsive during warm-up.
                def _load_sync():
                    return asyncio.run(self._registry.register_default_engines())

                await asyncio.to_thread(_load_sync)
                self._registry_ready = True
                logger.info("TTS engine registry initialized")
            except Exception as exc:
                logger.error("Failed to init TTS registry: %s", exc)
                self._registry_ready = False

    async def prewarm(self):
        """Pre-load the TTS engine in the background at server startup."""
        try:
            await self._ensure_registry()
            status = self._registry.get_status()
            if status is not None:
                logger.info("TTS engine pre-warmed: %s", status.engine_id)
        except Exception as exc:
            logger.error("TTS engine pre-warm failed: %s", exc)

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------
    async def dispatch(self, method, params, req_id):
        """Route a JSON-RPC method call and return a response dict."""
        try:
            if method == "parse_file":
                return await self._parse_file(params, req_id)
            elif method == "parse_content":
                return await self._parse_content(params, req_id)
            elif method == "segment_text":
                return await self._segment_text(params, req_id)
            elif method == "parse_pdf":
                return await self._parse_pdf(params, req_id)
            elif method == "get_progress":
                return await self._get_progress(params, req_id)
            elif method == "save_progress":
                return await self._save_progress(params, req_id)
            elif method == "tts_status":
                return await self._tts_status(params, req_id)
            elif method == "tts_generate":
                return await self._tts_generate(params, req_id)
            elif method == "tts_select_engine":
                return await self._tts_select_engine(params, req_id)
            elif method == "status":
                return await self._status(params, req_id)
            elif method == "vision_status":
                return await self._vision_status(params, req_id)
            elif method == "describe_image":
                return await self._describe_image(params, req_id)
            elif method == "shutdown":
                return await self._shutdown(params, req_id)
            else:
                return _make_error(
                    req_id, METHOD_NOT_FOUND,
                    "Method not found: %s" % method,
                )
        except Exception as exc:
            logger.exception("Unhandled error in dispatch(%s)", method)
            return _make_error(
                req_id, INTERNAL_ERROR,
                "Internal error: %s" % str(exc),
            )

    # ------------------------------------------------------------------
    # Method handlers
    # ------------------------------------------------------------------
    async def _parse_file(self, params, req_id):
        """Parse a file on disk into content blocks."""
        file_path = params.get("file_path", "")
        if not file_path:
            return _make_error(req_id, INVALID_PARAMS, "Missing file_path")
        fmt = params.get("format")
        if fmt is None:
            # Extension whitelist: unknown formats must not fall through to
            # the TXT parser (a .docx/.bin would otherwise be read as text).
            ext = Path(file_path).suffix.lower()
            if ext not in ALLOWED_DOC_EXTENSIONS:
                return _make_error(
                    req_id,
                    INVALID_PARAMS,
                    "不支持的文档格式: %s（支持 txt/md/markdown/pdf）" % (ext or "(无扩展名)"),
                )
            fmt = _guess_format(file_path)
        elif fmt not in ("txt", "markdown", "pdf"):
            return _make_error(req_id, INVALID_PARAMS, "未知格式: %s" % fmt)
        try:
            if fmt == "markdown":
                blocks = parse_markdown(file_path)
            elif fmt == "pdf":
                blocks = parse_pdf(file_path)
            else:
                blocks = parse_txt(file_path)
            return _make_response(req_id, {"blocks": blocks, "format": fmt})
        except FileNotFoundError as exc:
            return _make_error(req_id, RUNTIME_ERROR, str(exc))
        except ValueError as exc:
            return _make_error(req_id, RUNTIME_ERROR, str(exc))
        except Exception as exc:
            logger.exception("parse_file failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def _parse_content(self, params, req_id):
        """Parse raw text content into blocks."""
        content = params.get("content", "")
        source_name = params.get("source_name", "inline")
        fmt = params.get("format", "txt")
        try:
            if fmt == "markdown":
                blocks = parse_markdown_content(content, source_name)
            else:
                blocks = parse_txt_content(content, source_name)
            return _make_response(req_id, {"blocks": blocks, "format": fmt})
        except Exception as exc:
            logger.exception("parse_content failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def _segment_text(self, params, req_id):
        """Segment text into TTS-ready chunks."""
        text = params.get("text", "")
        block_index = params.get("block_index", 0)
        if not text:
            return _make_response(req_id, {"segments": [], "total_chars": 0})
        try:
            segments = segment_text(text, block_index)
            seg_dicts = [
                {
                    "text": s.text,
                    "index": s.index,
                    "block_index": s.block_index,
                    "is_sentence_end": s.is_sentence_end,
                }
                for s in segments
            ]
            chars = sum(len(s.text) for s in segments)
            return _make_response(req_id, {
                "segments": seg_dicts,
                "total_chars": chars,
            })
        except Exception as exc:
            logger.exception("segment_text failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def _tts_status(self, params, req_id):
        """Report status of all TTS engines."""
        try:
            await self._ensure_registry()
            if self._registry is None:
                return _make_response(req_id, {"engines": [], "active": None})
            engines = self._registry.list_engines()
            active = None
            eng_dicts = []
            for eng in engines:
                d = {
                    "engine_id": eng.engine_id,
                    "is_ready": eng.is_ready,
                    "supports_streaming": eng.supports_streaming,
                    "supports_voice_clone": eng.supports_voice_clone,
                    "warm_latency_ms": eng.warm_latency_ms,
                    "cold_latency_ms": eng.cold_latency_ms,
                    "model_size_gb": eng.model_size_gb,
                    "memory_usage_gb": eng.memory_usage_gb,
                    "error": eng.error,
                }
                eng_dicts.append(d)
                if eng.is_ready:
                    active = eng.engine_id
            return _make_response(req_id, {
                "engines": eng_dicts,
                "active": active,
            })
        except Exception as exc:
            logger.exception("tts_status failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def _tts_generate(self, params, req_id):
        """Generate TTS audio for a text segment."""
        text = params.get("text", "").strip()
        voice_profile_id = params.get("voice_profile_id", "")
        if not text:
            return _make_error(req_id, INVALID_PARAMS, "Missing text")
        if not voice_profile_id:
            return _make_error(
                req_id, INVALID_PARAMS,
                "A cloned-voice reference audio file is required",
            )

        await self._ensure_registry()
        if self._registry is None or not self._registry_ready:
            return _make_error(req_id, RUNTIME_ERROR, "TTS engine not available")

        engine = self._registry.get_active_engine()
        if engine is None:
            return _make_error(req_id, RUNTIME_ERROR, "No active TTS engine")

        speed = float(params.get("speed", 1.0))
        sample_rate = int(params.get("sample_rate", 24000))

        try:
            config = TTSConfig(
                text=text,
                voice_profile_id=voice_profile_id,
                speed=speed,
                sample_rate=sample_rate,
            )
            chunks = []
            total_ms = 0
            async for chunk in engine.generate_stream(config):
                if chunk.error:
                    return _make_error(req_id, RUNTIME_ERROR, chunk.error)
                chunks.append(chunk.audio_bytes)
                total_ms += chunk.duration_ms
                if chunk.is_final:
                    break
            audio_data = b"".join(chunks)
            audio_b64 = base64.b64encode(audio_data).decode("ascii")
            return _make_response(req_id, {
                "audio_base64": audio_b64,
                "sample_rate": sample_rate,
                "duration_ms": total_ms,
                "format": "pcm_s16le",
            })
        except Exception as exc:
            logger.exception("tts_generate failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def stream_tts(self, params):
        """Yield transport-ready PCM chunks for one cloned-voice segment."""
        text = params.get("text", "").strip()
        voice_profile_id = params.get("voice_profile_id", "")
        if not text:
            raise ValueError("Missing text")
        if not voice_profile_id:
            raise ValueError("A cloned-voice reference audio file is required")

        await self._ensure_registry()
        if self._registry is None or not self._registry_ready:
            raise RuntimeError("TTS engine not available")
        engine = self._registry.get_active_engine()
        if engine is None:
            raise RuntimeError("No active TTS engine")

        config = TTSConfig(
            text=text,
            voice_profile_id=voice_profile_id,
            speed=float(params.get("speed", 1.0)),
            sample_rate=int(params.get("sample_rate", 24000)),
        )
        started = asyncio.get_running_loop().time()
        chunk_index = 0
        total_duration_ms = 0
        truncated = False
        warning = None
        async for chunk in engine.generate_stream(config):
            if chunk.error:
                if chunk.error.startswith(TTS_SAFE_DURATION_ERROR):
                    truncated = True
                    warning = chunk.error
                    logger.warning(
                        "TTS segment reached its safe duration; continuing with the next segment"
                    )
                    break
                raise RuntimeError(chunk.error)
            if not chunk.audio_bytes:
                continue
            total_duration_ms += chunk.duration_ms
            yield {
                "chunk_index": chunk_index,
                "audio_base64": base64.b64encode(chunk.audio_bytes).decode("ascii"),
                "sample_rate": chunk.sample_rate,
                "duration_ms": chunk.duration_ms,
                "first_audio_ms": (
                    int((asyncio.get_running_loop().time() - started) * 1000)
                    if chunk_index == 0 else None
                ),
                "format": "pcm_s16le",
            }
            chunk_index += 1

        if chunk_index == 0 and not truncated:
            raise RuntimeError("Model produced no audio")

        self._last_stream_summary = {
            "chunk_count": chunk_index,
            "duration_ms": total_duration_ms,
            "truncated": truncated,
            "warning": warning,
        }

    async def _tts_select_engine(self, params, req_id):
        """Select the active TTS engine by ID."""
        engine_id = params.get("engine_id", "")
        if not engine_id:
            return _make_error(req_id, INVALID_PARAMS, "Missing engine_id")
        try:
            await self._ensure_registry()
            if self._registry is None:
                return _make_error(req_id, RUNTIME_ERROR, "Registry not available")
            ok = await self._registry.select_engine(engine_id)
            return _make_response(req_id, {"selected": ok, "engine_id": engine_id})
        except Exception as exc:
            logger.exception("tts_select_engine failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def _parse_pdf(self, params, req_id):
        """Parse a PDF file into content blocks."""
        file_path = params.get("file_path", "")
        if not file_path:
            return _make_error(req_id, INVALID_PARAMS, "Missing file_path")
        try:
            blocks = parse_pdf(file_path)
            return _make_response(req_id, {"blocks": blocks, "format": "pdf"})
        except FileNotFoundError as exc:
            return _make_error(req_id, RUNTIME_ERROR, str(exc))
        except ValueError as exc:
            return _make_error(req_id, RUNTIME_ERROR, str(exc))
        except Exception as exc:
            logger.exception("parse_pdf failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def _get_progress(self, params, req_id):
        """Return saved playback progress for a content fingerprint."""
        fingerprint = params.get("fingerprint", "")
        if not fingerprint:
            return _make_error(req_id, INVALID_PARAMS, "Missing fingerprint")
        try:
            progress_data = {}
            if PROGRESS_FILE.exists():
                progress_data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
            entry = progress_data.get(fingerprint)
            if entry is None:
                return _make_response(req_id, {
                    "found": False,
                    "fingerprint": fingerprint,
                    "position": 0,
                })
            return _make_response(req_id, {
                "found": True,
                "fingerprint": fingerprint,
                "segment_index": entry.get("segmentIndex", 0),
                "title": entry.get("title", ""),
                "source_url": entry.get("sourceUrl", ""),
                "language": entry.get("language", "en"),
                "elapsed_ms": entry.get("elapsedPlaybackMsAccum", 0),
                "total_duration_estimate_ms": entry.get("totalDurationEstimateMs", 0),
            })
        except Exception as exc:
            logger.exception("get_progress failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def _save_progress(self, params, req_id):
        """Save playback position for a content fingerprint."""
        fingerprint = params.get("fingerprint", "")
        if not fingerprint:
            return _make_error(req_id, INVALID_PARAMS, "Missing fingerprint")
        try:
            PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
            progress_data: dict[str, Any] = {}
            if PROGRESS_FILE.exists():
                try:
                    progress_data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, FileNotFoundError):
                    progress_data = {}
            # Merge new entry
            entry: dict[str, Any] = {
                "segmentIndex": params.get("segment_index", 0),
                "title": params.get("title", ""),
                "sourceUrl": params.get("source_url", ""),
                "language": params.get("language", "en"),
                "elapsedPlaybackMsAccum": params.get("elapsed_ms", 0),
                "totalDurationEstimateMs": params.get("total_duration_estimate_ms", 0),
                "updatedAt": params.get("updated_at", ""),
            }
            progress_data[fingerprint] = entry
            PROGRESS_FILE.write_text(
                json.dumps(progress_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return _make_response(req_id, {
                "saved": True,
                "fingerprint": fingerprint,
            })
        except Exception as exc:
            logger.exception("save_progress failed")
            return _make_error(req_id, RUNTIME_ERROR, str(exc))

    async def _status(self, params, req_id):
        """Return server health status."""
        return _make_response(req_id, {
            "server": "reader-backend",
            "version": "0.1.0",
            "pid": os.getpid(),
            "socket": SOCKET_PATH,
            "tts_ready": self._registry_ready,
        })

    # ------------------------------------------------------------------
    # Vision (local Ollama minicpm-v4.6)
    # ------------------------------------------------------------------
    def _get_vision_engine(self):
        if getattr(self, "_vision_engine", None) is None:
            from backend.vision.ollama_vision import OllamaVisionEngine
            self._vision_engine = OllamaVisionEngine()
        return self._vision_engine

    async def _vision_status(self, params, req_id):
        try:
            engine = self._get_vision_engine()
            status = await asyncio.to_thread(engine.status)
            return _make_response(req_id, status)
        except Exception as exc:
            logger.exception("vision_status failed")
            return _make_error(req_id, INTERNAL_ERROR, f"vision_status failed: {exc}")

    async def _describe_image(self, params, req_id):
        if not isinstance(params, dict):
            return _make_error(req_id, INVALID_PARAMS, "params must be an object")
        source = {}
        if params.get("image_url"):
            source["image_url"] = params["image_url"]
        if params.get("image_path"):
            source["image_path"] = params["image_path"]
        if params.get("image_data"):
            source["image_data"] = params["image_data"]
        if not source:
            return _make_error(
                req_id,
                INVALID_PARAMS,
                "describe_image 需要 image_url / image_path / image_data 之一",
            )
        try:
            engine = self._get_vision_engine()
            result = await asyncio.to_thread(
                engine.describe_image,
                source,
                alt=params.get("alt") or "",
                context=params.get("context") or "",
            )
            result["model"] = engine.model
            return _make_response(req_id, result)
        except Exception as exc:
            logger.exception("describe_image failed")
            return _make_error(req_id, INTERNAL_ERROR, f"describe_image failed: {exc}")

    async def _shutdown(self, params, req_id):
        """Request graceful server shutdown."""
        self._shutdown_requested = True
        logger.info("Shutdown requested via RPC")
        return _make_response(req_id, {"shutting_down": True})


# ------------------------------------------------------------------
# Length-prefixed protocol helpers
# ------------------------------------------------------------------
LENGTH_HEADER = struct.Struct("!I")
MAX_MESSAGE_BYTES = 16 * 1024 * 1024  # 16 MiB safety cap
TTS_SAFE_DURATION_ERROR = "TTS generation exceeded the safe duration"


async def _read_message(reader):
    """Read a length-prefixed message from the stream.

    Returns the raw payload bytes or None on EOF / read error.
    """
    try:
        header = await reader.readexactly(LENGTH_HEADER.size)
    except asyncio.IncompleteReadError:
        return None
    length = LENGTH_HEADER.unpack(header)[0]
    if length <= 0 or length > MAX_MESSAGE_BYTES:
        logger.warning("Invalid message length: %d", length)
        return None
    try:
        payload = await reader.readexactly(length)
    except asyncio.IncompleteReadError:
        return None
    return payload


async def _write_message(writer, payload):
    """Write a length-prefixed message to the stream."""
    header = LENGTH_HEADER.pack(len(payload))
    writer.write(header + payload)
    await writer.drain()


# ------------------------------------------------------------------
# Unix-socket server
# ------------------------------------------------------------------
class UnixSocketRPCServer:
    """Async Unix-domain-socket JSON-RPC server."""

    def __init__(self, socket_path=None):
        self._socket_path = socket_path or SOCKET_PATH
        self._server = None
        self._handler = RPCHandler()
        self._tasks = set()

    @property
    def shutdown_requested(self):
        """Whether the server has been asked to shut down."""
        return self._handler._shutdown_requested

    async def start(self):
        """Bind, listen, and begin accepting connections."""
        sock_path = Path(self._socket_path)
        if sock_path.exists():
            sock_path.unlink()

        self._server = await asyncio.start_unix_server(
            self._handle_client,
            path=self._socket_path,
        )
        sock_path.chmod(0o600)
        logger.info("Server listening on %s", self._socket_path)

    async def stop(self):
        """Shut down the server gracefully."""
        if self._handler._registry:
            try:
                await self._handler._registry.shutdown_all()
            except Exception:
                logger.exception("Error shutting down TTS registry")

        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

        sock_path = Path(self._socket_path)
        if sock_path.exists():
            sock_path.unlink()

        logger.info("Server stopped")

    async def _handle_client(self, reader, writer):
        """Process one client connection."""
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            while True:
                payload = await _read_message(reader)
                if payload is None:
                    break

                try:
                    request = json.loads(payload.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                    err_resp = _make_error(None, PARSE_ERROR,
                                           "Parse error: %s" % exc)
                    resp_bytes = json.dumps(err_resp).encode("utf-8")
                    await _write_message(writer, resp_bytes)
                    continue

                method = request.get("method", "")
                params = request.get("params", {})
                req_id = request.get("id")

                if req_id is None:
                    if method:
                        await self._handler.dispatch(method, params, None)
                    continue

                if method == "tts_generate_stream":
                    try:
                        async for chunk in self._handler.stream_tts(params):
                            notification = {
                                "jsonrpc": "2.0",
                                "method": "tts_chunk",
                                "params": {"request_id": req_id, **chunk},
                            }
                            await _write_message(
                                writer,
                                json.dumps(notification).encode("utf-8"),
                            )
                        summary = getattr(self._handler, "_last_stream_summary", {})
                        response = _make_response(req_id, {
                            "completed": True,
                            **summary,
                        })
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    except ValueError as exc:
                        response = _make_error(req_id, INVALID_PARAMS, str(exc))
                    except RuntimeError as exc:
                        logger.warning("tts_generate_stream stopped: %s", exc)
                        response = _make_error(req_id, RUNTIME_ERROR, str(exc))
                    except Exception as exc:
                        logger.exception("tts_generate_stream failed")
                        response = _make_error(req_id, RUNTIME_ERROR, str(exc))
                else:
                    response = await self._handler.dispatch(method, params, req_id)
                resp_bytes = json.dumps(
                    response, ensure_ascii=False
                ).encode("utf-8")
                await _write_message(writer, resp_bytes)

        except asyncio.CancelledError:
            pass
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logger.exception("Client handler error")
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            if task is not None and task in self._tasks:
                self._tasks.discard(task)


# ------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------
# ------------------------------------------------------------------
# Process launch helper
# ------------------------------------------------------------------
def get_python_executable() -> str:
    """Return the venv Python executable path.

    Used when spawning subprocesses that need the MLX environment,
    e.g. TTS warm-up or benchmarking.
    """
    return PYTHON_EXECUTABLE


def _parent_died(launcher_pid: int) -> bool:
    """True when the process that launched us is no longer our parent.

    A reparented child (parent killed, adopted by launchd, pid 1) would
    otherwise keep running forever as an orphan.
    """
    return os.getppid() != launcher_pid


def main():
    """Start the JSON-RPC server with signal handling."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )

    server = UnixSocketRPCServer()

    async def _serve():
        await server.start()
        # Remember who launched us (the Swift app, a shell, or a test runner).
        # If that parent dies (e.g. the app is force-quit), we get reparented
        # and must shut down instead of lingering as an orphaned backend.
        launcher_pid = os.getppid()
        # Pre-load the local TTS model in the background so the first
        # "read" request gets warm-started audio (cold-start <= 6s PRD).
        prewarm_task = asyncio.create_task(server._handler.prewarm())

        while not server.shutdown_requested:
            if _parent_died(launcher_pid):
                logger.info("Parent process %s exited; shutting down backend", launcher_pid)
                server._handler._shutdown_requested = True
                break
            await asyncio.sleep(0.5)

        # Cancel the pre-warm so shutdown never waits on model loading
        # (PRD: exit and cleanup <= 1s).
        if prewarm_task and not prewarm_task.done():
            prewarm_task.cancel()
        await server.stop()

    def _signal_handler(sig, frame):
        logger.info("Received signal %s, shutting down", sig)
        server._handler._shutdown_requested = True

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    try:
        asyncio.run(_serve())
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt, exiting")
    except Exception:
        logger.exception("Fatal error in main loop")
        sys.exit(1)


if __name__ == "__main__":
    main()
