import SwiftUI
import DeskModel

/// Label + big number tile.
public struct StatTile: View {
    let label: String
    let value: String
    var detail: String?
    var color: Color?

    public init(_ label: String, _ value: String, detail: String? = nil, color: Color? = nil) {
        self.label = label
        self.value = value
        self.detail = detail
        self.color = color
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).sectionHeader()
            Text(value).statValue().foregroundStyle(color ?? .primary)
            if let detail {
                Text(detail).font(.caption).foregroundStyle(.secondary)
            }
        }
        .deskCard()
    }
}

/// Capsule pill colored by verdict string.
public struct VerdictPill: View {
    @Environment(\.deskTheme) private var theme
    let verdict: String

    public init(_ verdict: String) { self.verdict = verdict }

    public var body: some View {
        Text(verdict)
            .font(.caption.weight(.semibold)).monospaced()
            .padding(.horizontal, 8).padding(.vertical, 3)
            .background(theme.color(forVerdict: verdict).opacity(0.18), in: Capsule())
            .foregroundStyle(theme.color(forVerdict: verdict))
    }
}

/// Freshness chip derived from Loaded metadata.
public struct StalenessBadge: View {
    @Environment(\.deskTheme) private var theme
    let freshness: Freshness

    public init(_ freshness: Freshness) { self.freshness = freshness }

    public var body: some View {
        switch freshness {
        case .fresh:
            Label("fresh", systemImage: "checkmark.circle.fill")
                .font(.caption2).foregroundStyle(theme.positive)
        case .stale(let days):
            Label("\(days)d old", systemImage: "clock")
                .font(.caption2).foregroundStyle(theme.warn)
        case .missing:
            Label("missing", systemImage: "questionmark.circle")
                .font(.caption2).foregroundStyle(.secondary)
        case .parseError(let message):
            Label("parse issue", systemImage: "exclamationmark.triangle")
                .font(.caption2).foregroundStyle(theme.negative)
                .help(message)
        }
    }
}

/// The win-streak dots: n filled, winsNeeded hollow.
public struct StreakDots: View {
    @Environment(\.deskTheme) private var theme
    let wins: Int
    let losses: Int
    let needed: Int

    public init(wins: Int, losses: Int = 0, needed: Int) {
        self.wins = wins
        self.losses = losses
        self.needed = needed
    }

    private let columns = [GridItem(.adaptive(minimum: 14, maximum: 14), spacing: 6)]

    public var body: some View {
        LazyVGrid(columns: columns, alignment: .leading, spacing: 6) {
            ForEach(0..<wins, id: \.self) { _ in
                Circle().fill(theme.positive).frame(width: 10, height: 10)
            }
            ForEach(0..<losses, id: \.self) { _ in
                Circle().fill(theme.negative).frame(width: 10, height: 10)
            }
            ForEach(0..<max(needed, 0), id: \.self) { _ in
                Circle().strokeBorder(theme.accent, lineWidth: 1.5).frame(width: 10, height: 10)
            }
        }
    }
}

/// Monospaced raw-file sheet — every parsed card can fall back to its source text.
public struct RawTextSheet: View {
    let title: String
    let text: String
    @Environment(\.dismiss) private var dismiss

    public init(title: String, text: String) {
        self.title = title
        self.text = text
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(title).font(.headline)
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
            .padding()
            Divider()
            ScrollView {
                Text(text)
                    .font(.system(.caption, design: .monospaced))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding()
                    .textSelection(.enabled)
            }
        }
        .frame(minWidth: 560, minHeight: 420)
    }
}

/// Parsed-lite card for INTEL briefs with a "view source" affordance.
public struct MiniBriefCard: View {
    let brief: MiniBrief
    @State private var showRaw = false

    public init(_ brief: MiniBrief) { self.brief = brief }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(brief.title).font(.headline)
                Spacer()
                Button {
                    showRaw = true
                } label: {
                    Image(systemName: "doc.plaintext")
                }
                .buttonStyle(.borderless)
                .help("View source file")
            }
            ForEach(brief.keyValues.prefix(6), id: \.0) { pair in
                HStack(alignment: .firstTextBaseline) {
                    Text(pair.0).font(.caption).foregroundStyle(.secondary)
                        .frame(width: 150, alignment: .leading)
                    Text(pair.1).font(.caption).monospacedDigit()
                }
            }
            ForEach(brief.bullets.prefix(6), id: \.self) { bullet in
                Text("• \(bullet)").font(.caption).lineLimit(2)
            }
        }
        .deskCard()
        .sheet(isPresented: $showRaw) {
            RawTextSheet(title: brief.title, text: brief.rawText)
        }
    }
}
