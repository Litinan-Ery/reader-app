"""TTS engine catalog, connection status, and ephemeral credential store.

P0-A 配置与安全基础：

- 三个稳定引擎 ID（PRD 三选一），对 RPC 层公开的目录信息。
- 云端凭证只保存在后端进程内存中（由 Swift 通过 `tts_set_credentials`
  注入，短生命周期认证上下文）；绝不写入磁盘、绝不进入日志。
- 脱敏工具：任何日志、错误信息、RPC 参数序列化都不得包含完整凭证。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Dict, Optional

# ---------------------------------------------------------------------------
# 稳定引擎 ID（与 TECHNICAL_ARCHITECTURE.md §8.2 对齐）
# ---------------------------------------------------------------------------
ENGINE_LOCAL_QWEN3 = "local.qwen3.0_6b"
ENGINE_ALIYUN_REALTIME = "aliyun.qwen_tts_vc_realtime"
ENGINE_VOLCENGINE_V3 = "volcengine.doubao_voice_v3"

ALL_ENGINE_IDS = (
    ENGINE_LOCAL_QWEN3,
    ENGINE_ALIYUN_REALTIME,
    ENGINE_VOLCENGINE_V3,
)

# 本地引擎内部实例 ID（mlx 引擎，保持既有实现不变）
LOCAL_INTERNAL_ENGINE_ID = "mlx_qwen3_0.6b"

# 阿里云百炼 · Qwen3-TTS-VC-Realtime（华北2 北京，PRD 固定端点，不做地域切换）
# 声音复刻系列最新快照版；克隆音色须以 target_model 绑定本模型（不能跨模型使用）。
ALIYUN_MODEL_ID = "qwen3-tts-vc-realtime-2026-01-15"
# 旧域 dashscope.aliyuncs.com 仍完全可用且只需 API Key（官方文档确认），
# 新域 {WorkspaceId}.cn-beijing.maas.aliyuncs.com 需要业务空间 ID，v1 界面
# 不提供该字段，故使用旧域；P0-C 流式适配器如需更低延迟可再评估。
# Qwen-TTS Realtime 协议：模型经 URL 查询参数 model 指定（不带 model 参数会失败）。
ALIYUN_WS_URL = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=" + ALIYUN_MODEL_ID
)

# 阿里云百炼 · 声音复刻（qwen-voice-enrollment，HTTP 创建云端克隆音色）
# 官方接口：POST customization；target_model 必须与合成模型完全一致。
ALIYUN_ENROLL_ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization"
)
ALIYUN_ENROLL_MODEL = "qwen-voice-enrollment"
ENROLL_PREFERRED_NAME = "readerapp"
ENROLL_HTTP_TIMEOUT_SEC = 30.0
# 声音复刻输入上限（官方：推荐 10–20 秒，最长 60 秒，≤10MB）
ENROLL_MAX_DURATION_SEC = 60.0
ENROLL_MAX_FILE_BYTES = 10 * 1024 * 1024

# 火山引擎 · 豆包语音合成大模型 V3（单向流式端点）
VOLCENGINE_WS_URL = "wss://openspeech.bytedance.com/api/v3/tts/unidirectional/stream"
VOLCENGINE_RESOURCE_ID = "seed-tts-2.0"  # 大模型语音合成（非 ICL）资源

# ---------------------------------------------------------------------------
# 连接状态（PRD：未配置/待验证/已连接/验证失败；本地另有 可用/未安装/加载失败）
# ---------------------------------------------------------------------------
STATUS_UNCONFIGURED = "unconfigured"   # 未配置（缺凭证）
STATUS_UNVALIDATED = "unvalidated"     # 待验证（已配置但尚未验证 / 修改后）
STATUS_VALIDATING = "validating"       # 验证中（瞬时）
STATUS_CONNECTED = "connected"         # 已连接
STATUS_INVALID = "invalid"             # 验证失败
STATUS_UNAVAILABLE = "unavailable"     # 服务不可用 / 适配器未实现 / 网络错误

# 稳定业务错误码（TECHNICAL_ARCHITECTURE.md §11.2）
ERROR_ENGINE_NOT_CONFIGURED = "ENGINE_NOT_CONFIGURED"
ERROR_CREDENTIALS_MISSING = "CREDENTIALS_MISSING"
ERROR_CREDENTIALS_INVALID = "CREDENTIALS_INVALID"
ERROR_VOICE_ID_MISSING = "VOICE_ID_MISSING"
ERROR_ENGINE_UNAVAILABLE = "ENGINE_UNAVAILABLE"
ERROR_REQUEST_CANCELLED = "REQUEST_CANCELLED"
ERROR_AUDIO_FORMAT_UNSUPPORTED = "AUDIO_FORMAT_UNSUPPORTED"
ERROR_ENROLL_AUDIO_INVALID = "ENROLL_AUDIO_INVALID"
ERROR_SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
ERROR_SESSION_ENGINE_MISMATCH = "SESSION_ENGINE_MISMATCH"


def mask_credential(value: Optional[str]) -> str:
    """脱敏：只保留末四位，其余以星号代替。空值返回 <empty>。

    用于日志与错误信息；任何情况下不得输出完整凭证。
    """
    if not value:
        return "<empty>"
    if len(value) < 5:
        return "****"  # 极短值整体掩蔽
    return "*" * (len(value) - 4) + value[-4:]


def mask_error_message(message: str) -> str:
    """对服务端/网络错误信息做粗粒度脱敏。

    云端错误文本可能回显请求头（含凭证），此处仅允许已知的错误码与
    固定文案通过；其余一律替换为通用提示。
    """
    if not message:
        return ""
    known_safe = (
        "InvalidApiKey",
        "Invalid API Key",
        "unauthorized",
        "Unauthorized",
        "forbidden",
        "Forbidden",
        "authenticate request",
        "grant not found",
        "access denied",
        "InvalidAccessKeyId",
        "SignatureDoesNotMatch",
        "quota",
        "Quota",
        "resource id is mismatched",
    )
    if any(k in message for k in known_safe):
        return message
    # 不认识的错误文本可能夹带请求内容，只保留分类前缀
    return "连接失败（详情已脱敏）"


# ---------------------------------------------------------------------------
# 引擎目录（RPC `tts_list_engines` 数据源）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class EngineCatalogEntry:
    engine_id: str
    provider: str            # "local" | "aliyun" | "volcengine"
    name: str                # 界面展示名
    model_id: str            # 模型标识
    requires_credential: bool
    requires_cloud_voice_id: bool  # 云端引擎必须使用 VoiceProfile 云端克隆音色
    endpoint: str = ""       # 固定端点（界面只读提示）
    local_internal_id: Optional[str] = None  # 本地引擎内部实例 ID


ENGINE_CATALOG: Dict[str, EngineCatalogEntry] = {
    ENGINE_LOCAL_QWEN3: EngineCatalogEntry(
        engine_id=ENGINE_LOCAL_QWEN3,
        provider="local",
        name="本地 Qwen3",
        model_id="Qwen3-TTS-12Hz-0.6B-Base",
        requires_credential=False,
        requires_cloud_voice_id=False,
        local_internal_id=LOCAL_INTERNAL_ENGINE_ID,
    ),
    ENGINE_ALIYUN_REALTIME: EngineCatalogEntry(
        engine_id=ENGINE_ALIYUN_REALTIME,
        provider="aliyun",
        name="阿里云百炼 · Qwen3-TTS-VC-Realtime",
        model_id=ALIYUN_MODEL_ID,
        requires_credential=True,
        requires_cloud_voice_id=True,
        endpoint=ALIYUN_WS_URL,
    ),
    ENGINE_VOLCENGINE_V3: EngineCatalogEntry(
        engine_id=ENGINE_VOLCENGINE_V3,
        provider="volcengine",
        name="火山引擎 · 豆包语音",
        model_id="语音合成大模型 V3",
        requires_credential=True,
        requires_cloud_voice_id=True,
        endpoint=VOLCENGINE_WS_URL,
    ),
}


def get_catalog_entry(engine_id: str) -> Optional[EngineCatalogEntry]:
    return ENGINE_CATALOG.get(engine_id)


# ---------------------------------------------------------------------------
# 云端凭证（进程内、短生命周期）
# ---------------------------------------------------------------------------
class CredentialStore:
    """In-memory credential store injected by the Swift app.

    - 只保存在进程内存，退出即失；绝不写盘、绝不进日志、绝不进缓存键。
    - 结构按提供商区分：aliyun 有 api_key；volcengine 有 app_id + access_token。
    - 同一引擎重复注入会整体替换。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._credentials: Dict[str, Dict[str, str]] = {}

    def set_credentials(self, engine_id: str, credentials: Dict[str, str]) -> None:
        """Replace the in-memory credentials for an engine (Swift 注入)。"""
        allowed = self._allowed_fields(engine_id)
        cleaned = {k: v for k, v in credentials.items() if k in allowed and v}
        with self._lock:
            self._credentials[engine_id] = cleaned

    def get_credentials(self, engine_id: str) -> Dict[str, str]:
        with self._lock:
            return dict(self._credentials.get(engine_id, {}))

    def has_credentials(self, engine_id: str) -> bool:
        entry = get_catalog_entry(engine_id)
        if entry is None or not entry.requires_credential:
            return True
        creds = self.get_credentials(engine_id)
        if entry.provider == "aliyun":
            return bool(creds.get("api_key"))
        if entry.provider == "volcengine":
            return bool(creds.get("app_id")) and bool(creds.get("access_token"))
        return True

    def mask_summary(self, engine_id: str) -> Dict[str, str]:
        """脱敏摘要（只含末四位），供界面回显，绝不含完整凭证。"""
        creds = self.get_credentials(engine_id)
        return {k: mask_credential(v) for k, v in creds.items()}

    def clear(self, engine_id: str) -> None:
        with self._lock:
            self._credentials.pop(engine_id, None)

    @staticmethod
    def _allowed_fields(engine_id: str) -> set:
        entry = get_catalog_entry(engine_id)
        if entry is None:
            return set()
        if entry.provider == "aliyun":
            return {"api_key"}
        if entry.provider == "volcengine":
            return {"app_id", "access_token"}
        return set()


# 全局单例：后端进程内唯一凭证持有者
credential_store = CredentialStore()
