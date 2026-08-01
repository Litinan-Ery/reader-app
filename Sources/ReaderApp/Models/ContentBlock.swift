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
                return "Heading: \(content)"
            }
            return "Heading."
        case .text:
            return content ?? ""
        case .list:
            guard let items = items else { return "" }
            return items.enumerated().map { i, item in
                (ordered == true) ? "\(i + 1). \(item)" : "• \(item)"
            }.joined(separator: ". ")
        case .table:
            guard let headers = headers, let rows = rows else { return "" }
            var parts = headers.joined(separator: ", ") + ". "
            for (i, row) in rows.enumerated() {
                parts += "Row \(i + 1): " + row.joined(separator: ", ") + ". "
            }
            return parts
        case .image:
            return alt ?? "Image."
        case .chart:
            return alt ?? "Chart."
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
