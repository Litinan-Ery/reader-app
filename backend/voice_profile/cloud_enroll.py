"""云端音色生成管线：本地声音素材 → 阿里云百炼云端克隆音色 Voice ID。

设计见 TECHNICAL_ARCHITECTURE.md §11.3 与 PLAN.md「云端音色生成」。

官方接口（千问 AI 平台 / 阿里云百炼，声音复刻 Qwen-TTS 系列）：

    POST https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization
    Authorization: Bearer <DashScope API Key>
    {
      "model": "qwen-voice-enrollment",
      "input": {
        "action": "create",
        "target_model": "qwen3-tts-vc-realtime-2026-01-15",  // 必须与合成模型一致
        "preferred_name": "readerapp",
        "audio": { "data": "data:audio/wav;base64,<...>" }
      }
    }
    → 200: {"output": {"voice": "<voice_id>", "target_model": "..."}}

音频要求：WAV(16bit)/MP3/M4A；推荐 10–20 秒、最长 60 秒；≤10MB；≥16kHz；
至少 5 秒连续清晰朗读（无 BGM/噪音/他人声）。

管线（stdlib-only，复用现有资产）：
  1. miniaudio 解码（bytes → float32 单声道 24kHz；覆盖 wav/aiff/flac/mp3/m4a/ogg），
     失败回退 soundfile（aiff 等 miniaudio 不支持格式）。
  2. 质量闸门：复用 audio_analyzer（静音比/噪声/削波），不合格本地拦截。
  3. 时长适配：≤20 秒且达标直接用；>20 秒用 segment_selector 选 8–15 秒最优段。
  4. 16bit PCM WAV 24kHz 临时文件（≤10MB 恒成立：60s ≈ 2.9MB），用完即删。
  5. base64 data URI → urllib.request POST → 解析 output.voice。

安全：凭证由调用方从进程内 credential_store 传入；voice_id 与错误消息经
mask_credential / mask_error_message 脱敏；录音内容不写日志。
"""

from __future__ import annotations

import base64
import json
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from backend.tts.engine_config import (
    ALIYUN_ENROLL_ENDPOINT,
    ALIYUN_ENROLL_MODEL,
    ALIYUN_MODEL_ID,
    ENROLL_HTTP_TIMEOUT_SEC,
    ENROLL_MAX_DURATION_SEC,
    ENROLL_MAX_FILE_BYTES,
    ENROLL_PREFERRED_NAME,
    ERROR_CREDENTIALS_INVALID,
    ERROR_ENROLL_AUDIO_INVALID,
    ERROR_ENGINE_UNAVAILABLE,
    mask_credential,
    mask_error_message,
)
from backend.voice_profile import audio_analyzer
from backend.voice_profile.segment_selector import select_reference_segments

# 输出音频规格：与 TTS 播放管线一致（24kHz 16bit 单声道）
ENROLL_SAMPLE_RATE = 24000
# 官方推荐直接使用的时长上限（超过则切段选最优 8–15 秒片段）
DIRECT_USE_MAX_SEC = 20.0
# 质量闸门阈值（与 audio_analyzer.analyze_recording 的 is_suitable 一致）
MAX_SILENCE_RATIO = 0.30
MAX_NOISE_DB = -30.0
MAX_CLIPPING_RATIO = 0.01

# 支持的输入格式（解码失败按格式不支持处理）
SUPPORTED_EXTENSIONS = {".wav", ".aiff", ".aif", ".flac", ".mp3", ".m4a", ".aac", ".ogg"}


class EnrollError(Exception):
    """携带稳定业务错误码的云音色生成失败。"""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def enroll_voice(
    api_key: str,
    audio_path: str,
    preferred_name: Optional[str] = None,
    tmp_dir: Optional[str] = None,
) -> dict:
    """把本地声音素材转为阿里云百炼云端克隆音色 ID（同步，供 to_thread 调用）。

    Args:
        api_key: DashScope API Key（进程内 credential_store 注入，绝不落盘）。
        audio_path: 本地素材绝对路径（WAV/AIFF/FLAC/MP3/M4A/AAC/OGG）。
        preferred_name: 音色名前缀（默认 readerapp）。
        tmp_dir: 临时目录（默认系统 tempfile），用完即删。

    Returns:
        {"status": "ok", "voice_id": ..., "target_model": ..., "message": ..., "error_code": ""}
        或 {"status": "error", "voice_id": "", "message": ..., "error_code": <稳定码>}
    """
    try:
        samples = _load_and_validate(audio_path)
    except EnrollError as exc:
        return _error(exc.error_code, exc.message)

    # 临时 WAV（16bit PCM 24kHz 单声道；≤60s ⇒ ≤2.9MB，恒低于 10MB 上限）
    tmp_path: Optional[str] = None
    try:
        try:
            import soundfile as sf
        except ImportError as exc:  # pragma: no cover - 依赖缺失兜底
            return _error(ERROR_ENGINE_UNAVAILABLE, "音频写入组件不可用")
        fd, tmp_path = tempfile.mkstemp(
            prefix="reader_enroll_", suffix=".wav",
            dir=tmp_dir or tempfile.gettempdir(),
        )
        os.close(fd)
        sf.write(tmp_path, samples, ENROLL_SAMPLE_RATE, subtype="PCM_16")

        voice_id, target_model = _upload(api_key, tmp_path, preferred_name)
        return {
            "status": "ok",
            "voice_id": voice_id,
            "target_model": target_model,
            "message": "云端音色已生成（%s）" % mask_credential(voice_id),
            "error_code": "",
        }
    except EnrollError as exc:
        return _error(exc.error_code, exc.message)
    except Exception as exc:  # noqa: BLE001 - 边界兜底，绝不抛给 RPC 层
        return _error(
            ERROR_ENGINE_UNAVAILABLE,
            "音色生成失败（详情已脱敏）",
        )
    finally:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# 预处理管线
# ---------------------------------------------------------------------------
def _load_and_validate(audio_path: str) -> np.ndarray:
    """解码 → 质量闸门 → 时长适配，返回 24kHz float32 单声道样本。"""
    path = Path(audio_path)
    if not path.is_file():
        raise EnrollError(ERROR_ENROLL_AUDIO_INVALID, "素材文件不存在")
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise EnrollError(
            ERROR_ENROLL_AUDIO_INVALID,
            "不支持的音频格式（支持 WAV/AIFF/FLAC/MP3/M4A/AAC/OGG）",
        )
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise EnrollError(ERROR_ENROLL_AUDIO_INVALID, "素材读取失败") from exc
    if len(raw) > ENROLL_MAX_FILE_BYTES * 4:
        # 原始素材可大于 10MB（如 120s 44.1kHz 立体声），但离谱大小直接拒绝
        raise EnrollError(ERROR_ENROLL_AUDIO_INVALID, "素材文件过大")

    samples = _decode_audio(raw)
    if samples is None or len(samples) == 0:
        raise EnrollError(ERROR_ENROLL_AUDIO_INVALID, "无法解码音频（格式损坏或不支持）")

    duration = len(samples) / ENROLL_SAMPLE_RATE
    if duration < 5.0:
        raise EnrollError(
            ERROR_ENROLL_AUDIO_INVALID,
            "素材过短（至少需要 5 秒清晰朗读内容）",
        )

    # 质量闸门（复用 audio_analyzer，阈值与其 is_suitable 一致）
    regions = audio_analyzer.detect_silence(
        samples, ENROLL_SAMPLE_RATE, threshold_db=-40.0
    )
    silence_ratio = sum(e - s for s, e in regions) / len(samples)
    noise_db = audio_analyzer.estimate_noise_level(samples, ENROLL_SAMPLE_RATE)
    clipping_ratio = audio_analyzer.detect_clipping(samples, threshold=0.98)
    if silence_ratio > MAX_SILENCE_RATIO:
        raise EnrollError(
            ERROR_ENROLL_AUDIO_INVALID,
            "素材静音占比过高（%.0f%%），请选择包含清晰朗读的片段"
            % (silence_ratio * 100),
        )
    if noise_db > MAX_NOISE_DB:
        raise EnrollError(
            ERROR_ENROLL_AUDIO_INVALID,
            "素材底噪过高（%.0f dB），请使用无背景噪音的录音" % noise_db,
        )
    if clipping_ratio > MAX_CLIPPING_RATIO:
        raise EnrollError(
            ERROR_ENROLL_AUDIO_INVALID,
            "素材存在削波失真（%.1f%%），请降低录音音量重录"
            % (clipping_ratio * 100),
        )

    # 时长适配：>20 秒选 8–15 秒最优段（硬上限 60 秒由切段窗口保证）
    if duration > DIRECT_USE_MAX_SEC:
        segments = select_reference_segments(
            samples, ENROLL_SAMPLE_RATE, min_dur=8.0, max_dur=15.0, max_seg=1
        )
        if not segments:
            raise EnrollError(
                ERROR_ENROLL_AUDIO_INVALID,
                "无法从素材中选出 8–15 秒干净片段，请更换素材",
            )
        best = segments[0]
        samples = samples[best["start_sample"]:best["end_sample"]]
    return samples


def _decode_audio(raw: bytes) -> Optional[np.ndarray]:
    """解码为 24kHz float32 单声道；失败返回 None。

    优先 miniaudio（一步完成解码 + 重采样 + 单声道，覆盖 wav/aiff/flac/mp3/
    m4a/ogg），失败回退 soundfile（原始采样率，再 numpy 线性重采样）。
    """
    try:
        import miniaudio

        decoded = miniaudio.decode(
            raw,
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=1,
            sample_rate=ENROLL_SAMPLE_RATE,
        )
        samples = np.asarray(decoded.samples, dtype=np.float32)
        if samples.size > 0:
            return samples
    except Exception:  # noqa: BLE001 - 回退到 soundfile
        pass

    try:
        import soundfile as sf

        data, sr = sf.read(__bytesio(raw), dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = np.mean(data, axis=1)
        if sr != ENROLL_SAMPLE_RATE:
            data = _resample_linear(data, sr, ENROLL_SAMPLE_RATE)
        return data.astype(np.float32)
    except Exception:  # noqa: BLE001
        return None


def _resample_linear(x: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """numpy 线性插值重采样（语音场景足够；miniaudio 失败路径兜底）。"""
    if src_rate <= 0 or dst_rate <= 0 or len(x) == 0:
        return x
    n_out = int(round(len(x) * dst_rate / src_rate))
    if n_out <= 0:
        return x[:0]
    src_pos = np.linspace(0.0, len(x) - 1, n_out)
    return np.interp(src_pos, np.arange(len(x)), x).astype(np.float32)


def __bytesio(raw: bytes):
    import io

    return io.BytesIO(raw)


# ---------------------------------------------------------------------------
# 上传
# ---------------------------------------------------------------------------
def _upload(api_key: str, wav_path: str, preferred_name: Optional[str]) -> Tuple[str, str]:
    """POST customization 创建音色，返回 (voice_id, target_model)。"""
    if not api_key:
        raise EnrollError(ERROR_CREDENTIALS_INVALID, "未配置 DashScope API Key")

    b64 = base64.b64encode(Path(wav_path).read_bytes()).decode("ascii")
    body = {
        "model": ALIYUN_ENROLL_MODEL,
        "input": {
            "action": "create",
            "target_model": ALIYUN_MODEL_ID,
            "preferred_name": (preferred_name or ENROLL_PREFERRED_NAME).strip(),
            "audio": {"data": "data:audio/wav;base64," + b64},
        },
    }
    request = urllib.request.Request(
        ALIYUN_ENROLL_ENDPOINT,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + api_key.strip(),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=ENROLL_HTTP_TIMEOUT_SEC) as resp:
            payload = resp.read()
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        status = exc.code
        if status in (401, 403):
            raise EnrollError(
                ERROR_CREDENTIALS_INVALID, "API Key 无效（HTTP %d）" % status
            ) from exc
        if 400 <= status < 500:
            raise EnrollError(
                ERROR_ENROLL_AUDIO_INVALID,
                "服务端拒绝素材（HTTP %d）：%s"
                % (status, _safe_detail(payload)),
            ) from exc
        raise EnrollError(
            ERROR_ENGINE_UNAVAILABLE, "服务端错误（HTTP %d）" % status
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise EnrollError(
            ERROR_ENGINE_UNAVAILABLE,
            "连接百炼服务失败：%s" % mask_error_message(str(exc)),
        ) from exc

    try:
        result = json.loads(payload.decode("utf-8"))
        output = result.get("output") or {}
        voice_id = str(output.get("voice", "")).strip()
        target_model = str(output.get("target_model", "")).strip()
    except (json.JSONDecodeError, UnicodeDecodeError, AttributeError) as exc:
        raise EnrollError(
            ERROR_ENGINE_UNAVAILABLE, "服务端返回无法解析"
        ) from exc
    if not voice_id:
        raise EnrollError(
            ERROR_ENGINE_UNAVAILABLE,
            "服务端未返回音色 ID（%s）" % _safe_detail(payload),
        )
    return voice_id, target_model


def _safe_detail(payload: bytes) -> str:
    """从错误响应提取可安全展示的摘要（经 mask_error_message 脱敏）。"""
    try:
        detail = json.loads(payload.decode("utf-8"))
        message = detail.get("message") or str(detail)
    except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
        message = payload[:120].decode("utf-8", errors="replace")
    return mask_error_message(message)


def _error(error_code: str, message: str) -> dict:
    return {
        "status": "error",
        "voice_id": "",
        "target_model": ALIYUN_MODEL_ID,
        "message": message,
        "error_code": error_code,
    }
