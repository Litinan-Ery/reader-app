import Foundation

// MARK: - RPC Messages

struct RPCRequest: Codable {
    let jsonrpc: String
    let id: Int
    let method: String
    let params: AnyCodable?

    init(id: Int, method: String, params: AnyCodable? = nil) {
        self.jsonrpc = "2.0"
        self.id = id
        self.method = method
        self.params = params
    }
}

struct RPCResponse: Codable {
    let jsonrpc: String
    let id: Int
    let result: AnyCodable?
    let error: RPCErrorPayload?

    init(id: Int, result: AnyCodable? = nil, error: RPCErrorPayload? = nil) {
        self.jsonrpc = "2.0"
        self.id = id
        self.result = result
        self.error = error
    }
}

struct RPCErrorPayload: Codable {
    let code: Int
    let message: String
    let data: AnyCodable?
}

// MARK: - AnyCodable

enum AnyCodable: Codable {
    case string(String)
    case int(Int)
    case double(Double)
    case bool(Bool)
    case array([AnyCodable])
    case dict([String: AnyCodable])
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() { self = .null; return }
        if let v = try? container.decode(String.self) { self = .string(v); return }
        if let v = try? container.decode(Int.self) { self = .int(v); return }
        if let v = try? container.decode(Double.self) { self = .double(v); return }
        if let v = try? container.decode(Bool.self) { self = .bool(v); return }
        if let v = try? container.decode([AnyCodable].self) { self = .array(v); return }
        if let v = try? container.decode([String: AnyCodable].self) { self = .dict(v); return }
        throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unsupported AnyCodable type")
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .string(let v): try container.encode(v)
        case .int(let v): try container.encode(v)
        case .double(let v): try container.encode(v)
        case .bool(let v): try container.encode(v)
        case .array(let v): try container.encode(v)
        case .dict(let v): try container.encode(v)
        case .null: try container.encodeNil()
        }
    }

    var stringValue: String? { if case .string(let v) = self { return v }; return nil }
    var intValue: Int? { if case .int(let v) = self { return v }; return nil }
    var doubleValue: Double? { if case .double(let v) = self { return v }; return nil }
    var boolValue: Bool? { if case .bool(let v) = self { return v }; return nil }
    var arrayValue: [AnyCodable]? { if case .array(let v) = self { return v }; return nil }
    var dictValue: [String: AnyCodable]? { if case .dict(let v) = self { return v }; return nil }
    var isNull: Bool { if case .null = self { return true }; return false }
}
