import Foundation

/// TTS 模型配置模块状态机（TECHNICAL_ARCHITECTURE.md §9.2）：
/// closed → open.clean → open.dirty → open.validating → open.valid/invalid
/// → close.persisting → closed
///
/// 关闭即保存（PRD）：模型选择存 UserDefaults，凭证只进 Keychain；
/// 云端状态修改后立即降为“待验证”；关闭不强制联网验证。
// 后台任务只执行阻塞式 RPC/Keychain 读取；所有 @Published 写入均切回主线程。
final class TTSSettingsViewModel: ObservableObject, @unchecked Sendable {
    // MARK: - Published UI state

    @Published private(set) var engines: [TTSEngineInfo] = TTSEngineInfo.fallbackCatalog
    @Published var selectedEngineID: TTSEngineID {
        didSet { markDirty() }
    }
    @Published private(set) var isPresented = false
    @Published private(set) var isDirty = false
    @Published private(set) var isValidating = false
    @Published private(set) var validationMessage = ""
    @Published private(set) var catalogLoaded = false
    /// 当前声音样本文件名（由主视图模型同步，用于本地引擎卡展示）
    @Published var referenceVoiceName = "未选择"

    var referenceVoiceLabel: String {
        referenceVoiceName.isEmpty ? "未选择" : referenceVoiceName
    }

    // 表单（空 = 未编辑，保持原 Keychain 值；非空 = 关闭时替换）
    @Published var apiKeyInput = ""
    @Published var cloudVoiceIDInput = ""
    @Published var appIDInput = ""
    @Published var accessTokenInput = ""
    @Published var showAPIKey = false
    @Published var showCloudVoiceID = false
    @Published var showAccessToken = false

    /// SwiftUI 首屏渲染不得同步访问 Keychain。这里缓存非敏感的“已配置”状态
    /// 和遮蔽值；用户主动打开设置时再用 Keychain 实值校准。
    @Published private var credentialConfigured: [TTSEngineID: Bool] = [:]
    @Published private var cloudVoiceConfigured: [TTSEngineID: Bool] = [:]
    @Published private var maskedCredentialValues: [KeychainCredentialStore.Kind: String] = [:]
    private var runtimeCredentials: [KeychainCredentialStore.Kind: String] = [:]

    /// 连接状态（内存中；关闭时一次性持久化到 UserDefaults）
    private var statuses: [TTSEngineID: TTSConnectionStatus] = [:]
    private var validatedAt: [TTSEngineID: Date?] = [:]

    // MARK: - Services

    private let store = TTSSettingsStore()
    private let rpc = PythonRPCClient()

    init() {
        selectedEngineID = store.selectedEngineID
        for id in TTSEngineID.allCases {
            statuses[id] = store.connectionStatus(for: id)
            validatedAt[id] = store.validatedAt(for: id)
        }
        credentialConfigured[.localQwen3] = true
        credentialConfigured[.aliyun] = statuses[.aliyun] != .unconfigured
        credentialConfigured[.volcengine] = statuses[.volcengine] != .unconfigured
        cloudVoiceConfigured[.localQwen3] = true
        // connected 表示此前已经越过播放门；打开设置时再按 Keychain 校准。
        cloudVoiceConfigured[.aliyun] = statuses[.aliyun] == .connected
        cloudVoiceConfigured[.volcengine] = false
        if credentialConfigured[.aliyun] == true {
            maskedCredentialValues[.aliyunAPIKey] = "•••••••• 已配置"
        }
        if credentialConfigured[.volcengine] == true {
            maskedCredentialValues[.volcengineAppID] = "•••••••• 已配置"
            maskedCredentialValues[.volcengineAccessToken] = "•••••••• 已配置"
        }
        if cloudVoiceConfigured[.aliyun] == true {
            maskedCredentialValues[.aliyunCloudVoiceID] = "•••••••• 已配置"
        }
        refreshSecurityCacheAsync()
    }

    // MARK: - 状态派生

    /// 界面显示状态：表单修改后云端立即“待验证”；未配置凭证显示“未配置”。
    func displayStatus(for id: TTSEngineID) -> TTSConnectionStatus {
        if id == .localQwen3 { return .connected }
        if !hasCredentialsConfigured(id) { return .unconfigured }
        if fieldEdited(for: id) { return .unvalidated }
        return statuses[id] ?? .unvalidated
    }

    func validatedAtText(for id: TTSEngineID) -> String? {
        guard let date = validatedAt[id] ?? nil else { return nil }
        return Self.formatter.string(from: date)
    }

    /// 云端缺音色 → 不可用（PRD：不得改用提供商预设音色）
    func isCloudVoiceMissing(for id: TTSEngineID) -> Bool {
        guard id != .localQwen3 else { return false }
        if id == .aliyun && !cloudVoiceIDInput.isEmpty { return false }
        return !(cloudVoiceConfigured[id] ?? false)
    }

    var aliyunCloudVoiceConfigured: Bool {
        cloudVoiceConfigured[.aliyun] ?? false
    }

    /// 本地引擎就绪状态（目录来自后端）
    func localReadyLabel(for id: TTSEngineID) -> (text: String, isError: Bool) {
        guard id == .localQwen3 else { return ("", false) }
        guard let entry = engines.first(where: { $0.engineID == .localQwen3 }) else {
            return ("状态未知", false)
        }
        guard let local = entry.local else { return ("可用", false) }
        if local.ready { return ("可用", false) }
        return ("加载失败：" + (local.error ?? "未知错误"), true)
    }

    /// 齿轮警示点（PRD：已选云端模型缺少凭证 / 缺少克隆音色 / 验证失败）
    var gearWarningVisible: Bool {
        guard selectedEngineID != .localQwen3 else { return false }
        if !(credentialConfigured[selectedEngineID] ?? false) { return true }
        if !(cloudVoiceConfigured[selectedEngineID] ?? false) { return true }
        if statuses[selectedEngineID] == .invalid || statuses[selectedEngineID] == .unavailable {
            return true
        }
        return false
    }

    /// 播放前可用性门（PRD：不可用引擎阻断播放并引导回设置）
    func playbackGate() -> EngineGateResult {
        let id = selectedEngineID
        guard id != .localQwen3 else { return .allowed(engineID: id) }
        guard hasCredentialsConfigured(id) else {
            return .blocked(reason: "当前 TTS 引擎未配置凭证，请在设置中配置后重试")
        }
        guard !isCloudVoiceMissing(for: id) else {
            return .blocked(reason: "当前云端引擎缺少已授权的克隆音色，暂时不可用")
        }
        if statuses[id] == .invalid {
            return .blocked(reason: "当前 TTS 引擎凭证验证失败，请在设置中重新验证")
        }
        return .allowed(engineID: id)
    }

    // MARK: - 表单编辑

    func fieldEdited(for id: TTSEngineID) -> Bool {
        switch id {
        case .aliyun: return !apiKeyInput.isEmpty
        case .volcengine: return !appIDInput.isEmpty || !accessTokenInput.isEmpty
        case .localQwen3: return false
        }
    }

    func select(_ id: TTSEngineID) {
        guard id != selectedEngineID else { return }
        selectedEngineID = id
        validationMessage = ""
        markDirty()
    }

    func apiKeyEdited() { markDirty() }
    func cloudVoiceIDEdited() { markDirty() }
    func appIDEdited() { markDirty() }
    func tokenEdited() { markDirty() }

    private func markDirty() {
        isDirty = true
        validationMessage = ""
    }

    // MARK: - 打开 / 关闭（关闭即保存）

    func open() {
        guard !isPresented else { return }
        isPresented = true
        isDirty = false
        validationMessage = ""
        apiKeyInput = ""
        cloudVoiceIDInput = ""
        appIDInput = ""
        accessTokenInput = ""
        showAPIKey = false
        showCloudVoiceID = false
        showAccessToken = false
        refreshSecurityCacheAsync()
        // 目录从后端刷新（含本地引擎就绪状态）；失败时保留静态兜底目录
        Task {
            await refreshCatalog()
        }
    }

    func close() {
        persist()
        isPresented = false
    }

    private func persist() {
        // 1) 选择与状态 → UserDefaults（非敏感）
        store.selectedEngineID = selectedEngineID
        for id in TTSEngineID.allCases {
            store.setConnectionStatus(statuses[id] ?? .unconfigured, for: id)
            store.setValidatedAt(validatedAt[id] ?? nil, for: id)
        }
        // 2) 凭证 → Keychain（仅保存编辑过的字段；空 = 保持不变）
        if !apiKeyInput.isEmpty {
            try? KeychainCredentialStore.save(apiKeyInput, kind: .aliyunAPIKey)
            runtimeCredentials[.aliyunAPIKey] = apiKeyInput
            credentialConfigured[.aliyun] = true
            maskedCredentialValues[.aliyunAPIKey] = KeychainCredentialStore.masked(apiKeyInput)
        }
        if !appIDInput.isEmpty {
            try? KeychainCredentialStore.save(appIDInput, kind: .volcengineAppID)
            runtimeCredentials[.volcengineAppID] = appIDInput
            maskedCredentialValues[.volcengineAppID] = KeychainCredentialStore.masked(appIDInput)
        }
        if !accessTokenInput.isEmpty {
            try? KeychainCredentialStore.save(accessTokenInput, kind: .volcengineAccessToken)
            runtimeCredentials[.volcengineAccessToken] = accessTokenInput
            maskedCredentialValues[.volcengineAccessToken] = KeychainCredentialStore.masked(accessTokenInput)
        }
        credentialConfigured[.volcengine] = maskedCredentialValues[.volcengineAppID] != nil
            && maskedCredentialValues[.volcengineAppID] != "未配置"
            && maskedCredentialValues[.volcengineAccessToken] != nil
            && maskedCredentialValues[.volcengineAccessToken] != "未配置"
        // 3) 云端克隆音色 ID → Keychain（同样空 = 保持不变）
        if !cloudVoiceIDInput.isEmpty {
            VoiceProfile.shared.setCloudVoiceID(
                provider: "aliyun", id: cloudVoiceIDInput
            )
            noteCloudVoiceID(cloudVoiceIDInput)
        }
        isDirty = false
    }

    private struct SecurityCacheSnapshot: Sendable {
        let apiKey: String?
        let cloudVoiceID: String?
        let appID: String?
        let accessToken: String?
    }

    private static func loadSecurityCache() -> SecurityCacheSnapshot {
        SecurityCacheSnapshot(
            apiKey: KeychainCredentialStore.load(kind: .aliyunAPIKey),
            cloudVoiceID: KeychainCredentialStore.load(kind: .aliyunCloudVoiceID),
            appID: KeychainCredentialStore.load(kind: .volcengineAppID),
            accessToken: KeychainCredentialStore.load(kind: .volcengineAccessToken)
        )
    }

    private func refreshSecurityCacheAsync() {
        DispatchQueue.global(qos: .userInitiated).async {
            let snapshot = Self.loadSecurityCache()
            RunLoop.main.perform { [weak self] in
                self?.applySecurityCache(snapshot)
            }
        }
    }

    private func applySecurityCache(_ snapshot: SecurityCacheSnapshot) {
        let apiKey = snapshot.apiKey
        let cloudVoiceID = snapshot.cloudVoiceID
        let appID = snapshot.appID
        let accessToken = snapshot.accessToken
        credentialConfigured[.aliyun] = apiKey != nil
        credentialConfigured[.volcengine] = appID != nil && accessToken != nil
        cloudVoiceConfigured[.aliyun] = cloudVoiceID != nil
        maskedCredentialValues[.aliyunAPIKey] = KeychainCredentialStore.masked(apiKey)
        maskedCredentialValues[.aliyunCloudVoiceID] = KeychainCredentialStore.masked(cloudVoiceID)
        maskedCredentialValues[.volcengineAppID] = KeychainCredentialStore.masked(appID)
        maskedCredentialValues[.volcengineAccessToken] = KeychainCredentialStore.masked(accessToken)
        runtimeCredentials[.aliyunAPIKey] = apiKey
        runtimeCredentials[.aliyunCloudVoiceID] = cloudVoiceID
        runtimeCredentials[.volcengineAppID] = appID
        runtimeCredentials[.volcengineAccessToken] = accessToken
    }

    func noteCloudVoiceID(_ id: String) {
        cloudVoiceConfigured[.aliyun] = !id.isEmpty
        runtimeCredentials[.aliyunCloudVoiceID] = id.isEmpty ? nil : id
        maskedCredentialValues[.aliyunCloudVoiceID] = KeychainCredentialStore.masked(id)
    }

    func providerVoiceID(for id: TTSEngineID) -> String? {
        switch id {
        case .localQwen3:
            return nil
        case .aliyun:
            return runtimeCredentials[.aliyunCloudVoiceID]
                ?? VoiceProfile.shared.cloudVoiceID(provider: id.provider)
        case .volcengine:
            return VoiceProfile.shared.cloudVoiceID(provider: id.provider)
        }
    }

    // MARK: - RPC

    private func refreshCatalog() async {
        let list: [TTSEngineInfo]
        do {
            list = try rpc.ttsListEngines()
        } catch {
            // 目录请求失败时保留静态兜底（三个选项仍可操作）
            list = []
        }
        guard !list.isEmpty else { return }
        RunLoop.main.perform { [weak self] in
            guard let self else { return }
            self.engines = list
            self.catalogLoaded = true
        }
    }

    /// 验证连接：先注入进程内凭证（短生命周期认证上下文），再做最小连接检查。
    func validate() {
        guard !isValidating else { return }
        let id = selectedEngineID
        guard id != .localQwen3 else {
            validationMessage = "本地引擎无需验证"
            return
        }
        let effective = effectiveCredentials(for: id)
        guard !effective.isEmpty else {
            validationMessage = "请先填写凭证再验证"
            return
        }

        isValidating = true
        statuses[id] = .validating
        validationMessage = ""
        Task {
            let outcome: (status: TTSConnectionStatus, message: String, date: Date?)
            do {
                // 1) 注入进程内凭证（不落盘）
                _ = try rpc.ttsSetCredentials(
                    engineID: id.rawValue,
                    apiKey: id == .aliyun ? effective["api_key"] : nil,
                    appID: id == .volcengine ? effective["app_id"] : nil,
                    accessToken: id == .volcengine ? effective["access_token"] : nil
                )
                // 2) 最小连接检查（只做鉴权，不上传正文/录音）
                let result = try rpc.ttsValidateConfig(engineID: id.rawValue)
                outcome = (result.status, result.message, result.validatedAt)
            } catch {
                outcome = (.unavailable, "验证失败：\(error.localizedDescription)", nil)
            }
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.statuses[id] = outcome.status
                self.validatedAt[id] = outcome.date
                self.validationMessage = outcome.message
                self.isValidating = false
            }
        }
    }

    /// 当前生效凭证：已编辑值优先，否则用 Keychain 存量（供验证/注入）
    func effectiveCredentials(for id: TTSEngineID) -> [String: String] {
        switch id {
        case .localQwen3:
            return [:]
        case .aliyun:
            let stored = runtimeCredentials[.aliyunAPIKey]
                ?? KeychainCredentialStore.load(kind: .aliyunAPIKey)
            if let value = apiKeyInput.isEmpty ? stored : apiKeyInput {
                return ["api_key": value]
            }
            return [:]
        case .volcengine:
            var result: [String: String] = [:]
            let storedApp = runtimeCredentials[.volcengineAppID]
                ?? KeychainCredentialStore.load(kind: .volcengineAppID)
            let storedToken = runtimeCredentials[.volcengineAccessToken]
                ?? KeychainCredentialStore.load(kind: .volcengineAccessToken)
            if let value = appIDInput.isEmpty ? storedApp : appIDInput {
                result["app_id"] = value
            }
            if let value = accessTokenInput.isEmpty ? storedToken : accessTokenInput {
                result["access_token"] = value
            }
            return result
        }
    }

    func hasCredentialsConfigured(_ id: TTSEngineID) -> Bool {
        switch id {
        case .localQwen3:
            return true
        case .aliyun:
            return !apiKeyInput.isEmpty || (credentialConfigured[id] ?? false)
        case .volcengine:
            let hasAppID = !appIDInput.isEmpty
                || (maskedCredentialValues[.volcengineAppID] != nil
                    && maskedCredentialValues[.volcengineAppID] != "未配置")
            let hasToken = !accessTokenInput.isEmpty
                || (maskedCredentialValues[.volcengineAccessToken] != nil
                    && maskedCredentialValues[.volcengineAccessToken] != "未配置")
            return hasAppID && hasToken
        }
    }

    // MARK: - 遮蔽值展示（只显示末四位）

    func maskedValue(for kind: KeychainCredentialStore.Kind) -> String {
        maskedCredentialValues[kind] ?? "未配置"
    }

    private static let formatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateFormat = "MM-dd HH:mm"
        return formatter
    }()
}
