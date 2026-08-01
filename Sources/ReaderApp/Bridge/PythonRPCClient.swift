import Foundation

struct TTSStreamSummary {
    let chunkCount: Int
    let durationMs: Int
    let truncated: Bool
    let warning: String?
}

enum RPCError: Error, LocalizedError {
    case socketError(String)
    case serverError(code: Int, message: String)
    case protocolError(String)

    var errorDescription: String? {
        switch self {
        case .socketError(let message):
            return "连接错误：\(message)"
        case .serverError(_, let message):
            return message
        case .protocolError(let message):
            return "协议错误：\(message)"
        }
    }
}

final class PythonRPCClient {
    private let socketPath: String
    private var fd: Int32 = -1
    private let idLock = NSLock()
    private let ioLock = NSLock()
    private var nextRequestId = 1
    private let maximumMessageBytes = 16 * 1024 * 1024

    init(socketPath: String = NSHomeDirectory() + "/.reader/backend.sock") {
        self.socketPath = socketPath
    }

    func connect() throws {
        ioLock.lock()
        defer { ioLock.unlock() }
        try openSocketIfNeeded()
    }

    func getStatus() throws -> RPCResponse {
        try sendRequest(method: "status")
    }

    func parseFile(path: String) throws -> RPCResponse {
        try sendRequest(
            method: "parse_file",
            params: .dict(["file_path": .string(path)])
        )
    }

    func parseFileBlocks(path: String) throws -> [ContentBlock] {
        let response = try parseFile(path: path)
        guard
            let result = response.result?.dictValue,
            let rawBlocks = result["blocks"]?.arrayValue
        else {
            throw RPCError.protocolError("parse_file 缺少 blocks")
        }
        do {
            let data = try JSONEncoder().encode(rawBlocks)
            return try JSONDecoder().decode([ContentBlock].self, from: data)
        } catch {
            throw RPCError.protocolError("内容块解码失败：\(error.localizedDescription)")
        }
    }

    func parseContent(content: String, sourceUrl: String? = nil) throws -> RPCResponse {
        var params: [String: AnyCodable] = ["content": .string(content)]
        if let sourceUrl { params["source_url"] = .string(sourceUrl) }
        return try sendRequest(method: "parse_content", params: .dict(params))
    }

    func segmentText(text: String) throws -> RPCResponse {
        try sendRequest(method: "segment_text", params: .dict(["text": .string(text)]))
    }

    func segmentStrings(text: String) throws -> [String] {
        let response = try segmentText(text: text)
        guard
            let result = response.result?.dictValue,
            let items = result["segments"]?.arrayValue
        else {
            throw RPCError.protocolError("segment_text 缺少 segments")
        }
        return items.compactMap { $0.dictValue?["text"]?.stringValue }
            .filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }

    func ttsStatus() throws -> RPCResponse {
        try sendRequest(method: "tts_status")
    }

    func ttsGenerate(text: String, segmentIndex: Int) throws -> RPCResponse {
        throw RPCError.protocolError("必须通过流式接口提供克隆声音参考音频")
    }

    func ttsGenerateStream(
        text: String,
        segmentIndex: Int,
        voiceReferencePath: String,
        speed: Double,
        onChunk: (Data, Int, Int, Int?) -> Void
    ) throws -> TTSStreamSummary {
        let requestId = generateRequestId()
        let request = RPCRequest(
            id: requestId,
            method: "tts_generate_stream",
            params: .dict([
                "text": .string(text),
                "segment_index": .int(segmentIndex),
                "voice_profile_id": .string(voiceReferencePath),
                "speed": .double(speed),
                "sample_rate": .int(24_000),
            ])
        )
        let requestData = try JSONEncoder().encode(request)

        ioLock.lock()
        defer { ioLock.unlock() }
        try openSocketIfNeeded()
        do {
            try writePacket(requestData)
            while true {
                let data = try readMessage()
                guard
                    let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
                else {
                    throw RPCError.protocolError("收到非 JSON 对象")
                }

                if object["method"] as? String == "tts_chunk" {
                    guard
                        let params = object["params"] as? [String: Any],
                        (params["request_id"] as? NSNumber)?.intValue == requestId,
                        let encoded = params["audio_base64"] as? String,
                        let pcmData = Data(base64Encoded: encoded)
                    else {
                        throw RPCError.protocolError("tts_chunk 字段不完整")
                    }
                    let sampleRate = (params["sample_rate"] as? NSNumber)?.intValue ?? 24_000
                    let durationMs = (params["duration_ms"] as? NSNumber)?.intValue ?? 0
                    let firstAudioMs = (params["first_audio_ms"] as? NSNumber)?.intValue
                    onChunk(pcmData, sampleRate, durationMs, firstAudioMs)
                    continue
                }

                guard (object["id"] as? NSNumber)?.intValue == requestId else {
                    throw RPCError.protocolError("响应 ID 不匹配")
                }
                if let error = object["error"] as? [String: Any] {
                    throw RPCError.serverError(
                        code: (error["code"] as? NSNumber)?.intValue ?? -32_000,
                        message: error["message"] as? String ?? "TTS 生成失败"
                    )
                }
                let result = object["result"] as? [String: Any] ?? [:]
                return TTSStreamSummary(
                    chunkCount: (result["chunk_count"] as? NSNumber)?.intValue ?? 0,
                    durationMs: (result["duration_ms"] as? NSNumber)?.intValue ?? 0,
                    truncated: result["truncated"] as? Bool ?? false,
                    warning: result["warning"] as? String
                )
            }
        } catch {
            closeSocket()
            throw error
        }
    }

    func ttsSelectEngine(engine: String) throws -> RPCResponse {
        try sendRequest(
            method: "tts_select_engine",
            params: .dict(["engine_id": .string(engine)])
        )
    }

    func visionStatus() throws -> RPCResponse {
        try sendRequest(method: "vision_status")
    }

    /// Describe an image with the local Ollama vision model.
    /// Pass either imageURL (http/https) or imagePath (local file).
    func describeImage(
        imageURL: String? = nil,
        imagePath: String? = nil,
        alt: String = "",
        context: String = ""
    ) throws -> RPCResponse {
        var params: [String: AnyCodable] = [:]
        if let imageURL { params["image_url"] = .string(imageURL) }
        if let imagePath { params["image_path"] = .string(imagePath) }
        if !alt.isEmpty { params["alt"] = .string(alt) }
        if !context.isEmpty { params["context"] = .string(context) }
        return try sendRequest(method: "describe_image", params: .dict(params))
    }

    func sendShutdown() throws -> RPCResponse {
        try sendRequest(method: "shutdown")
    }

    func cancelActiveRequest() {
        let activeFD = fd
        if activeFD >= 0 {
            Darwin.shutdown(activeFD, SHUT_RDWR)
        }
    }

    private func sendRequest(method: String, params: AnyCodable? = nil) throws -> RPCResponse {
        let request = RPCRequest(id: generateRequestId(), method: method, params: params)
        let data = try JSONEncoder().encode(request)
        ioLock.lock()
        defer { ioLock.unlock() }
        try openSocketIfNeeded()
        do {
            try writePacket(data)
            let responseData = try readMessage()
            let response = try JSONDecoder().decode(RPCResponse.self, from: responseData)
            if let error = response.error {
                throw RPCError.serverError(code: error.code, message: error.message)
            }
            return response
        } catch {
            closeSocket()
            throw error
        }
    }

    private func generateRequestId() -> Int {
        idLock.lock()
        defer { idLock.unlock() }
        let id = nextRequestId
        nextRequestId += 1
        return id
    }

    private func openSocketIfNeeded() throws {
        guard fd == -1 else { return }
        let newFD = socket(AF_UNIX, SOCK_STREAM, 0)
        guard newFD >= 0 else { throw RPCError.socketError("无法创建 Unix Socket") }

        var suppressSignal: Int32 = 1
        guard setsockopt(
            newFD,
            SOL_SOCKET,
            SO_NOSIGPIPE,
            &suppressSignal,
            socklen_t(MemoryLayout<Int32>.size)
        ) == 0 else {
            let message = String(cString: strerror(errno))
            close(newFD)
            throw RPCError.socketError("无法配置 Socket：\(message)")
        }

        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        let pathBytes = Array(socketPath.utf8CString)
        let capacity = MemoryLayout.size(ofValue: address.sun_path)
        guard pathBytes.count <= capacity else {
            close(newFD)
            throw RPCError.socketError("Socket 路径过长")
        }
        withUnsafeMutableBytes(of: &address.sun_path) { destination in
            pathBytes.withUnsafeBytes { source in
                destination.copyBytes(from: source)
            }
        }

        let result = withUnsafePointer(to: &address) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.connect(newFD, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard result == 0 else {
            let message = String(cString: strerror(errno))
            close(newFD)
            throw RPCError.socketError(message)
        }
        fd = newFD
    }

    private func writePacket(_ payload: Data) throws {
        var packet = withUnsafeBytes(of: UInt32(payload.count).bigEndian) { Data($0) }
        packet.append(payload)
        var offset = 0
        while offset < packet.count {
            let written = packet.withUnsafeBytes { bytes in
                Darwin.write(fd, bytes.baseAddress!.advanced(by: offset), packet.count - offset)
            }
            guard written > 0 else {
                throw RPCError.socketError("写入失败：\(String(cString: strerror(errno)))")
            }
            offset += written
        }
    }

    private func readExactly(_ count: Int) throws -> Data {
        var data = Data(count: count)
        var offset = 0
        while offset < count {
            let received = data.withUnsafeMutableBytes { bytes in
                Darwin.read(fd, bytes.baseAddress!.advanced(by: offset), count - offset)
            }
            guard received > 0 else {
                throw RPCError.socketError("连接已关闭")
            }
            offset += received
        }
        return data
    }

    private func readMessage() throws -> Data {
        let header = try readExactly(4)
        let length = header.withUnsafeBytes { bytes -> UInt32 in
            var value: UInt32 = 0
            memcpy(&value, bytes.baseAddress!, 4)
            return UInt32(bigEndian: value)
        }
        guard length > 0, length <= maximumMessageBytes else {
            throw RPCError.protocolError("消息长度非法：\(length)")
        }
        return try readExactly(Int(length))
    }

    private func closeSocket() {
        if fd >= 0 {
            close(fd)
            fd = -1
        }
    }

    deinit {
        closeSocket()
    }
}
