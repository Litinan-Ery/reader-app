import Foundation
import Combine

// MARK: - SessionState

enum SessionState: String {
    case idle
    case preparing
    case buffering
    case playing
    case paused
    case completed
    case error
}

// MARK: - SegmentInfo

struct SegmentInfo {
    let globalIndex: Int
    let blockIndex: Int
    let text: String
    let isSentenceEnd: Bool
}

// MARK: - SessionManager

final class SessionManager: ObservableObject {
    @Published var state: SessionState = .idle
    @Published var errorMessage: String?

    private let rpcClient = PythonRPCClient()
    private let playbackEngine = PlaybackEngine()
    private let queue = DispatchQueue(label: "com.readerapp.session", qos: .userInitiated)

    private var segments: [SegmentInfo] = []
    private var currentSegmentIndex = 0
    private var contentFingerprint: String?
    private var title: String?
    private var sourceUrl: String?
    private var language: String = "en"
    private var isGenerating = false

    private let userDefaultsProgressKey = "com.readerapp.session.progress"

    // MARK: - Prepare

    func prepare(snapshot: ContentSnapshot) {
        queue.async { [weak self] in
            guard let self = self else { return }
            DispatchQueue.main.async { self.state = .preparing }

            self.title = snapshot.title
            self.sourceUrl = snapshot.sourceUrl
            self.language = snapshot.language
            self.contentFingerprint = snapshot.contentFingerprint

            // Collect all segments from text blocks
            var allSegments: [SegmentInfo] = []
            for block in snapshot.blocks {
                let spoken = block.spokenText
                guard !spoken.isEmpty else { continue }
                do {
                    let response = try self.rpcClient.segmentText(text: spoken)
                    if let items = response.result?.arrayValue {
                        for (i, item) in items.enumerated() {
                            let text = item.dictValue?["text"]?.stringValue ?? ""
                            let isEnd = item.dictValue?["is_sentence_end"]?.boolValue ?? false
                            allSegments.append(SegmentInfo(
                                globalIndex: allSegments.count,
                                blockIndex: block.index,
                                text: text,
                                isSentenceEnd: isEnd
                            ))
                        }
                    } else {
                        // Fallback: treat entire block text as one segment
                        allSegments.append(SegmentInfo(
                            globalIndex: allSegments.count,
                            blockIndex: block.index,
                            text: spoken,
                            isSentenceEnd: true
                        ))
                    }
                } catch {
                    // On error, use the whole block as one segment
                    allSegments.append(SegmentInfo(
                        globalIndex: allSegments.count,
                        blockIndex: block.index,
                        text: spoken,
                        isSentenceEnd: true
                    ))
                }
            }

            self.segments = allSegments
            self.currentSegmentIndex = self.restoreProgress()

            DispatchQueue.main.async { self.state = .buffering }
            self.scheduleSegments()
        }
    }

    // MARK: - Playback Controls

    func play() {
        playbackEngine.play()
        DispatchQueue.main.async { self.state = .playing }
        scheduleSegments()
    }

    func pause() {
        playbackEngine.pause()
        DispatchQueue.main.async { self.state = .paused }
    }

    func stop() {
        playbackEngine.stop()
        currentSegmentIndex = 0
        clearProgress()
        DispatchQueue.main.async { self.state = .idle }
    }

    func retry() {
        playbackEngine.stop()
        currentSegmentIndex = restoreProgress()
        DispatchQueue.main.async { self.state = .buffering }
        scheduleSegments()
    }

    func skipForward() {
        guard currentSegmentIndex < segments.count - 1 else { return }
        currentSegmentIndex += 1
        DispatchQueue.main.async { self.state = .buffering }
        scheduleSegments()
    }

    func skipBackward() {
        guard currentSegmentIndex > 0 else { return }
        currentSegmentIndex = max(0, currentSegmentIndex - 1)
        DispatchQueue.main.async { self.state = .buffering }
        scheduleSegments()
    }

    // MARK: - Private: Segment Scheduling

    private func scheduleSegments() {
        queue.async { [weak self] in
            guard let self = self else { return }

            while self.state == .playing || self.state == .buffering {
                // Check if we've finished all segments
                if self.currentSegmentIndex >= self.segments.count {
                    DispatchQueue.main.async { self.state = .completed }
                    self.persistProgress()
                    return
                }

                // Yield if buffer has enough data to keep playing
                if !self.needsMoreAudio() {
                    Thread.sleep(forTimeInterval: 0.1)
                    continue
                }

                // Avoid overlapping generation cycles
                guard !self.isGenerating else {
                    Thread.sleep(forTimeInterval: 0.1)
                    continue
                }
                self.isGenerating = true

                // Generate up to 3 segments ahead
                let endIndex = min(self.currentSegmentIndex + 3, self.segments.count)
                for i in self.currentSegmentIndex..<endIndex {
                    let seg = self.segments[i]
                    do {
                        let response = try self.rpcClient.ttsGenerate(
                            text: seg.text,
                            segmentIndex: seg.globalIndex
                        )
                        if let b64 = response.result?.dictValue?["audio"]?.stringValue,
                           let pcmData = Data(base64Encoded: b64) {
                            let durationMs = response.result?.dictValue?["duration_ms"]?.intValue ?? 0
                            self.playbackEngine.feed(
                                pcmData: pcmData,
                                segmentIndex: seg.globalIndex,
                                durationMs: durationMs
                            )
                        }
                    } catch {
                        DispatchQueue.main.async {
                            self.state = .error
                            self.errorMessage = error.localizedDescription
                        }
                        self.isGenerating = false
                        return
                    }
                }

                self.currentSegmentIndex = endIndex
                self.persistProgress()
                self.isGenerating = false

                // Start playback if not already playing
                if !self.playbackEngine.isPlaying {
                    self.playbackEngine.play()
                    DispatchQueue.main.async { self.state = .playing }
                }
            }
        }
    }

    private func needsMoreAudio() -> Bool {
        // Check if we have less than ~10 seconds buffered
        // This is a simplified heuristic; in practice you'd track scheduled duration
        return true
    }

    // MARK: - Progress Persistence

    private func persistProgress() {
        guard let fingerprint = contentFingerprint else { return }
        let data: [String: Any] = [
            "fingerprint": fingerprint,
            "segmentIndex": currentSegmentIndex,
            "title": title ?? "",
            "sourceUrl": sourceUrl ?? "",
            "language": language
        ]
        UserDefaults.standard.set(data, forKey: userDefaultsProgressKey)
    }

    private func restoreProgress() -> Int {
        guard let fingerprint = contentFingerprint,
              let data = UserDefaults.standard.dictionary(forKey: userDefaultsProgressKey),
              let storedFingerprint = data["fingerprint"] as? String,
              storedFingerprint == fingerprint,
              let idx = data["segmentIndex"] as? Int else {
            return 0
        }
        return idx
    }

    private func clearProgress() {
        UserDefaults.standard.removeObject(forKey: userDefaultsProgressKey)
    }
}
