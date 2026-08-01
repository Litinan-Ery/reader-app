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
                    RoundedRectangle(cornerRadius: radius, style: .continuous)
                        .fill(.ultraThinMaterial)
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
                        .font(.system(size: 11, weight: kind == .neon ? .bold : .medium))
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
        (kind == .icon || title == nil || width != nil) ? 0 : 10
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
        case globe, folder, doc, waveform, speaker, check, alert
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
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
