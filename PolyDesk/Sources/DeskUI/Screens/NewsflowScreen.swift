import SwiftUI
import DeskData
import DeskModel

/// The `newsflow` REFLEX variant's stream: 14 news watches on a 30-min cadence across three
/// lanes (geopolitics, market-moving, official releases).
///
/// Shows what the variant DETECTED, which is deliberately more than what it posted — the
/// RADAR lane gates suppress most headlines, and a suppressed item is still evidence the
/// watch is alive. Read-only intel: nothing here gates a trade.
struct NewsflowScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    private let statColumns = [GridItem(.adaptive(minimum: 160, maximum: 230), spacing: 12)]

    private let buckets: [(id: String, label: String, icon: String, blurb: String)] = [
        ("geo", "Geopolitics", "globe",
         "BBC · Al Jazeera · Guardian · AP (via Jina) · Reuters (via Google News) · Trump/tariffs"),
        ("market", "Market-moving", "chart.line.uptrend.xyaxis",
         "CNBC · MarketWatch · Yahoo Finance · breaking headlines"),
        ("official", "Official releases", "building.columns",
         "Fed FOMC · Fed press · BLS releases · EIA"),
    ]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header
                if let nf = store.snapshot.radarBridge.value?.newsflow, nf.available {
                    summary(nf)
                    ForEach(buckets, id: \.id) { b in
                        section(b, items: nf.items(in: b.id))
                    }
                    Text("Detected ≠ posted: the RADAR lanes gate on keyword relevance and cap at "
                         + "2–4 cards per cycle, so most of these never reach Discord. They are "
                         + "shown here because a gated headline still proves the watch is alive.")
                        .font(.caption2).foregroundStyle(.secondary)
                } else {
                    ContentUnavailableView(
                        "No newsflow yet", systemImage: "newspaper",
                        description: Text("The variant runs at :08 and :38. Artifacts appear only "
                                          + "when a feed's newest item changes, so a quiet stretch "
                                          + "is normal — check Ops Health for degraded polls."))
                }
            }
            .padding()
        }
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Newsflow").font(.title2.weight(.semibold))
                Text("14 watches · 30-min cadence · read-only intel, not a trade gate")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            StalenessBadge(store.snapshot.radarBridge.freshness())
        }
    }

    private func summary(_ nf: RadarBridgeSnapshot.Newsflow) -> some View {
        LazyVGrid(columns: statColumns, alignment: .leading, spacing: 12) {
            StatTile("Cards", "\(nf.total)", detail: "last 14 days (pruned)", color: theme.accent)
            ForEach(buckets, id: \.id) { b in
                StatTile(b.label, "\(nf.counts[b.id] ?? 0)", detail: "detected",
                         color: (nf.counts[b.id] ?? 0) > 0 ? theme.accent : theme.quiet)
            }
        }
    }

    private func section(_ b: (id: String, label: String, icon: String, blurb: String),
                         items: [RadarBridgeSnapshot.Newsflow.Item]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Label(b.label, systemImage: b.icon).font(.headline)
                Spacer()
                Text("\(items.count)").font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
            Text(b.blurb).font(.caption2).foregroundStyle(.secondary)
            if items.isEmpty {
                Text("quiet — no change detected in this lane")
                    .font(.caption).foregroundStyle(.secondary).padding(.vertical, 2)
            } else {
                ForEach(items.prefix(12)) { item in
                    VStack(alignment: .leading, spacing: 2) {
                        if let link = item.link, let url = URL(string: link) {
                            Link(item.title.isEmpty ? item.watch : item.title, destination: url)
                                .font(.callout)
                        } else {
                            Text(item.title.isEmpty ? item.watch : item.title).font(.callout)
                        }
                        Text("\(item.watch)\(item.detected.map { " · \($0)" } ?? "")")
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .deskCard()
    }
}
