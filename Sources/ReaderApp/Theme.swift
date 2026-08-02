import AppKit
import SwiftUI

// MARK: - Tokyo Night + City Pop palette

enum ReaderTheme {
    static let bg = Color(red: 26/255, green: 27/255, blue: 38/255)
    static let panel = Color(red: 36/255, green: 40/255, blue: 59/255)
    static let panel2 = Color(red: 31/255, green: 35/255, blue: 53/255)
    static let border = Color(red: 58/255, green: 52/255, blue: 84/255)
    static let text = Color(red: 215/255, green: 211/255, blue: 239/255)
    static let dim = Color(red: 179/255, green: 174/255, blue: 219/255)
    static let muted = Color(red: 122/255, green: 116/255, blue: 163/255)
    static let pink = Color(red: 247/255, green: 118/255, blue: 142/255)
    static let orange = Color(red: 255/255, green: 158/255, blue: 100/255)
    static let amber = Color(red: 224/255, green: 175/255, blue: 104/255)
    static let cyan = Color(red: 125/255, green: 207/255, blue: 255/255)
    static let blue = Color(red: 122/255, green: 162/255, blue: 247/255)
    static let purple = Color(red: 187/255, green: 154/255, blue: 247/255)
    static let green = Color(red: 158/255, green: 206/255, blue: 106/255)
    static let pinkSoft = Color(red: 255/255, green: 194/255, blue: 206/255)

    static let sunset = LinearGradient(
        colors: [pink, orange, amber],
        startPoint: .leading, endPoint: .trailing
    )
    static let neon = LinearGradient(
        colors: [blue, cyan, Color(red: 179/255, green: 236/255, blue: 1)],
        startPoint: .leading, endPoint: .trailing
    )
    static let neonEdge = Color(red: 190/255, green: 240/255, blue: 1)
    static let sunsetText = LinearGradient(
        colors: [Color(red: 1, green: 217/255, blue: 168/255), pink],
        startPoint: .leading, endPoint: .trailing
    )
    static let hairline = LinearGradient(
        colors: [.clear, pink, orange, amber, .clear],
        startPoint: .leading, endPoint: .trailing
    )
}

// MARK: - Film grain overlay

struct NoiseOverlay: View {
    private static let noiseImage: CGImage? = makeNoise()

    var body: some View {
        ZStack {
            if let image = Self.noiseImage {
                Image(decorative: image, scale: 1)
                    .resizable(resizingMode: .tile)
                    .opacity(0.055)
                    .blendMode(.overlay)
            }
        }
        .allowsHitTesting(false)
    }

    private static func makeNoise() -> CGImage? {
        let size = 140
        guard let ctx = CGContext(
            data: nil, width: size, height: size,
            bitsPerComponent: 8, bytesPerRow: size * 4,
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else { return nil }
        var pixels = [UInt8](repeating: 0, count: size * size * 4)
        for i in stride(from: 0, to: pixels.count, by: 4) {
            let v = UInt8.random(in: 0...255)
            pixels[i] = v
            pixels[i + 1] = v
            pixels[i + 2] = v
            pixels[i + 3] = 255
        }
        ctx.data?.copyMemory(from: &pixels, byteCount: pixels.count)
        return ctx.makeImage()
    }
}

// MARK: - Glass panel

struct GlassPanel<Content: View>: View {
    var radius: CGFloat = 9
    @ViewBuilder var content: Content

    var body: some View {
        content
            .background(
                ZStack {
                    RoundedRectangle(cornerRadius: radius, style: .continuous)
                        .fill(LinearGradient(
                            colors: [ReaderTheme.pink.opacity(0.05), ReaderTheme.bg.opacity(0.35)],
                            startPoint: .top, endPoint: .bottom
                        ))
                    RoundedRectangle(cornerRadius: radius, style: .continuous)
                        .fill(ReaderTheme.panel.opacity(0.55))
                    // 45° highlight
                    RoundedRectangle(cornerRadius: radius, style: .continuous)
                        .fill(LinearGradient(
                            colors: [Color.white.opacity(0.09), .clear],
                            startPoint: .topLeading, endPoint: .init(x: 0.45, y: 0.75)
                        ))
                }
            )
            .overlay(
                RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .stroke(ReaderTheme.border.opacity(0.85), lineWidth: 1)
            )
            .overlay(
                RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .stroke(Color.white.opacity(0.06), lineWidth: 1)
                    .padding(1)
            )
    }
}

// MARK: - Buttons

struct ThemeButton: View {
    enum Kind {
        case neon      // primary action
        case sunset    // equal-weight source actions
        case glass     // secondary
        case ghost     // low frequency
        case danger    // ghost, red on hover
        case icon      // square icon button
    }

    let kind: Kind
    var title: String? = nil
    var systemImage: String? = nil
    var customIcon: ReaderIconView.Kind? = nil
    var minWidth: CGFloat = 0
    var width: CGFloat? = nil
    var height: CGFloat = 30
    var iconSize: CGFloat = 11
    var fontSize: CGFloat = 11
    var contentPadding: CGFloat? = nil
    var drawsBorder: Bool = true
    var isDisabled: Bool = false
    let action: () -> Void

    @State private var hover = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                if let customIcon {
                    ReaderIconView(kind: customIcon, size: iconSize)
                        .foregroundStyle(foreground)
                } else if let systemImage {
                    Image(systemName: systemImage)
                        .font(.system(size: 11, weight: .semibold))
                }
                if let title {
                    Text(title)
                        .font(.system(size: fontSize, weight: kind == .neon ? .bold : .medium))
                }
            }
            .frame(maxWidth: kind == .sunset ? .infinity : nil, maxHeight: .infinity)
            .padding(.horizontal, horizontalPadding)
            .frame(width: resolvedWidth, height: height)
            .background {
                backgroundView
                    .clipShape(RoundedRectangle(cornerRadius: 7, style: .continuous))
            }
            .overlay(
                Group {
                    if drawsBorder {
                        RoundedRectangle(cornerRadius: 7, style: .continuous).stroke(border, lineWidth: 1)
                    }
                }
            )
            .overlay {
                if kind == .neon {
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .stroke(Color.white.opacity(hover ? 0.40 : 0.28), lineWidth: 1)
                        .padding(1)
                }
            }
            .foregroundStyle(foreground)
            .brightness(kind == .neon && hover ? 0.15 : 0)
            .saturation(kind == .neon && hover ? 1.15 : 1)
            .offset(y: kind == .neon && hover ? -1 : 0)
            .shadow(color: glow, radius: kind == .neon ? (hover ? 24 : 16) : (hover ? 10 : 0))
            .shadow(
                color: kind == .neon ? ReaderTheme.neonEdge.opacity(hover ? 0.80 : 0.60) : .clear,
                radius: kind == .neon ? (hover ? 8 : 4) : 0
            )
        }
        .buttonStyle(ThemePressButtonStyle())
        .onHover { hover = isDisabled ? false : $0 }
        .disabled(isDisabled)
        .opacity(isDisabled ? (kind == .neon ? 0.55 : 0.65) : 1)
    }

    private var resolvedWidth: CGFloat? {
        if let width { return width }
        if kind == .icon { return 30 }
        if minWidth > 0 { return minWidth }
        return nil
    }

    private var horizontalPadding: CGFloat {
        if let contentPadding { return contentPadding }
        return (kind == .icon || title == nil || width != nil) ? 0 : 10
    }

    @ViewBuilder
    private var backgroundView: some View {
        switch kind {
        case .neon:
            ReaderTheme.neon
                .overlay(
                    LinearGradient(
                        colors: [Color.white.opacity(hover ? 0.45 : 0.28), .clear],
                        startPoint: .top, endPoint: .bottom
                    )
                )
        case .sunset:
            LinearGradient(
                colors: [
                    ReaderTheme.pink.opacity(hover ? 0.30 : 0.13),
                    ReaderTheme.orange.opacity(hover ? 0.22 : 0.09),
                ],
                startPoint: .top, endPoint: .bottom
            )
        case .glass:
            ReaderTheme.panel.opacity(hover ? 0.85 : 0.35)
        case .ghost, .danger:
            Color.clear
        case .icon:
            ReaderTheme.panel.opacity(hover ? 0.85 : 0.35)
        }
    }

    private var border: Color {
        switch kind {
        case .neon: return ReaderTheme.neonEdge.opacity(0.9)
        case .sunset: return ReaderTheme.orange.opacity(hover ? 1 : 0.35)
        case .glass: return hover ? ReaderTheme.pink.opacity(0.5) : ReaderTheme.border
        case .ghost: return .clear
        case .danger: return hover ? ReaderTheme.pink.opacity(0.4) : .clear
        case .icon: return hover ? ReaderTheme.pink.opacity(0.5) : ReaderTheme.border
        }
    }

    private var foreground: Color {
        switch kind {
        case .neon: return ReaderTheme.bg
        case .sunset: return hover ? ReaderTheme.pinkSoft : Color(red: 243/255, green: 198/255, blue: 207/255)
        case .glass: return hover ? ReaderTheme.pinkSoft : ReaderTheme.dim
        case .ghost: return hover ? ReaderTheme.pinkSoft : ReaderTheme.dim
        case .danger: return hover ? ReaderTheme.pink : ReaderTheme.dim
        case .icon: return hover ? ReaderTheme.pinkSoft : ReaderTheme.dim
        }
    }

    private var glow: Color {
        switch kind {
        case .neon: return ReaderTheme.cyan.opacity(hover ? 0.8 : 0.5)
        case .sunset: return ReaderTheme.pink.opacity(hover ? 0.28 : 0)
        case .glass: return ReaderTheme.pink.opacity(hover ? 0.18 : 0)
        case .ghost, .danger: return .clear
        case .icon: return ReaderTheme.pink.opacity(hover ? 0.18 : 0)
        }
    }
}

private struct ThemePressButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
    }
}

// MARK: - Sunset slider

struct SunsetSlider: View {
    let icon: ReaderIconView.Kind
    let label: String
    let value: Double
    let range: ClosedRange<Double>
    let display: String
    let onChange: (Double) -> Void

    var body: some View {
        HStack(spacing: 6) {
            ReaderIconView(kind: icon, size: 10)
                .foregroundStyle(ReaderTheme.muted)
                .frame(width: 14)
            Text(label)
                .font(.system(size: 9))
                .foregroundStyle(ReaderTheme.muted)
                .frame(width: 34, alignment: .leading)
            SliderGeometry(value: value, range: range) { onChange($0) }
            Text(display)
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(ReaderTheme.dim)
                .frame(width: 32, alignment: .trailing)
                .monospacedDigit()
        }
        .frame(height: 14)
    }
}

private struct SliderGeometry: View {
    let value: Double
    let range: ClosedRange<Double>
    let onChange: (Double) -> Void
    @State private var hover = false

    private var ratio: Double {
        (value - range.lowerBound) / (range.upperBound - range.lowerBound)
    }

    var body: some View {
        GeometryReader { geo in
            let width = geo.size.width
            let x = max(0, min(width, width * ratio))
            ZStack(alignment: .leading) {
                Capsule()
                    .fill(ReaderTheme.orange.opacity(0.14))
                    .frame(height: 2)
                Capsule()
                    .fill(ReaderTheme.sunset)
                    .frame(width: x, height: 2)
                    .shadow(color: ReaderTheme.orange.opacity(0.5), radius: 3)
                Circle()
                    .fill(Color.white)
                    .frame(width: 9, height: 9)
                    .overlay(Circle().stroke(ReaderTheme.orange, lineWidth: 2))
                    .shadow(
                        color: ReaderTheme.orange.opacity(hover ? 0.85 : 0.5),
                        radius: hover ? 6 : 3
                    )
                    .scaleEffect(hover ? 1.2 : 1)
                    .offset(x: x - 4.5, y: -2)
            }
            .contentShape(Rectangle())
            .onHover { hover = $0 }
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { g in
                        let v = range.lowerBound
                            + Double(g.location.x / max(width, 1))
                            * (range.upperBound - range.lowerBound)
                        onChange(min(max(v, range.lowerBound), range.upperBound))
                    }
            )
        }
        .frame(height: 12)
    }
}

// MARK: - Progress bar with tail-light dot

struct SunsetProgressBar: View {
    let progress: Double
    var dimmed: Bool = false

    var body: some View {
        GeometryReader { geo in
            let width = geo.size.width
            let x = max(0, min(width, width * progress))
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 3, style: .continuous)
                    .fill(ReaderTheme.orange.opacity(0.10))
                    .overlay(RoundedRectangle(cornerRadius: 3).stroke(ReaderTheme.orange.opacity(0.14), lineWidth: 1))
                    .frame(height: 3)
                RoundedRectangle(cornerRadius: 3, style: .continuous)
                    .fill(progress >= 1
                        ? LinearGradient(colors: [ReaderTheme.green, ReaderTheme.amber], startPoint: .leading, endPoint: .trailing)
                        : ReaderTheme.sunset)
                    .frame(width: x, height: 3)
                    .shadow(color: ReaderTheme.orange.opacity(0.5), radius: 4)
                    .opacity(dimmed ? 0.55 : 1)
                Circle()
                    .fill(dimmed
                        ? Color(red: 1, green: 179/255, blue: 191/255)
                        : (progress >= 1
                            ? Color(red: 234/255, green: 255/255, blue: 207/255)
                            : Color(red: 1, green: 217/255, blue: 168/255)))
                    .frame(width: 7, height: 7)
                    .shadow(
                        color: (dimmed ? ReaderTheme.pink
                            : (progress >= 1 ? ReaderTheme.green : ReaderTheme.orange)).opacity(0.8),
                        radius: 4
                    )
                    .offset(x: x - 3.5, y: -2)
                    .opacity(progress > 0 ? (dimmed ? 0.55 : 1) : 0)
            }
        }
        .frame(height: 9)
    }
}

// MARK: - Status dot / bookmark / tag

/// 原生鼠标命中面：Reader 主窗口允许拖动背景，SwiftUI 透明层或普通
/// DragGesture 会被窗口拖动仲裁抢走。NSView 显式拒绝移动窗口，并完整
/// 接收 mouseDown → mouseDragged → mouseUp 生命周期。
private struct SeekThumbMouseSurface: NSViewRepresentable {
    let fraction: Double
    let barWidth: CGFloat
    let enabled: Bool
    let onHover: (Bool) -> Void
    let onPreview: (Double) -> Void
    let onCommit: (Double) -> Void

    func makeNSView(context: Context) -> SeekThumbMouseView {
        let view = SeekThumbMouseView()
        view.configure(
            fraction: fraction,
            barWidth: barWidth,
            enabled: enabled,
            onHover: onHover,
            onPreview: onPreview,
            onCommit: onCommit
        )
        return view
    }

    func updateNSView(_ view: SeekThumbMouseView, context: Context) {
        view.configure(
            fraction: fraction,
            barWidth: barWidth,
            enabled: enabled,
            onHover: onHover,
            onPreview: onPreview,
            onCommit: onCommit
        )
    }
}

private final class SeekThumbMouseView: NSView {
    private var currentFraction = 0.0
    private var barWidth: CGFloat = 1
    private var interactionEnabled = false
    private var dragStartFraction = 0.0
    private var dragStartWindowX: CGFloat = 0
    private var isTrackingDrag = false
    private var hoverHandler: (Bool) -> Void = { _ in }
    private var previewHandler: (Double) -> Void = { _ in }
    private var commitHandler: (Double) -> Void = { _ in }
    private var pointerTrackingArea: NSTrackingArea?

    override var mouseDownCanMoveWindow: Bool { false }
    override var acceptsFirstResponder: Bool { true }

    func configure(
        fraction: Double,
        barWidth: CGFloat,
        enabled: Bool,
        onHover: @escaping (Bool) -> Void,
        onPreview: @escaping (Double) -> Void,
        onCommit: @escaping (Double) -> Void
    ) {
        if !isTrackingDrag {
            currentFraction = min(1, max(0, fraction))
        }
        self.barWidth = max(1, barWidth)
        interactionEnabled = enabled
        hoverHandler = onHover
        previewHandler = onPreview
        commitHandler = onCommit
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func hitTest(_ point: NSPoint) -> NSView? {
        guard interactionEnabled else { return nil }
        return containsPointer(point) ? self : nil
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let pointerTrackingArea {
            removeTrackingArea(pointerTrackingArea)
        }
        let area = NSTrackingArea(
            rect: .zero,
            options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        pointerTrackingArea = area
    }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .pointingHand)
    }

    override func mouseEntered(with event: NSEvent) {
        guard interactionEnabled else { return }
        hoverHandler(true)
    }

    override func mouseExited(with event: NSEvent) {
        hoverHandler(false)
    }

    override func mouseDown(with event: NSEvent) {
        guard interactionEnabled else { return }
        window?.makeFirstResponder(self)
        isTrackingDrag = true
        dragStartFraction = currentFraction
        dragStartWindowX = event.locationInWindow.x
        hoverHandler(true)
        onPreview(targetFraction(for: event))
    }

    override func mouseDragged(with event: NSEvent) {
        guard interactionEnabled, isTrackingDrag else { return }
        onPreview(targetFraction(for: event))
    }

    override func mouseUp(with event: NSEvent) {
        guard isTrackingDrag else { return }
        let finalFraction = targetFraction(for: event)
        isTrackingDrag = false
        currentFraction = finalFraction
        let localPoint = convert(event.locationInWindow, from: nil)
        hoverHandler(containsPointer(localPoint))
        onCommit(finalFraction)
    }

    private func targetFraction(for event: NSEvent) -> Double {
        let delta = Double((event.locationInWindow.x - dragStartWindowX) / barWidth)
        return min(1, max(0, dragStartFraction + delta))
    }

    private func containsPointer(_ point: NSPoint) -> Bool {
        guard bounds.width > 0, bounds.height > 0 else { return false }
        let radiusX = bounds.width / 2
        let radiusY = bounds.height / 2
        let dx = (point.x - bounds.midX) / radiusX
        let dy = (point.y - bounds.midY) / radiusY
        return dx * dx + dy * dy <= 1
    }

    private func onPreview(_ fraction: Double) {
        previewHandler(fraction)
    }

    private func onCommit(_ fraction: Double) {
        commitHandler(fraction)
    }
}

/// P0-B 可拖动进度条（PRD 界面规范）：
/// 可见轨道 3px；拖点使用 20×16px 圆形热区，默认 7px，
/// hover/拖动时 11px + 蓝青聚焦环；
/// 拖拽中显示 preview（不触发生成）；方向键按上一句/下一句微调；
/// 内容索引不可用时禁用并降为 55% 透明度。
struct SunsetSeekBar: View {
    let progress: Double
    let preview: Double?
    let previewLabel: String?
    let canSeek: Bool
    var dimmed: Bool = false
    let onPreview: (Double) -> Void
    let onCommit: (Double) -> Void
    let onStep: (Int) -> Void

    @State private var dragging = false
    @State private var hovering = false
    @FocusState private var focused: Bool

    /// 拖点是否可见：有进度 / 拖拽预览 / 悬停 / 键盘聚焦都显示。
    /// 关键：seek 提交后 progress 归 0 且 preview 清空，此时悬停与拖动
    /// 仍应能看到光圈（否则“光圈消失”）。
    private var dotVisible: Bool {
        progress > 0 || preview != nil || dragging || hovering || focused
    }

    var body: some View {
        // 鼠标交互只归圆形拖点所有：必须从拖点按下才建立拖动会话；
        // 3px 轨道只负责渲染，不支持点击跳转。键盘仍由外层接收。
        GeometryReader { geo in
            let width = geo.size.width
            let fraction = min(1.0, max(0.0, preview ?? progress))
            let x = width * fraction
            let dotSize: CGFloat = (dragging || hovering || focused) ? 11 : 7
            // 端点处把 20×16px 热区向轨道内收 4px，确保 0%/100%
            // 的圆点仍可完整命中，同时视觉圆点继续对齐轨道端点。
            let hotspotX = min(max(4, x), max(4, width - 4))

            ZStack(alignment: .leading) {
                // 可见轨道（始终 3px）
                RoundedRectangle(cornerRadius: 3, style: .continuous)
                    .fill(ReaderTheme.orange.opacity(0.10))
                    .overlay(
                        RoundedRectangle(cornerRadius: 3)
                            .stroke(ReaderTheme.orange.opacity(0.14), lineWidth: 1)
                    )
                    .frame(height: 3)
                    .frame(maxHeight: .infinity, alignment: .center)
                // 日落填充（完成态绿金）
                RoundedRectangle(cornerRadius: 3, style: .continuous)
                    .fill(progress >= 1
                        ? LinearGradient(
                            colors: [ReaderTheme.green, ReaderTheme.amber],
                            startPoint: .leading, endPoint: .trailing
                        )
                        : ReaderTheme.sunset)
                    .frame(width: x, height: 3)
                    .shadow(color: ReaderTheme.orange.opacity(0.5), radius: 4)
                    .frame(maxHeight: .infinity, alignment: .center)
                // 发光拖点（车尾灯）只负责渲染；原生 NSView 命中面
                // 在同一位置接收鼠标生命周期并阻止窗口背景拖动。
                ZStack {
                    Circle()
                        .fill(dragging
                            ? Color(red: 1, green: 0.98, blue: 0.9)
                            : (progress >= 1
                                ? Color(red: 234 / 255, green: 255 / 255, blue: 207 / 255)
                                : Color(red: 1, green: 217 / 255, blue: 168 / 255)))
                        .frame(width: dotSize, height: dotSize)
                        .shadow(
                            color: (progress >= 1 ? ReaderTheme.green : ReaderTheme.orange)
                                .opacity(dragging ? 1.0 : 0.8),
                            radius: dragging ? 6 : 4
                        )
                        .overlay(
                            // 蓝青聚焦环（拖拽 / 键盘聚焦 / 悬停）
                            Circle()
                                .stroke(
                                    LinearGradient(
                                        colors: [ReaderTheme.blue, ReaderTheme.cyan],
                                        startPoint: .leading, endPoint: .trailing
                                    ),
                                    lineWidth: 1.4
                                )
                                .frame(width: dotSize + 6, height: dotSize + 6)
                                .opacity((focused || dragging || hovering) ? 1 : 0)
                        )
                        .opacity(dotVisible ? 1 : 0)
                }
                    .frame(width: 20, height: 16)
                    .position(x: hotspotX, y: geo.size.height / 2)
                    .allowsHitTesting(false)

                SeekThumbMouseSurface(
                    fraction: fraction,
                    barWidth: width,
                    enabled: canSeek && !dimmed,
                    onHover: { hovering = $0 },
                    onPreview: { target in
                        dragging = true
                        onPreview(target)
                    },
                    onCommit: { target in
                        // mouse-up 即结束拖动捕获；提交只发生一次。
                        dragging = false
                        onCommit(target)
                    }
                )
                    .frame(width: 20, height: 16)
                    .position(x: hotspotX, y: geo.size.height / 2)
                    .allowsHitTesting(canSeek && !dimmed)
                    .zIndex(3)

                if preview != nil, let previewLabel {
                    VStack(spacing: -2) {
                        Text(previewLabel)
                            .font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(ReaderTheme.text)
                            .monospacedDigit()
                            .lineLimit(1)
                            .padding(.horizontal, 9)
                            .frame(height: 26)
                            .background(
                                ReaderTheme.panel,
                                in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                    .stroke(ReaderTheme.border, lineWidth: 1)
                            )
                            .shadow(color: .black.opacity(0.35), radius: 8, y: 3)
                        Rectangle()
                            .fill(ReaderTheme.panel)
                            .frame(width: 7, height: 7)
                            .rotationEffect(.degrees(45))
                            .overlay(
                                Rectangle()
                                    .stroke(ReaderTheme.border, lineWidth: 0.8)
                                    .rotationEffect(.degrees(45))
                            )
                    }
                    .fixedSize()
                    .position(
                        x: min(max(92, x), max(92, width - 92)),
                        y: -15
                    )
                    .allowsHitTesting(false)
                    .zIndex(2)
                }
            }
        }
        .frame(height: 16)
        .contentShape(Rectangle())     // 键盘聚焦区；鼠标 seek 仍只由圆点接收
        .focusable(canSeek)
        .focusEffectDisabled()
        .focused($focused)
        .onKeyPress(.leftArrow) { onStep(-1); return .handled }
        .onKeyPress(.rightArrow) { onStep(1); return .handled }
        .allowsHitTesting(canSeek && !dimmed)
        .opacity((dimmed || !canSeek) ? 0.55 : 1)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("朗读进度")
        .accessibilityValue("\(Int(min(1, max(0, preview ?? progress)) * 100))%")
        .accessibilityHint(canSeek ? "将鼠标移到圆点后按住拖动，或使用左右方向键按节调整" : "内容索引就绪后可调整")
        .accessibilityAdjustableAction { direction in
            guard canSeek && !dimmed else { return }
            switch direction {
            case .increment:
                onStep(1)
            case .decrement:
                onStep(-1)
            @unknown default:
                break
            }
        }
    }
}

struct StatusDot: View {
    var body: some View {
        Circle()
            .fill(ReaderTheme.cyan)
            .frame(width: 6, height: 6)
            .shadow(color: ReaderTheme.cyan.opacity(0.9), radius: 3)
    }
}

struct TrafficLightCluster: View {
    var body: some View {
        HStack(spacing: 6) {
            trafficLight(color: ReaderTheme.pink, label: "关闭") {
                NSApplication.shared.keyWindow?.close()
            }
            trafficLight(color: ReaderTheme.amber, label: "最小化") {
                NSApplication.shared.keyWindow?.miniaturize(nil)
            }
            trafficLight(color: ReaderTheme.green, label: "缩放") {
                // V9 是固定尺寸窗口，绿灯保留标准窗灯语义与视觉位置。
            }
        }
    }

    private func trafficLight(
        color: Color,
        label: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Circle()
                .fill(color)
                .frame(width: 9, height: 9)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

struct BookmarkBar: View {
    var body: some View {
        RoundedRectangle(cornerRadius: 2)
            .fill(ReaderTheme.sunset)
            .frame(width: 3, height: 16)
            .shadow(color: ReaderTheme.orange.opacity(0.5), radius: 3)
    }
}

struct TagBadge: View {
    let text: String
    var systemImage: String? = nil
    var icon: ReaderIconView.Kind? = nil
    var color: Color = ReaderTheme.cyan

    var body: some View {
        HStack(spacing: 3) {
            if let icon {
                ReaderIconView(kind: icon, size: 8).foregroundStyle(color)
            } else if let systemImage {
                Image(systemName: systemImage).font(.system(size: 8, weight: .bold))
            }
            Text(text)
                .font(.system(size: 8.5, weight: .semibold))
                .kerning(0.4)
        }
        .foregroundStyle(color)
        .padding(.horizontal, 6)
        .padding(.vertical, 1.5)
        .background(color.opacity(0.08))
        .overlay(Capsule().stroke(color.opacity(0.28), lineWidth: 1))
    }
}

// MARK: - Empty hero sun

struct SunsetSun: View {
    var body: some View {
        ZStack {
            Circle()
                .fill(RadialGradient(
                    colors: [Color(red: 1, green: 217/255, blue: 168/255), ReaderTheme.orange, ReaderTheme.pink],
                    center: .init(x: 0.34, y: 0.3), startRadius: 2, endRadius: 34
                ))
                .frame(width: 64, height: 64)
                .shadow(color: ReaderTheme.orange.opacity(0.45), radius: 16)
                .shadow(color: ReaderTheme.pink.opacity(0.25), radius: 40)
            Circle()
                .stroke(ReaderTheme.orange.opacity(0.35), style: StrokeStyle(lineWidth: 1, dash: [4, 5]))
                .frame(width: 84, height: 84)
        }
        .frame(width: 96, height: 96)
    }
}

// MARK: - CSS-style hand-drawn icons (stroke 1.5, foreground-tinted)

struct ReaderIconView: View {
    enum Kind {
        case play, pause, stop, chevronLeft, chevronRight, close, retry, power
        case globe, folder, doc, waveform, speaker, check, alert, gear, eye
    }

    let kind: Kind
    var size: CGFloat = 12
    var line: CGFloat = 1.5

    var body: some View {
        ZStack {
            switch kind {
            case .play:
                Path { p in
                    p.move(to: CGPoint(x: size * 0.28, y: size * 0.12))
                    p.addLine(to: CGPoint(x: size * 0.28, y: size * 0.88))
                    p.addLine(to: CGPoint(x: size * 0.9, y: size * 0.5))
                    p.closeSubpath()
                }
                .fill(.foreground)
            case .pause:
                HStack(spacing: size * 0.22) {
                    RoundedRectangle(cornerRadius: 1)
                        .fill(.foreground)
                        .frame(width: max(2, size * 0.24), height: size * 0.78)
                    RoundedRectangle(cornerRadius: 1)
                        .fill(.foreground)
                        .frame(width: max(2, size * 0.24), height: size * 0.78)
                }
            case .stop:
                RoundedRectangle(cornerRadius: 1)
                    .fill(.foreground)
                    .frame(width: size * 0.62, height: size * 0.62)
            case .chevronLeft:
                Path { p in
                    p.move(to: CGPoint(x: size * 0.62, y: size * 0.15))
                    p.addLine(to: CGPoint(x: size * 0.28, y: size * 0.5))
                    p.addLine(to: CGPoint(x: size * 0.62, y: size * 0.85))
                }
                .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round, lineJoin: .round))
            case .chevronRight:
                Path { p in
                    p.move(to: CGPoint(x: size * 0.38, y: size * 0.15))
                    p.addLine(to: CGPoint(x: size * 0.72, y: size * 0.5))
                    p.addLine(to: CGPoint(x: size * 0.38, y: size * 0.85))
                }
                .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round, lineJoin: .round))
            case .close:
                Path { p in
                    p.move(to: CGPoint(x: size * 0.15, y: size * 0.15))
                    p.addLine(to: CGPoint(x: size * 0.85, y: size * 0.85))
                    p.move(to: CGPoint(x: size * 0.85, y: size * 0.15))
                    p.addLine(to: CGPoint(x: size * 0.15, y: size * 0.85))
                }
                .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round))
            case .retry:
                ZStack {
                    Path { p in
                        p.addArc(
                            center: CGPoint(x: size * 0.5, y: size * 0.52),
                            radius: size * 0.36,
                            startAngle: .degrees(-90),
                            endAngle: .degrees(130),
                            clockwise: false
                        )
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round))
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.62, y: size * 0.1))
                        p.addLine(to: CGPoint(x: size * 0.9, y: size * 0.14))
                        p.addLine(to: CGPoint(x: size * 0.74, y: size * 0.34))
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round, lineJoin: .round))
                }
            case .power:
                ZStack {
                    Path { p in
                        p.addArc(
                            center: CGPoint(x: size * 0.5, y: size * 0.56),
                            radius: size * 0.36,
                            startAngle: .degrees(115),
                            endAngle: .degrees(425),
                            clockwise: false
                        )
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round))
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.5, y: size * 0.06))
                        p.addLine(to: CGPoint(x: size * 0.5, y: size * 0.46))
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round))
                }
            case .globe:
                ZStack {
                    Circle().stroke(.foreground, lineWidth: line)
                    Path { p in
                        p.addEllipse(in: CGRect(x: size * 0.16, y: size * 0.34, width: size * 0.68, height: size * 0.32))
                    }
                    .stroke(.foreground, lineWidth: line)
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.5, y: size * 0.08))
                        p.addLine(to: CGPoint(x: size * 0.5, y: size * 0.92))
                    }
                    .stroke(.foreground, lineWidth: line)
                }
            case .folder:
                ZStack {
                    RoundedRectangle(cornerRadius: 1.5)
                        .stroke(.foreground, lineWidth: line)
                        .frame(width: size * 0.92, height: size * 0.66)
                        .offset(y: size * 0.18)
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.04, y: size * 0.2))
                        p.addLine(to: CGPoint(x: size * 0.04, y: size * 0.06))
                        p.addLine(to: CGPoint(x: size * 0.44, y: size * 0.06))
                        p.addLine(to: CGPoint(x: size * 0.56, y: size * 0.2))
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineJoin: .round))
                }
            case .doc:
                ZStack {
                    RoundedRectangle(cornerRadius: 1.5)
                        .stroke(.foreground, lineWidth: line)
                        .frame(width: size * 0.72, height: size * 0.92)
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.72, y: size * 0.06))
                        p.addLine(to: CGPoint(x: size * 0.72, y: size * 0.32))
                        p.addLine(to: CGPoint(x: size * 0.46, y: size * 0.32))
                        p.addLine(to: CGPoint(x: size * 0.46, y: size * 0.06))
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineJoin: .round))
                }
            case .waveform:
                HStack(spacing: size * 0.14) {
                    RoundedRectangle(cornerRadius: 1).fill(.foreground).frame(width: max(2, size * 0.2), height: size * 0.5)
                    RoundedRectangle(cornerRadius: 1).fill(.foreground).frame(width: max(2, size * 0.2), height: size * 0.92)
                    RoundedRectangle(cornerRadius: 1).fill(.foreground).frame(width: max(2, size * 0.2), height: size * 0.5)
                }
            case .speaker:
                ZStack {
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.06, y: size * 0.3))
                        p.addLine(to: CGPoint(x: size * 0.06, y: size * 0.7))
                        p.addLine(to: CGPoint(x: size * 0.34, y: size * 0.7))
                        p.addLine(to: CGPoint(x: size * 0.6, y: size * 0.92))
                        p.addLine(to: CGPoint(x: size * 0.6, y: size * 0.08))
                        p.addLine(to: CGPoint(x: size * 0.34, y: size * 0.3))
                        p.closeSubpath()
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineJoin: .round))
                    Path { p in
                        p.addArc(center: CGPoint(x: size * 0.72, y: size * 0.5), radius: size * 0.22, startAngle: .degrees(-50), endAngle: .degrees(50), clockwise: false)
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round))
                }
            case .check:
                Path { p in
                    p.move(to: CGPoint(x: size * 0.08, y: size * 0.55))
                    p.addLine(to: CGPoint(x: size * 0.38, y: size * 0.85))
                    p.addLine(to: CGPoint(x: size * 0.92, y: size * 0.15))
                }
                .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round, lineJoin: .round))
            case .alert:
                ZStack {
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.5, y: size * 0.06))
                        p.addLine(to: CGPoint(x: size * 0.92, y: size * 0.92))
                        p.addLine(to: CGPoint(x: size * 0.08, y: size * 0.92))
                        p.closeSubpath()
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineJoin: .round))
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.5, y: size * 0.36))
                        p.addLine(to: CGPoint(x: size * 0.5, y: size * 0.62))
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round))
                    Circle()
                        .fill(.foreground)
                        .frame(width: max(1.5, line), height: max(1.5, line))
                        .offset(y: size * 0.3)
                }
            case .gear:
                ZStack {
                    Circle()
                        .stroke(.foreground, lineWidth: line)
                        .frame(width: size * 0.58, height: size * 0.58)
                    Circle()
                        .fill(.foreground)
                        .frame(width: size * 0.16, height: size * 0.16)
                    ForEach(0..<8, id: \.self) { i in
                        Rectangle()
                            .fill(.foreground)
                            .frame(width: max(1.4, size * 0.11), height: size * 0.2)
                            .offset(y: -size * 0.36)
                            .rotationEffect(.degrees(Double(i) * 45))
                    }
                }
            case .eye:
                ZStack {
                    Path { p in
                        p.move(to: CGPoint(x: size * 0.04, y: size * 0.5))
                        p.addQuadCurve(
                            to: CGPoint(x: size * 0.96, y: size * 0.5),
                            control: CGPoint(x: size * 0.5, y: size * 0.88)
                        )
                        p.addQuadCurve(
                            to: CGPoint(x: size * 0.04, y: size * 0.5),
                            control: CGPoint(x: size * 0.5, y: size * 0.12)
                        )
                    }
                    .stroke(.foreground, style: StrokeStyle(lineWidth: line, lineCap: .round))
                    Circle()
                        .fill(.foreground)
                        .frame(width: size * 0.24, height: size * 0.24)
                }
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
