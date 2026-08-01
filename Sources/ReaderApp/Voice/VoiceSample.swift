import AVFAudio
import Foundation

struct VoiceSample: Equatable {
    let path: String
    let fileName: String
    let durationSeconds: Double
    let sampleRate: Double
    let channelCount: Int

    var displaySummary: String {
        let channelLabel = channelCount == 1 ? "单声道" : "\(channelCount) 声道"
        return String(
            format: "%@ · %.1f 秒 · %.1f kHz · %@",
            fileName,
            durationSeconds,
            sampleRate / 1000.0,
            channelLabel
        )
    }
}

enum VoiceSampleError: Error, LocalizedError {
    case unsupportedFormat
    case unreadable(String)
    case invalidDuration(Double)
    case lowSampleRate(Double)
    case invalidChannels(Int)

    var errorDescription: String? {
        switch self {
        case .unsupportedFormat:
            return "请选择 WAV、FLAC、AIFF、M4A、AAC 或 MP3 格式的声音样本"
        case .unreadable(let message):
            return "无法读取声音样本：\(message)"
        case .invalidDuration(let seconds):
            return String(format: "声音样本时长为 %.1f 秒，请选择 3–120 秒的参考片段", seconds)
        case .lowSampleRate(let sampleRate):
            return String(format: "采样率 %.0f Hz 过低，请选择至少 16000 Hz 的音频", sampleRate)
        case .invalidChannels(let channels):
            return "不支持 \(channels) 声道音频，请选择单声道或双声道样本"
        }
    }
}

enum VoiceSampleValidator {
    static let supportedExtensions = [
        "wav", "flac", "aiff", "aif", "m4a", "aac", "mp3",
    ]

    static func validate(url: URL) throws -> VoiceSample {
        guard supportedExtensions.contains(url.pathExtension.lowercased()) else {
            throw VoiceSampleError.unsupportedFormat
        }
        guard FileManager.default.isReadableFile(atPath: url.path) else {
            throw VoiceSampleError.unreadable("文件不存在或没有读取权限")
        }

        let file: AVAudioFile
        do {
            file = try AVAudioFile(forReading: url)
        } catch {
            throw VoiceSampleError.unreadable(error.localizedDescription)
        }

        let sampleRate = file.processingFormat.sampleRate
        let channels = Int(file.processingFormat.channelCount)
        let duration = sampleRate > 0 ? Double(file.length) / sampleRate : 0
        guard duration >= 3, duration <= 120 else {
            throw VoiceSampleError.invalidDuration(duration)
        }
        guard sampleRate >= 16_000 else {
            throw VoiceSampleError.lowSampleRate(sampleRate)
        }
        guard channels == 1 || channels == 2 else {
            throw VoiceSampleError.invalidChannels(channels)
        }

        return VoiceSample(
            path: url.path,
            fileName: url.lastPathComponent,
            durationSeconds: duration,
            sampleRate: sampleRate,
            channelCount: channels
        )
    }
}
