import Foundation

/// Encapsulates seek math and one-shot restoration state.
final class SeekCoordinator {
    private let restoreLock = NSLock()
    private var restoreInFlight = false
    private var restoredSegmentIndex: Int?

    /// Main-thread state captured when a pointer seek begins.
    var originPaused = false

    func clampedFraction(_ fraction: Double) -> Double {
        min(1.0, max(0.0, fraction))
    }

    func targetSegmentIndex(for fraction: Double, segmentCount: Int) -> Int {
        guard segmentCount > 0 else { return 0 }
        let clamped = clampedFraction(fraction)
        return min(segmentCount - 1, max(0, Int(clamped * Double(segmentCount))))
    }

    func beginRestore() {
        restoreLock.lock()
        restoreInFlight = true
        restoredSegmentIndex = nil
        restoreLock.unlock()
    }

    func finishRestore(index: Int?) {
        restoreLock.lock()
        restoredSegmentIndex = index
        restoreInFlight = false
        restoreLock.unlock()
    }

    /// Waits briefly for the persisted position and consumes it exactly once.
    func consumeRestoredIndex(defaultIndex: Int, timeout: TimeInterval = 1.5) -> Int {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            restoreLock.lock()
            let inFlight = restoreInFlight
            let restored = restoredSegmentIndex
            if !inFlight {
                restoredSegmentIndex = nil
            }
            restoreLock.unlock()
            if !inFlight { return restored ?? defaultIndex }
            Thread.sleep(forTimeInterval: 0.02)
        }

        restoreLock.lock()
        let restored = restoredSegmentIndex
        restoredSegmentIndex = nil
        restoreLock.unlock()
        return restored ?? defaultIndex
    }

    func reset() {
        restoreLock.lock()
        restoreInFlight = false
        restoredSegmentIndex = nil
        restoreLock.unlock()
        originPaused = false
    }
}
