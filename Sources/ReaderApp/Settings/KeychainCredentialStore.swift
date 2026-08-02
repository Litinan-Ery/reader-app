import Foundation
import Security

/// macOS Keychain 凭证存储（P0-A 安全边界）。
///
/// PRD：阿里云 API Key、火山引擎 App ID 和 Access Token 仅保存到 Keychain；
/// 应用偏好只保存不可逆的引用；日志、遥测和错误信息不得包含完整凭证。
enum KeychainCredentialStore {
    static let service = Bundle.main.bundleIdentifier ?? "com.hna.readerapp"

    enum Kind: String, CaseIterable {
        case aliyunAPIKey = "aliyun/dashscope_api_key"
        case aliyunCloudVoiceID = "aliyun/cloud_voice_id"
        case volcengineAppID = "volcengine/app_id"
        case volcengineAccessToken = "volcengine/access_token"

        var displayName: String {
            switch self {
            case .aliyunAPIKey: return "DashScope API Key"
            case .aliyunCloudVoiceID: return "云端克隆音色 ID"
            case .volcengineAppID: return "火山 App ID"
            case .volcengineAccessToken: return "Access Token"
            }
        }
    }

    enum KeychainError: Error, LocalizedError {
        case unexpectedStatus(OSStatus)
        case notFound

        var errorDescription: String? {
            switch self {
            case .unexpectedStatus(let status):
                return "Keychain 操作失败（\(status)）"
            case .notFound:
                return "Keychain 中未找到凭证"
            }
        }
    }

    // MARK: - CRUD

    static func save(_ value: String, kind: Kind) throws {
        guard !value.isEmpty else {
            try delete(kind: kind)
            return
        }
        let data = Data(value.utf8)
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: kind.rawValue,
        ]
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlock,
        ]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            var addQuery = query
            addQuery[kSecValueData as String] = data
            addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
            let addStatus = SecItemAdd(addQuery as CFDictionary, nil)
            guard addStatus == errSecSuccess else {
                throw KeychainError.unexpectedStatus(addStatus)
            }
        } else if status != errSecSuccess {
            throw KeychainError.unexpectedStatus(status)
        }
    }

    static func load(kind: Kind) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: kind.rawValue,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        guard status == errSecSuccess,
              let data = item as? Data,
              let value = String(data: data, encoding: .utf8) else {
            return nil
        }
        return value
    }

    static func delete(kind: Kind) throws {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: kind.rawValue,
        ]
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw KeychainError.unexpectedStatus(status)
        }
    }

    // MARK: - 遮蔽（只显示末四位；日志不得包含完整凭证）

    static func masked(_ value: String?) -> String {
        guard let value, !value.isEmpty else { return "未配置" }
        if value.count < 5 { return "••••" }
        let tail = String(value.suffix(4))
        return "•••••••• \(tail)"
    }

    static func redact(_ text: String) -> String {
        // 日志脱敏：把形如 sk-xxx 的 Key 形态替换为占位符
        let pattern = #"sk-[A-Za-z0-9_\-]{6,}"#
        return text.replacingOccurrences(
            of: pattern,
            with: "<redacted-key>",
            options: .regularExpression
        )
    }
}
