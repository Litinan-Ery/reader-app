import Foundation

// MARK: - PythonRPCClient

final class PythonRPCClient {
    private let socketPath: String
    private var fd: Int32 = -1
    private let lock = NSLock()
    private var nextRequestId = 1

    init(socketPath: String = NSHomeDirectory() + "/.reader/backend.sock") {
        self.socketPath = socketPath
    }

    // MARK: - Request ID

    private func generateRequestId() -> Int {
        lock.lock(); defer { lock.unlock() }
        let id = nextRequestId
        nextRequestId += 1
        return id
    }

    // MARK: - Core Send

    private func sendRequest(method: String, params: AnyCodable? = nil) throws -> RPCResponse {
        let id = generateRequestId()
        let request = RPCRequest(id: id, method: method, params: params)
        let data = try JSONEncoder().encode(request)
        try openSocketIfNeeded()
        var packet = withUnsafeBytes(of: UInt32(data.count).bigEndian) { Data($0) }
        packet.append(data)
        try writeAll(packet)
        let responseData = try readResponse()
        let response = try JSONDecoder().decode(RPCResponse.self, from: responseData)
        if let errorPayload = response.error {
            throw RPCError.serverError(code: errorPayload.code, message: errorPayload.message)
        }
        return response
    }

    // MARK: - Convenience Methods

    func getStatus() throws -> RPCResponse {
        return try sendRequest(method: "get_status")
    }

    func parseFile(path: String) throws -> RPCResponse {
        return try sendRequest(method: "parse_file", params: .dict(["file_path": .string(path)]))
    }

    func parseContent(content: String, sourceUrl: String? = nil) throws -> RPCResponse {
        var params: [String: AnyCodable] = ["content": .string(content)]
        if let url = sourceUrl { params["source_url"] = .string(url) }
        return try sendRequest(method: "parse_content", params: .dict(params))
    }

    func segmentText(text: String) throws -> RPCResponse {
        return try sendRequest(method: "segment_text", params: .dict(["text": .string(text)]))
    }

    func ttsStatus() throws -> RPCResponse {
        return try sendRequest(method: "tts_status")
    }

    func ttsGenerate(text: String, segmentIndex: Int) throws -> RPCResponse {
        return try sendRequest(method: "tts_generate", params: .dict([
            "text": .string(text),
            "segment_index": .int(segmentIndex)
        ]))
    }

    func ttsSelectEngine(engine: String) throws -> RPCResponse {
        return try sendRequest(method: "tts_select_engine", params: .dict(["engine": .string(engine)]))
    }

    func sendShutdown() throws -> RPCResponse {
        return try sendRequest(method: "shutdown")
    }

    // MARK: - Socket Management

    private func openSocketIfNeeded() throws {
        guard fd == -1 else { return }
        fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { throw RPCError.socketError("socket() failed") }

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        socketPath.withCString { cStr in
            withUnsafeMutablePointer(to: &addr.sun_path) { sunPathPtr in
                sunPathPtr.withMemoryRebound(to: Int8.self, capacity: Int(addr.sun_path.count)) { dst in
                    _ = strncpy(dst, cStr, addr.sun_path.count)
                }
            }
        }

        let pathLen = socketPath.withCString { strlen($0) }
        var addrLen = socklen_t(MemoryLayout<sockaddr_un>.size)
        if pathLen < addr.sun_path.count {
            addrLen = socklen_t(pathLen) + socklen_t(MemoryLayout<sa_family_t>.size)
        }

        let result = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(fd, $0, addrLen)
            }
        }
        guard result == 0 else {
            let msg = String(cString: strerror(errno))
            close(fd); fd = -1
            throw RPCError.socketError("connect() failed: \(msg)")
        }
    }

    private func writeAll(_ data: Data) throws {
        let count = data.count
        let sent = data.withUnsafeBytes { ptr in
            Darwin.write(fd, ptr.baseAddress!, count)
        }
        guard sent == count else {
            throw RPCError.socketError("write() incomplete: \(sent)/\(count)")
        }
    }

    private func readExactly(_ count: Int) throws -> Data {
        var buf = Data(count: count)
        var received = 0
        while received < count {
            let n = buf.withUnsafeMutableBytes { ptr in
                Darwin.read(fd, ptr.baseAddress!.advanced(by: received), count - received)
            }
            if n <= 0 { throw RPCError.socketError("read() returned \(n)") }
            received += n
        }
        return buf
    }

    private func readResponse() throws -> Data {
        let lenBytes = try readExactly(4)
        let length = lenBytes.withUnsafeBytes { $0.load(as: UInt32.self).bigEndian }
        return try readExactly(Int(length))
    }

    deinit {
        if fd >= 0 { close(fd) }
    }
}

// MARK: - RPCError

enum RPCError: Error, LocalizedError {
    case socketError(String)
    case serverError(code: Int, message: String)

    var errorDescription: String? {
        switch self {
        case .socketError(let msg):
            return "Socket error: \(msg)"
        case .serverError(let code, let msg):
            return "Server error \(code): \(msg)"
        }
    }
}
