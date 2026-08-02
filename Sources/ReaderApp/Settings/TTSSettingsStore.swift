import Foundation

/// 非敏感偏好存储（选中引擎、连接状态、验证时间）。
/// 凭证绝不进入 UserDefaults——只存 Keychain（见 KeychainCredentialStore）。
final class TTSSettingsStore {
    private let defaults: UserDefaults

    static let schemaVersion = 1
    private static let versionKey = "tts.settings.schemaVersion"
    private static let selectedEngineKey = "tts.settings.selectedEngineID"
    private static func statusKey(_ id: TTSEngineID) -> String { "tts.status.\(id.rawValue)" }
    private static func validatedAtKey(_ id: TTSEngineID) -> String { "tts.status.\(id.rawValue).validatedAt" }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        // 首次写入 schema 版本；将来迁移时按版本升级
        if defaults.object(forKey: Self.versionKey) == nil {
            defaults.set(Self.schemaVersion, forKey: Self.versionKey)
            defaults.set(TTSEngineID.localQwen3.rawValue, forKey: Self.selectedEngineKey)
        }
    }

    // MARK: - 选中引擎（PRD：首次启动默认本地 Qwen3）

    var selectedEngineID: TTSEngineID {
        get {
            guard let raw = defaults.string(forKey: Self.selectedEngineKey),
                  let id = TTSEngineID(rawValue: raw) else {
                return .localQwen3
            }
            return id
        }
        set { defaults.set(newValue.rawValue, forKey: Self.selectedEngineKey) }
    }

    // MARK: - 连接状态（只存状态与时间，不存凭证）

    func connectionStatus(for id: TTSEngineID) -> TTSConnectionStatus {
        guard let raw = defaults.string(forKey: Self.statusKey(id)),
              let status = TTSConnectionStatus(rawValue: raw) else {
            return .unconfigured
        }
        return status
    }

    func setConnectionStatus(_ status: TTSConnectionStatus, for id: TTSEngineID) {
        defaults.set(status.rawValue, forKey: Self.statusKey(id))
    }

    func validatedAt(for id: TTSEngineID) -> Date? {
        defaults.object(forKey: Self.validatedAtKey(id)) as? Date
    }

    func setValidatedAt(_ date: Date?, for id: TTSEngineID) {
        if let date {
            defaults.set(date, forKey: Self.validatedAtKey(id))
        } else {
            defaults.removeObject(forKey: Self.validatedAtKey(id))
        }
    }

    // MARK: - 云端凭证是否已配置（Keychain 为准）

    func hasCloudCredentials(for id: TTSEngineID) -> Bool {
        switch id {
        case .localQwen3:
            return true
        case .aliyun:
            return KeychainCredentialStore.load(kind: .aliyunAPIKey) != nil
        case .volcengine:
            return KeychainCredentialStore.load(kind: .volcengineAppID) != nil
                && KeychainCredentialStore.load(kind: .volcengineAccessToken) != nil
        }
    }

    /// 播放前可用性检查（PRD：不可用云端引擎阻断并引导设置，不静默回退）。
    /// - Parameter showOpenSettings: 阻断时是否自动打开设置（调用方决定）。
    func playbackGate(for id: TTSEngineID) -> EngineGateResult {
        switch id {
        case .localQwen3:
            return .allowed(engineID: id)
        case .aliyun, .volcengine:
            if !hasCloudCredentials(for: id) {
                return .blocked(reason: "当前 TTS 引擎未配置凭证，请在设置中配置后重试")
            }
            if !VoiceProfile.shared.hasCloudVoice(for: id.provider) {
                return .blocked(reason: "当前云端引擎缺少已授权的克隆音色，暂时不可用")
            }
            if connectionStatus(for: id) == .invalid {
                return .blocked(reason: "当前 TTS 引擎凭证验证失败，请在设置中重新验证")
            }
            return .allowed(engineID: id)
        }
    }
}
