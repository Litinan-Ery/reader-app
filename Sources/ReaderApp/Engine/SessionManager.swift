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
    @Published var progressPercentage: Double = 0.0
    @Published var estimatedTimeRemaining: TimeInterval = 0.0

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
    private var totalDurationEstimateMs: Int = 0

    /// Key under which the fingerprint → progress dictionary is stored.
    private let progressStoreKey = "com.readerapp.session.progressStore"
    /// Running tally of ms generated so far (for progressPercentage / ETA).
    private var elapsedPlaybackMsAccum: Int = 0
    private let playbackMsLock = NSLock()

    // MARK: - Prepare

    func prepare(snapshot: ContentSnapshot) {
        queue.async { [weak self] in
            guard let self = self else { return }
            DispatchQueue.main.async { self.state = .preparing }

            self.title = snapshot.title
            self.sourceUrl = snapshot.sourceUrl
            self.language = snapshot.language
            self.contentFingerprint = snapshot.contentFingerprint

            // Estimate total duration: 150 ms per character (TTS heuristic).
            var totalChars = 0
            for block in snapshot.blocks {
                totalChars += block.spokenText.count
            }
            self.totalDurationEstimateMs = max(1, totalChars * 150)
            self.elapsedPlaybackMsAccum = 0

            // Restore saved position for this content fingerprint
            let restored = self.restoreProgress()
            if restored > 0 {
                // We'll skip already-played segments; approximate elapsed ms.
                // For simplicity, assume each prior segment contributed
                // its proportional share of the total estimate.
            }
            // Reset progress display
            self.updateProgressDisplay()

            // Collect all segments from text blocks
            var allSegments: [SegmentInfo] = []
            for block in snapshot.blocks {
                let spoken = block.spokenText
                guard !spoken.isEmpty else { continue }
                do {
                    let response = try self.rpcClient.segmentText(text: spoken)
                    if let items = response.result?.dictValue?["segments"]?.arrayValue {
                        for item in items {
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
            let restoredIdx = self.restoreProgress()
            self.currentSegmentIndex = min(restoredIdx, allSegments.count)
            self.updateProgressDisplay()

            DispatchQueue.main.async { self.state = .buffering }
            self.scheduleSegments()
        }
    }

    // MARK: - Playback Controls

    func play() {
        playbackEngine.play()
        DispatchQueue.main.async { self.state = .playing }
        self.updateProgressDisplay()
        scheduleSegments()
    }

    func pause() {
        playbackEngine.pause()
        DispatchQueue.main.async { self.state = .paused }
        persistProgress()
        updateProgressDisplay()
    }

    func stop() {
        playbackEngine.stop()
        persistProgress()
        currentSegmentIndex = 0
        DispatchQueue.main.async { self.state = .idle }
        updateProgressDisplay()
    }

    func retry() {
        playbackEngine.stop()
        currentSegmentIndex = restoreProgress()
        DispatchQueue.main.async { self.state = .buffering }
        scheduleSegments()
        updateProgressDisplay()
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
                DispatchQueue.main.async {
                    self.updateProgressDisplay()
                }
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

    /// Persist current playback position keyed by content fingerprint.
    private func persistProgress() {
        guard let fingerprint = contentFingerprint else { return }

        var store = loadProgressStore()
        store[fingerprint] = [
            "segmentIndex": currentSegmentIndex,
            "title": title ?? "",
            "sourceUrl": sourceUrl ?? "",
            "language": language,
            "elapsedPlaybackMsAccum": elapsedPlaybackMsAccum,
            "totalDurationEstimateMs": totalDurationEstimateMs,
        ]
        saveProgressStore(store)
    }

    /// Restore the last-saved segment index for the current fingerprint.
    private func restoreProgress() -> Int {
        guard let fingerprint = contentFingerprint,
              let entry = loadProgressStore()[fingerprint],
              let idx = entry["segmentIndex"] as? Int else {
            return 0
        }
        // Also restore elapsed time accumulator if present
        if let acc = entry["elapsedPlaybackMsAccum"] as? Int {
            elapsedPlaybackMsAccum = acc
        }
        return idx
    }

    /// Remove saved progress for the current fingerprint.
    private func clearProgress() {
        guard let fingerprint = contentFingerprint else { return }
        var store = loadProgressStore()
        store.removeValue(forKey: fingerprint)
        saveProgressStore(store)
        elapsedPlaybackMsAccum = 0
        updateProgressDisplay()
    }

    // MARK: - Progress Store Helpers

    private func loadProgressStore() -> [String: [String: Any]] {
        guard let raw = UserDefaults.standard.dictionary(forKey: progressStoreKey) as? [String: [String: Any]] else {
            return [:]
        }
        return raw
    }

    private func saveProgressStore(_ store: [String: [String: Any]]) {
        UserDefaults.standard.set(store, forKey: progressStoreKey)
    }

    // MARK: - Computed Progress Display

    /// Recalculate ``progressPercentage`` and ``estimatedTimeRemaining``.
    private func updateProgressDisplay() {
        guard totalDurationEstimateMs > 0 else {
            DispatchQueue.main.async {
                self.progressPercentage = 0.0
                self.estimatedTimeRemaining = Double(self.totalDurationEstimateMs) / 1000.0
            }
            return
        }

        // Elapsed = accumulated from already-played segments + estimate for current
        let alreadyMs = Double(elapsedPlaybackMsAccum)
        let totalMs = Double(totalDurationEstimateMs)

        // If we have segment-level granularity, adjust for currentSegmentIndex
        let segmentRatio: Double
        if segments.isEmpty {
            segmentRatio = 0.0
        } else {
            segmentRatio = Double(currentSegmentIndex) / Double(segments.count)
        }

        // Blend accumulator and segment-based estimates
        let blendedMs: Double
        if alreadyMs > 0 {
            blendedMs = alreadyMs
        } else {
            blendedMs = segmentRatio * totalMs
        }

        let pct = min(1.0, blendedMs / totalMs)
        let remainingSec = max(0.0, (totalMs - blendedMs) / 1000.0)

        DispatchQueue.main.async {
            self.progressPercentage = pct
            self.estimatedTimeRemaining = remainingSec
        }
    }

    /// Call this from the segment scheduling loop each time a segment finishes playback.
    func didFinishSegment(_ segment: SegmentInfo, durationMs: Int) {
        playbackMsLock.lock()
        elapsedPlaybackMsAccum += durationMs
        playbackMsLock.unlock()
        updateProgressDisplay()
    }

    // MARK: - Error Handling

    /// Transition to error state and persist progress so the user can resume later.
    func handleError(_ message: String) {
        persistProgress()
        DispatchQueue.main.async {
            self.state = .error
            self.errorMessage = message
        }
        updateProgressDisplay()
    }
}
