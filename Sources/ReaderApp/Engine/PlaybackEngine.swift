import Foundation
import AVFAudio

final class PlaybackEngine {
    private let engine = AVAudioEngine()
    private let playerNode = AVAudioPlayerNode()
    private let varispeed = AVAudioUnitVarispeed()
    private let queue = DispatchQueue(label: "com.readerapp.playback", qos: .userInitiated)

    private var paused = false
    private var stopped = false
    private var inputFinished = false
    private var pendingBuffers = 0

    private let playbackFormat = AVAudioFormat(
        commonFormat: .pcmFormatFloat32,
        sampleRate: 24_000,
        channels: 1,
        interleaved: false
    )!

    var onPlaybackDrained: (() -> Void)?
    var onDebugEvent: ((String) -> Void)?

    var isPlaying: Bool {
        playerNode.isPlaying
    }

    var speed: Float {
        get { varispeed.rate }
        set { varispeed.rate = max(0.5, min(2.0, newValue)) }
    }

    var volume: Float {
        get { playerNode.volume }
        set { playerNode.volume = max(0.0, min(1.0, newValue)) }
    }

    init() {
        engine.attach(playerNode)
        engine.attach(varispeed)
        engine.connect(playerNode, to: varispeed, format: playbackFormat)
        engine.connect(varispeed, to: engine.mainMixerNode, format: playbackFormat)
        engine.prepare()
    }

    func reset() {
        queue.sync {
            playerNode.stop()
            engine.stop()
            paused = false
            stopped = false
            inputFinished = false
            pendingBuffers = 0
        }
    }

    func enqueue(pcmData: Data, sampleRate: Int, durationMs: Int) throws {
        guard let pcmBuffer = makePCMBuffer(data: pcmData, sampleRate: sampleRate) else {
            throw PlaybackError.invalidPCM
        }

        queue.async { [weak self] in
            guard let self, !self.stopped else { return }
            do {
                if !self.engine.isRunning {
                    try self.engine.start()
                }
                self.pendingBuffers += 1
                self.onDebugEvent?("scheduled pending=\(self.pendingBuffers)")
                self.playerNode.scheduleBuffer(
                    pcmBuffer,
                    completionCallbackType: .dataPlayedBack
                ) { [weak self] _ in
                    self?.queue.async {
                        guard let self else { return }
                        self.pendingBuffers = max(0, self.pendingBuffers - 1)
                        self.onDebugEvent?("played pending=\(self.pendingBuffers)")
                        self.notifyIfDrained()
                    }
                }
                if !self.paused && !self.playerNode.isPlaying {
                    self.playerNode.play()
                }
            } catch {
                self.onDebugEvent?("engine start failed: \(error.localizedDescription)")
                self.stopped = true
            }
        }
    }

    // Compatibility for the older SessionManager while the first vertical
    // slice moves to chunked streaming.
    func feed(pcmData: Data, segmentIndex: Int, durationMs: Int) {
        try? enqueue(pcmData: pcmData, sampleRate: 24_000, durationMs: durationMs)
    }

    func play() {
        queue.sync {
            guard !stopped else { return }
            paused = false
            if !engine.isRunning {
                do {
                    try engine.start()
                } catch {
                    onDebugEvent?("resume start failed: \(error.localizedDescription)")
                    stopped = true
                    return
                }
            }
            if pendingBuffers > 0 && !playerNode.isPlaying {
                playerNode.play()
            }
        }
    }

    func pause() {
        queue.sync {
            paused = true
            playerNode.pause()
        }
    }

    func stop() {
        queue.sync {
            stopped = true
            playerNode.stop()
            engine.stop()
            pendingBuffers = 0
            inputFinished = true
        }
    }

    func markInputFinished() {
        queue.async { [weak self] in
            guard let self else { return }
            self.inputFinished = true
            self.onDebugEvent?("input finished pending=\(self.pendingBuffers)")
            self.notifyIfDrained()
        }
    }

    func setSpeed(_ value: Float) {
        speed = value
    }

    func setVolume(_ value: Float) {
        volume = value
    }

    private func notifyIfDrained() {
        guard inputFinished, pendingBuffers == 0, !stopped else { return }
        DispatchQueue.main.async { [weak self] in
            self?.onPlaybackDrained?()
        }
    }

    private func makePCMBuffer(data: Data, sampleRate: Int) -> AVAudioPCMBuffer? {
        guard
            !data.isEmpty,
            data.count.isMultiple(of: MemoryLayout<Int16>.stride),
            sampleRate == 24_000
        else {
            return nil
        }

        let frameCount = AVAudioFrameCount(data.count / MemoryLayout<Int16>.stride)
        guard let buffer = AVAudioPCMBuffer(
            pcmFormat: playbackFormat,
            frameCapacity: frameCount
        ) else {
            return nil
        }
        buffer.frameLength = frameCount
        data.withUnsafeBytes { source in
            let samples = source.bindMemory(to: Int16.self)
            guard let destination = buffer.floatChannelData?[0] else { return }
            for index in 0..<Int(frameCount) {
                let sample = Int16(littleEndian: samples[index])
                destination[index] = Float(sample) / 32_768.0
            }
        }
        return buffer
    }
}

enum PlaybackError: Error, LocalizedError {
    case invalidPCM

    var errorDescription: String? {
        "收到无效的 PCM 音频数据"
    }
}
