import Foundation

// MARK: - ContentBlockType

enum ContentBlockType: String, Codable {
    case heading
    case text
    case list
    case table
    case image
    case chart
}

// MARK: - ContentBlock

struct ContentBlock: Codable, Identifiable {
    let type: ContentBlockType
    let index: Int
    let content: String?
    let level: Int?
    let items: [String]?
    let ordered: Bool?
    let headers: [String]?
    let rows: [[String]]?
    let alt: String?
    let url: String?
    let source: String?

    var id: Int { index }

    var spokenText: String {
        switch type {
        case .heading:
            if let content = content {
                return "标题。\(content)"
            }
            return "标题。"
        case .text:
            return content ?? ""
        case .list:
            guard let items = items else { return "" }
            return items.enumerated().map { i, item in
                "第\(i + 1)项。\(item)"
            }.joined(separator: "。")
        case .table:
            guard let rows = rows, !rows.isEmpty else {
                guard let content, !content.isEmpty else { return "" }
                return "表格。\(content)"
            }
            let columnNames = headers ?? []
            var parts = ["表格。列标题是：\(columnNames.joined(separator: "，"))。"]
            for (rowIndex, row) in rows.enumerated() {
                let cells = row.enumerated().map { columnIndex, value in
                    let name = columnIndex < columnNames.count
                        ? columnNames[columnIndex]
                        : "第\(columnIndex + 1)列"
                    return "\(name)：\(value)"
                }
                parts.append("第\(rowIndex + 1)行。\(cells.joined(separator: "，"))。")
            }
            return parts.joined()
        case .image:
            if let alt, !alt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return "让我来看看。网页提供的图片说明是：\(alt)。"
            }
            return "让我来看看。这张图片暂时无法读取。"
        case .chart:
            if let alt, !alt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return "让我来看看。图表附带的说明是：\(alt)。"
            }
            return "让我来看看。这张图表暂时无法读取。"
        }
    }
}

// MARK: - ContentSnapshot

struct ContentSnapshot: Codable {
    let title: String?
    let sourceUrl: String?
    let language: String
    let contentFingerprint: String?
    let capturedAt: Date
    let blocks: [ContentBlock]
}

// MARK: - SourceDescriptor

enum SourceDescriptor: String, Codable {
    case localFile
    case publicURL
    case chromeTab
    case selection
}
