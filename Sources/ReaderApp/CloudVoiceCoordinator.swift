import Foundation

/// 云端音色生成状态机（TECHNICAL_ARCHITECTURE.md §11.3）
enum CloudEnrollState: Equatable {
    case idle
    case enrolling
    case done(String)      // voice_id（已写入 Keychain）
    case failed(String)    // 用户可读原因
}

struct CloudVoiceEnrollmentOutcome {
    let state: CloudEnrollState
    let statusText: String?
}

/// Runs cloud voice enrollment without owning any SwiftUI state.
final class CloudVoiceCoordinator {
    private let rpcClient: PythonRPCClient

    init(rpcClient: PythonRPCClient) {
        self.rpcClient = rpcClient
    }

    func enroll(voiceSample: VoiceSample) -> CloudVoiceEnrollmentOutcome {
        do {
            let result = try rpcClient.voiceEnroll(
                audioPath: voiceSample.path,
                preferredName: "readerapp"
            )
            if result.isSuccess {
                VoiceProfile.shared.setCloudVoiceID(
                    provider: "aliyun",
                    id: result.voiceID
                )
                return CloudVoiceEnrollmentOutcome(
                    state: .done(result.voiceID),
                    statusText: "云端音色已生成并保存"
                )
            }
            return CloudVoiceEnrollmentOutcome(
                state: .failed(result.message),
                statusText: nil
            )
        } catch {
            return CloudVoiceEnrollmentOutcome(
                state: .failed(error.localizedDescription),
                statusText: nil
            )
        }
    }
}
