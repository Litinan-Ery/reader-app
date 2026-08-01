import Foundation

// MARK: - AudioBuffer

final class AudioBuffer {
    struct Chunk {
        let pcmData: Data
        let sampleRate: Int
        let segmentIndex: Int
        let durationMs: Int
    }

    private var chunks: [Chunk] = []
    private let lock = NSLock()

    var totalDurationMs: Int {
        lock.lock(); defer { lock.unlock() }
        return chunks.reduce(0) { $0 + $1.durationMs }
    }

    var count: Int {
        lock.lock(); defer { lock.unlock() }
        return chunks.count
    }

    var hasData: Bool {
        lock.lock(); defer { lock.unlock() }
        return !chunks.isEmpty
    }

    var needsMoreData: Bool {
        lock.lock(); defer { lock.unlock() }
        return chunks.reduce(0) { $0 + $1.durationMs } < 10_000
    }

    func enqueue(_ chunk: Chunk) {
        lock.lock(); defer { lock.unlock() }
        chunks.append(chunk)
    }

    func enqueueAll(_ newChunks: [Chunk]) {
        lock.lock(); defer { lock.unlock() }
        chunks.append(contentsOf: newChunks)
    }

    func dequeue() -> Chunk? {
        lock.lock(); defer { lock.unlock() }
        guard !chunks.isEmpty else { return nil }
        return chunks.removeFirst()
    }

    func peek() -> Chunk? {
        lock.lock(); defer { lock.unlock() }
        return chunks.first
    }

    func clear() {
        lock.lock(); defer { lock.unlock() }
        chunks.removeAll()
    }

    func discardUpTo(segmentIndex: Int) {
        lock.lock(); defer { lock.unlock() }
        while let first = chunks.first, first.segmentIndex <= segmentIndex {
            chunks.removeFirst()
        }
    }

    func mergedPCM() -> Data {
        lock.lock(); defer { lock.unlock() }
        var result = Data()
        for chunk in chunks {
            result.append(chunk.pcmData)
        }
        return result
    }
}
