import AppKit
import Darwin
import SwiftUI
import UniformTypeIdentifiers

let readerProjectRoot = ProcessInfo.processInfo.environment["READER_PROJECT_ROOT"]
    ?? "/Users/hna/Developer/personal/reader-app"
private let defaultVoiceReferencePath = "/Users/hna/content/voice/spk_1781260470.wav"
private let voiceSampleDefaultsKey = "com.hna.readerapp.voiceSamplePath"

private func smokeLog(_ message: String) {
    print(message)
    fflush(stdout)
}

private func isSmokeTestProcess() -> Bool {
    guard let value = getenv("READER_SMOKE_TEST") else { return false }
    return String(cString: value) == "1"
}

/// Per-segment metadata used by the vision pipeline.
private struct SegmentMeta {
    let blockIndex: Int
    let blockType: String
    let imageKey: String?   // image URL or local path (image/chart blocks only)
    let alt: String?
}

private func isNavigationSmokeTestProcess() -> Bool {
    guard let value = getenv("READER_NAVIGATION_SMOKE_TEST") else { return false }
    return String(cString: value) == "1"
}

private func isWebExtractionSmokeTestProcess() -> Bool {
    guard let value = getenv("READER_WEB_EXTRACTION_SMOKE_TEST") else { return false }
    return String(cString: value) == "1"
}

final class ReaderViewModel: ObservableObject {
    @Published var selectedDocument = "尚未选择内容"
    @Published var webURLText = ""
    @Published var status = "正在启动本地朗读服务…"
    @Published var progress = 0.0
    @Published var firstAudioMs: Int?
    @Published var generationSpeed: Double?
    @Published var isRunning = false
    @Published var isPaused = false
    @Published var isPreparingSource = false
    @Published var hasContent = false
    @Published var canNavigateSegments = false
    @Published var segmentPosition = ""
    @Published var voiceSampleSummary = "尚未选择声音样本"
    @Published var hasVoiceSample = false
    @Published var speed = 1.0
    @Published var volume = 1.0

    private let rpcClient = PythonRPCClient()
    private let playbackEngine = PlaybackEngine()
    private var incomingWatcher: DispatchSourceTimer?
    private var lastIncomingSnapshotStamp: (mtime: TimeInterval, size: Int)?
    @MainActor private lazy var webPageExtractor = WebPageExtractor()
    private let generationQueue = DispatchQueue(
        label: "com.readerapp.generation",
        qos: .userInitiated
    )
    private let stateLock = NSLock()
    private var backendProcess: Process?
    private var contentSnapshot: ContentSnapshot?
    private var preparedSegments: [String] = []
    private var segmentMetas: [SegmentMeta] = []
    /// Image URL/path -> description, resolved ahead of playback (PRD: 2 blocks prefetch).
    private var imageDescriptionCache: [String: String] = [:]
    private var currentSegmentIndex = 0
    private var sessionStartDate: Date?
    private var sessionDuration: TimeInterval?
    private var activeRunID: UUID?
    private var selectedVoiceSample: VoiceSample?
    private var truncatedSegmentCount = 0
    private var cancelled = false
    private let smokeTestEnabled = isSmokeTestProcess()
    private let webExtractionSmokeTestEnabled = isWebExtractionSmokeTestProcess()

    init() {
        if smokeTestEnabled { smokeLog("[smoke] view model init") }
        restoreVoiceSample()
        if smokeTestEnabled {
            playbackEngine.onDebugEvent = { smokeLog("[smoke] audio \($0)") }
        }
        playbackEngine.onPlaybackDrained = { [weak self] in
            guard let self, !self.isCancelled else { return }
            self.isRunning = false
            self.isPaused = false
            self.progress = 1.0
            if let start = self.sessionStartDate {
                self.sessionDuration = Date().timeIntervalSince(start)
            }
            let durationText = self.sessionDuration.map(Self.formatDuration) ?? ""
            self.status = self.truncatedSegmentCount > 0
                ? "朗读完成 · 用时 \(durationText)（已跳过 \(self.truncatedSegmentCount) 个异常片段的尾部）"
                : "朗读完成 · 用时 \(durationText)"
            if self.smokeTestEnabled {
                smokeLog("[smoke] playback completed")
                // Debug aid: READER_SMOKE_HOLD=1 keeps the window open after
                // completion so states can be screenshotted.
                guard getenv("READER_SMOKE_HOLD") == nil else { return }
                NSApplication.shared.terminate(nil)
            }
        }
        startIncomingSnapshotWatcher()
        launchBackend()
        confirmBackendReadiness()
        if let initialSource = CommandLine.arguments.dropFirst().first {
            if initialSource.hasPrefix("https://") || initialSource.hasPrefix("http://") {
                webURLText = initialSource
                DispatchQueue.main.async { [weak self] in
                    self?.loadWebPage()
                }
            } else {
                loadDocument(at: URL(fileURLWithPath: initialSource))
            }
        }
        if smokeTestEnabled {
            scheduleSmokeTest()
        }
    }

    func selectDocument() {
        let panel = NSOpenPanel()
        panel.title = "选择需要朗读的文本、Markdown 或原生文本 PDF"
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowedContentTypes = [
            .plainText,
            UTType(filenameExtension: "md") ?? .plainText,
            .pdf,
        ]
        guard panel.runModal() == .OK, let url = panel.url else { return }

        loadDocument(at: url)
    }

    func selectVoiceSample() {
        guard !isRunning else { return }
        let panel = NSOpenPanel()
        panel.title = "选择用于克隆的声音样本（3–120 秒）"
        panel.message = "支持 WAV、FLAC、AIFF、M4A、AAC 和 MP3；样本只在本机使用。"
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowedContentTypes = VoiceSampleValidator.supportedExtensions.compactMap {
            UTType(filenameExtension: $0)
        }
        guard panel.runModal() == .OK, let url = panel.url else { return }

        do {
            let sample = try VoiceSampleValidator.validate(url: url)
            applyVoiceSample(sample, persist: true)
            status = "声音样本已更换，下一次朗读将使用该克隆音色"
        } catch {
            status = "声音样本不可用：\(error.localizedDescription)"
        }
    }

    func startOrResume() {
        if isPaused {
            playbackEngine.play()
            isPaused = false
            status = "继续朗读"
            return
        }
        guard !isRunning else { return }
        guard let snapshot = contentSnapshot else {
            status = "请先选择文档或读取网页"
            return
        }
        guard let voiceSample = selectedVoiceSample else {
            status = "请先选择可用的声音样本"
            return
        }

        beginReading(snapshot: snapshot, startAt: 0, voiceSample: voiceSample)
    }

    @MainActor func loadWebPage() {
        guard !isRunning, !isPreparingSource else { return }
        let requestedURL = webURLText.trimmingCharacters(in: .whitespacesAndNewlines)
        isPreparingSource = true
        hasContent = false
        contentSnapshot = nil
        preparedSegments = []
        canNavigateSegments = false
        segmentPosition = ""
        selectedDocument = requestedURL.isEmpty ? "正在读取网页" : requestedURL
        status = "正在隔离环境中加载网页并提取正文…"
        webPageExtractor.extract(urlText: requestedURL) { [weak self] result in
            guard let self else { return }
            self.isPreparingSource = false
            switch result {
            case .success(let snapshot):
                self.contentSnapshot = snapshot
                self.hasContent = true
                self.selectedDocument = snapshot.title ?? snapshot.sourceUrl ?? "网页快照"
                self.status = "网页快照已就绪，共 \(snapshot.blocks.count) 个内容块"
                self.progress = 0
                self.firstAudioMs = nil
                self.generationSpeed = nil
                if self.webExtractionSmokeTestEnabled {
                    let spokenCharacters = snapshot.blocks.reduce(0) {
                        $0 + $1.spokenText.count
                    }
                    smokeLog(
                        "[web-smoke] blocks=\(snapshot.blocks.count) "
                        + "spoken_characters=\(spokenCharacters)"
                    )
                    NSApplication.shared.terminate(nil)
                }
            case .failure(let error):
                self.status = "网页读取失败：\(error.localizedDescription)"
                if self.webExtractionSmokeTestEnabled {
                    smokeLog("[web-smoke] failed: \(error.localizedDescription)")
                    NSApplication.shared.terminate(nil)
                }
            }
        }
    }

    func retry() {
        guard
            let snapshot = contentSnapshot,
            let voiceSample = selectedVoiceSample,
            !isRunning
        else { return }
        beginReading(
            snapshot: snapshot,
            startAt: currentSegmentIndex,
            voiceSample: voiceSample
        )
    }

    func previousSegment() {
        guard canNavigateSegments, currentSegmentIndex > 0 else { return }
        restartFromPreparedSegment(currentSegmentIndex - 1)
    }

    func nextSegment() {
        guard canNavigateSegments, currentSegmentIndex + 1 < preparedSegments.count else { return }
        restartFromPreparedSegment(currentSegmentIndex + 1)
    }

    /// PRD“关闭”按钮：结束当前朗读会话并恢复初始状态——文档重新可更改、
    /// 粘贴链接重新可修改、参考音频恢复可更改、播放进展回到起点。
    /// 与“退出”不同：不终止 App 与后端服务，只清理当前会话和内容快照。
    func closeSession() {
        cancelActiveRun()
        playbackEngine.stop()

        currentSegmentIndex = 0
        progress = 0
        firstAudioMs = nil
        generationSpeed = nil
        truncatedSegmentCount = 0
        sessionStartDate = nil
        sessionDuration = nil

        contentSnapshot = nil
        preparedSegments = []
        segmentMetas = []
        imageDescriptionCache = [:]
        selectedDocument = "尚未选择内容"
        webURLText = ""
        hasContent = false
        canNavigateSegments = false
        segmentPosition = ""
        isRunning = false
        isPaused = false
        isPreparingSource = false
        status = "已关闭当前朗读，请选择文档或粘贴网页"

        if smokeTestEnabled {
            smokeLog("[smoke] session closed (hasContent=\(hasContent), progress=\(progress))")
        }
    }

    private func beginReading(
        snapshot: ContentSnapshot,
        startAt: Int,
        voiceSample: VoiceSample
    ) {
        let runID = activateRun()

        isRunning = true
        isPaused = false
        progress = 0
        firstAudioMs = nil
        generationSpeed = nil
        truncatedSegmentCount = 0
        sessionStartDate = Date()
        sessionDuration = nil
        status = "正在加载克隆语音模型…"
        playbackEngine.reset()
        playbackEngine.setSpeed(Float(speed))
        playbackEngine.setVolume(Float(volume))

        let requestedSpeed = speed
        generationQueue.async { [weak self] in
            self?.runReadingPipeline(
                snapshot: snapshot,
                startAt: startAt,
                speed: requestedSpeed,
                voiceReferencePath: voiceSample.path,
                runID: runID
            )
        }
    }

    private func restartFromPreparedSegment(_ index: Int) {
        guard let snapshot = contentSnapshot, let voiceSample = selectedVoiceSample else { return }
        cancelActiveRun()
        playbackEngine.stop()
        beginReading(snapshot: snapshot, startAt: index, voiceSample: voiceSample)
    }

    func pause() {
        guard isRunning, !isPaused else { return }
        playbackEngine.pause()
        isPaused = true
        status = "已暂停，音频缓冲已保留"
    }

    /// 停止朗读但保留当前会话与内容（用于错误态"停止"）。
    func stopReading() {
        cancelActiveRun()
        playbackEngine.stop()
        isRunning = false
        isPaused = false
        sessionStartDate = nil
        sessionDuration = nil
        status = "已停止朗读"
    }

    /// 状态行文案与 ETA（对齐设计稿："正在朗读 · 第 X / N 节 · 快照已锁定"）
    var remainingTimeText: String? {
        guard isRunning, progress > 0.02, let start = sessionStartDate else { return nil }
        let elapsed = Date().timeIntervalSince(start)
        let remaining = elapsed * (1 - progress) / progress
        return Self.formatDuration(remaining)
    }

    var completedDurationText: String? {
        sessionDuration.map(Self.formatDuration)
    }

    static func formatDuration(_ seconds: TimeInterval) -> String {
        let total = max(0, Int(seconds.rounded()))
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    var voiceSampleFileName: String {
        selectedVoiceSample?.fileName ?? ""
    }

    var voiceSampleDisplayName: String {
        guard let selectedVoiceSample else { return "尚未选择声音样本" }
        return selectedVoiceSample.path == defaultVoiceReferencePath
            ? "默认克隆音色"
            : "自定义克隆音色"
    }

    var preparedSegmentsCount: Int {
        preparedSegments.count
    }

    func updateSpeed(_ value: Double) {
        speed = value
        playbackEngine.setSpeed(Float(value))
    }

    func updateVolume(_ value: Double) {
        volume = value
        playbackEngine.setVolume(Float(value))
    }

    func quit() {
        shutdown()
        NSApplication.shared.terminate(nil)
    }

    func shutdown() {
        incomingWatcher?.cancel()
        incomingWatcher = nil
        cancelActiveRun()
        playbackEngine.stop()
        DispatchQueue.global(qos: .utility).async {
            _ = try? PythonRPCClient().sendShutdown()
        }
        if let backendProcess, backendProcess.isRunning {
            backendProcess.terminate()
        }
    }

    private func restoreVoiceSample() {
        let defaults = UserDefaults.standard
        if let savedPath = defaults.string(forKey: voiceSampleDefaultsKey) {
            do {
                let sample = try VoiceSampleValidator.validate(
                    url: URL(fileURLWithPath: savedPath)
                )
                applyVoiceSample(sample, persist: false)
                return
            } catch {
                defaults.removeObject(forKey: voiceSampleDefaultsKey)
                selectedVoiceSample = nil
                hasVoiceSample = false
                voiceSampleSummary = "上次选择的声音样本已不可用，请重新选择"
                return
            }
        }

        do {
            let sample = try VoiceSampleValidator.validate(
                url: URL(fileURLWithPath: defaultVoiceReferencePath)
            )
            applyVoiceSample(sample, persist: false)
        } catch {
            selectedVoiceSample = nil
            hasVoiceSample = false
            voiceSampleSummary = "没有可用声音样本，请重新选择"
        }
    }

    private func applyVoiceSample(_ sample: VoiceSample, persist: Bool) {
        selectedVoiceSample = sample
        hasVoiceSample = true
        voiceSampleSummary = sample.displaySummary
        if persist {
            UserDefaults.standard.set(sample.path, forKey: voiceSampleDefaultsKey)
        }
        if smokeTestEnabled {
            smokeLog("[smoke] voice sample: \(sample.fileName)")
        }
    }

    private func launchBackend() {
        let process = Process()
        let resources = Bundle.main.resourceURL
        var backendRoot = readerProjectRoot
        var pythonPath = readerProjectRoot + "/.venv/bin/python3"

        // Prefer the bundled standalone runtime when running from the .app.
        if let resources {
            let bundledPython = resources.appendingPathComponent("python/bin/python3.12")
            if FileManager.default.fileExists(atPath: bundledPython.path) {
                pythonPath = bundledPython.path
                backendRoot = resources.path
            } else {
                let bundledVenv = resources.appendingPathComponent("backend/venv/bin/python3")
                if FileManager.default.fileExists(atPath: bundledVenv.path) {
                    pythonPath = bundledVenv.path
                    backendRoot = resources.path
                }
            }
        }

        process.executableURL = URL(fileURLWithPath: pythonPath)
        process.arguments = ["-m", "backend.server"]
        process.currentDirectoryURL = URL(fileURLWithPath: backendRoot)
        var environment = ProcessInfo.processInfo.environment
        environment["READER_PROJECT_ROOT"] = backendRoot
        // The bundled backend lives inside the signed app. Never let Python
        // create __pycache__ files there and invalidate the code signature.
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["HF_HUB_OFFLINE"] = "1"
        environment["TRANSFORMERS_OFFLINE"] = "1"
        // Use the bundled model cache when present; otherwise fall back to the
        // user's HuggingFace cache (models must exist locally to run offline).
        let bundledModels = URL(fileURLWithPath: backendRoot).appendingPathComponent("models")
        if FileManager.default.fileExists(atPath: bundledModels.path) {
            environment["HF_HOME"] = bundledModels.path
        }
        process.environment = environment
        process.standardOutput = FileHandle.standardOutput
        process.standardError = FileHandle.standardError
        do {
            try process.run()
            backendProcess = process
        } catch {
            status = "后端启动失败：\(error.localizedDescription)"
        }
    }

    private func confirmBackendReadiness() {
        generationQueue.async { [weak self] in
            guard let self else { return }
            do {
                try self.waitForBackend()
                // Wait for the local TTS model to finish pre-warming so the
                // first read request gets warm-start audio (cold-start <= 6s).
                try self.waitForTTSWarm()
                DispatchQueue.main.async {
                    guard !self.hasContent, !self.isPreparingSource else { return }
                    self.status = "本地朗读服务已就绪，请选择文档或粘贴网页"
                }
            } catch {
                DispatchQueue.main.async {
                    guard !self.hasContent, !self.isPreparingSource else { return }
                    self.status = "本地朗读服务启动失败：\(error.localizedDescription)"
                }
            }
        }
    }

    private func waitForTTSWarm() throws {
        var lastError: Error?
        for _ in 0..<150 {
            do {
                let response = try rpcClient.ttsStatus()
                if let engines = response.result?.dictValue?["engines"]?.arrayValue,
                   let first = engines.first?.dictValue,
                   let isReady = first["is_ready"]?.boolValue, isReady {
                    return
                }
                lastError = ReaderError.ttsUnavailable("本地模型未就绪")
            } catch {
                lastError = error
            }
            Thread.sleep(forTimeInterval: 0.1)
        }
        throw lastError ?? ReaderError.ttsUnavailable("本地模型预热超时")
    }

    private func loadDocument(at url: URL) {
        guard !isRunning, !isPreparingSource else { return }
        let supportedExtensions = ["txt", "md", "markdown", "pdf"]
        guard supportedExtensions.contains(url.pathExtension.lowercased()) else {
            status = "暂不支持该文档格式"
            return
        }

        contentSnapshot = nil
        hasContent = false
        preparedSegments = []
        currentSegmentIndex = 0
        canNavigateSegments = false
        segmentPosition = ""
        selectedDocument = url.lastPathComponent
        isPreparingSource = true
        status = url.pathExtension.lowercased() == "pdf"
            ? "正在解析 PDF 文本和页面顺序…"
            : "正在解析文档结构…"

        generationQueue.async { [weak self] in
            guard let self else { return }
            do {
                try self.waitForBackend()
                let blocks = try self.rpcClient.parseFileBlocks(path: url.path)
                guard blocks.contains(where: {
                    !$0.spokenText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                }) else {
                    throw ReaderError.emptyDocument
                }
                let snapshot = SnapshotBuilder.make(
                    title: url.deletingPathExtension().lastPathComponent,
                    sourceURL: url.absoluteString,
                    language: "und",
                    blocks: blocks
                )
                DispatchQueue.main.async {
                    self.contentSnapshot = snapshot
                    self.hasContent = true
                    self.isPreparingSource = false
                    self.status = "文档已就绪，共 \(blocks.count) 个内容块"
                    self.progress = 0
                    self.firstAudioMs = nil
                    self.generationSpeed = nil
                }
            } catch {
                DispatchQueue.main.async {
                    self.isPreparingSource = false
                    self.status = "无法读取文档：\(error.localizedDescription)"
                }
            }
        }
    }

    private func runReadingPipeline(
        snapshot: ContentSnapshot,
        startAt: Int,
        speed: Double,
        voiceReferencePath: String,
        runID: UUID
    ) {
        do {
            try waitForBackend(runID: runID)
            guard isRunActive(runID) else { return }

            var segments: [String] = []
            var metas: [SegmentMeta] = []
            for block in snapshot.blocks {
                guard isRunActive(runID) else { return }
                if block.type == .image || block.type == .chart {
                    // Image/chart blocks are spoken as one segment; the final
                    // text ("让我来看看。{描述}") is resolved at generation time
                    // so vision latency never stalls the audio pipeline.
                    let placeholder = block.spokenText
                        .trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !placeholder.isEmpty else { continue }
                    segments.append(placeholder)
                    metas.append(SegmentMeta(
                        blockIndex: block.index,
                        blockType: block.type.rawValue,
                        imageKey: (block.url?.isEmpty == false) ? block.url : nil,
                        alt: block.alt
                    ))
                } else {
                    let spoken = block.spokenText
                        .trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !spoken.isEmpty else { continue }
                    let pieces = try rpcClient.segmentStrings(text: spoken)
                    segments.append(contentsOf: pieces)
                    metas.append(contentsOf: pieces.map { _ in
                        SegmentMeta(
                            blockIndex: block.index,
                            blockType: block.type.rawValue,
                            imageKey: nil,
                            alt: nil
                        )
                    })
                }
            }
            guard !segments.isEmpty else { throw ReaderError.emptyDocument }
            let firstIndex = min(max(0, startAt), segments.count - 1)

            DispatchQueue.main.async { [weak self] in
                guard let self, self.isRunActive(runID) else { return }
                self.preparedSegments = segments
                self.segmentMetas = metas
                self.currentSegmentIndex = firstIndex
                self.canNavigateSegments = segments.count > 1
                self.segmentPosition = "第 \(firstIndex + 1) / \(segments.count) 节"
            }

            let ttsResponse = try rpcClient.ttsStatus()
            guard ttsResponse.result?.dictValue?["active"]?.stringValue != nil else {
                let engineError = ttsResponse.result?.dictValue?["engines"]?
                    .arrayValue?.first?.dictValue?["error"]?.stringValue
                throw ReaderError.ttsUnavailable(engineError ?? "本地模型未就绪")
            }
            guard isRunActive(runID) else { return }

            DispatchQueue.main.async { [weak self] in
                guard let self, self.isRunActive(runID) else { return }
                self.status = "正在生成首段克隆语音…"
            }

            let generationStarted = Date()
            var totalAudioMs = 0
            var receivedChunks = 0
            var truncatedSegments = 0
            for index in firstIndex..<segments.count {
                guard isRunActive(runID) else { return }
                let segment = try textForSegment(at: index, segments: segments)
                prefetchImageDescriptions(around: index, total: segments.count)
                DispatchQueue.main.async { [weak self] in
                    guard let self, self.isRunActive(runID) else { return }
                    self.currentSegmentIndex = index
                    self.segmentPosition = "第 \(index + 1) / \(segments.count) 节"
                }
                let summary = try rpcClient.ttsGenerateStream(
                    text: segment,
                    segmentIndex: index,
                    voiceReferencePath: voiceReferencePath,
                    speed: speed
                ) { [weak self] pcmData, sampleRate, durationMs, firstChunkMs in
                    guard let self, self.isRunActive(runID) else { return }
                    do {
                        try self.playbackEngine.enqueue(
                            pcmData: pcmData,
                            sampleRate: sampleRate,
                            durationMs: durationMs
                        )
                    } catch {
                        self.fail(error, runID: runID)
                        return
                    }
                    receivedChunks += 1
                    if self.smokeTestEnabled, let firstChunkMs {
                        smokeLog("[smoke] first audio in \(firstChunkMs) ms")
                    }
                    DispatchQueue.main.async {
                        guard self.isRunActive(runID) else { return }
                        if self.firstAudioMs == nil, let firstChunkMs {
                            self.firstAudioMs = firstChunkMs
                        }
                        if !self.isPaused {
                            self.status = "正在朗读 · 第 \(index + 1) / \(segments.count) 节 · 快照已锁定"
                        }
                    }
                }
                totalAudioMs += summary.durationMs
                if summary.truncated {
                    truncatedSegments += 1
                    if smokeTestEnabled {
                        smokeLog(
                            "[smoke] segment \(index + 1) truncated: "
                            + (summary.warning ?? "safe duration reached")
                        )
                    }
                }
                if smokeTestEnabled {
                    smokeLog(
                        "[smoke] segment \(index + 1) generated "
                        + "chunks=\(summary.chunkCount) audio_ms=\(summary.durationMs)"
                    )
                }
                DispatchQueue.main.async { [weak self] in
                    guard let self, self.isRunActive(runID) else { return }
                    self.progress = Double(index + 1) / Double(segments.count)
                }
            }

            guard isRunActive(runID) else { return }
            guard receivedChunks > 0 else {
                throw ReaderError.ttsUnavailable("模型没有返回音频")
            }
            let generationSeconds = Date().timeIntervalSince(generationStarted)
            let audioSeconds = Double(totalAudioMs) / 1000.0
            DispatchQueue.main.async { [weak self] in
                guard let self, self.isRunActive(runID) else { return }
                self.generationSpeed = generationSeconds > 0
                    ? audioSeconds / generationSeconds : nil
                self.truncatedSegmentCount = truncatedSegments
                if !self.isPaused {
                    self.status = truncatedSegments > 0
                        ? "全文音频已生成，已跳过 \(truncatedSegments) 个异常片段的尾部"
                        : "全文音频已生成，正在播放剩余缓冲"
                }
            }
            playbackEngine.markInputFinished()
            if smokeTestEnabled { smokeLog("[smoke] generation finished") }
        } catch {
            guard isRunActive(runID) else { return }
            fail(error, runID: runID)
        }
    }

    private func scheduleSmokeTest() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
            self?.startSmokeTestWhenReady(remainingAttempts: 50)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { [weak self] in
            guard let self, self.isRunning else { return }
            let started = CFAbsoluteTimeGetCurrent()
            self.pause()
            let elapsedMs = (CFAbsoluteTimeGetCurrent() - started) * 1000
            smokeLog("[smoke] paused in \(Int(elapsedMs)) ms")
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 3.5) { [weak self] in
            guard let self, self.isPaused else { return }
            let started = CFAbsoluteTimeGetCurrent()
            self.startOrResume()
            let elapsedMs = (CFAbsoluteTimeGetCurrent() - started) * 1000
            smokeLog("[smoke] resumed in \(Int(elapsedMs)) ms")
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { [weak self] in
            guard let self, self.smokeTestEnabled else { return }
            smokeLog("[smoke] timeout")
            self.quit()
        }
    }

    private func startSmokeTestWhenReady(remainingAttempts: Int) {
        guard remainingAttempts > 0 else {
            smokeLog("[smoke] source preparation timeout")
            quit()
            return
        }
        guard contentSnapshot != nil, !isPreparingSource else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { [weak self] in
                self?.startSmokeTestWhenReady(remainingAttempts: remainingAttempts - 1)
            }
            return
        }
        smokeLog("[smoke] start")
        startOrResume()
        if isNavigationSmokeTestProcess() {
            DispatchQueue.main.asyncAfter(deadline: .now() + 8.0) { [weak self] in
                guard let self, self.canNavigateSegments else { return }
                smokeLog("[smoke] previous segment")
                self.previousSegment()
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 9.5) { [weak self] in
                guard let self, self.canNavigateSegments else { return }
                smokeLog("[smoke] next segment")
                self.nextSegment()
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 11.0) { [weak self] in
                guard let self, self.hasContent || self.isRunning else { return }
                self.closeSession()
                let resetOK = !self.hasContent
                    && self.progress == 0
                    && self.selectedDocument == "尚未选择内容"
                    && self.webURLText.isEmpty
                    && !self.isRunning
                    && !self.isPreparingSource
                smokeLog("[smoke] close reset \(resetOK ? "OK" : "FAILED")")
            }
        }
    }

    // MARK: - Vision-aware segment text

    /// Resolve the spoken text for a segment; image/chart segments get their
    /// description from the local Ollama vision model (cached per image).
    private func textForSegment(at index: Int, segments: [String]) throws -> String {
        guard index < segmentMetas.count else { return segments[index] }
        let meta = segmentMetas[index]
        guard meta.blockType == "image" || meta.blockType == "chart",
              let key = meta.imageKey, !key.isEmpty else {
            return segments[index]
        }
        let description = resolveImageDescription(key: key, alt: meta.alt)
        if smokeTestEnabled {
            smokeLog(
                "[smoke] image segment \(index): "
                + (description.map { String($0.prefix(60)) } ?? "FALLBACK")
            )
        }
        if let description, !description.isEmpty {
            return "让我来看看。\(description)"
        }
        return "让我来看看。这张图片暂时无法读取。"
    }

    private func resolveImageDescription(key: String, alt: String?) -> String? {
        if let cached = imageDescriptionCache[key] { return cached }
        guard let response = describeImageRPC(key: key, alt: alt) else {
            return nil
        }
        let description = response.result?.dictValue?["description"]?.stringValue
        if let description, !description.isEmpty {
            imageDescriptionCache[key] = description
        }
        return description
    }

    private func describeImageRPC(key: String, alt: String?) -> RPCResponse? {
        if key.hasPrefix("http://") || key.hasPrefix("https://") {
            return try? rpcClient.describeImage(imageURL: key, alt: alt ?? "")
        }
        return try? rpcClient.describeImage(imagePath: key, alt: alt ?? "")
    }

    /// Pre-fetch descriptions for up to two upcoming image segments so the
    /// "让我来看看" utterance never waits on vision (PRD image prefetch).
    private func prefetchImageDescriptions(around index: Int, total: Int) {
        let lookahead = 2
        let upper = min(index + lookahead, total - 1)
        guard upper > index else { return }
        for j in (index + 1)...upper {
            guard j < segmentMetas.count else { continue }
            let meta = segmentMetas[j]
            guard let key = meta.imageKey, !key.isEmpty,
                  imageDescriptionCache[key] == nil else { continue }
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                guard let self else { return }
                let description = self.describeImageRPC(key: key, alt: meta.alt)?
                    .result?.dictValue?["description"]?.stringValue
                guard let description, !description.isEmpty else { return }
                self.generationQueue.async {
                    self.imageDescriptionCache[key] = description
                }
            }
        }
    }

    // MARK: - Chrome incoming snapshot watcher

    /// Polls ~/.reader/incoming/snapshot.json written by the Chrome native
    /// messaging host and auto-starts reading when the app is idle.
    private func startIncomingSnapshotWatcher() {
        let path = NSHomeDirectory() + "/.reader/incoming/snapshot.json"
        // 只响应启动之后新到达的快照：预置已有文件的戳，避免每次启动
        // 都重播上一次的 Chrome 内容（也会让 idle 状态无法进入）。
        if let attributes = try? FileManager.default.attributesOfItem(atPath: path),
           let mtime = (attributes[.modificationDate] as? Date)?.timeIntervalSince1970,
           let size = attributes[.size] as? Int {
            lastIncomingSnapshotStamp = (mtime, size)
        }
        let queue = DispatchQueue(label: "com.readerapp.incoming", qos: .utility)
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + 2, repeating: 1.5)
        timer.setEventHandler { [weak self] in
            self?.checkIncomingSnapshot(path: path)
        }
        timer.resume()
        incomingWatcher = timer
    }

    private func checkIncomingSnapshot(path: String) {
        let url = URL(fileURLWithPath: path)
        guard
            let attributes = try? FileManager.default.attributesOfItem(atPath: path),
            let mtime = (attributes[.modificationDate] as? Date)?.timeIntervalSince1970,
            let size = attributes[.size] as? Int
        else { return }
        let stamp = (mtime, size)
        if let last = lastIncomingSnapshotStamp, last == stamp { return }
        lastIncomingSnapshotStamp = stamp

        guard
            let data = try? Data(contentsOf: url),
            let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
            let rawBlocks = object["blocks"] as? [[String: Any]],
            !rawBlocks.isEmpty
        else { return }

        do {
            let blockData = try JSONSerialization.data(withJSONObject: rawBlocks)
            let blocks = try JSONDecoder().decode([ContentBlock].self, from: blockData)
            guard blocks.contains(where: {
                !$0.spokenText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            }) else { return }
            let source = object["source"] as? String ?? "chromeTab"
            let snapshot = SnapshotBuilder.make(
                title: object["title"] as? String,
                sourceURL: object["url"] as? String,
                language: object["language"] as? String ?? "und",
                blocks: blocks
            )
            DispatchQueue.main.async { [weak self] in
                self?.handleIncomingSnapshot(snapshot, source: source)
            }
        } catch {
            if smokeTestEnabled {
                smokeLog("[smoke] incoming snapshot decode failed: \(error.localizedDescription)")
            }
        }
    }

    private func handleIncomingSnapshot(_ snapshot: ContentSnapshot, source: String) {
        guard !isRunning, !isPreparingSource else {
            status = "已收到 Chrome 内容，但当前正在播放；请先“关闭”再接收"
            return
        }
        let label = source == "selection" ? "Chrome 选中文字" : "Chrome 当前页"
        contentSnapshot = snapshot
        hasContent = true
        selectedDocument = label + "：" + (snapshot.title ?? snapshot.sourceUrl ?? "未命名内容")
        canNavigateSegments = false
        segmentPosition = ""
        progress = 0
        firstAudioMs = nil
        generationSpeed = nil
        isPreparingSource = false
        if smokeTestEnabled {
            smokeLog("[smoke] incoming snapshot: \(label) blocks=\(snapshot.blocks.count)")
        }
        guard let voiceSample = selectedVoiceSample else {
            status = "已从 Chrome 接收内容，请先选择声音样本"
            return
        }
        status = "已从 Chrome 接收内容，开始朗读"
        beginReading(snapshot: snapshot, startAt: 0, voiceSample: voiceSample)
    }

    private func waitForBackend(runID: UUID? = nil) throws {
        var lastError: Error?
        // 120 x 0.1s = 12s window; the backend may be loading the TTS model
        // on cold start (which can take >5s under GPU load).
        for _ in 0..<120 {
            if let runID, !isRunActive(runID) { throw ReaderError.cancelled }
            do {
                _ = try rpcClient.getStatus()
                return
            } catch {
                lastError = error
                Thread.sleep(forTimeInterval: 0.1)
            }
        }
        throw lastError ?? ReaderError.backendUnavailable
    }

    private func fail(_ error: Error, runID: UUID) {
        guard isRunActive(runID) else { return }
        playbackEngine.stop()
        DispatchQueue.main.async { [weak self] in
            guard let self, self.isRunActive(runID) else { return }
            self.isRunning = false
            self.isPaused = false
            self.status = "朗读失败：\(error.localizedDescription)"
            if self.smokeTestEnabled {
                smokeLog("[smoke] failed: \(error.localizedDescription)")
                NSApplication.shared.terminate(nil)
            }
        }
    }

    private var isCancelled: Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        return cancelled
    }

    private func activateRun() -> UUID {
        let runID = UUID()
        stateLock.lock()
        cancelled = false
        activeRunID = runID
        stateLock.unlock()
        return runID
    }

    private func cancelActiveRun() {
        stateLock.lock()
        cancelled = true
        activeRunID = nil
        stateLock.unlock()
        rpcClient.cancelActiveRequest()
    }

    private func isRunActive(_ runID: UUID) -> Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        return !cancelled && activeRunID == runID
    }
}

struct ReaderView: View {
    @ObservedObject var model: ReaderViewModel

    private var isEmptyState: Bool { !model.hasContent && !model.isPreparingSource }
    private var isCompleted: Bool {
        model.hasContent && !model.isRunning && !model.isPreparingSource && model.progress >= 1.0
    }
    private var isErrorState: Bool {
        model.status.contains("失败") || model.status.contains("错误")
            || model.status.contains("不可用") || model.status.contains("无法")
    }
    private var progressText: String { String(format: "%.0f%%", model.progress * 100) }

    private var progressLabel: String {
        if isCompleted {
            if let duration = model.completedDurationText {
                return "100% · 用时 \(duration)"
            }
            return "100%"
        }
        if let remaining = model.remainingTimeText {
            return "\(progressText) · 剩余 \(remaining)"
        }
        return progressText
    }

    private var segmentLabel: String {
        if !model.hasContent { return "等待开始" }
        if isCompleted { return "共 \(model.preparedSegmentsCount) 节" }
        return model.segmentPosition.isEmpty ? "—" : model.segmentPosition
    }
    private var playDisabled: Bool {
        !model.hasContent || !model.hasVoiceSample || model.isPreparingSource
            || (model.isRunning && !model.isPaused)
    }
    private var retryDisabled: Bool {
        !model.hasContent || !model.hasVoiceSample || model.isRunning || model.isPreparingSource
    }

    var body: some View {
        ZStack {
            ReaderTheme.bg
            // City Pop atmosphere: sunset glow (top-right) + purple mist (bottom-left)
            RadialGradient(
                colors: [ReaderTheme.orange.opacity(0.16), .clear],
                center: .init(x: 0.96, y: -0.05), startRadius: 0, endRadius: 150
            )
            RadialGradient(
                colors: [ReaderTheme.pink.opacity(0.10), .clear],
                center: .init(x: 1.0, y: 0.06), startRadius: 0, endRadius: 190
            )
            RadialGradient(
                colors: [ReaderTheme.purple.opacity(0.10), .clear],
                center: .init(x: -0.04, y: 1.08), startRadius: 0, endRadius: 220
            )

            VStack(spacing: 0) {
                chromeBar
                VStack(spacing: 7) {
                    sourceGroup
                    progressBlock
                    transportRow
                    bottomGrid
                    Spacer(minLength: 0)
                    footerBar
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 9)
            }

            if isErrorState {
                errorToast
            }
        }
        .frame(width: 648, height: 351)
        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(ReaderTheme.border.opacity(0.85), lineWidth: 1)
        )
        .overlay(alignment: .top) {
            Rectangle()
                .fill(ReaderTheme.hairline)
                .frame(height: 1.5)
                .padding(.top, 26)
                .allowsHitTesting(false)
        }
        .overlay(NoiseOverlay())
    }

    // MARK: - Chrome

    private var chromeBar: some View {
        HStack(spacing: 6) {
            TrafficLightCluster()
            Text("READER")
                .font(.system(size: 9, weight: .bold))
                .kerning(2.2)
                .foregroundStyle(ReaderTheme.muted)
                .padding(.leading, 8)
            Spacer()
            HStack(spacing: 6) {
                StatusDot()
                Text("本地服务在线")
                    .font(.system(size: 9))
                    .foregroundStyle(ReaderTheme.muted)
            }
        }
        .frame(height: 26)
        .padding(.horizontal, 12)
        .background(ReaderTheme.orange.opacity(0.03))
    }

    // MARK: - Source group

    private var sourceGroup: some View {
        GlassPanel {
            VStack(spacing: 6) {
                HStack(spacing: 7) {
                    BookmarkBar()
                    ReaderIconView(kind: .doc, size: 10)
                        .foregroundStyle(ReaderTheme.pinkSoft)
                        .frame(width: 17, height: 17)
                        .background(
                            LinearGradient(
                                colors: [ReaderTheme.pink.opacity(0.25), ReaderTheme.orange.opacity(0.25)],
                                startPoint: .topLeading, endPoint: .bottomTrailing
                            ),
                            in: RoundedRectangle(cornerRadius: 5, style: .continuous)
                        )
                    Text(model.hasContent ? model.selectedDocument : "尚未选择内容")
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(model.hasContent ? ReaderTheme.text : ReaderTheme.muted)
                        .lineLimit(1)
                    if isCompleted {
                        TagBadge(text: "完成", systemImage: nil, icon: .check, color: ReaderTheme.green)
                    } else if isErrorState {
                        TagBadge(text: "错误", systemImage: nil, icon: .alert, color: ReaderTheme.pink)
                    } else if !model.hasContent {
                        TagBadge(text: "idle", color: ReaderTheme.muted)
                    } else {
                        TagBadge(text: "chromeTab", color: ReaderTheme.cyan)
                    }
                    Spacer(minLength: 4)
                    Text(segmentLabel)
                        .font(.system(size: 9.5))
                        .foregroundStyle(ReaderTheme.muted)
                        .monospacedDigit()
                }

                HStack(spacing: 7) {
                    // URL group: input + attached submit button
                    HStack(spacing: 0) {
                        ReaderIconView(kind: .globe, size: 11)
                            .foregroundStyle(Color(red: 232/255, green: 169/255, blue: 184/255))
                            .padding(.leading, 9)
                        TextField("粘贴公开网页链接（https://…）", text: $model.webURLText)
                            .textFieldStyle(.plain)
                            .font(.system(size: 10.5))
                            .foregroundStyle(ReaderTheme.text)
                            .padding(.horizontal, 7)
                            .onSubmit { model.loadWebPage() }
                        Rectangle()
                            .fill(ReaderTheme.orange.opacity(0.28))
                            .frame(width: 1)
                            .padding(.vertical, 6)
                        ThemeButton(
                            kind: .sunset,
                            title: "读取网页",
                            systemImage: nil,
                            customIcon: .chevronRight,
                            drawsBorder: false,
                            isDisabled: model.webURLText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                || model.isRunning || model.isPreparingSource
                        ) { model.loadWebPage() }
                    }
                    .frame(height: 30)
                    .background(
                        LinearGradient(
                            colors: [ReaderTheme.pink.opacity(0.13), ReaderTheme.orange.opacity(0.09)],
                            startPoint: .top, endPoint: .bottom
                        )
                    )
                    .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(ReaderTheme.orange.opacity(0.35), lineWidth: 1))

                    ThemeButton(
                        kind: .sunset,
                        title: "选择文档…",
                        systemImage: nil,
                        customIcon: .folder,
                        isDisabled: model.isRunning || model.isPreparingSource
                    ) { model.selectDocument() }
                }

                // 状态反馈：加载中 / 成功 / 失败 / 空闲提示始终可见
                Text(model.status)
                    .font(.system(size: 9))
                    .foregroundStyle(isErrorState ? ReaderTheme.pink : ReaderTheme.muted)
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.top, 1)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
        }
    }

    // MARK: - Progress

    private var progressBlock: some View {
        VStack(spacing: 3) {
            HStack {
                Text("朗读进度")
                    .font(.system(size: 9.5))
                    .foregroundStyle(ReaderTheme.muted)
                Spacer()
                Text(progressLabel)
                    .font(.system(size: 9.5, weight: .semibold))
                    .foregroundStyle(ReaderTheme.dim)
                    .monospacedDigit()
            }
            SunsetProgressBar(progress: model.progress, dimmed: isErrorState)
        }
    }

    // MARK: - Transport

    private var transportRow: some View {
        HStack(spacing: 6) {
            // PRD 固定顺序：上一节 → 播放/暂停 → 关闭 → 下一节
            ThemeButton(kind: .icon, title: nil, systemImage: nil, customIcon: .chevronLeft) { model.previousSegment() }
                .help("上一节")
                .disabled(!model.canNavigateSegments)

            if isErrorState {
                ThemeButton(
                    kind: .neon,
                    title: nil,
                    systemImage: nil,
                    customIcon: .retry,
                    width: 40,
                    height: 40,
                    iconSize: 12
                ) { model.retry() }
                    .help("重试")
            } else if model.isRunning && !model.isPaused {
                ThemeButton(
                    kind: .neon,
                    title: nil,
                    systemImage: nil,
                    customIcon: .pause,
                    width: 40,
                    height: 40,
                    iconSize: 12
                ) { model.pause() }
                    .help("暂停")
            } else {
                ThemeButton(
                    kind: .neon,
                    title: nil,
                    systemImage: nil,
                    customIcon: .play,
                    width: 40,
                    height: 40,
                    iconSize: 12,
                    isDisabled: playDisabled
                ) { model.startOrResume() }
                .help(isCompleted ? "重新播放" : (model.isPaused ? "继续" : "开始"))
            }

            ThemeButton(kind: .icon, title: nil, systemImage: nil, customIcon: .close) { model.closeSession() }
                .help("关闭")
                .disabled(!model.hasContent && !model.isRunning && !model.isPreparingSource)

            ThemeButton(kind: .icon, title: nil, systemImage: nil, customIcon: .chevronRight) { model.nextSegment() }
                .help("下一节")
                .disabled(!model.canNavigateSegments)

            Rectangle()
                .fill(ReaderTheme.border)
                .frame(width: 1, height: 15)
                .padding(.horizontal, 4)
            if isErrorState {
                ThemeButton(kind: .glass, title: "停止", systemImage: nil, customIcon: .stop) {
                    model.stopReading()
                }
            } else {
                ThemeButton(kind: .glass, title: "重试", systemImage: nil, customIcon: .retry, isDisabled: retryDisabled) {
                    model.retry()
                }
            }
            Spacer()
            ThemeButton(kind: .danger, title: "退出", systemImage: nil, customIcon: .power) { model.quit() }
        }
    }

    // MARK: - Bottom cards

    private var bottomGrid: some View {
        HStack(spacing: 7) {
            GlassPanel {
                VStack(alignment: .leading, spacing: 4) {
                    Text("声音样本")
                        .font(.system(size: 8, weight: .bold))
                        .kerning(1.6)
                        .foregroundStyle(ReaderTheme.muted)
                    HStack(spacing: 7) {
                        ReaderIconView(kind: .waveform, size: 11)
                            .foregroundStyle(ReaderTheme.pinkSoft)
                            .frame(width: 22, height: 22)
                            .background(
                                LinearGradient(
                                    colors: [ReaderTheme.pink.opacity(0.3), ReaderTheme.orange.opacity(0.3)],
                                    startPoint: .topLeading, endPoint: .bottomTrailing
                                ),
                                in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                            )
                            .shadow(color: ReaderTheme.pink.opacity(0.25), radius: 4)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(model.voiceSampleDisplayName)
                                .font(.system(size: 10, weight: .semibold))
                                .lineLimit(1)
                            Text(model.voiceSampleFileName.isEmpty ? "3–120 秒 · 仅本机" : model.voiceSampleFileName)
                                .font(.system(size: 8))
                                .foregroundStyle(ReaderTheme.muted)
                                .monospacedDigit()
                                .lineLimit(1)
                        }
                        Spacer(minLength: 4)
                        ThemeButton(kind: .glass, title: "更换", isDisabled: model.isRunning) {
                            model.selectVoiceSample()
                        }
                    }
                }
                .padding(9)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            GlassPanel {
                VStack(spacing: 5) {
                    Text("语速与音量")
                        .font(.system(size: 8, weight: .bold))
                        .kerning(1.6)
                        .foregroundStyle(ReaderTheme.muted)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    SunsetSlider(
                        icon: .speaker,
                        label: "语速",
                        value: model.speed,
                        range: 0.5...2.0,
                        display: String(format: "%.1f×", model.speed)
                    ) { model.updateSpeed($0) }
                    SunsetSlider(
                        icon: .speaker,
                        label: "音量",
                        value: model.volume,
                        range: 0...1,
                        display: "\(Int(model.volume * 100))%"
                    ) { model.updateVolume($0) }
                }
                .padding(9)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(minHeight: 100, maxHeight: 100)
        .layoutPriority(1)
    }

    // MARK: - Footer

    private var footerBar: some View {
        HStack(spacing: 12) {
            Text("首段音频")
            Text(model.firstAudioMs.map { "\(String(format: "%.2f", Double($0) / 1000))s" } ?? "—")
                .foregroundStyle(ReaderTheme.dim)
            Text("生成速度")
            Text(model.generationSpeed.map { String(format: "%.1f×", $0) } ?? "—")
                .foregroundStyle(ReaderTheme.dim)
            Text("视觉")
            Text("minicpm-v4.6")
                .foregroundStyle(ReaderTheme.dim)
            Spacer()
            if isErrorState {
                EmptyView()
            } else if isCompleted {
                Text("朗读完成 ✓")
                    .foregroundStyle(ReaderTheme.green)
            } else {
                Text("图片将先提示“让我来看看”")
                    .foregroundStyle(ReaderTheme.muted)
            }
        }
        .font(.system(size: 8.5))
        .foregroundStyle(ReaderTheme.muted)
    }

    // MARK: - Error toast

    private var errorToast: some View {
        HStack(spacing: 8) {
            ReaderIconView(kind: .alert, size: 13)
                .foregroundStyle(ReaderTheme.pink)
            Text(model.status)
                .font(.system(size: 10))
                .foregroundStyle(Color(red: 1, green: 211/255, blue: 218/255))
                .lineLimit(2)
                .frame(width: 260, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(
            LinearGradient(
                colors: [ReaderTheme.pink.opacity(0.12), ReaderTheme.panel.opacity(0.6)],
                startPoint: .top, endPoint: .bottom
            ),
            in: RoundedRectangle(cornerRadius: 9, style: .continuous)
        )
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(ReaderTheme.pink.opacity(0.45), lineWidth: 1))
        .shadow(color: .black.opacity(0.4), radius: 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
        .padding(.trailing, 10)
        .padding(.bottom, 9)
        .allowsHitTesting(false)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow?
    private var model: ReaderViewModel?

    func applicationDidFinishLaunching(_ notification: Notification) {
        start()
    }

    func start() {
        guard model == nil else { return }
        if isSmokeTestProcess() { smokeLog("[smoke] application start") }
        let model = ReaderViewModel()
        self.model = model
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 648, height: 351),
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        window.title = "Reader App"
        window.backgroundColor = .clear
        window.isOpaque = false
        window.hasShadow = true
        window.isMovableByWindowBackground = true
        window.minSize = NSSize(width: 648, height: 351)
        window.maxSize = NSSize(width: 648, height: 351)
        window.setFrame(NSRect(x: 0, y: 0, width: 648, height: 351), display: false)
        window.center()
        window.contentView = NSHostingView(rootView: ReaderView(model: model))
        window.makeKeyAndOrderFront(nil)
        self.window = window
        NSApplication.shared.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        model?.shutdown()
    }
}

enum ReaderError: Error, LocalizedError {
    case emptyDocument
    case backendUnavailable
    case ttsUnavailable(String)
    case cancelled

    var errorDescription: String? {
        switch self {
        case .emptyDocument: return "文档没有可朗读内容"
        case .backendUnavailable: return "本地朗读服务未启动"
        case .ttsUnavailable(let message): return message
        case .cancelled: return "任务已取消"
        }
    }
}

let application = NSApplication.shared
let applicationDelegate = AppDelegate()
if isSmokeTestProcess() {
    smokeLog("[smoke] main configured")
}
application.delegate = applicationDelegate
application.setActivationPolicy(.regular)
application.finishLaunching()
applicationDelegate.start()
if isSmokeTestProcess() {
    smokeLog("[smoke] finishLaunching returned")
}
withExtendedLifetime(applicationDelegate) {
    application.run()
}
