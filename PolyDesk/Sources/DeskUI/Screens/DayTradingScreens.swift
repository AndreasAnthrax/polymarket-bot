import SwiftUI
import Charts
import DeskData
import DeskModel

// MARK: - Day Desk

/// Forward paper-trading state for the equity/ETF books, plus the editable paper cash.
struct DayDeskScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme
    @State private var dailyAmount = ""
    @State private var isSaving = false
    @State private var saveMessage: String?

    private let statColumns = [GridItem(.adaptive(minimum: 170, maximum: 240), spacing: 12)]
    private let cardColumns = [GridItem(.adaptive(minimum: 320, maximum: 480), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header
                if let day = store.snapshot.dayTrading.value {
                    summary(day)
                    macroGate(day)
                    capitalPlan(day)
                    ForEach(day.laneGroups) { group in
                        laneGroup(group, books: day.books(in: group.id))
                    }
                    if !day.openBooks.isEmpty { openPositions(day) }
                    scanContext
                    if let note = day.sourceNote {
                        Text(note).font(.caption2).foregroundStyle(.secondary)
                    }
                } else {
                    ContentUnavailableView(
                        "No day-trading session yet",
                        systemImage: "chart.line.uptrend.xyaxis",
                        description: Text("Run `day_trade_lab.py run` after the close to replay "
                                          + "the session into day_trade_summary.json."))
                }
            }
            .padding()
        }
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Day Desk").font(.title2.weight(.semibold))
                Text("paper equity/ETF books — no broker, no orders")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if let st = store.snapshot.dayTrading.value?.sessionTotals, st.trades > 0 {
                Text("stops:targets \(st.stopToTarget)")
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
            if let session = store.snapshot.dayTrading.value?.session {
                Text("session \(session)").font(.caption).foregroundStyle(.secondary)
            }
            StalenessBadge(store.snapshot.dayTrading.freshness())
        }
    }

    private func summary(_ day: DayTradingSnapshot) -> some View {
        LazyVGrid(columns: statColumns, alignment: .leading, spacing: 12) {
            StatTile("Paper Cash", Fmt.plainMoney(day.capitalPlan?.dailyAmount),
                     detail: day.capitalPlan?.allocationMode ?? "manual plan", color: theme.accent)
            StatTile("Books", "\(day.totals.books)",
                     detail: "\(day.totals.edgeBooks) at EDGE",
                     color: day.totals.edgeBooks > 0 ? theme.positive : theme.quiet)
            if let st = day.sessionTotals {
                StatTile("Today", Fmt.money(st.realizedPnl),
                         detail: "\(st.trades) trades · session \(st.session ?? "–")",
                         color: st.realizedPnl >= 0 ? theme.positive : theme.negative)
            }
            StatTile("Trades", "\(day.totals.trades)", detail: "all sessions", color: theme.accent)
            StatTile("Realized P&L", Fmt.money(day.totals.realizedPnl), detail: "after costs",
                     color: day.totals.realizedPnl >= 0 ? theme.positive : theme.negative)
            StatTile("Open", "\(day.totalOpenPositions)",
                     detail: "swing only — intraday is flat", color: theme.warn)
        }
    }

    private func macroGate(_ day: DayTradingSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Label("Macro Gate", systemImage: "building.columns")
                    .font(.headline)
                Spacer()
                if day.gate?.isPending == true, let raw = day.gate?.rawBias {
                    Text("pending \(raw.replacingOccurrences(of: "_", with: "-"))")
                        .font(.caption2.weight(.semibold))
                        .padding(.horizontal, 7).padding(.vertical, 3)
                        .background(theme.warn.opacity(0.18), in: Capsule())
                }
                Text(day.gate?.summary ?? "–")
                    .font(.caption.weight(.bold))
                    .foregroundStyle((day.gate?.allow ?? false) ? theme.positive : theme.quiet)
            }
            Text("The swing book only trades when the central-bank and world-intel lanes agree "
                 + "on a regime. This is where the bot's existing intel reaches equities.")
                .font(.caption2).foregroundStyle(.secondary)

            if let gate = day.gate {
                HStack(spacing: 18) {
                    metric("VIX", gate.vix.map { String(format: "%.1f", $0) } ?? "–")
                    metric("Risk tags", "\(gate.riskTags.count)")
                    metric("Guardians", "\(gate.guardians.count)")
                    if !gate.newsPressure.isEmpty {
                        metric("News 24h", "\(gate.newsPressure["total"] ?? 0)")
                    }
                }
                if !gate.newsPressure.isEmpty {
                    Text("newsflow reflex: \(gate.newsPressure["geo"] ?? 0) geo · "
                         + "\(gate.newsPressure["mkt"] ?? 0) market · "
                         + "\(gate.newsPressure["official"] ?? 0) official — context only, "
                         + "not a gate input")
                        .font(.caption2).foregroundStyle(.secondary)
                }
                ForEach(gate.reasons, id: \.self) { reason in
                    Label(reason, systemImage: "arrow.turn.down.right")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if !gate.riskTags.isEmpty {
                    ForEach(gate.riskTags, id: \.self) { tag in
                        Text(tag).font(.caption2)
                            .padding(.horizontal, 7).padding(.vertical, 3)
                            .background(theme.warn.opacity(0.16), in: Capsule())
                    }
                }
                if !gate.guardians.isEmpty {
                    Chart(gate.guardians.sorted(by: { $0.key < $1.key }), id: \.key) { item in
                        BarMark(x: .value("Price", item.value),
                                y: .value("Guardian", item.key))
                        .foregroundStyle(theme.accent)
                    }
                    .chartXScale(domain: 0...1)
                    .frame(height: max(90, CGFloat(gate.guardians.count) * 26))
                }
            }
        }
        .deskCard()
    }

    private func capitalPlan(_ day: DayTradingSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Label("Paper Cash", systemImage: "dollarsign.arrow.circlepath").font(.headline)
                Spacer()
                Text(day.capitalPlan?.updatedAt ?? "not saved")
                    .font(.caption2).foregroundStyle(.secondary)
            }
            HStack(spacing: 10) {
                TextField("2000", text: $dailyAmount)
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 150)
                    .monospacedDigit()
                    .onAppear {
                        if dailyAmount.isEmpty, let amount = day.capitalPlan?.dailyAmount, amount > 0 {
                            dailyAmount = String(format: "%.0f", amount)
                        }
                    }
                Button {
                    saveCapital()
                } label: {
                    Label(isSaving ? "Running" : "Save & Run",
                          systemImage: isSaving ? "hourglass" : "play.fill")
                }
                .disabled(isSaving || parseAmount(dailyAmount) <= 0)
                Text("split across lane groups, then evenly within each")
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
            }
            if let saveMessage {
                Text(saveMessage).font(.caption)
                    .foregroundStyle(saveMessage.hasPrefix("Saved") ? theme.positive : theme.negative)
            }
        }
        .deskCard()
    }

    private func laneGroup(_ group: DayTradingSnapshot.LaneGroup,
                           books: [DayTradingSnapshot.Book]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text(group.label).font(.headline)
                Spacer()
                Text("\(Fmt.pct(group.allocationPct, digits: 0)) of cash · \(group.trades) trades")
                    .font(.caption2).foregroundStyle(.secondary)
                Text(Fmt.money(group.realizedPnl))
                    .font(.caption.weight(.semibold)).monospacedDigit()
                    .foregroundStyle(group.realizedPnl >= 0 ? theme.positive : theme.negative)
            }
            if let d = group.description {
                Text(d).font(.caption2).foregroundStyle(.secondary)
            }
            LazyVGrid(columns: cardColumns, alignment: .leading, spacing: 12) {
                ForEach(books) { book in bookCard(book) }
            }
        }
    }

    private func bookCard(_ book: DayTradingSnapshot.Book) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text(book.label).font(.subheadline.weight(.semibold))
                Spacer()
                VerdictPill(book.verdict)
            }
            HStack(spacing: 6) {
                if let tf = book.timeframe { tag(tf, theme.quiet) }
                if book.isForwardOnly { tag("forward-only", theme.warn) }
                if book.retuned { tag("retuned — new family", theme.negative) }
            }
            let m = book.metrics
            HStack(spacing: 16) {
                metric("Trades", "\(m.n)")
                metric("Win", Fmt.pct(m.winRate))
                metric("Breakeven", Fmt.pct(m.breakevenWinRate))
                metric("P&L", Fmt.money(m.realizedPnl))
            }
            HStack(spacing: 16) {
                metric("Expectancy", Fmt.money(m.expectancy))
                metric("Profit factor", m.profitFactor.map { String(format: "%.2f", $0) } ?? "–")
                metric("Max DD", Fmt.plainMoney(m.maxDrawdown))
                metric("Costs", Fmt.plainMoney(m.costs))
            }
            costDragRow(book)
            verdictBar(book)
            if let note = book.note, !note.isEmpty {
                Text(note).font(.caption2).foregroundStyle(.secondary).lineLimit(2)
            }
        }
        .deskCard()
    }

    /// Cost drag: what share of one risk unit goes straight to fees. It is set by the stop
    /// WIDTH, not by position size, so a book above the bar cannot be traded out of it.
    @ViewBuilder
    private func costDragRow(_ book: DayTradingSnapshot.Book) -> some View {
        if let drag = book.metrics.costDrag {
            HStack(spacing: 8) {
                Text("cost drag \(Fmt.pct(drag, digits: 0)) of 1R")
                    .font(.caption2).monospacedDigit()
                if let w = book.metrics.stopWidthPct {
                    Text("· stop \(Fmt.pct(w, digits: 3))")
                        .font(.caption2).foregroundStyle(.secondary).monospacedDigit()
                }
                if book.costBlocked {
                    Text("EDGE BLOCKED").font(.caption2.weight(.bold))
                        .padding(.horizontal, 6).padding(.vertical, 2)
                        .background(theme.negative.opacity(0.18), in: Capsule())
                }
                Spacer()
            }
            .foregroundStyle(book.costBlocked ? theme.negative : .secondary)
        }
    }

    /// The whole verdict in one line: the multiplicity-deflated Wilson floor against the
    /// win rate this book needs just to break even at its own payoff ratio.
    @ViewBuilder
    private func verdictBar(_ book: DayTradingSnapshot.Book) -> some View {
        if let wl = book.wilsonDeflated, let bar = book.bar {
            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Text("Wilson↓ \(Fmt.pct(wl)) vs breakeven \(Fmt.pct(bar))")
                        .font(.caption2).monospacedDigit()
                    Spacer()
                    if let n = book.trialsN {
                        Text("N=\(n)").font(.caption2).foregroundStyle(.secondary)
                    }
                }
                ProgressView(value: min(max(wl / max(bar, 0.0001), 0), 1.5), total: 1.5)
                    .tint(wl > bar ? theme.positive : theme.negative)
            }
        }
    }

    private func openPositions(_ day: DayTradingSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Open positions", systemImage: "tray.full").font(.headline)
            ForEach(day.openBooks) { book in
                ForEach(book.openPositions) { pos in
                    HStack(spacing: 12) {
                        Text(pos.side).font(.caption.weight(.bold))
                            .foregroundStyle(pos.side == "LONG" ? theme.positive : theme.negative)
                            .frame(width: 52, alignment: .leading)
                        Text(pos.symbol).font(.caption.weight(.semibold)).frame(width: 52, alignment: .leading)
                        Text("@ \(String(format: "%.2f", pos.entryPrice))")
                            .font(.caption).monospacedDigit()
                        Text("qty \(String(format: "%.4f", pos.qty))")
                            .font(.caption2).foregroundStyle(.secondary).monospacedDigit()
                        Spacer()
                        Text(book.label).font(.caption2).foregroundStyle(.secondary)
                    }
                }
            }
        }
        .deskCard()
    }

    /// What the scans already knew. Read-only by design: these feeds are not wired into the
    /// macro gate, because a single-name 8-K says nothing testable about a broad-ETF book.
    @ViewBuilder
    private var scanContext: some View {
        if let rb = store.snapshot.radarBridge.value {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .firstTextBaseline) {
                    Label("Scan context", systemImage: "antenna.radiowaves.left.and.right")
                        .font(.headline)
                    Spacer()
                    Text("context only — not a gate input")
                        .font(.caption2).foregroundStyle(.secondary)
                }
                if let sec = rb.sec, !sec.recent.isEmpty {
                    Text("SEC 8-K — \(sec.total) banked").sectionHeader()
                    ForEach(sec.recent.prefix(4)) { f in
                        HStack(spacing: 10) {
                            Text(f.ticker.map { "$\($0)" } ?? "–")
                                .font(.caption.weight(.semibold)).frame(width: 62, alignment: .leading)
                            Text(f.filedDate ?? "").font(.caption2).foregroundStyle(.secondary)
                            Text(f.items.first ?? "\(f.items.count) item(s)")
                                .font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                            Spacer()
                        }
                    }
                }
                if let pulse = rb.trendPulse, !pulse.rows.isEmpty {
                    Text("Sector trend pulse — \(pulse.counts.map { "\($0.key) \($0.value)" }.sorted().joined(separator: " · "))")
                        .sectionHeader()
                    ForEach(pulse.rows.prefix(5)) { r in
                        HStack(spacing: 10) {
                            Text(r.ticker).font(.caption.weight(.semibold))
                                .frame(width: 62, alignment: .leading)
                            Text(r.state ?? "–").font(.caption2)
                                .foregroundStyle(r.state == "active" ? theme.positive
                                                 : r.state == "veto" ? theme.negative : .secondary)
                                .frame(width: 52, alignment: .leading)
                            Text(r.combinedScore.map { String(format: "%.1f", $0) } ?? "–")
                                .font(.caption2).monospacedDigit().foregroundStyle(.secondary)
                            Text(r.sector ?? "").font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                            Spacer()
                        }
                    }
                }
            }
            .deskCard()
        }
    }

    private func tag(_ text: String, _ color: Color) -> some View {
        Text(text).font(.caption2)
            .padding(.horizontal, 6).padding(.vertical, 2)
            .background(color.opacity(0.18), in: Capsule())
    }

    private func metric(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).sectionHeader()
            Text(value).font(.caption.weight(.semibold)).monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func parseAmount(_ value: String) -> Double {
        let cleaned = value.replacingOccurrences(of: "$", with: "")
            .replacingOccurrences(of: ",", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return Double(cleaned) ?? 0
    }

    private func saveCapital() {
        let amount = parseAmount(dailyAmount)
        guard amount > 0 else { return }
        isSaving = true
        saveMessage = nil
        Task {
            do {
                // The lanes all run on homebrew 3.11; /usr/bin/python3 is 3.9 here.
                let brew = "/opt/homebrew/bin/python3.11"
                let interpreter = FileManager.default.isExecutableFile(atPath: brew)
                    ? brew : "/usr/bin/python3"
                let script = store.root.appendingPathComponent("day_trade_lab.py")
                let process = Process()
                process.executableURL = URL(fileURLWithPath: interpreter)
                process.currentDirectoryURL = store.root
                process.arguments = [script.path, "--daily-budget", String(format: "%.2f", amount)]
                try process.run()
                process.waitUntilExit()
                if process.terminationStatus != 0 { throw CocoaError(.executableLoad) }
                await store.refreshNow()
                await MainActor.run {
                    saveMessage = "Saved \(Fmt.plainMoney(amount)); day lab reran."
                    isSaving = false
                }
            } catch {
                await MainActor.run {
                    saveMessage = "Could not save paper cash: \(error.localizedDescription)"
                    isSaving = false
                }
            }
        }
    }
}

// MARK: - Day Evidence

/// The firewalled replay. Deliberately styled as a lab bench, not a P&L screen — these
/// numbers rank hypotheses and are never allowed to become evidence.
struct DayEvidenceScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    private let cardColumns = [GridItem(.adaptive(minimum: 320, maximum: 480), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header
                firewallBanner
                if let bt = store.snapshot.dayBacktest.value {
                    if !bt.replayedBooks.isEmpty {
                        LazyVGrid(columns: cardColumns, alignment: .leading, spacing: 12) {
                            ForEach(bt.replayedBooks) { book in replayCard(book) }
                        }
                    }
                    ForEach(bt.refusedBooks) { book in refusedCard(book) }
                    if !bt.errors.isEmpty {
                        Text("errors: \(bt.errors.joined(separator: "; "))")
                            .font(.caption2).foregroundStyle(theme.negative)
                    }
                } else {
                    ContentUnavailableView(
                        "No replay yet", systemImage: "flask",
                        description: Text("Run `day_trade_lab.py --backtest` to rank strategies "
                                          + "over 60 days of 5m bars."))
                }
                forwardComparison
            }
            .padding()
        }
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Day Evidence").font(.title2.weight(.semibold))
                Text("firewalled replay — hypothesis generation only")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            StalenessBadge(store.snapshot.dayBacktest.freshness())
        }
    }

    private var firewallBanner: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.shield.fill").foregroundStyle(theme.warn)
            VStack(alignment: .leading, spacing: 3) {
                Text("These numbers are not evidence").font(.subheadline.weight(.semibold))
                Text("This desk has already retracted two backtest-derived claims. Replay results "
                     + "rank strategies and are never written to trials.db — only forward paper "
                     + "trades on the Day Desk count.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(theme.warn.opacity(0.12), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    private func replayCard(_ book: DayBacktestSnapshot.Book) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text(book.label).font(.subheadline.weight(.semibold))
                Spacer()
                Text(book.clearsBreakeven ? "clears" : "below")
                    .font(.caption2.weight(.bold))
                    .padding(.horizontal, 7).padding(.vertical, 3)
                    .background((book.clearsBreakeven ? theme.positive : theme.negative).opacity(0.18),
                                in: Capsule())
            }
            if let m = book.metrics {
                HStack(spacing: 16) {
                    metric("Trades", "\(m.n)")
                    metric("Win", Fmt.pct(m.winRate))
                    metric("Breakeven", Fmt.pct(m.breakevenWinRate))
                    metric("Sessions", "\(book.sessions ?? 0)")
                }
                HStack(spacing: 16) {
                    metric("Gross", Fmt.money(m.grossPnl))
                    metric("Costs", Fmt.plainMoney(m.costs))
                    metric("Net", Fmt.money(m.realizedPnl))
                    metric("Expectancy", Fmt.money(m.expectancy))
                }
                // Gross-vs-net is the whole story for intraday: several of these books are
                // profitable before costs and lose badly after them.
                Chart {
                    BarMark(x: .value("P&L", m.grossPnl), y: .value("Leg", "gross"))
                        .foregroundStyle(m.grossPnl >= 0 ? theme.positive : theme.negative)
                    BarMark(x: .value("P&L", -m.costs), y: .value("Leg", "costs"))
                        .foregroundStyle(theme.warn)
                    BarMark(x: .value("P&L", m.realizedPnl), y: .value("Leg", "net"))
                        .foregroundStyle(m.realizedPnl >= 0 ? theme.positive : theme.negative)
                }
                .frame(height: 96)
            }
            if let exits = book.exitReasons, !exits.isEmpty {
                Text(exits.sorted(by: { $0.key < $1.key })
                    .map { "\($0.key) \($0.value)" }.joined(separator: " · "))
                    .font(.caption2).foregroundStyle(.secondary)
            }
        }
        .deskCard()
    }

    private func refusedCard(_ book: DayBacktestSnapshot.Book) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Label(book.label, systemImage: "hand.raised.fill").font(.subheadline.weight(.semibold))
                Spacer()
                Text("REFUSED").font(.caption2.weight(.bold)).foregroundStyle(theme.warn)
            }
            Text(book.reason ?? "not backtestable")
                .font(.caption).foregroundStyle(.secondary)
        }
        .deskCard()
    }

    @ViewBuilder
    private var forwardComparison: some View {
        if let day = store.snapshot.dayTrading.value, !day.books.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Label("Forward evidence (the real record)", systemImage: "checkmark.seal")
                    .font(.headline)
                ForEach(day.rankedBooks) { book in
                    HStack(spacing: 12) {
                        VerdictPill(book.verdict)
                        Text(book.label).font(.caption.weight(.semibold))
                        Spacer()
                        Text("n=\(book.metrics.n)").font(.caption2).foregroundStyle(.secondary)
                        Text(Fmt.money(book.metrics.realizedPnl))
                            .font(.caption).monospacedDigit()
                            .foregroundStyle(book.metrics.realizedPnl >= 0 ? theme.positive : theme.negative)
                    }
                }
            }
            .deskCard()
        }
    }

    private func metric(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).sectionHeader()
            Text(value).font(.caption.weight(.semibold)).monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
