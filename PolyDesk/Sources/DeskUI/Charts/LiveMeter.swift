import SwiftUI
import DeskModel

/// Animated radial meter — a 180° arc with a sweeping needle, ported from the gauge card in
/// ESP-DashboardPlus (MIT, © 2024 Aaron Beckmann & contributors,
/// github.com/aaronbeckmann/ESP-DashboardPlus, `extras/dashboard.html`).
///
/// The original is SVG + CSS, so this is a port of the geometry and motion, not the code:
///
///     ESP (SVG/CSS)                          PolyDesk (SwiftUI)
///     pct = (v - min)/(max - min)        →   fraction
///     angle = pct * 180 - 90             →   .rotationEffect(.degrees(fraction * 180 - 90))
///     stroke-dasharray/dashoffset        →   .trim(from: 0, to: fraction)
///     transition 0.5s ease-out           →   .animation(.easeOut(duration: 0.5))
///     filter: drop-shadow(0 0 8px c)     →   .shadow(color: c, radius: 8)
///
/// Motion is the point: PolyDesk already refreshes live (FileWatcher + 60s timer), but every
/// value was static text, so a change was invisible unless you were reading that exact line.
/// The needle sweep makes a refresh legible from across the room.
public struct LiveMeter: View {
    @Environment(\.deskTheme) private var theme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    public struct Threshold: Equatable, Sendable {
        public var value: Double        // in the meter's own units
        public var label: String
        public init(value: Double, label: String) {
            self.value = value
            self.label = label
        }
    }

    let title: String
    let value: Double?
    let range: ClosedRange<Double>
    let display: String
    let caption: String?
    let threshold: Threshold?
    let tint: Color

    public init(title: String,
                value: Double?,
                range: ClosedRange<Double> = 0...1,
                display: String,
                caption: String? = nil,
                threshold: Threshold? = nil,
                tint: Color) {
        self.title = title
        self.value = value
        self.range = range
        self.display = display
        self.caption = caption
        self.threshold = threshold
        self.tint = tint
    }

    private func fraction(_ raw: Double) -> Double {
        let span = range.upperBound - range.lowerBound
        guard span > 0 else { return 0 }
        return min(max((raw - range.lowerBound) / span, 0), 1)
    }

    private var fill: Double { value.map(fraction) ?? 0 }
    private var thresholdFraction: Double? { threshold.map { fraction($0.value) } }
    private var motion: Animation? { reduceMotion ? nil : .easeOut(duration: 0.5) }

    public var body: some View {
        VStack(spacing: 6) {
            Text(title)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
                .textCase(.uppercase)

            ZStack {
                MeterArc()
                    .stroke(.quaternary, style: .init(lineWidth: 12, lineCap: .round))

                MeterArc()
                    .trim(from: 0, to: fill)
                    .stroke(tint, style: .init(lineWidth: 12, lineCap: .round))
                    .shadow(color: tint.opacity(0.55), radius: 8)
                    .animation(motion, value: fill)

                if let mark = thresholdFraction {
                    MeterArc()
                        .trim(from: max(mark - 0.004, 0), to: min(mark + 0.004, 1))
                        .stroke(theme.warn, style: .init(lineWidth: 16, lineCap: .butt))
                        .animation(motion, value: mark)
                }

                if value != nil {
                    Needle(tint: tint)
                        .rotationEffect(.degrees(fill * 180 - 90))
                        .animation(motion, value: fill)
                }
            }
            .frame(height: 66)
            .padding(.horizontal, 8)

            VStack(spacing: 1) {
                Text(display)
                    .font(.system(.title3, design: .rounded).weight(.bold))
                    .monospacedDigit()
                    .foregroundStyle(value == nil ? Color.secondary : tint)
                    .contentTransition(.numericText())
                    .animation(motion, value: display)
                if let caption {
                    Text(caption)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .minimumScaleFactor(0.75)
                }
            }
        }
        .frame(maxWidth: .infinity)
        .deskCard()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(title)
        .accessibilityValue(accessibilityText)
    }

    private var accessibilityText: String {
        guard value != nil else { return "no data" }
        var parts = [display]
        if let threshold { parts.append("threshold \(threshold.label)") }
        if let caption { parts.append(caption) }
        return parts.joined(separator: ", ")
    }
}

/// The ESP arc: `M 20 100 A 80 80 0 0 1 180 100` — a 180° sweep opening upward.
private struct MeterArc: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        let radius = min(rect.width / 2, rect.height) - 8
        let center = CGPoint(x: rect.midX, y: rect.maxY - 4)
        path.addArc(center: center,
                    radius: max(radius, 1),
                    startAngle: .degrees(180),
                    endAngle: .degrees(360),
                    clockwise: false)
        return path
    }
}

/// Needle + hub, matching the ESP `<g>`: a line from the hub plus two stacked circles.
private struct Needle: View {
    let tint: Color

    var body: some View {
        GeometryReader { geo in
            let radius = min(geo.size.width / 2, geo.size.height) - 8
            let center = CGPoint(x: geo.size.width / 2, y: geo.size.height - 4)
            ZStack {
                Path { p in
                    p.move(to: center)
                    p.addLine(to: CGPoint(x: center.x, y: center.y - max(radius - 6, 1)))
                }
                .stroke(tint, style: .init(lineWidth: 2.5, lineCap: .round))

                Circle()
                    .fill(tint)
                    .frame(width: 11, height: 11)
                    .position(center)
                Circle()
                    .fill(Color(nsColor: .windowBackgroundColor))
                    .frame(width: 5, height: 5)
                    .position(center)
            }
        }
    }
}
