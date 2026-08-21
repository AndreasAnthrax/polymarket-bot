import SwiftUI
import DeskModel

/// Semantic palette for the desk — dark "trading terminal" leaning, but derived from system
/// colors so light mode stays legible. Threaded through the environment (PokeSwift pattern).
public struct DeskTheme: Sendable {
    public var positive: Color
    public var negative: Color
    public var warn: Color
    public var quiet: Color
    public var accent: Color
    public var cardFill: Color
    public var heroGradient: LinearGradient

    public static let standard = DeskTheme(
        positive: Color(red: 0.22, green: 0.78, blue: 0.45),
        negative: Color(red: 0.92, green: 0.30, blue: 0.30),
        warn: Color(red: 0.95, green: 0.72, blue: 0.20),
        quiet: Color.secondary,
        accent: Color(red: 0.35, green: 0.62, blue: 0.98),
        cardFill: Color(nsColor: .quaternarySystemFill),
        heroGradient: LinearGradient(colors: [Color(red: 0.35, green: 0.62, blue: 0.98),
                                              Color(red: 0.22, green: 0.78, blue: 0.45)],
                                     startPoint: .leading, endPoint: .trailing)
    )

    public func color(for mood: Mood) -> Color {
        switch mood {
        case .good: positive
        case .watch: warn
        case .alarm: negative
        case .sleeping: quiet
        case .neutral: .primary
        }
    }

    public func color(forVerdict verdict: String) -> Color {
        switch verdict.uppercased() {
        case "EDGE", "STRONG_EDGE": positive
        case "WEAK_EDGE", "INCONCLUSIVE": warn
        case "FALSE_POSITIVE": negative
        default: quiet    // NO_EDGE is the honest default state, not a failure
        }
    }
}

extension EnvironmentValues {
    @Entry public var deskTheme: DeskTheme = .standard
}

// MARK: - Shared modifiers

public struct DeskCard: ViewModifier {
    @Environment(\.deskTheme) private var theme

    public func body(content: Content) -> some View {
        content
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(theme.cardFill, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }
}

extension View {
    public func deskCard() -> some View { modifier(DeskCard()) }

    public func statValue() -> some View {
        font(.system(.title2, design: .rounded).weight(.semibold)).monospacedDigit()
    }

    public func sectionHeader() -> some View {
        font(.caption.weight(.semibold)).foregroundStyle(.secondary).textCase(.uppercase)
    }
}

// MARK: - Formatting helpers shared by screens

public enum Fmt {
    public static func pct(_ value: Double?, digits: Int = 1) -> String {
        guard let value else { return "–" }
        return String(format: "%.\(digits)f%%", value * 100)
    }

    public static func money(_ value: Double?) -> String {
        guard let value else { return "–" }
        return String(format: "$%+.2f", value)
    }

    public static func plainMoney(_ value: Double?) -> String {
        guard let value else { return "–" }
        return String(format: "$%.2f", value)
    }

    public static func compact(_ value: Double?) -> String {
        guard let value else { return "–" }
        if value >= 1_000_000 { return String(format: "%.1fM", value / 1_000_000) }
        if value >= 1_000 { return String(format: "%.0fk", value / 1_000) }
        return String(format: "%.0f", value)
    }
}
