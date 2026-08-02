import Foundation

struct TTSStreamSummary {
    let chunkCount: Int
    let durationMs: Int
    let truncated: Bool
    let warning: String?
}

/// `voice_enroll` 结果（声音素材 → 云端克隆音色 ID，§11.3）
struct VoiceEnrollResult {
    let status: String
    let voiceID: String
    let targetModel: String
    let message: String
    let errorCode: String?

    var isSuccess: Bool { status == "ok" && !voiceID.isEmpty }
}

enum RPCError: Error, LocalizedError {
    case socketError(String)
    case serverError(code: Int, message: String, errorCode: String? = nil)
    case protocolError(String)

    var errorDescription: String? {
        switch self {
        case .socketError(let message):
            return "连接错误：\(message)"
        case .serverError(_, let message, _):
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
    /// `ioLock` serializes RPC traffic, but cancellation must be able to
    /// interrupt a blocking read while that lock is held.
    private let socketStateLock = NSLock()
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

    /// 读取持久化阅读进度（P0-B：来源标识 + 内容指纹）。
    func getProgress(fingerprint: String) throws -> (found: Bool, segmentIndex: Int) {
        let response = try sendRequest(
            method: "get_progress",
            params: .dict(["fingerprint": .string(fingerprint)])
        )
        guard let result = response.result?.dictValue else {
            throw RPCError.protocolError("get_progress 缺少 result")
        }
        return (
            found: result["found"]?.boolValue ?? false,
            segmentIndex: result["segment_index"]?.intValue ?? 0
        )
    }

    /// 保存播放位置（P0-B：松开进度条后立即原子持久化）。
    func saveProgress(
        fingerprint: String,
        segmentIndex: Int,
        title: String,
        sourceURL: String,
        language: String
    ) throws -> RPCResponse {
        try sendRequest(
            method: "save_progress",
            params: .dict([
                "fingerprint": .string(fingerprint),
                "segment_index": .int(segmentIndex),
                "title": .string(title),
                "source_url": .string(sourceURL),
                "language": .string(language),
                "elapsed_ms": .int(0),
                "total_duration_estimate_ms": .int(0),
                "updated_at": .string(Self.isoDateFormatter.string(from: Date())),
            ])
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
        sessionID: String = "",
        requestID: String = "",
        onChunk: (Data, Int, Int, Int?) -> Void
    ) throws -> TTSStreamSummary {
        let requestId = generateRequestId()
        var params: [String: AnyCodable] = [
            "text": .string(text),
            "segment_index": .int(segmentIndex),
            "voice_profile_id": .string(voiceReferencePath),
            "speed": .double(speed),
            "sample_rate": .int(24_000),
        ]
        if !sessionID.isEmpty {
            // P0-A 会话引擎锁定：后端按 session 解析引擎
            params["session_id"] = .string(sessionID)
        }
        if !requestID.isEmpty {
            // P0-C 请求级标识：供 tts_cancel 定位
            params["request_id"] = .string(requestID)
        }
        let request = RPCRequest(
            id: requestId,
            method: "tts_generate_stream",
            params: .dict(params)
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
                    let errorCode = (error["data"] as? [String: Any])?["error_code"] as? String
                    throw RPCError.serverError(
                        code: (error["code"] as? NSNumber)?.intValue ?? -32_000,
                        message: error["message"] as? String ?? "TTS 生成失败",
                        errorCode: errorCode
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

    // MARK: - P0-A: 三引擎目录 / 凭证注入 / 连接验证 / 会话锁定

    /// 返回三引擎稳定目录（含本地引擎就绪状态）。
    func ttsListEngines() throws -> [TTSEngineInfo] {
        let response = try sendRequest(method: "tts_list_engines")
        guard
            let result = response.result?.dictValue,
            let rawEngines = result["engines"]?.arrayValue
        else {
            throw RPCError.protocolError("tts_list_engines 缺少 engines")
        }
        do {
            let data = try JSONEncoder().encode(rawEngines)
            return try JSONDecoder().decode([TTSEngineInfo].self, from: data)
        } catch {
            throw RPCError.protocolError("引擎目录解码失败：\(error.localizedDescription)")
        }
    }

    /// 注入进程内凭证（短生命周期认证上下文；后端绝不落盘、绝不记录完整凭证）。
    func ttsSetCredentials(
        engineID: String,
        apiKey: String? = nil,
        appID: String? = nil,
        accessToken: String? = nil
    ) throws -> RPCResponse {
        var params: [String: AnyCodable] = ["engine_id": .string(engineID)]
        if let apiKey { params["api_key"] = .string(apiKey) }
        if let appID { params["app_id"] = .string(appID) }
        if let accessToken { params["access_token"] = .string(accessToken) }
        return try sendRequest(method: "tts_set_credentials", params: .dict(params))
    }

    /// 最小连接检查（只做鉴权；不发送正文、图片、文档或参考录音）。
    func ttsValidateConfig(engineID: String) throws -> TTSValidationResult {
        let response = try sendRequest(
            method: "tts_validate_config",
            params: .dict(["engine_id": .string(engineID)])
        )
        guard let result = response.result?.dictValue else {
            throw RPCError.protocolError("tts_validate_config 缺少 result")
        }
        let rawStatus = result["status"]?.stringValue ?? "unavailable"
        let status = TTSConnectionStatus(rawValue: rawStatus) ?? .unavailable
        let rawDate = result["validated_at"]?.stringValue
        return TTSValidationResult(
            status: status,
            message: result["message"]?.stringValue ?? "",
            errorCode: result["error_code"]?.stringValue,
            validatedAt: rawDate.flatMap(Self.isoDateFormatter.date)
        )
    }

    /// 创建云端克隆音色：本地素材 → 阿里云百炼 Voice ID（§11.3）。
    /// 成功后调用方把 voiceID 写入 VoiceProfile（Keychain）。
    func voiceEnroll(audioPath: String, preferredName: String) throws -> VoiceEnrollResult {
        let response = try sendRequest(
            method: "voice_enroll",
            params: .dict([
                "audio_path": .string(audioPath),
                "preferred_name": .string(preferredName),
            ])
        )
        guard let result = response.result?.dictValue else {
            throw RPCError.protocolError("voice_enroll 缺少 result")
        }
        return VoiceEnrollResult(
            status: result["status"]?.stringValue ?? "error",
            voiceID: result["voice_id"]?.stringValue ?? "",
            targetModel: result["target_model"]?.stringValue ?? "",
            message: result["message"]?.stringValue ?? "",
            errorCode: result["error_code"]?.stringValue
        )
    }    /// 锁定 TTS 引擎到播放会话（PRD 硬约束：会话内引擎固定）。
    /// P0-C：云端引擎必须携带 VoiceProfile 中已授权的克隆音色 ID。
    func ttsBeginSession(
        sessionID: String,
        engineID: String,
        providerVoiceID: String = ""
    ) throws -> RPCResponse {
        var params: [String: AnyCodable] = [
            "session_id": .string(sessionID),
            "engine_id": .string(engineID),
        ]
        if !providerVoiceID.isEmpty {
            params["provider_voice_id"] = .string(providerVoiceID)
        }
        return try sendRequest(method: "tts_begin_session", params: .dict(params))
    }

    /// 释放播放会话的引擎锁定。
    func ttsEndSession(sessionID: String) throws -> RPCResponse {
        try sendRequest(
            method: "tts_end_session",
            params: .dict(["session_id": .string(sessionID)])
        )
    }

    /// 取消进行中的云端生成请求（P0-C；正确性由调用方 generation token 保证）。
    func ttsCancel(requestID: String, sessionID: String = "") throws -> RPCResponse {
        var params: [String: AnyCodable] = ["request_id": .string(requestID)]
        if !sessionID.isEmpty {
            params["session_id"] = .string(sessionID)
        }
        return try sendRequest(method: "tts_cancel", params: .dict(params))
    }

    private static let isoDateFormatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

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
        // Do not acquire ioLock here: a streaming request holds it while
        // blocked in readMessage(), and cancellation exists to interrupt
        // exactly that read.
        let activeFD = takeActiveSocket()
        if activeFD >= 0 {
            Darwin.shutdown(activeFD, SHUT_RDWR)
            Darwin.close(activeFD)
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
        guard currentSocket() == -1 else { return }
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
        socketStateLock.lock()
        if fd == -1 {
            fd = newFD
            socketStateLock.unlock()
        } else {
            socketStateLock.unlock()
            Darwin.close(newFD)
        }
    }

    private func writePacket(_ payload: Data) throws {
        var packet = withUnsafeBytes(of: UInt32(payload.count).bigEndian) { Data($0) }
        packet.append(payload)
        var offset = 0
        while offset < packet.count {
            let activeFD = currentSocket()
            guard activeFD >= 0 else {
                throw RPCError.socketError("连接已关闭")
            }
            let written = packet.withUnsafeBytes { bytes in
                Darwin.write(
                    activeFD,
                    bytes.baseAddress!.advanced(by: offset),
                    packet.count - offset
                )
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
            let activeFD = currentSocket()
            guard activeFD >= 0 else {
                throw RPCError.socketError("连接已关闭")
            }
            let received = data.withUnsafeMutableBytes { bytes in
                Darwin.read(activeFD, bytes.baseAddress!.advanced(by: offset), count - offset)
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
        let activeFD = takeActiveSocket()
        if activeFD >= 0 {
            Darwin.close(activeFD)
        }
    }

    private func currentSocket() -> Int32 {
        socketStateLock.lock()
        defer { socketStateLock.unlock() }
        return fd
    }

    private func takeActiveSocket() -> Int32 {
        socketStateLock.lock()
        defer { socketStateLock.unlock() }
        let activeFD = fd
        fd = -1
        return activeFD
    }

    deinit {
        closeSocket()
    }
}
