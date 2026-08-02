import Foundation

/// Owns the mutable playback runtime shared by document sessions.
///
/// `DocumentSessionController` remains the observable UI facade. This object
/// keeps engine/RPC resources and the cancellation token lifecycle out of that
/// facade so seeking, closing, and retrying all use one atomic run boundary.
final class PlaybackCoordinator {
    let rpcClient: PythonRPCClient
    let engine: PlaybackEngine
    let generationQueue: DispatchQueue

    private let stateLock = NSLock()
    private let smokeTestEnabled: Bool
    private var cancelled = false
    private var activeRunID: UUID?
    private var activeSessionID: String?

    init(
        rpcClient: PythonRPCClient = PythonRPCClient(),
        engine: PlaybackEngine = PlaybackEngine(),
        smokeTestEnabled: Bool
    ) {
        self.rpcClient = rpcClient
        self.engine = engine
        self.smokeTestEnabled = smokeTestEnabled
        generationQueue = DispatchQueue(
            label: "com.readerapp.generation",
            qos: .userInitiated
        )
    }

    var isCancelled: Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        return cancelled
    }

    func activateRun() -> UUID {
        let runID = UUID()
        stateLock.lock()
        cancelled = false
        activeRunID = runID
        stateLock.unlock()
        return runID
    }

    func isRunActive(_ runID: UUID) -> Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        return !cancelled && activeRunID == runID
    }

    func markSessionActive(_ sessionID: String) {
        stateLock.lock()
        activeSessionID = sessionID
        stateLock.unlock()
    }

    /// Interrupts a blocking stream before session cleanup, preserving the
    /// seek/close ordering required by the progress interaction contract.
    func cancelActiveRun() {
        stateLock.lock()
        cancelled = true
        activeRunID = nil
        stateLock.unlock()
        rpcClient.cancelActiveRequest()
        endActiveSession()
    }

    /// Releases the backend engine lock for the current playback session.
    func endActiveSession() {
        stateLock.lock()
        let sessionID = activeSessionID
        activeSessionID = nil
        stateLock.unlock()
        guard let sessionID else { return }

        do {
            _ = try rpcClient.ttsEndSession(sessionID: sessionID)
        } catch {
            // The backend may already be gone during App termination.
        }
        if smokeTestEnabled {
            smokeLog("[smoke] tts session ended: \(sessionID)")
        }
    }
}
