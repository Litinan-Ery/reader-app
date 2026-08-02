import SwiftUI

private struct DashedSeparator: View {
    var body: some View {
        GeometryReader { geometry in
            Path { path in
                path.move(to: CGPoint(x: 0, y: 0.5))
                path.addLine(to: CGPoint(x: geometry.size.width, y: 0.5))
            }
            .stroke(
                ReaderTheme.muted.opacity(0.28),
                style: StrokeStyle(lineWidth: 1, dash: [3, 3])
            )
        }
        .frame(height: 1)
        .allowsHitTesting(false)
    }
}

struct ReaderView: View {
    @ObservedObject var model: DocumentSessionController
    @State private var gearHovered = false
    @State private var urlGroupHovered = false
    @FocusState private var gearFocused: Bool

    private var isEmptyState: Bool { !model.hasContent && !model.isPreparingSource }
    private var isCompleted: Bool {
        model.hasContent && !model.isRunning && !model.isPreparingSource && model.progress >= 1.0
    }
    private var isErrorState: Bool {
        model.status.contains("失败") || model.status.contains("错误")
            || model.status.contains("不可用") || model.status.contains("无法")
    }
    private var progressText: String { String(format: "%.0f%%", model.progress * 100) }

    private var progressLabel: String {
        // P0-B 拖拽中：显示定位预览（不触发生成/写盘）
        if let preview = model.previewProgress {
            return String(format: "%.0f%% · 定位预览", preview * 100)
        }
        if isCompleted {
            if let duration = model.completedDurationText {
                return "100% · 用时 \(duration)"
            }
            return "100%"
        }
        if let remaining = model.remainingTimeText {
            return "\(progressText) · 剩余 \(remaining)"
        }
        return progressText
    }

    private var seekPreviewBubbleText: String? {
        guard let preview = model.previewProgress else { return nil }
        var value = String(format: "%.0f%% · %@", preview * 100, model.seekTargetText)
        if let remaining = model.seekPreviewRemainingTimeText {
            value += " · 预计 \(remaining)"
        }
        return value
    }

    private var segmentLabel: String {
        if !model.hasContent { return "等待开始" }
        if isCompleted { return "共 \(model.preparedSegmentsCount) 节" }
        return model.segmentPosition.isEmpty ? "—" : model.segmentPosition
    }
    private var playDisabled: Bool {
        !model.hasContent || !model.hasVoiceSample || model.isPreparingSource
            || (model.isRunning && !model.isPaused)
    }
    private var retryDisabled: Bool {
        !model.hasContent || !model.hasVoiceSample || model.isRunning || model.isPreparingSource
    }

    var body: some View {
        ZStack {
            ReaderTheme.bg
            // City Pop atmosphere: sunset glow (top-right) + purple mist (bottom-left)
            RadialGradient(
                colors: [ReaderTheme.orange.opacity(0.16), .clear],
                center: .init(x: 0.96, y: -0.05), startRadius: 0, endRadius: 150
            )
            RadialGradient(
                colors: [ReaderTheme.pink.opacity(0.10), .clear],
                center: .init(x: 1.0, y: 0.06), startRadius: 0, endRadius: 190
            )
            RadialGradient(
                colors: [ReaderTheme.purple.opacity(0.10), .clear],
                center: .init(x: -0.04, y: 1.08), startRadius: 0, endRadius: 220
            )

            VStack(spacing: 0) {
                chromeBar
                VStack(spacing: 7) {
                    sourceGroup
                    progressBlock
                    transportRow
                    bottomGrid
                    Spacer(minLength: 0)
                    footerBar
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 9)
            }
            .allowsHitTesting(!model.showTTSSettings)
            .accessibilityHidden(model.showTTSSettings)

            if isErrorState {
                errorToast
            }

            if model.showTTSSettings {
                TTSSettingsView(model: model.settings) {
                    model.showTTSSettings = false
                }
                .zIndex(10)
            }
        }
        .frame(width: 648, height: 351)
        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(ReaderTheme.border.opacity(0.85), lineWidth: 1)
        )
        .overlay(alignment: .top) {
            Rectangle()
                .fill(ReaderTheme.hairline)
                .frame(height: 1.5)
                .padding(.top, 26)
                .allowsHitTesting(false)
        }
        .overlay(NoiseOverlay())
    }

    // MARK: - Chrome

    private var chromeBar: some View {
        HStack(spacing: 6) {
            TrafficLightCluster()
            Text("READER")
                .font(.system(size: 9, weight: .bold))
                .kerning(2.2)
                .foregroundStyle(ReaderTheme.muted)
                .padding(.leading, 8)
            Spacer()
            HStack(spacing: 6) {
                settingsGearButton
                StatusDot()
                Text("本地服务在线")
                    .font(.system(size: 9))
                    .foregroundStyle(ReaderTheme.muted)
            }
        }
        .frame(height: 26)
        .padding(.horizontal, 12)
        .background(ReaderTheme.orange.opacity(0.03))
    }

    // MARK: - TTS 模型设置入口（PRD：顶栏右侧、“本地服务在线”之前）

    private var settingsGearButton: some View {
        Button {
            model.settings.open()
            model.showTTSSettings = true
        } label: {
            ZStack {
                ZStack(alignment: .topTrailing) {
                    ReaderIconView(kind: .gear, size: 12)
                        .foregroundStyle(
                            model.settings.gearWarningVisible
                                ? ReaderTheme.pinkSoft
                                : ((gearHovered || gearFocused) ? ReaderTheme.pinkSoft : ReaderTheme.muted)
                        )
                        .frame(width: 22, height: 22)
                        .shadow(
                            color: (gearHovered || gearFocused)
                                ? ReaderTheme.cyan.opacity(0.65)
                                : .clear,
                            radius: 3
                        )
                    // 警示点：已选云端模型缺凭证 / 缺克隆音色 / 验证失败
                    if model.settings.gearWarningVisible {
                        Circle()
                            .fill(ReaderTheme.pink)
                            .frame(width: 5, height: 5)
                            .shadow(color: ReaderTheme.pink.opacity(0.9), radius: 2.5)
                            .offset(x: 2.5, y: -2.5)
                    }
                }
                .frame(width: 22, height: 22)
            }
            // 保持 12px 齿轮的无框视觉，只扩大透明命中区。
            .frame(width: 28, height: 26)
            .contentShape(Rectangle())
        }
        .buttonStyle(GearPressStyle())
        .focusable()
        .focused($gearFocused)
        .onHover { gearHovered = $0 }
        .help("TTS 模型设置")
        .accessibilityLabel("TTS 模型设置")
    }

    // MARK: - Source group

    private var sourceGroup: some View {
        GlassPanel {
            VStack(spacing: 6) {
                HStack(spacing: 7) {
                    BookmarkBar()
                    ReaderIconView(kind: .doc, size: 10)
                        .foregroundStyle(ReaderTheme.pinkSoft)
                        .frame(width: 17, height: 17)
                        .background(
                            LinearGradient(
                                colors: [ReaderTheme.pink.opacity(0.25), ReaderTheme.orange.opacity(0.25)],
                                startPoint: .topLeading, endPoint: .bottomTrailing
                            ),
                            in: RoundedRectangle(cornerRadius: 5, style: .continuous)
                        )
                    Text(model.hasContent ? model.selectedDocument : "尚未选择内容")
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(model.hasContent ? ReaderTheme.text : ReaderTheme.muted)
                        .lineLimit(1)
                    if isCompleted {
                        TagBadge(text: "完成", systemImage: nil, icon: .check, color: ReaderTheme.green)
                    } else if isErrorState {
                        TagBadge(text: "错误", systemImage: nil, icon: .alert, color: ReaderTheme.pink)
                    } else if !model.hasContent {
                        TagBadge(text: "idle", color: ReaderTheme.muted)
                    } else {
                        TagBadge(text: "chromeTab", color: ReaderTheme.cyan)
                    }
                    Spacer(minLength: 4)
                    Text(segmentLabel)
                        .font(.system(size: 9.5))
                        .foregroundStyle(ReaderTheme.muted)
                        .monospacedDigit()
                }

                HStack(spacing: 7) {
                    // URL group: input + attached submit button
                    HStack(spacing: 0) {
                        ReaderIconView(kind: .globe, size: 11)
                            .foregroundStyle(Color(red: 232/255, green: 169/255, blue: 184/255))
                            .padding(.leading, 9)
                        TextField("粘贴公开网页链接（https://…）", text: $model.webURLText)
                            .textFieldStyle(.plain)
                            .font(.system(size: 10.5))
                            .foregroundStyle(ReaderTheme.text)
                            .padding(.horizontal, 7)
                            .onSubmit { model.loadWebPage() }
                        Rectangle()
                            .fill(ReaderTheme.orange.opacity(0.28))
                            .frame(width: 1)
                            .padding(.vertical, 6)
                        ThemeButton(
                            kind: .sunset,
                            title: "读取网页",
                            systemImage: nil,
                            customIcon: .chevronRight,
                            drawsBorder: false,
                            isDisabled: model.webURLText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                || model.isRunning || model.isPreparingSource
                        ) { model.loadWebPage() }
                    }
                    .frame(height: 30)
                    .background(
                        LinearGradient(
                            colors: [
                                ReaderTheme.pink.opacity(urlGroupHovered ? 0.30 : 0.13),
                                ReaderTheme.orange.opacity(urlGroupHovered ? 0.22 : 0.09),
                            ],
                            startPoint: .top, endPoint: .bottom
                        )
                    )
                    .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .stroke(ReaderTheme.orange.opacity(urlGroupHovered ? 1 : 0.35), lineWidth: 1)
                    )
                    .shadow(
                        color: ReaderTheme.pink.opacity(urlGroupHovered ? 0.28 : 0),
                        radius: urlGroupHovered ? 10 : 0
                    )
                    .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .onHover { urlGroupHovered = $0 }
                    .animation(.easeOut(duration: 0.15), value: urlGroupHovered)

                    ThemeButton(
                        kind: .sunset,
                        title: "选择文档…",
                        systemImage: nil,
                        customIcon: .folder,
                        isDisabled: model.isRunning || model.isPreparingSource
                    ) { model.selectDocument() }
                }

                // 状态反馈：加载中 / 成功 / 失败 / 空闲提示始终可见；
                // P0-B 拖拽中显示“定位到 · 第 X / N 节”
                Text(model.previewProgress != nil
                    ? "定位到 · " + model.seekTargetText
                    : model.status)
                    .font(.system(size: 9))
                    .foregroundStyle(isErrorState ? ReaderTheme.pink : ReaderTheme.muted)
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.top, 1)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
        }
    }

    // MARK: - Progress

    private var progressBlock: some View {
        VStack(spacing: 3) {
            HStack {
                Text("朗读进度")
                    .font(.system(size: 9.5))
                    .foregroundStyle(ReaderTheme.muted)
                Spacer()
                Text(progressLabel)
                    .font(.system(size: 9.5, weight: .semibold))
                    .foregroundStyle(ReaderTheme.dim)
                    .monospacedDigit()
            }
            SunsetSeekBar(
                progress: model.progress,
                preview: model.previewProgress,
                previewLabel: seekPreviewBubbleText,
                canSeek: model.canSeek,
                dimmed: isErrorState,
                onPreview: { model.seekPreview(to: $0) },
                onCommit: { model.commitSeek(to: $0) },
                onStep: { model.seekByStep($0) }
            )
        }
    }

    // MARK: - Transport

    private var transportRow: some View {
        HStack(spacing: 6) {
            // PRD 固定顺序：上一节 → 播放/暂停 → 关闭 → 下一节
            ThemeButton(kind: .icon, title: nil, systemImage: nil, customIcon: .chevronLeft) { model.previousSegment() }
                .help("上一节")
                .accessibilityLabel("上一节")
                .disabled(!model.canNavigateSegments)

            if isErrorState {
                ThemeButton(
                    kind: .neon,
                    title: nil,
                    systemImage: nil,
                    customIcon: .retry,
                    width: 40,
                    height: 40,
                    iconSize: 12
                ) { model.retry() }
                    .help("重试")
                    .accessibilityLabel("重试")
            } else if model.isRunning && !model.isPaused {
                ThemeButton(
                    kind: .neon,
                    title: nil,
                    systemImage: nil,
                    customIcon: .pause,
                    width: 40,
                    height: 40,
                    iconSize: 12
                ) { model.pause() }
                    .help("暂停")
                    .accessibilityLabel("暂停")
            } else {
                ThemeButton(
                    kind: .neon,
                    title: nil,
                    systemImage: nil,
                    customIcon: .play,
                    width: 40,
                    height: 40,
                    iconSize: 12,
                    isDisabled: playDisabled
                ) { model.startOrResume() }
                .help(isCompleted ? "重新播放" : (model.isPaused ? "继续" : "开始"))
                .accessibilityLabel(isCompleted ? "重新播放" : (model.isPaused ? "继续" : "开始"))
            }

            ThemeButton(kind: .icon, title: nil, systemImage: nil, customIcon: .close) { model.closeSession() }
                .help("关闭")
                .accessibilityLabel("关闭当前朗读")
                .disabled(!model.hasContent && !model.isRunning && !model.isPreparingSource)

            ThemeButton(kind: .icon, title: nil, systemImage: nil, customIcon: .chevronRight) { model.nextSegment() }
                .help("下一节")
                .accessibilityLabel("下一节")
                .disabled(!model.canNavigateSegments)

            Rectangle()
                .fill(ReaderTheme.border)
                .frame(width: 1, height: 15)
                .padding(.horizontal, 4)
            if isErrorState {
                ThemeButton(kind: .glass, title: "停止", systemImage: nil, customIcon: .stop) {
                    model.stopReading()
                }
            } else {
                ThemeButton(kind: .glass, title: "重试", systemImage: nil, customIcon: .retry, isDisabled: retryDisabled) {
                    model.retry()
                }
            }
            Spacer()
            ThemeButton(kind: .danger, title: "退出", systemImage: nil, customIcon: .power) { model.quit() }
        }
    }

    // MARK: - Bottom cards

    // MARK: - 云端音色生成（§11.3；入口始终显示，执行时校验阿里云配置）

    private var cloudEnrollRow: some View {
        let state = model.cloudEnrollState
        let isBusy = state == .enrolling
        let disabled = model.isRunning || !model.hasVoiceSample || isBusy
        return HStack(spacing: 6) {
            Text(cloudEnrollLabel(state))
                .font(.system(size: 8))
                .foregroundStyle(cloudEnrollColor(state))
                .lineLimit(1)
                .truncationMode(.tail)
            Spacer(minLength: 2)
            ThemeButton(
                kind: .glass,
                title: isBusy ? "生成中…" : "生成云端音色",
                height: 20,
                fontSize: 8,
                contentPadding: 7,
                isDisabled: disabled
            ) {
                model.generateCloudVoice()
            }
            .help("把当前声音素材转为阿里云百炼云端克隆音色（需已选素材、选中阿里云引擎并配置 API Key）")
        }
        .padding(.top, 4)
        .overlay(alignment: .top) {
            DashedSeparator()
        }
    }

    private func cloudEnrollLabel(_ state: CloudEnrollState) -> String {
        switch state {
        case .idle:
            return model.settings.aliyunCloudVoiceConfigured
                ? "云端音色已配置"
                : "云端音色未生成"
        case .enrolling:
            return "正在生成云端音色…"
        case .done(let voiceID):
            return "云端音色已生成 · \(KeychainCredentialStore.masked(voiceID))"
        case .failed(let message):
            return "生成失败：\(message)"
        }
    }

    private func cloudEnrollColor(_ state: CloudEnrollState) -> Color {
        switch state {
        case .idle: return ReaderTheme.muted
        case .enrolling: return ReaderTheme.cyan
        case .done: return ReaderTheme.green
        case .failed: return ReaderTheme.pink
        }
    }

    private var bottomGrid: some View {
        HStack(spacing: 7) {
            GlassPanel {
                VStack(alignment: .leading, spacing: 4) {
                    Text("声音样本")
                        .font(.system(size: 8, weight: .bold))
                        .kerning(1.6)
                        .foregroundStyle(ReaderTheme.muted)
                    HStack(spacing: 7) {
                        ReaderIconView(kind: .waveform, size: 11)
                            .foregroundStyle(ReaderTheme.pinkSoft)
                            .frame(width: 22, height: 22)
                            .background(
                                LinearGradient(
                                    colors: [ReaderTheme.pink.opacity(0.3), ReaderTheme.orange.opacity(0.3)],
                                    startPoint: .topLeading, endPoint: .bottomTrailing
                                ),
                                in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                            )
                            .shadow(color: ReaderTheme.pink.opacity(0.25), radius: 4)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(model.voiceSampleDisplayName)
                                .font(.system(size: 10, weight: .semibold))
                                .lineLimit(1)
                            Text(model.voiceSampleFileName.isEmpty ? "3–120 秒 · 仅本机" : model.voiceSampleFileName)
                                .font(.system(size: 8))
                                .foregroundStyle(ReaderTheme.muted)
                                .monospacedDigit()
                                .lineLimit(1)
                        }
                        Spacer(minLength: 4)
                        ThemeButton(
                            kind: .glass,
                            title: "更换",
                            height: 24,
                            fontSize: 10,
                            contentPadding: 8,
                            isDisabled: model.isRunning
                        ) {
                            model.selectVoiceSample()
                        }
                    }
                    cloudEnrollRow
                }
                .padding(.horizontal, 9)
                .padding(.vertical, 6)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            GlassPanel {
                VStack(spacing: 5) {
                    Text("语速与音量")
                        .font(.system(size: 8, weight: .bold))
                        .kerning(1.6)
                        .foregroundStyle(ReaderTheme.muted)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    SunsetSlider(
                        icon: .speaker,
                        label: "语速",
                        value: model.speed,
                        range: 0.5...2.0,
                        display: String(format: "%.1f×", model.speed)
                    ) { model.updateSpeed($0) }
                    SunsetSlider(
                        icon: .speaker,
                        label: "音量",
                        value: model.volume,
                        range: 0...1,
                        display: "\(Int(model.volume * 100))%"
                    ) { model.updateVolume($0) }
                }
                .padding(9)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(minHeight: 100, maxHeight: 100)
        .layoutPriority(1)
    }

    // MARK: - Footer

    private var footerBar: some View {
        HStack(spacing: 12) {
            Text("首段音频")
            Text(model.firstAudioMs.map { "\(String(format: "%.2f", Double($0) / 1000))s" } ?? "—")
                .foregroundStyle(ReaderTheme.dim)
            Text("生成速度")
            Text(model.generationSpeed.map { String(format: "%.1f×", $0) } ?? "—")
                .foregroundStyle(ReaderTheme.dim)
            Text("视觉")
            Text("minicpm-v4.6")
                .foregroundStyle(ReaderTheme.dim)
            Spacer()
            if isErrorState {
                EmptyView()
            } else if isCompleted {
                Text("朗读完成 ✓")
                    .foregroundStyle(ReaderTheme.green)
            } else {
                Text("图片将先提示“让我来看看”")
                    .foregroundStyle(ReaderTheme.muted)
            }
        }
        .font(.system(size: 8.5))
        .foregroundStyle(ReaderTheme.muted)
    }

    // MARK: - Error toast

    private var errorToast: some View {
        HStack(spacing: 8) {
            ReaderIconView(kind: .alert, size: 13)
                .foregroundStyle(ReaderTheme.pink)
            Text(model.status)
                .font(.system(size: 10))
                .foregroundStyle(Color(red: 1, green: 211/255, blue: 218/255))
                .lineLimit(2)
                .frame(width: 260, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(
            LinearGradient(
                colors: [ReaderTheme.pink.opacity(0.12), ReaderTheme.panel.opacity(0.6)],
                startPoint: .top, endPoint: .bottom
            ),
            in: RoundedRectangle(cornerRadius: 9, style: .continuous)
        )
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(ReaderTheme.pink.opacity(0.45), lineWidth: 1))
        .shadow(color: .black.opacity(0.4), radius: 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
        .padding(.trailing, 10)
        .padding(.bottom, 9)
        .allowsHitTesting(false)
    }
}

private struct GearPressStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.scaleEffect(configuration.isPressed ? 0.97 : 1)
    }
}
