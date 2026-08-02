import Foundation

// MARK: - TTS 引擎三选一（PRD：本地 Qwen3 / 阿里云百炼 / 火山引擎豆包语音）

enum TTSEngineID: String, Codable, CaseIterable, Identifiable {
    case localQwen3 = "local.qwen3.0_6b"
    case aliyun = "aliyun.qwen_tts_vc_realtime"
    case volcengine = "volcengine.doubao_voice_v3"

    var id: String { rawValue }

    var provider: String {
        switch self {
        case .localQwen3: return "local"
        case .aliyun: return "aliyun"
        case .volcengine: return "volcengine"
        }
    }

    var displayName: String {
        switch self {
        case .localQwen3: return "本地 Qwen3"
        case .aliyun: return "阿里云百炼 · Qwen3-TTS-VC-Realtime"
        case .volcengine: return "火山引擎 · 豆包语音"
        }
    }

    var modelName: String {
        switch self {
        case .localQwen3: return "Qwen3-TTS-12Hz-0.6B-Base"
        case .aliyun: return "qwen3-tts-vc-realtime-2026-01-15"
        case .volcengine: return "语音合成大模型 V3"
        }
    }
}

/// 连接状态（PRD：未配置 / 待验证 / 已连接 / 验证失败；本地另分可用/未安装/加载失败）
enum TTSConnectionStatus: String, Codable {
    case unconfigured   // 未配置（缺凭证）
    case unvalidated    // 待验证
    case validating     // 验证中…
    case connected      // 已连接
    case invalid        // 验证失败
    case unavailable    // 服务不可用

    var label: String {
        switch self {
        case .unconfigured: return "未配置"
        case .unvalidated: return "待验证"
        case .validating: return "验证中…"
        case .connected: return "已连接"
        case .invalid: return "验证失败"
        case .unavailable: return "不可用"
        }
    }
}

/// `tts_list_engines` 返回的目录项
struct TTSEngineInfo: Codable, Identifiable {
    let engineId: String
    let provider: String
    let name: String
    let modelId: String
    let requiresCredential: Bool
    let requiresCloudVoiceId: Bool
    let endpoint: String
    let credentialConfigured: Bool
    let local: LocalStatus?

    var id: String { engineId }

    struct LocalStatus: Codable {
        let ready: Bool
        let error: String?
        let warmLatencyMs: Int?
    }

    var engineID: TTSEngineID? { TTSEngineID(rawValue: engineId) }

    /// 目录请求失败时的静态兜底（界面始终显示三个选项）
    static let fallbackCatalog: [TTSEngineInfo] = TTSEngineID.allCases.map { id in
        TTSEngineInfo(
            engineId: id.rawValue,
            provider: id.provider,
            name: id.displayName,
            modelId: id.modelName,
            requiresCredential: id != .localQwen3,
            requiresCloudVoiceId: id != .localQwen3,
            endpoint: "",
            credentialConfigured: false,
            local: nil
        )
    }
}

/// `tts_validate_config` 结果
struct TTSValidationResult {
    let status: TTSConnectionStatus
    let message: String
    let errorCode: String?
    let validatedAt: Date?
}

/// VoiceProfile 云端音色标识（P1 声音档案流程填充；当前由 TTS 模型设置直接录入）。
/// PRD 硬约束：云端引擎必须使用 VoiceProfile 中已授权的云端克隆音色 ID，
/// 缺少时该模型标记“不可用”，不得改用提供商预设音色。
/// 音色 ID 属于敏感标识（可关联用户身份），与凭证同等对待：只存 Keychain，
/// 界面回显遮蔽末四位，日志不得输出完整值。
struct VoiceProfile {
    static let shared = VoiceProfile()

    /// provider -> 已授权的云端克隆音色 ID（Keychain 为准，永驻内存）
    func cloudVoiceID(provider: String) -> String? {
        switch provider {
        case "aliyun":
            return KeychainCredentialStore.load(kind: .aliyunCloudVoiceID)
        default:
            return nil
        }
    }

    func hasCloudVoice(for provider: String) -> Bool {
        cloudVoiceID(provider: provider) != nil
    }

    /// 设置 / 清空云端克隆音色 ID（关闭即保存时调用；空值 = 删除）。
    func setCloudVoiceID(provider: String, id: String) {
        switch provider {
        case "aliyun":
            try? KeychainCredentialStore.save(id, kind: .aliyunCloudVoiceID)
        default:
            break
        }
    }
}

/// 播放前引擎可用性检查结果
enum EngineGateResult {
    case allowed(engineID: TTSEngineID)
    case blocked(reason: String)

    var isAllowed: Bool {
        if case .allowed = self { return true }
        return false
    }
}
