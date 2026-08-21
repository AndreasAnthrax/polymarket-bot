import SwiftUI
import DeskData
import DeskModel

/// Central-bank intel from the macro reflex: the two Fed-decision guardians as live probability
/// tiles, the latest item per bank feed, and the review-artifact feed (detected changes).
struct CentralBanksScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let state = store.snapshot.centralBanks.value {
                    header
                    guardiansSection(state)
                    feedsSection(state)
                    artifactsSection(state)
                } else {
                    ContentUnavailableView("No reflex data",
                                           systemImage: "building.columns",
                                           description: Text("Reads the macro reflex at ~/.openclaw/reflexes/macro/pilot (override: POLYDESK_REFLEX_ROOT). It runs hourly at :20."))
                }
            }
            .padding()
        }
    }

    private var header: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text("Central banks").font(.title2.weight(.semibold))
                Text("macro reflex, hourly · cards also post to #central-banks")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            StalenessBadge(store.snapshot.centralBanks.freshness())
        }
    }

    private func guardiansSection(_ state: CentralBankState) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Watched markets (Polymarket guardians)").sectionHeader()
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 170, maximum: 240), spacing: 12)],
                      alignment: .leading, spacing: 12) {
                ForEach(state.guardians) { guardian in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(guardian.displayName).sectionHeader()
                        Text(guardian.probability.map { Fmt.pct($0, digits: 0) } ?? guardian.value)
                            .statValue()
                            .foregroundStyle(gaugeColor(guardian.probability))
                        ProbabilityBar(value: guardian.probability ?? 0)
                        Text("updated \(shortTime(guardian.updated))")
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                    .deskCard()
                }
            }
            Text("A ≥2¢ move on any guardian fires a reflex card — Fed legs roll after each FOMC; WTI rolls monthly. These are sensors, not positions.")
                .font(.caption2).foregroundStyle(.secondary)
        }
    }

    private func feedsSection(_ state: CentralBankState) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Latest per source").sectionHeader()
            ForEach(state.feeds) { feed in
                HStack(spacing: 10) {
                    Image(systemName: "dot.radiowaves.up.forward")
                        .foregroundStyle(theme.accent).font(.caption)
                    Text(feed.displayName).font(.callout.weight(.medium))
                        .frame(width: 150, alignment: .leading)
                    if feed.value.hasPrefix("http"), let url = URL(string: feed.value) {
                        Link(displayValue(feed.value), destination: url)
                            .font(.caption).lineLimit(1)
                    } else {
                        Text(displayValue(feed.value))
                            .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    }
                    Spacer()
                    Text(shortTime(feed.updated)).font(.caption2).foregroundStyle(.secondary)
                }
                .deskCard()
            }
        }
    }

    private func artifactsSection(_ state: CentralBankState) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Detected changes (review artifacts)").sectionHeader()
            if state.artifacts.isEmpty {
                Text("Quiet so far — artifacts appear here the hour a speech, release, or ≥2¢ market move lands.")
                    .font(.caption).foregroundStyle(.secondary)
                    .deskCard()
            }
            ForEach(state.artifacts) { artifact in
                HStack(alignment: .top, spacing: 10) {
                    Image(systemName: artifact.watch.contains("nochange") || artifact.watch.hasSuffix("_mkt")
                          ? "chart.line.uptrend.xyaxis" : "newspaper")
                        .foregroundStyle(theme.warn)
                        .padding(.top, 2)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(artifact.title).font(.callout)
                        HStack(spacing: 8) {
                            Text(artifact.detected.replacingOccurrences(of: "T", with: " "))
                                .font(.caption2).monospaced().foregroundStyle(.secondary)
                            if !artifact.oldValue.isEmpty, artifact.oldValue != artifact.newValue {
                                Text("\(compact(artifact.oldValue)) → \(compact(artifact.newValue))")
                                    .font(.caption2).monospaced()
                                    .foregroundStyle(theme.accent)
                            }
                            if let link = artifact.link, let url = URL(string: link) {
                                Link("open", destination: url).font(.caption2)
                            }
                        }
                    }
                    Spacer()
                }
                .deskCard()
            }
        }
    }

    private func gaugeColor(_ probability: Double?) -> Color {
        guard let probability else { return .primary }
        if probability >= 0.85 { return theme.positive }
        if probability >= 0.45 { return theme.warn }
        return theme.negative
    }

    private func shortTime(_ iso: String) -> String {
        iso.replacingOccurrences(of: "T", with: " ")
    }

    private func displayValue(_ value: String) -> String {
        // Show the tail of URLs (the document name) rather than the whole address.
        if value.hasPrefix("http"), let last = value.split(separator: "/").last {
            return String(last)
        }
        return value
    }

    private func compact(_ value: String) -> String {
        value.count > 18 ? String(value.prefix(15)) + "…" : value
    }
}

/// Thin probability bar for the guardian tiles.
struct ProbabilityBar: View {
    @Environment(\.deskTheme) private var theme
    let value: Double

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(.quaternary)
                Capsule().fill(theme.heroGradient)
                    .frame(width: max(4, geo.size.width * value))
            }
        }
        .frame(height: 6)
    }
}
