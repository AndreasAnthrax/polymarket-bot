import SwiftUI
import Charts
import DeskData
import DeskModel

/// Read-only market surface: PMXT-style market rows plus macro quotes and decision overlays.
struct MarketSurfaceScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    private let statColumns = [GridItem(.adaptive(minimum: 180, maximum: 260), spacing: 12)]
    private let surfaceColumns = [GridItem(.adaptive(minimum: 320, maximum: 520), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header

                if let pmxt = store.snapshot.pmxtReadonly.value {
                    summary(pmxt)
                    macroStrip(store.snapshot.worldIntel.value)
                    riskSurface(pmxt)
                    surfaceGrid(pmxt)
                    marketLadder(pmxt.allMarkets)
                    candidateOverlay(store.snapshot.decisionLayer.value?.candidates ?? [])
                    whaleContext(store.snapshot.decisionLayer.value?.candidates ?? [])
                    sourceNotes(pmxt: pmxt, world: store.snapshot.worldIntel.value)
                } else {
                    ContentUnavailableView("No market surface yet",
                                           systemImage: "chart.xyaxis.line",
                                           description: Text("pmxt_readonly_snapshot.json is written by pmxt_readonly_scan.py during the digest run."))
                }
            }
            .padding()
        }
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Market Surface").font(.title2.weight(.semibold))
                Text("read-only PMXT + world-intel chart layer")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            HStack(spacing: 10) {
                StalenessBadge(store.snapshot.worldIntel.freshness())
                StalenessBadge(store.snapshot.pmxtReadonly.freshness())
            }
        }
    }

    private func summary(_ pmxt: PMXTReadOnlySnapshot) -> some View {
        LazyVGrid(columns: statColumns, alignment: .leading, spacing: 12) {
            StatTile("Markets Scanned", "\(pmxt.marketsScanned)", detail: pmxt.generatedAt)
            StatTile("Watched Themes", "\(pmxt.themes.count)", detail: "\(pmxt.allMarkets.count) visible rows", color: theme.accent)
            StatTile("Tail Risk", "\(pmxt.tailRiskMarkets.count)", detail: "YES 5-25c band", color: theme.warn)
            StatTile("Liquid Tails", "\(pmxt.liquidTailRiskMarkets.count)", detail: ">= $100k liquidity", color: theme.positive)
        }
    }

    private func macroStrip(_ world: WorldIntelSnapshot?) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Macro surface", systemImage: "waveform.path.ecg")
                .font(.headline)

            if let world {
                LazyVGrid(columns: statColumns, alignment: .leading, spacing: 10) {
                    ForEach(world.sortedQuotes.prefix(10)) { quote in
                        macroTile(quote)
                    }
                }

                ForEach(world.riskTags.prefix(4), id: \.self) { tag in
                    Label(tag, systemImage: "exclamationmark.triangle")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(theme.warn)
                }
            } else {
                Text("world_intel_snapshot.json is missing or still being written.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .deskCard()
    }

    private func macroTile(_ quote: WorldIntelSnapshot.Quote) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text(quote.label)
                    .font(.caption.weight(.semibold))
                    .lineLimit(1)
                Spacer()
                Text(quote.symbol)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            Text(priceText(quote.price))
                .font(.system(.headline, design: .rounded).weight(.semibold))
                .monospacedDigit()
            Text(changeText(quote.changePct))
                .font(.caption.weight(.medium))
                .foregroundStyle(changeColor(quote.changePct))
        }
        .padding(10)
        .frame(minHeight: 86, alignment: .topLeading)
        .background(changeColor(quote.changePct).opacity(0.10), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
    }

    private func surfaceGrid(_ pmxt: PMXTReadOnlySnapshot) -> some View {
        LazyVGrid(columns: surfaceColumns, alignment: .leading, spacing: 12) {
            themeHeatmap(pmxt.themeSummaries)
            tailRiskBands(pmxt.tailRiskMarkets)
        }
    }

    private func riskSurface(_ pmxt: PMXTReadOnlySnapshot) -> some View {
        let rows = Derived.surfaceRiskRows(pmxt.allMarkets)
        return LazyVGrid(columns: surfaceColumns, alignment: .leading, spacing: 12) {
            depthRiskPanel(rows)
            imbalancePanel(rows)
        }
    }

    private func depthRiskPanel(_ rows: [Derived.SurfaceRiskRow]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Label("Depth / circuit-breaker risk", systemImage: "shield.lefthalf.filled")
                .font(.headline)

            if rows.isEmpty {
                Text("No YES price rows available for depth scoring.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                Chart(rows.prefix(8)) { row in
                    BarMark(x: .value("Depth score", row.depthScore),
                            y: .value("Market", shortQuestion(row.question)))
                        .foregroundStyle(row.tripFlag ? theme.warn : theme.positive)
                }
                .chartXScale(domain: 0...1)
                .chartXAxisLabel("proxy depth score")
                .frame(height: 220)

                ForEach(rows.prefix(5)) { row in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Image(systemName: row.tripFlag ? "exclamationmark.triangle" : "checkmark.circle")
                            .foregroundStyle(row.tripFlag ? theme.warn : theme.positive)
                            .frame(width: 18)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(row.question)
                                .font(.caption.weight(.semibold))
                                .lineLimit(1)
                                .help(row.question)
                            Text("\(row.riskLabel) · liq $\(Fmt.compact(row.liquidity)) · 24h $\(Fmt.compact(row.volume24h))")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .monospacedDigit()
                        }
                        Spacer()
                        Text(Fmt.pct(row.yes, digits: 1))
                            .font(.caption.weight(.bold))
                            .monospacedDigit()
                    }
                }
            }

            Text("Harrier-inspired guardrail: this uses public liquidity/velocity as a proxy until live top-5 book depth is stored.")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .deskCard()
    }

    private func imbalancePanel(_ rows: [Derived.SurfaceRiskRow]) -> some View {
        let plotted = rows
            .sorted { abs($0.imbalanceProxy) > abs($1.imbalanceProxy) }
            .prefix(8)
        return VStack(alignment: .leading, spacing: 12) {
            Label("OBI proxy", systemImage: "chart.line.uptrend.xyaxis")
                .font(.headline)

            if plotted.isEmpty {
                Text("No movement/liquidity rows available for imbalance proxy.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                Chart(Array(plotted)) { row in
                    BarMark(x: .value("Proxy", row.imbalanceProxy),
                            y: .value("Market", shortQuestion(row.question)))
                        .foregroundStyle(row.imbalanceProxy >= 0 ? theme.positive : theme.negative)
                    RuleMark(x: .value("Neutral", 0))
                        .foregroundStyle(.secondary.opacity(0.35))
                }
                .chartXScale(domain: -1...1)
                .chartXAxisLabel("YES pressure < 0 > NO pressure")
                .frame(height: 220)
            }

            Text("This is not live bid/ask imbalance yet. It approximates pressure from 1d move and 24h volume/liquidity.")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .deskCard()
    }

    private func themeHeatmap(_ summaries: [PMXTReadOnlySnapshot.ThemeSummary]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Label("Theme liquidity heatmap", systemImage: "square.grid.3x3")
                .font(.headline)
            let maxLiquidity = summaries.map(\.liquidity).max() ?? 1
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 128, maximum: 170), spacing: 8)], spacing: 8) {
                ForEach(summaries) { summary in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(displayTheme(summary.theme))
                            .font(.caption.weight(.semibold))
                            .lineLimit(1)
                        Text("$\(Fmt.compact(summary.liquidity))")
                            .font(.headline)
                            .monospacedDigit()
                        HStack {
                            Text("\(summary.markets) rows")
                            Spacer()
                            Text("\(summary.tailRisk) tails")
                        }
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                    }
                    .padding(10)
                    .frame(minHeight: 86, alignment: .topLeading)
                    .background(heatColor(summary.liquidity / max(maxLiquidity, 1)).opacity(0.22),
                                in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .overlay(alignment: .bottomLeading) {
                        Rectangle()
                            .fill(heatColor(summary.liquidity / max(maxLiquidity, 1)))
                            .frame(width: max(8, CGFloat(summary.liquidity / max(maxLiquidity, 1)) * 150), height: 3)
                            .clipShape(Capsule())
                            .padding(.horizontal, 10)
                            .padding(.bottom, 7)
                    }
                    .help("\(displayTheme(summary.theme)): \(summary.markets) markets, $\(Fmt.compact(summary.liquidity)) liquidity")
                }
            }
        }
        .deskCard()
    }

    private func tailRiskBands(_ markets: [PMXTReadOnlySnapshot.Market]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Label("Tail-risk price bands", systemImage: "chart.bar.xaxis")
                .font(.headline)
            Chart(priceBands(markets)) { band in
                BarMark(x: .value("YES band", band.label),
                        y: .value("Markets", band.count))
                    .foregroundStyle(theme.warn)
                    .annotation(position: .top) {
                        Text("\(band.count)")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
            }
            .chartYAxisLabel("markets")
            .frame(height: 210)

            Text("Band is based on public YES price. It is context, not a buy signal.")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .deskCard()
    }

    private func marketLadder(_ markets: [PMXTReadOnlySnapshot.Market]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Label("YES / NO ladder", systemImage: "list.bullet.rectangle")
                .font(.headline)

            ForEach(markets.prefix(12)) { market in
                ladderRow(market)
            }
        }
        .deskCard()
    }

    private func ladderRow(_ market: PMXTReadOnlySnapshot.Market) -> some View {
        let yes = max(0, min(1, market.yes ?? 0))
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(market.question)
                    .font(.caption.weight(.semibold))
                    .lineLimit(2)
                Spacer()
                Text(displayTheme(market.theme))
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }

            HStack(spacing: 8) {
                Text("YES \(Fmt.pct(yes, digits: 1))")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(theme.positive)
                    .frame(width: 74, alignment: .leading)

                GeometryReader { proxy in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Color.secondary.opacity(0.14))
                        Capsule()
                            .fill(theme.positive.opacity(0.72))
                            .frame(width: max(4, proxy.size.width * CGFloat(yes)))
                        Capsule()
                            .fill(theme.negative.opacity(0.72))
                            .frame(width: max(4, proxy.size.width * CGFloat(1 - yes)))
                            .frame(maxWidth: .infinity, alignment: .trailing)
                    }
                }
                .frame(height: 8)

                Text("NO \(Fmt.pct(1 - yes, digits: 1))")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(theme.negative)
                    .frame(width: 74, alignment: .trailing)
            }

            HStack {
                Text("liq $\(Fmt.compact(market.liquidity))")
                Text("vol24 $\(Fmt.compact(market.volume24h))")
                if let move = market.oneDayChange {
                    Text("1d \(signedPct(move))").foregroundStyle(changeColor(move * 100))
                }
            }
            .font(.caption2)
            .foregroundStyle(.secondary)
            .monospacedDigit()
        }
        .padding(.vertical, 6)
    }

    private func candidateOverlay(_ candidates: [DecisionLayer.Candidate]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Decision overlay", systemImage: "scope")
                .font(.headline)

            if candidates.isEmpty {
                Text("No daily decision candidates loaded.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(candidates.prefix(6)) { candidate in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Image(systemName: overlayIcon(candidate.read))
                            .foregroundStyle(overlayColor(candidate.read))
                            .frame(width: 18)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(candidate.title)
                                .font(.caption.weight(.semibold))
                                .lineLimit(1)
                            Text(candidate.action)
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                        }
                        Spacer()
                        Text(candidate.read)
                            .font(.caption2.weight(.bold))
                            .padding(.horizontal, 7)
                            .padding(.vertical, 3)
                            .background(overlayColor(candidate.read).opacity(0.14), in: Capsule())
                            .foregroundStyle(overlayColor(candidate.read))
                    }
                }
            }
        }
        .deskCard()
    }

    private func whaleContext(_ candidates: [DecisionLayer.Candidate]) -> some View {
        let whaleRows = candidates.filter { candidate in
            candidate.lane.localizedCaseInsensitiveContains("whale")
            || candidate.lane.localizedCaseInsensitiveContains("copy")
            || candidate.sources.contains { source in
                source.localizedCaseInsensitiveContains("whale")
                || source.localizedCaseInsensitiveContains("smart_money")
                || source.localizedCaseInsensitiveContains("copy")
            }
        }
        return VStack(alignment: .leading, spacing: 10) {
            Label("Whale / copy context", systemImage: "person.2.wave.2")
                .font(.headline)

            if whaleRows.isEmpty {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Image(systemName: "eye.slash")
                        .foregroundStyle(theme.quiet)
                        .frame(width: 18)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("No aligned whale signal loaded")
                            .font(.caption.weight(.semibold))
                        Text("Copy-trade stays context-only until a source appears in the daily decision layer.")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text("ignored")
                        .font(.caption2.weight(.bold))
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .background(theme.quiet.opacity(0.14), in: Capsule())
                        .foregroundStyle(theme.quiet)
                }
            } else {
                ForEach(whaleRows.prefix(5)) { candidate in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Image(systemName: overlayIcon(candidate.read))
                            .foregroundStyle(overlayColor(candidate.read))
                            .frame(width: 18)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(candidate.title)
                                .font(.caption.weight(.semibold))
                                .lineLimit(1)
                            Text(candidate.vetoes.first ?? candidate.action)
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                        Spacer()
                        Text(candidate.read)
                            .font(.caption2.weight(.bold))
                            .padding(.horizontal, 7)
                            .padding(.vertical, 3)
                            .background(overlayColor(candidate.read).opacity(0.14), in: Capsule())
                            .foregroundStyle(overlayColor(candidate.read))
                    }
                }
            }
        }
        .deskCard()
    }

    private func sourceNotes(pmxt: PMXTReadOnlySnapshot, world: WorldIntelSnapshot?) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Source notes").sectionHeader()
            Text(pmxt.sourceNote)
                .font(.caption)
                .foregroundStyle(.secondary)
            if let world {
                Text(world.sourceNote)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .deskCard()
    }

    private struct PriceBand: Identifiable {
        var id: String { label }
        let label: String
        let count: Int
    }

    private func priceBands(_ markets: [PMXTReadOnlySnapshot.Market]) -> [PriceBand] {
        let ranges: [(String, ClosedRange<Double>)] = [
            ("5-10c", 0.05...0.10),
            ("10-15c", 0.10...0.15),
            ("15-20c", 0.15...0.20),
            ("20-25c", 0.20...0.25),
        ]
        return ranges.map { label, range in
            PriceBand(label: label, count: markets.filter { market in
                guard let yes = market.yes else { return false }
                return range.contains(yes)
            }.count)
        }
    }

    private func displayTheme(_ theme: String) -> String {
        theme.replacingOccurrences(of: "_", with: " ")
    }

    private func shortQuestion(_ question: String) -> String {
        if question.count <= 34 { return question }
        return String(question.prefix(31)) + "..."
    }

    private func priceText(_ value: Double?) -> String {
        guard let value else { return "n/a" }
        if value >= 1_000 { return String(format: "%.1f", value) }
        return String(format: "%.2f", value)
    }

    private func changeText(_ value: Double?) -> String {
        guard let value else { return "n/a" }
        return String(format: "%+.2f%%", value)
    }

    private func signedPct(_ value: Double) -> String {
        String(format: "%+.1f%%", value * 100)
    }

    private func changeColor(_ value: Double?) -> Color {
        guard let value else { return theme.quiet }
        if value > 0 { return theme.positive }
        if value < 0 { return theme.negative }
        return theme.quiet
    }

    private func heatColor(_ value: Double) -> Color {
        if value > 0.66 { return theme.positive }
        if value > 0.33 { return theme.accent }
        return theme.warn
    }

    private func overlayIcon(_ read: String) -> String {
        switch read {
        case "paper-test": "checkmark.seal"
        case "watch": "eye"
        case "stale": "clock"
        case "veto": "hand.raised"
        default: "circle.dashed"
        }
    }

    private func overlayColor(_ read: String) -> Color {
        switch read {
        case "paper-test": theme.positive
        case "watch": theme.accent
        case "stale": theme.warn
        case "veto": theme.negative
        default: theme.quiet
        }
    }
}
