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
        // 关键：JSONEncoder 的 keyed container 按哈希序输出（String 哈希跨进程
        // 随机 seed），必须 sortedKeys 才能得到跨运行稳定的指纹。
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let data = (try? encoder.encode(payload)) ?? Data()
        if getenv("READER_FP_DEBUG") != nil {
            print("[fp-debug] title=\(title ?? "nil") url=\(sourceURL ?? "nil") "
                + "blocks=\(blocks.count) json=\(String(data: data, encoding: .utf8)?.prefix(300) ?? "")")
            fflush(stdout)
        }
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}
