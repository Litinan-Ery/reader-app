import CryptoKit
import Foundation

enum SnapshotBuilder {
    static func make(
        title: String?,
        sourceURL: String?,
        language: String,
        blocks: [ContentBlock],
        capturedAt: Date = Date()
    ) -> ContentSnapshot {
        let fingerprint = makeFingerprint(
            title: title,
            sourceURL: sourceURL,
            blocks: blocks
        )
        return ContentSnapshot(
            title: title,
            sourceUrl: sourceURL,
            language: language.isEmpty ? "und" : language,
            contentFingerprint: fingerprint,
            capturedAt: capturedAt,
            blocks: blocks
        )
    }

    private static func makeFingerprint(
        title: String?,
        sourceURL: String?,
        blocks: [ContentBlock]
    ) -> String {
        struct FingerprintPayload: Encodable {
            let title: String?
            let sourceURL: String?
            let blocks: [ContentBlock]
        }

        let payload = FingerprintPayload(
            title: title,
            sourceURL: sourceURL,
            blocks: blocks
        )
        let data = (try? JSONEncoder().encode(payload)) ?? Data()
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}
