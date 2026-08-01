import Foundation
import AVFAudio

// MARK: - PlaybackEngine

final class PlaybackEngine {
    private let engine = AVAudioEngine()
    private let playerNode = AVAudioPlayerNode()
    private let varispeed = AVAudioUnitVarispeed()
    private let buffer = AudioBuffer()
    private let queue = DispatchQueue(label: "com.readerapp.playback", qos: .userInitiated)
    private var scheduledCount = 0

    private let sampleRate: Double = 24000.0
    private let isMono = true

    var isPlaying: Bool {
        return playerNode.isPlaying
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
        setupAudioGraph()
    }

    // MARK: - Audio Input

    func feed(pcmData: Data, segmentIndex: Int, durationMs: Int) {
        let chunk = AudioBuffer.Chunk(
            pcmData: pcmData,
            sampleRate: Int(sampleRate),
            segmentIndex: segmentIndex,
            durationMs: durationMs
        )
        buffer.enqueue(chunk)
        scheduleNextIfNeeded()
    }

    // MARK: - Playback Control

    func play() {
        if !engine.isRunning {
            try? engine.start()
        }
        if !playerNode.isPlaying {
            playerNode.play()
        }
        scheduleNextIfNeeded()
    }

    func pause() {
        playerNode.pause()
    }

    func stop() {
        playerNode.stop()
        engine.stop()
        buffer.clear()
        scheduledCount = 0
    }

    func setSpeed(_ value: Float) {
        speed = value
    }

    func setVolume(_ value: Float) {
        volume = value
    }

    // MARK: - Private Setup

    private func setupAudioGraph() {
        engine.attach(playerNode)
        engine.attach(varispeed)

        guard let format = AVAudioFormat(
            commonFormat: .pcmFormatInt16,
            sampleRate: sampleRate,
            channels: isMono ? 1 : 2,
            interleaved: false
        ) else {
            return
        }

        engine.connect(playerNode, to: varispeed, format: format)
        engine.connect(varispeed, to: engine.mainMixerNode, format: format)

        engine.prepare()
    }

    // MARK: - Scheduling

    private func scheduleNextIfNeeded() {
        queue.async { [weak self] in
            guard let self = self else { return }
            while self.buffer.hasData, self.scheduledCount < 2 {
                guard let chunk = self.buffer.dequeue() else { break }
                if let pcmBuffer = self.createPCMBuffer(from: chunk.pcmData) {
                    self.playerNode.scheduleBuffer(pcmBuffer, completionHandler: nil)
                    self.scheduledCount += 1
                }
            }
        }
    }

    private func createPCMBuffer(from data: Data) -> AVAudioPCMBuffer? {
        guard let format = AVAudioFormat(
            commonFormat: .pcmFormatInt16,
            sampleRate: sampleRate,
            channels: isMono ? 1 : 2,
            interleaved: false
        ) else {
            return nil
        }
        let frameCount = AVAudioFrameCount(data.count / MemoryLayout<Int16>.stride)
        guard let pcmBuffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frameCount) else {
            return nil
        }
        pcmBuffer.frameLength = frameCount
        data.withUnsafeBytes { src in
            guard let srcPtr = src.baseAddress else { return }
            pcmBuffer.int16ChannelData?.pointee.withMemoryRebound(to: UInt8.self, capacity: data.count) { dst in
                memcpy(dst, srcPtr, data.count)
            }
        }
        return pcmBuffer
    }
}
