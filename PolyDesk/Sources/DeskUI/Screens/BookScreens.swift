import SwiftUI
import Charts
import DeskData
import DeskModel

// MARK: - Strategy v2

struct StrategyV2Screen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    private var decisions: [StrategyDecision] {
        (store.snapshot.decisions.value ?? [])
            .sorted { ($0.decided_at ?? "") > ($1.decided_at ?? "") }
    }

    private var reasonSummaries: [Derived.DecisionReasonSummary] {
        Derived.decisionReasonSummaries(store.snapshot.decisions.value ?? [])
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 12) {
                    let brief = store.snapshot.strategyBrief.value
                    StatTile("Verdict", brief?.result?.fields["INCONCLUSIVE"] != nil ? "INCONCLUSIVE" : (brief?.result?.trailing.isEmpty == false ? "" : "INCONCLUSIVE"),
                             detail: "gate: |div| >= 0.30, horizon <= 7d - pre-registered, unchanged")
                    StatTile("Bankroll", "$" + (brief?.result?.fields["bankroll"] ?? "500.00"),
                             detail: "0 entries yet - the gate is honest, not broken")
                    StatTile("Decisions", "\(decisions.count)",
                             detail: "\(decisions.filter { $0.decision == "REJECT" }.count) rejected · \(decisions.filter { $0.decision == "WATCH" }.count) watching")
                    let shadows = decisions.filter { $0.outcome != nil }
                    StatTile("Shadows settled", "\(shadows.count)",
                             detail: "graded without capital")
                }
                .fixedSize(horizontal: false, vertical: true)

                diagnosticGrid

                Table(decisions) {
                    TableColumn("Decided") { (row: StrategyDecision) in
                        Text(String((row.decided_at ?? "?").prefix(10))).monospaced().font(.caption)
                    }
                    .width(90)
                    TableColumn("Question") { row in
                        Text(row.question ?? "?").lineLimit(1).help(row.question ?? "")
                    }
                    TableColumn("Decision") { row in
                        VerdictPill(row.decision ?? "?")
                    }
                    .width(80)
                    TableColumn("Reason") { row in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(row.reason_code ?? "").monospaced().font(.caption)
                            Text(reasonText(row.reason_code))
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                        }
                    }
                    .width(150)
                    TableColumn("|div|") { row in
                        Text(row.divergence_live.map { String(format: "%+.3f", $0) } ?? "–")
                            .monospacedDigit().font(.caption)
                    }
                    .width(60)
                    TableColumn("Horizon") { row in
                        Text(row.horizon_days.map { String(format: "%.0fd", $0) } ?? "–")
                            .monospacedDigit().font(.caption)
                    }
                    .width(55)
                    TableColumn("Shadow") { row in
                        shadowResult(row)
                    }
                    .width(70)
                }
                .frame(minHeight: 360)
            }
            .padding()
        }
    }

    private var diagnosticGrid: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 320, maximum: 520), spacing: 12)], spacing: 12) {
            reasonBreakdown
            allowBlockLens
            exitSimulator
        }
    }

    private var reasonBreakdown: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label("Reject / watch reason breakdown", systemImage: "list.clipboard")
                .font(.headline)

            Chart(reasonSummaries.prefix(8)) { summary in
                BarMark(x: .value("Rows", summary.count),
                        y: .value("Reason", summary.reasonCode))
                    .foregroundStyle(reasonColor(summary.reasonCode))
                    .annotation(position: .trailing) {
                        Text("\(summary.count)")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
            }
            .chartXAxisLabel("decision rows")
            .frame(height: 210)

            ForEach(reasonSummaries.prefix(4)) { summary in
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(summary.reasonCode).font(.caption.weight(.semibold)).monospaced()
                        Text(reasonText(summary.reasonCode))
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                    }
                    Spacer()
                    VStack(alignment: .trailing, spacing: 2) {
                        Text(summary.decision).font(.caption2.weight(.bold))
                        Text("avg |div| \(Fmt.pct(summary.averageAbsDivergence, digits: 1))")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
            }
        }
        .deskCard()
    }

    private var allowBlockLens: some View {
        let rows = store.snapshot.decisions.value ?? []
        let categoryBlocks = rows.filter { $0.reason_code == "R_CATEGORY" }
        let categories = Dictionary(grouping: rows.compactMap(\.category), by: { $0 })
            .map { (category: $0.key, count: $0.value.count) }
            .sorted {
                if $0.count == $1.count { return $0.category < $1.category }
                return $0.count > $1.count
            }
        return VStack(alignment: .leading, spacing: 12) {
            Label("Allow / block lens", systemImage: "line.3.horizontal.decrease.circle")
                .font(.headline)

            HStack(spacing: 10) {
                miniMetric("blocked", "\(categoryBlocks.count)", theme.negative)
                miniMetric("categories", "\(categories.count)", theme.accent)
                miniMetric("strict gate", "paper", theme.warn)
            }

            ForEach(categories.prefix(5), id: \.category) { item in
                HStack {
                    Text(item.category)
                        .font(.caption.weight(.semibold))
                    Spacer()
                    Text("\(item.count) rows")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                    if categoryBlocks.contains(where: { $0.category == item.category }) {
                        Text("blocked")
                            .font(.caption2.weight(.bold))
                            .padding(.horizontal, 7)
                            .padding(.vertical, 3)
                            .background(theme.negative.opacity(0.14), in: Capsule())
                            .foregroundStyle(theme.negative)
                    }
                }
            }

            Text("Harrier-style eligibility view: blocklists win first; anything not proven clean stays paper/watch.")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .deskCard()
    }

    private var exitSimulator: some View {
        let exits = Derived.exitSimulations(store.snapshot.decisions.value ?? [])
        return VStack(alignment: .leading, spacing: 12) {
            Label("Paper TP / SL simulator", systemImage: "arrow.triangle.2.circlepath")
                .font(.headline)

            if exits.isEmpty {
                Text("No paper/shadow rows available for exit simulation.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(exits.prefix(6)) { exit in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Circle()
                            .fill(exitColor(exit.colorHint))
                            .frame(width: 8, height: 8)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(exit.question)
                                .font(.caption.weight(.semibold))
                                .lineLimit(1)
                                .help(exit.question)
                            Text(exit.reason)
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text(Fmt.money(exit.returnValue))
                            .font(.caption.weight(.semibold))
                            .monospacedDigit()
                            .foregroundStyle(exitColor(exit.colorHint))
                    }
                }
            }

            Text("Simulation is ledger-only. Live midprice exits remain disabled.")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .deskCard()
    }

    private func miniMetric(_ label: String, _ value: String, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).sectionHeader()
            Text(value)
                .font(.system(.headline, design: .rounded).weight(.semibold))
                .foregroundStyle(color)
                .monospacedDigit()
        }
        .padding(9)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(color.opacity(0.10), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
    }

    @ViewBuilder
    private func shadowResult(_ row: StrategyDecision) -> some View {
        if let outcome = row.outcome, let forecast = row.forecast_prob,
           let market = row.live_market_prob ?? row.ledger_market_prob {
            let observerSideWon = (outcome == 1) == (forecast > market)
            Text(observerSideWon ? "obs ✓" : "obs ✗")
                .font(.caption.weight(.semibold))
                .foregroundStyle(observerSideWon ? theme.positive : theme.negative)
        } else if row.status == "shadow" {
            Text("pending").font(.caption2).foregroundStyle(.secondary)
        } else {
            Text("–").foregroundStyle(.secondary)
        }
    }

    private func reasonText(_ code: String?) -> String {
        switch code {
        case "R_DIVERGENCE": "model/crowd gap is below the watch floor"
        case "W_HORIZON": "interesting, but horizon is outside the entry gate"
        case "R_CATEGORY": "category is blocked by prior toxicity/no-edge evidence"
        case "R_CLOSED": "market was already closed at decision time"
        case "R_LIQUIDITY": "liquidity is below the paper gate"
        case "R_STALE": "input file or market quote is stale"
        default: "unmapped rule - inspect ledger source"
        }
    }

    private func reasonColor(_ code: String?) -> Color {
        switch code {
        case "W_HORIZON": theme.accent
        case "R_CATEGORY", "R_CLOSED": theme.negative
        case "R_DIVERGENCE": theme.warn
        default: theme.quiet
        }
    }

    private func exitColor(_ hint: String) -> Color {
        switch hint {
        case "positive": theme.positive
        case "negative": theme.negative
        case "warn": theme.warn
        case "accent": theme.accent
        default: theme.quiet
        }
    }
}

// MARK: - NO-carry

struct NoCarryScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme
    @State private var aboveFloorOnly = true

    private var rows: [NoCarryPosition] {
        let all = store.snapshot.noCarry.value ?? []
        let filtered = aboveFloorOnly ? all.filter { ($0.liquidity ?? 0) >= 10_000 } : all
        return filtered.sorted { ($0.end_date ?? "9999") < ($1.end_date ?? "9999") }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                if let split = Derived.liquiditySplit(store.snapshot.noCarry.value ?? [], floor: 10_000) {
                    StatTile("≥$10k record", "\(split.wins)/\(split.n)",
                             detail: "resolved NO — zero losses above the floor", color: theme.positive)
                    StatTile("Wilson 95% ↓", Fmt.pct(split.w95lo),
                             detail: "vs \(Fmt.pct(split.implied)) implied")
                    StatTile("Mean return", Fmt.pct(split.meanReturn, digits: 2),
                             detail: "per position, ~25 day holds")
                }
                let open = (store.snapshot.noCarry.value ?? []).filter { $0.status == "open" }
                StatTile("Open", "\(open.count)",
                         detail: "\(open.filter { ($0.liquidity ?? 0) >= 10_000 }.count) above the floor")
            }
            .fixedSize(horizontal: false, vertical: true)

            GroupBox("Cumulative realized return (resolved, in resolution order)") {
                NoCarryCurveChart(points: Derived.noCarryCurve(store.snapshot.noCarry.value ?? []))
                    .frame(height: 160)
                    .padding(4)
            }

            Toggle("Only positions above the $10k liquidity floor", isOn: $aboveFloorOnly)
                .toggleStyle(.checkbox)

            Table(rows) {
                TableColumn("Question") { (row: NoCarryPosition) in
                    Text(row.question ?? "?").lineLimit(1).help(row.question ?? "")
                }
                TableColumn("NO price") { row in
                    Text(row.no_price.map { String(format: "%.3f", $0) } ?? "–").monospacedDigit()
                }
                .width(70)
                TableColumn("Carry") { row in
                    Text(Fmt.pct(row.carry, digits: 1)).monospacedDigit()
                }
                .width(60)
                TableColumn("Liquidity") { row in
                    Text(Fmt.compact(row.liquidity)).monospacedDigit()
                        .foregroundStyle((row.liquidity ?? 0) >= 10_000 ? .primary : .secondary)
                }
                .width(70)
                TableColumn("Ends") { row in
                    Text(String((row.end_date ?? "–").prefix(10))).monospaced().font(.caption)
                }
                .width(90)
                TableColumn("Status") { row in
                    if row.status == "resolved" {
                        Text(row.outcome == "no" ? "WIN" : "LOSS")
                            .font(.caption.weight(.bold))
                            .foregroundStyle(row.outcome == "no" ? theme.positive : theme.negative)
                    } else {
                        Text("open").font(.caption).foregroundStyle(.secondary)
                    }
                }
                .width(60)
            }
        }
        .padding()
    }
}

// MARK: - Explore

struct ExploreScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        let trades = store.snapshot.explore.value ?? []
        let settled = trades.filter { $0.status == "settled" }
        return ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 12) {
                    StatTile("Settled", "\(settled.count)",
                             detail: "World-Cup NO basket went 3/3", color: theme.positive)
                    StatTile("P&L", Fmt.money(store.snapshot.strategyBrief.value?.explorePnl),
                             detail: "tiny stakes — learning, not evidence")
                    StatTile("Open", "\((store.snapshot.strategyBrief.value?.exploreOpen) ?? trades.filter { $0.status == "open" }.count)")
                }
                .fixedSize(horizontal: false, vertical: true)

                ForEach(trades) { trade in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(trade.question ?? "?").font(.callout)
                            Text("\(trade.side ?? "?") @ \(trade.entry_price.map { String(format: "%.4f", $0) } ?? "–") · \(trade.reason_code ?? "")")
                                .font(.caption).foregroundStyle(.secondary).monospacedDigit()
                        }
                        Spacer()
                        if trade.status == "settled" || trade.status == "shadow_settled" {
                            let won = (trade.realized_return ?? 0) >= 0
                            Text(trade.status == "settled" ? (won ? "WIN" : "LOSS") : "shadow")
                                .font(.caption.weight(.bold))
                                .foregroundStyle(won ? theme.positive : theme.negative)
                        } else {
                            Text(trade.status ?? "?").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    .deskCard()
                }
                Text("EXPERIMENTAL ledger — excluded from the core verdict by design.")
                    .font(.caption2).foregroundStyle(.secondary)
            }
            .padding()
        }
    }
}

// MARK: - Arb memorial

struct ArbMemorialScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 8) {
                    Label("Arb book — FROZEN since 2026-06-12", systemImage: "snowflake")
                        .font(.title3.weight(.semibold))
                    Text("$529.85").statValue().foregroundStyle(theme.negative)
                    Text("−$70.15 (−11.7%) · 0 wins, 2 losses — both French-Open non-exhaustive clusters. The full loss is logged as tuition in Lessons.")
                        .font(.callout).foregroundStyle(.secondary)
                }
                .deskCard()

                VStack(alignment: .leading, spacing: 8) {
                    Text("What it bought").sectionHeader()
                    Text("""
                         • Mutex arb proven structurally dead (−4%/$1 after fees) — receipts, not vibes.
                         • The sports/negRisk blacklist\(store.snapshot.arbBlacklistCount.map { " (\($0) entries)" } ?? "") \
                         now blocks the exact class that caused both losses.
                         • The scan keeps running as the collector/summary host — WATCH ONLY.
                         """)
                        .font(.caption).foregroundStyle(.secondary)
                }
                .deskCard()
            }
            .padding()
        }
    }
}
