import SwiftUI

/// TTS 模型配置覆层（PRD：528×288 居中模态，主窗口内展示，不新建系统设置窗）。
///
/// 结构：标题行（“TTS 模型 · 仅可选择一项” + 关闭）→ 左栏 176px 三单选卡
/// → 右栏模型说明/凭证表单/连接状态 → 底部常驻“关闭后自动保存”。
/// 点击遮罩不关闭；Esc 与关闭按钮等效（一次性保存并关闭）。
struct TTSSettingsView: View {
    @ObservedObject var model: TTSSettingsViewModel
    let onClose: () -> Void

    var body: some View {
        ZStack {
            // 45% 深色遮罩：不响应点击（PRD：点击遮罩不关闭）
            Color.black.opacity(0.45)
                .contentShape(Rectangle())
                .onTapGesture {
                    // 模态遮罩只吞掉点击，不关闭，也不把点击透传给主界面。
                }
            settingsPanel
        }
        .onExitCommand {
            model.close()
            onClose()
        }
    }

    // MARK: - Panel

    private var settingsPanel: some View {
        VStack(spacing: 0) {
            headerRow
            Divider()
                .overlay(ReaderTheme.border.opacity(0.6))
            HStack(spacing: 0) {
                engineCards
                    .frame(width: 176)
                Rectangle()
                    .fill(ReaderTheme.border.opacity(0.55))
                    .frame(width: 1)
                    .padding(.vertical, 12)
                detailPanel
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .padding(12)
            Text("关闭后自动保存")
                .font(.system(size: 9))
                .foregroundStyle(ReaderTheme.muted)
                .padding(.bottom, 8)
        }
        .frame(width: 528, height: 288)
        .background(panelBackground)
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(ReaderTheme.border.opacity(0.9), lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
        .shadow(color: .black.opacity(0.45), radius: 18)
    }

    private var panelBackground: some View {
        ZStack {
            LinearGradient(
                colors: [ReaderTheme.pink.opacity(0.06), ReaderTheme.bg.opacity(0.5)],
                startPoint: .top, endPoint: .bottom
            )
            ReaderTheme.panel.opacity(0.92)
            // 左上 45° 高光斜条
            LinearGradient(
                colors: [Color.white.opacity(0.08), .clear],
                startPoint: .topLeading, endPoint: .init(x: 0.45, y: 0.8)
            )
        }
    }

    // MARK: - Header

    private var headerRow: some View {
        HStack(spacing: 8) {
            Text("TTS 模型")
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(ReaderTheme.text)
            Text("仅可选择一项")
                .font(.system(size: 9))
                .foregroundStyle(ReaderTheme.muted)
            Spacer()
            ThemeButton(
                kind: .ghost,
                title: "关闭",
                customIcon: .close,
                width: 50,
                height: 24,
                iconSize: 11
            ) {
                model.close()
                onClose()
            }
            .help("关闭（自动保存）")
            .accessibilityLabel("关闭 TTS 模型设置")
            .keyboardShortcut(.cancelAction)
        }
        .padding(.horizontal, 14)
        .frame(height: 32)
    }

    // MARK: - Left: three radio cards

    private var engineCards: some View {
        VStack(spacing: 6) {
            ForEach(TTSEngineID.allCases) { id in
                engineCard(id)
            }
        }
    }

    private func engineCard(_ id: TTSEngineID) -> some View {
        let isSelected = model.selectedEngineID == id
        let status = model.displayStatus(for: id)
        let voiceMissing = model.isCloudVoiceMissing(for: id)

        return Button {
            model.select(id)
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    radioDot(selected: isSelected)
                    Text(id.displayName)
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(isSelected ? ReaderTheme.text : ReaderTheme.dim)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                }
                Text(id.modelName)
                    .font(.system(size: 8))
                    .foregroundStyle(ReaderTheme.muted)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                HStack(spacing: 4) {
                    statusDot(status, id: id)
                    Text(statusLabel(status, id: id))
                        .font(.system(size: 8.5))
                        .foregroundStyle(ReaderTheme.muted)
                    if voiceMissing {
                        Text("缺云端音色")
                            .font(.system(size: 8, weight: .semibold))
                            .foregroundStyle(ReaderTheme.pink)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 9)
            .padding(.vertical, 7)
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(isSelected
                        ? LinearGradient(
                            colors: [ReaderTheme.blue.opacity(0.16), ReaderTheme.bg.opacity(0.4)],
                            startPoint: .topLeading, endPoint: .bottomTrailing
                        )
                        : LinearGradient(
                            colors: [Color.white.opacity(0.03), .clear],
                            startPoint: .top, endPoint: .bottom
                        ))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .stroke(selectedStroke(isSelected), lineWidth: isSelected ? 1.4 : 1)
            )
        }
        .buttonStyle(.plain)
    }

    private func selectedStroke(_ selected: Bool) -> some ShapeStyle {
        if selected {
            return AnyShapeStyle(
                LinearGradient(
                    colors: [ReaderTheme.blue, ReaderTheme.cyan],
                    startPoint: .leading, endPoint: .trailing
                )
                .opacity(0.85)
            )
        }
        return AnyShapeStyle(ReaderTheme.border.opacity(0.5))
    }

    private func radioDot(selected: Bool) -> some View {
        ZStack {
            Circle()
                .stroke(
                    selected ? ReaderTheme.cyan : ReaderTheme.muted.opacity(0.7),
                    lineWidth: 1.2
                )
                .frame(width: 11, height: 11)
            if selected {
                Circle()
                    .fill(ReaderTheme.neon)
                    .frame(width: 6, height: 6)
                    .shadow(color: ReaderTheme.cyan.opacity(0.8), radius: 3)
            }
        }
    }

    // MARK: - Right detail panel

    @ViewBuilder
    private var detailPanel: some View {
        switch model.selectedEngineID {
        case .localQwen3: localDetail
        case .aliyun: aliyunDetail
        case .volcengine: volcengineDetail
        }
    }

    private func detailHeader(_ title: String, subtitle: String, tag: String?, tagColor: Color) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 6) {
                Text(title)
                    .font(.system(size: 11, weight: .bold))
                    .foregroundStyle(ReaderTheme.text)
                if let tag {
                    TagBadge(text: tag, color: tagColor)
                }
            }
            Text(subtitle)
                .font(.system(size: 8.5))
                .foregroundStyle(ReaderTheme.muted)
                .lineLimit(2)
        }
    }

    private var localDetail: some View {
        let status = model.localReadyLabel(for: .localQwen3)
        return VStack(alignment: .leading, spacing: 8) {
            detailHeader(
                "本地 Qwen3",
                subtitle: "Qwen3-TTS-12Hz-0.6B-Base · MLX 流式推理，Apple Silicon 本地运行",
                tag: "本地 · 无需 Key",
                tagColor: ReaderTheme.cyan
            )
            infoRow("模型路径", "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16")
            infoRow("参考音色", model.referenceVoiceLabel)
            HStack(spacing: 6) {
                statusDot(.connected, id: .localQwen3)
                Text(status.text)
                    .font(.system(size: 9.5, weight: .semibold))
                    .foregroundStyle(status.isError ? ReaderTheme.pink : ReaderTheme.green)
            }
            Spacer()
            Text("首次启动默认选择本地 Qwen3；完全离线可用。")
                .font(.system(size: 8.5))
                .foregroundStyle(ReaderTheme.muted)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(.leading, 12)
    }

    private var aliyunDetail: some View {
        VStack(alignment: .leading, spacing: 8) {
            detailHeader(
                "阿里云百炼 · Qwen3-TTS-VC-Realtime",
                subtitle: "模型 qwen3-tts-vc-realtime-2026-01-15 · 华北2（北京）端点",
                tag: "需 API Key",
                tagColor: ReaderTheme.orange
            )
            credentialField(
                title: "DashScope API Key",
                text: $model.apiKeyInput,
                shown: $model.showAPIKey,
                placeholder: model.maskedValue(for: .aliyunAPIKey),
                onEdit: { model.apiKeyEdited() }
            )
            credentialField(
                title: "云端克隆音色 ID",
                text: $model.cloudVoiceIDInput,
                shown: $model.showCloudVoiceID,
                placeholder: model.maskedValue(for: .aliyunCloudVoiceID),
                onEdit: { model.cloudVoiceIDEdited() }
            )
            Text("音色须在百炼控制台声音复刻中以 qwen3-tts-vc-realtime-2026-01-15 为 target_model 创建；凭证与音色 ID 仅存 macOS Keychain，重开只显示遮蔽值与末四位。")
                .font(.system(size: 8))
                .foregroundStyle(ReaderTheme.muted)
                .lineLimit(2)
            validationRow(for: .aliyun)
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(.leading, 12)
    }

    private var volcengineDetail: some View {
        VStack(alignment: .leading, spacing: 8) {
            detailHeader(
                "火山引擎 · 豆包语音",
                subtitle: "语音合成大模型 V3 流式接口",
                tag: "需 App ID + Token",
                tagColor: ReaderTheme.orange
            )
            credentialField(
                title: "App ID",
                text: $model.appIDInput,
                shown: nil,
                placeholder: model.maskedValue(for: .volcengineAppID),
                onEdit: { model.appIDEdited() }
            )
            credentialField(
                title: "Access Token",
                text: $model.accessTokenInput,
                shown: $model.showAccessToken,
                placeholder: model.maskedValue(for: .volcengineAccessToken),
                onEdit: { model.tokenEdited() }
            )
            Text("App ID 与 Access Token 仅保存到 macOS Keychain；Access Token 默认遮蔽。")
                .font(.system(size: 8))
                .foregroundStyle(ReaderTheme.muted)
                .lineLimit(2)
            validationRow(for: .volcengine)
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(.leading, 12)
    }

    // MARK: - Shared rows

    private func infoRow(_ title: String, _ value: String) -> some View {
        HStack(spacing: 6) {
            Text(title)
                .font(.system(size: 8.5))
                .foregroundStyle(ReaderTheme.muted)
                .frame(width: 52, alignment: .leading)
            Text(value)
                .font(.system(size: 8.5))
                .foregroundStyle(ReaderTheme.dim)
                .lineLimit(1)
                .truncationMode(.middle)
        }
    }

    private func credentialField(
        title: String,
        text: Binding<String>,
        shown: Binding<Bool>?,
        placeholder: String,
        onEdit: @escaping () -> Void
    ) -> some View {
        HStack(spacing: 6) {
            Text(title)
                .font(.system(size: 8.5))
                .foregroundStyle(ReaderTheme.muted)
                .frame(width: 92, alignment: .leading)
            Group {
                if let shown, shown.wrappedValue {
                    TextField(placeholder, text: text)
                        .textFieldStyle(.plain)
                } else {
                    SecureField(placeholder, text: text)
                        .textFieldStyle(.plain)
                }
            }
            .font(.system(size: 10, design: .monospaced))
            .foregroundStyle(ReaderTheme.text)
            .padding(.horizontal, 6)
            .frame(height: 22)
            .background(ReaderTheme.bg.opacity(0.5))
            .overlay(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .stroke(ReaderTheme.border.opacity(0.8), lineWidth: 1)
            )
            .onChange(of: text.wrappedValue) { _, _ in onEdit() }

            if let shown {
                ThemeButton(
                    kind: .ghost,
                    title: shown.wrappedValue ? "隐藏" : "显示",
                    minWidth: 34,
                    height: 22
                ) {
                    shown.wrappedValue.toggle()
                }
                .help(shown.wrappedValue ? "隐藏凭证" : "显示凭证")
            }
        }
    }

    @ViewBuilder
    private func validationRow(for id: TTSEngineID) -> some View {
        let status = model.displayStatus(for: id)
        HStack(spacing: 8) {
            ThemeButton(
                kind: .glass,
                title: "验证连接",
                height: 24,
                isDisabled: model.isValidating || !model.hasCredentialsConfigured(id)
            ) {
                model.validate()
            }
            .help("仅完成鉴权与最小连接检查，不发送正文、图片、文档或参考录音")
            statusDot(status, id: id)
            Text(statusLabel(status, id: id))
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(statusColor(status))
            if let time = model.validatedAtText(for: id) {
                Text(time)
                    .font(.system(size: 8))
                    .foregroundStyle(ReaderTheme.muted)
                    .monospacedDigit()
            }
        }
        if !model.validationMessage.isEmpty {
            Text(model.validationMessage)
                .font(.system(size: 8.5))
                .foregroundStyle(status == .connected ? ReaderTheme.green : ReaderTheme.pink)
                .lineLimit(2)
        }
    }

    private func statusDot(_ status: TTSConnectionStatus, id: TTSEngineID) -> some View {
        Circle()
            .fill(statusColor(status))
            .frame(width: 6, height: 6)
            .shadow(color: statusColor(status).opacity(0.8), radius: 2.5)
    }

    private func statusLabel(_ status: TTSConnectionStatus, id: TTSEngineID) -> String {
        if id == .localQwen3 {
            return model.localReadyLabel(for: id).text
        }
        if model.isCloudVoiceMissing(for: id) && (status == .connected || status == .unvalidated) {
            return status.label + " · 不可用"
        }
        return status.label
    }

    private func statusColor(_ status: TTSConnectionStatus) -> Color {
        switch status {
        case .connected: return ReaderTheme.green
        case .invalid, .unavailable: return ReaderTheme.pink
        case .validating: return ReaderTheme.cyan
        case .unvalidated: return ReaderTheme.amber
        case .unconfigured: return ReaderTheme.muted
        }
    }
}
