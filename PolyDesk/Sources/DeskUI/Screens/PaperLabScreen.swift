import SwiftUI
import Charts
import DeskData
import DeskModel

struct PaperLabScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme
    @State private var dailyAmount = ""
    @State private var isSavingCapital = false
    @State private var capitalMessage: String?

    private let statColumns = [GridItem(.adaptive(minimum: 170, maximum: 240), spacing: 12)]
    private let cardColumns = [GridItem(.adaptive(minimum: 300, maximum: 460), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header
                if let lab = store.snapshot.paperLab.value {
                    capitalPlan(lab)
                    summary(lab)
                    laneGroups(lab)
                    reflexLiveMovements(store.snapshot.reflexTrendPulse)
                    periodStrip(lab)
                    factorForces(lab)
                    charts(lab.rankedBooks)
                    watchProfiles(lab)
                    scanSources(lab)
                    bookGrid(lab.rankedBooks)
                    openPositions(lab.rankedBooks)
                    Text(lab.sourceNote)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                } else {
                    ContentUnavailableView("No paper lab yet",
                                           systemImage: "chart.bar.doc.horizontal",
                                           description: Text("Run paper_lab.py to create paper_lab_summary.json."))
                }
            }
            .padding()
        }
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Paper Lab").font(.title2.weight(.semibold))
                Text("isolated paper books by market type")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            StalenessBadge(store.snapshot.paperLab.freshness())
        }
    }

    private func summary(_ lab: PaperLabSnapshot) -> some View {
        LazyVGrid(columns: statColumns, alignment: .leading, spacing: 12) {
            StatTile("Daily Capital", Fmt.plainMoney(lab.capitalPlan?.dailyAmount),
                     detail: lab.capitalPlan?.allocationMode ?? "manual plan", color: theme.accent)
            StatTile("Books", "\(lab.books.count)", detail: "\(lab.activeBooks.count) active", color: theme.accent)
            StatTile("Open Stake", "$\(Fmt.compact(lab.totalOpenStake))", detail: "paper exposure", color: theme.warn)
            StatTile("Realized P&L", Fmt.money(lab.totalRealizedPnl), detail: lab.generatedAt,
                     color: lab.totalRealizedPnl >= 0 ? theme.positive : theme.negative)
            StatTile("Unrealized", Fmt.money(lab.totalUnrealizedPnl), detail: "live open movement",
                     color: lab.totalUnrealizedPnl >= 0 ? theme.positive : theme.negative)
            StatTile("Live P&L", Fmt.money(lab.totalLivePnl), detail: "realized + open",
                     color: lab.totalLivePnl >= 0 ? theme.positive : theme.negative)
            StatTile("Learning", "\(lab.books.filter { $0.verdict == "learning" }.count)",
                     detail: "books collecting evidence", color: theme.positive)
        }
    }

    private func capitalPlan(_ lab: PaperLabSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Label("Capital Plan", systemImage: "dollarsign.arrow.circlepath")
                    .font(.headline)
                Spacer()
                Text(lab.capitalPlan?.updatedAt ?? "not saved")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            HStack(spacing: 10) {
                TextField("1000", text: $dailyAmount)
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 150)
                    .monospacedDigit()
                    .onAppear {
                        if dailyAmount.isEmpty, let amount = lab.capitalPlan?.dailyAmount, amount > 0 {
                            dailyAmount = String(format: "%.0f", amount)
                        }
                    }
                Button {
                    saveCapitalPlan()
                } label: {
                    Label(isSavingCapital ? "Running" : "Save & Run", systemImage: isSavingCapital ? "hourglass" : "play.fill")
                }
                .disabled(isSavingCapital || parseAmount(dailyAmount) <= 0)
                Text("paper-only daily deployable amount")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Spacer()
            }
            if let capitalMessage {
                Text(capitalMessage)
                    .font(.caption)
                    .foregroundStyle(capitalMessage.hasPrefix("Saved") ? theme.positive : theme.negative)
            }
        }
        .deskCard()
    }

    private func periodStrip(_ lab: PaperLabSnapshot) -> some View {
        let periods = lab.periods ?? []
        return LazyVGrid(columns: statColumns, alignment: .leading, spacing: 12) {
            ForEach(periods) { period in
                StatTile(period.label,
                         Fmt.money(period.livePnl ?? period.generated),
                         detail: "realized \(Fmt.money(period.generated)) · open \(Fmt.plainMoney(period.openStake))",
                         color: (period.livePnl ?? period.generated) >= 0 ? theme.positive : theme.negative)
            }
        }
    }

    private func laneGroups(_ lab: PaperLabSnapshot) -> some View {
        let groups = lab.laneGroups ?? []
        return VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Label("Paper lanes", systemImage: "point.3.connected.trianglepath.dotted")
                    .font(.headline)
                Spacer()
                Text("core / risk / experimental")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            if groups.isEmpty {
                Text("No lane-group split yet.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 220, maximum: 340), spacing: 10)], spacing: 10) {
                    ForEach(groups) { group in
                        VStack(alignment: .leading, spacing: 8) {
                            HStack(alignment: .firstTextBaseline) {
                                Text(group.label)
                                    .font(.caption.weight(.semibold))
                                Spacer()
                                Text(Fmt.pct(group.allocationPct, digits: 0))
                                    .font(.caption.monospacedDigit().weight(.semibold))
                                    .foregroundStyle(laneColor(group.id))
                            }
                            HStack {
                                metric("Daily", Fmt.plainMoney(group.dailyAllocation))
                                metric("Open", Fmt.plainMoney(group.openStake))
                                metric("Live", Fmt.money(group.livePnl))
                            }
                            ProgressView(value: min(max(group.allocationPct, 0), 1), total: 1)
                                .tint(laneColor(group.id))
                            Text(group.description ?? "\(group.bookCount) books")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                        }
                        .padding(10)
                        .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    }
                }
            }
        }
        .deskCard()
    }

    private func reflexLiveMovements(_ loaded: Loaded<ReflexTrendPulseSnapshot>) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Label("REFLEX Live Movements", systemImage: "waveform.path.ecg.rectangle")
                    .font(.headline)
                Spacer()
                if let pulse = loaded.value {
                    Text(pulse.generatedAt)
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                } else {
                    Text(loaded.error ?? "waiting for REFLEX trend pulse")
                        .font(.caption2)
                        .foregroundStyle(theme.warn)
                }
            }

            if let pulse = loaded.value {
                LazyVGrid(columns: statColumns, alignment: .leading, spacing: 10) {
                    StatTile("Active", "\(pulse.count(state: "active"))",
                             detail: "trend evidence", color: theme.positive)
                    StatTile("Watch", "\(pulse.count(state: "watch"))",
                             detail: "near active", color: theme.warn)
                    StatTile("Quiet", "\(pulse.count(state: "quiet"))",
                             detail: "low motion", color: theme.quiet)
                    StatTile("Degraded", "\(pulse.count(state: "degraded"))",
                             detail: pulse.status, color: theme.negative)
                }

                Chart(pulse.rankedRows) { row in
                    BarMark(x: .value("Move", row.dayChangePct ?? 0),
                            y: .value("Ticker", row.ticker))
                        .foregroundStyle(stateColor(row.state))
                    RuleMark(x: .value("Flat", 0))
                        .foregroundStyle(.secondary.opacity(0.35))
                }
                .chartXAxisLabel("daily move %")
                .frame(height: max(190, CGFloat(pulse.rows.count) * 30))

                ScrollView(.horizontal) {
                    HStack(alignment: .top, spacing: 10) {
                        ForEach(pulse.topMovers.prefix(10)) { row in
                            VStack(alignment: .leading, spacing: 8) {
                                HStack(alignment: .firstTextBaseline) {
                                    Text(row.ticker)
                                        .font(.headline.monospacedDigit())
                                    Spacer()
                                    Text(row.state)
                                        .font(.caption2.weight(.semibold))
                                        .foregroundStyle(stateColor(row.state))
                                }
                                Text(row.sector)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                                HStack {
                                    metric("Score", String(format: "%.1f", row.combinedScore ?? 0))
                                    metric("Move", String(format: "%+.2f%%", row.dayChangePct ?? 0))
                                    metric("Delta", String(format: "%+.1f", row.scoreDelta ?? 0))
                                }
                                ProgressView(value: min(max(row.combinedScore ?? 0, 0), 100), total: 100)
                                    .tint(stateColor(row.state))
                                Text(row.movementLabel)
                                    .font(.caption2.weight(.semibold))
                                    .foregroundStyle(stateColor(row.state))
                            }
                            .frame(width: 210, alignment: .leading)
                            .padding(10)
                            .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                        }
                    }
                    .padding(.bottom, 2)
                }

                Text("REFLEX evidence only · no broker · no orders · no live signal promotion")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            } else {
                Text("Run RADAR `reflex-trend-pulse` to create `~/.openclaw/radar/state/trend_pulse/latest.json`.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .deskCard()
    }

    private func charts(_ books: [PaperLabSnapshot.Book]) -> some View {
        LazyVGrid(columns: cardColumns, alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 12) {
                Label("Open paper exposure", systemImage: "chart.bar.xaxis")
                    .font(.headline)
                Chart(books) { book in
                    BarMark(x: .value("Stake", book.openStake),
                            y: .value("Book", book.label))
                        .foregroundStyle(color(for: book.verdict))
                        .annotation(position: .trailing) {
                            Text("$\(Fmt.compact(book.openStake))")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                }
                .chartXAxisLabel("open stake")
                .frame(height: max(180, CGFloat(books.count) * 34))
            }
            .deskCard()

            VStack(alignment: .leading, spacing: 12) {
                Label("Realized P&L by book", systemImage: "chart.line.uptrend.xyaxis")
                    .font(.headline)
                Chart(books) { book in
                    BarMark(x: .value("P&L", book.realizedPnl),
                            y: .value("Book", book.label))
                        .foregroundStyle(book.realizedPnl >= 0 ? theme.positive : theme.negative)
                    RuleMark(x: .value("Flat", 0))
                        .foregroundStyle(.secondary.opacity(0.35))
                }
                .chartXAxisLabel("realized dollars")
                .frame(height: max(180, CGFloat(books.count) * 34))
            }
            .deskCard()

            if let periods = books.first.flatMap({ _ in store.snapshot.paperLab.value?.periods }), !periods.isEmpty {
                VStack(alignment: .leading, spacing: 12) {
                    Label("Generated by period", systemImage: "calendar")
                        .font(.headline)
                    Chart(periods) { period in
                        BarMark(x: .value("Period", period.label),
                                y: .value("Generated", period.generated))
                            .foregroundStyle(period.generated >= 0 ? theme.positive : theme.negative)
                        RuleMark(y: .value("Flat", 0))
                            .foregroundStyle(.secondary.opacity(0.35))
                    }
                    .chartYAxisLabel("realized paper P&L")
                    .frame(height: 180)
                }
                .deskCard()
            }
        }
    }

    private func factorForces(_ lab: PaperLabSnapshot) -> some View {
        let forces = lab.factorForces ?? []
        return VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Label("Hidden forces", systemImage: "square.stack.3d.up")
                    .font(.headline)
                Spacer()
                Text("compressed from paper books")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            if forces.isEmpty {
                Text("No factor-force summary yet.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 210, maximum: 320), spacing: 10)], spacing: 10) {
                    ForEach(forces) { force in
                        VStack(alignment: .leading, spacing: 8) {
                            HStack(alignment: .firstTextBaseline) {
                                Text(force.label)
                                    .font(.caption.weight(.semibold))
                                    .lineLimit(1)
                                Spacer()
                                Text(String(format: "%.0f", force.score))
                                    .font(.caption.monospacedDigit().weight(.bold))
                                    .foregroundStyle(forceColor(force.status))
                            }
                            ProgressView(value: min(max(force.score, 0.0), 100.0), total: 100.0)
                                .tint(forceColor(force.status))
                            HStack {
                                Text(force.status.replacingOccurrences(of: "_", with: " "))
                                    .font(.caption2.weight(.semibold))
                                    .foregroundStyle(forceColor(force.status))
                                Spacer()
                                Text(Fmt.plainMoney(force.openStake))
                                    .font(.caption2.monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                            Text(force.evidence.first ?? "no evidence")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                        .padding(10)
                        .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    }
                }
            }
        }
        .deskCard()
    }

    private func watchProfiles(_ lab: PaperLabSnapshot) -> some View {
        let profiles = lab.watchProfiles ?? []
        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Label("Quarantined watch profiles", systemImage: "eye.trianglebadge.exclamationmark")
                    .font(.headline)
                Spacer()
                Text("evidence only")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            if profiles.isEmpty {
                Text("No whale-watch profiles yet.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(profiles) { profile in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(profile.handle)
                                .font(.caption.weight(.semibold))
                            Text(profile.style)
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                                .help(profile.style)
                        }
                        Spacer()
                        metric("Volume", "$\(Fmt.compact(profile.observedVolume))")
                        metric("PnL", Fmt.money(profile.observedPnl))
                        metric("Proxy", profile.roiProxy.map { Fmt.pct($0, digits: 2) } ?? "-")
                        Text(profile.status.replacingOccurrences(of: "_", with: " "))
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(theme.warn)
                            .frame(width: 118, alignment: .trailing)
                    }
                    .padding(.vertical, 5)
                    Text(profile.guardrail)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                }
            }
        }
        .deskCard()
    }

    private func scanSources(_ lab: PaperLabSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Synchronized scan inputs", systemImage: "arrow.triangle.2.circlepath")
                .font(.headline)
            let sources = lab.scanSources ?? []
            if sources.isEmpty {
                Text("No scan-source metadata yet.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 210, maximum: 320), spacing: 10)], spacing: 10) {
                    ForEach(sources) { source in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Image(systemName: source.exists ? "checkmark.circle.fill" : "questionmark.circle")
                                .foregroundStyle(source.exists ? theme.positive : theme.warn)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(source.label)
                                    .font(.caption.weight(.semibold))
                                    .lineLimit(1)
                                Text("\(source.file) · \(source.modifiedAt ?? "missing")")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                        }
                    }
                }
            }
        }
        .deskCard()
    }

    private func bookGrid(_ books: [PaperLabSnapshot.Book]) -> some View {
        LazyVGrid(columns: cardColumns, alignment: .leading, spacing: 12) {
            ForEach(books) { book in
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        Text(book.label).font(.headline)
                        Spacer()
                        VerdictPill(book.verdict)
                    }
                    HStack(spacing: 12) {
                        metric("Bankroll", Fmt.plainMoney(book.bankroll))
                        metric("P&L", Fmt.money(book.realizedPnl))
                        metric("Live", Fmt.money(book.livePnl))
                        metric("Daily", Fmt.plainMoney(book.dailyAllocation))
                        metric("Open", "\(book.openCount)")
                        metric("Settled", "\(book.settledCount)")
                    }
                    Divider()
                    HStack {
                        Label(book.lastAction, systemImage: book.openedToday > 0 ? "plus.circle" : "minus.circle")
                            .font(.caption)
                        Spacer()
                        Text("DD \(Fmt.pct(book.maxDrawdown, digits: 1))")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .monospacedDigit()
                        Text((book.laneGroup ?? "core").replacingOccurrences(of: "_", with: " "))
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(laneColor(book.laneGroup ?? "core"))
                    }
                }
                .deskCard()
            }
        }
    }

    private func openPositions(_ books: [PaperLabSnapshot.Book]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Open paper positions", systemImage: "tray.full")
                .font(.headline)
            let positions = books.flatMap { book in
                book.openPositions.map { (book, $0) }
            }
            if positions.isEmpty {
                Text("No open paper positions.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(positions.prefix(12), id: \.1.id) { book, position in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(position.side)
                            .font(.caption.weight(.bold))
                            .monospaced()
                            .foregroundStyle(position.side == "NO" ? theme.negative : theme.positive)
                            .frame(width: 34, alignment: .leading)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(position.question)
                                .font(.caption.weight(.semibold))
                                .lineLimit(1)
                                .help(position.question)
                            Text("\(book.label) · \(position.reason ?? "paper") · \(position.theme ?? "uncategorized")")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 2) {
                            Text("\(Fmt.pct(position.entryPrice, digits: 1)) / $\(Fmt.compact(position.stake))")
                                .font(.caption.monospacedDigit())
                            if let pnl = position.unrealizedPnl {
                                Text("\(Fmt.money(pnl)) · \(String(format: "%+.2f%%", position.liveChangePct ?? 0))")
                                    .font(.caption2.monospacedDigit().weight(.semibold))
                                    .foregroundStyle(pnl >= 0 ? theme.positive : theme.negative)
                            }
                        }
                    }
                    .padding(.vertical, 5)
                }
            }
        }
        .deskCard()
    }

    private func metric(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).sectionHeader()
            Text(value)
                .font(.caption.weight(.semibold))
                .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func color(for verdict: String) -> Color {
        switch verdict {
        case "promising": theme.positive
        case "learning": theme.accent
        case "veto": theme.negative
            default: theme.quiet
        }
    }

    private func forceColor(_ status: String) -> Color {
        switch status {
        case "dominant": theme.positive
        case "active": theme.accent
        case "stale_watch": theme.warn
        default: theme.quiet
        }
    }

    private func stateColor(_ state: String) -> Color {
        switch state {
        case "active": theme.positive
        case "watch": theme.warn
        case "veto", "degraded": theme.negative
        default: theme.quiet
        }
    }

    private func laneColor(_ lane: String) -> Color {
        switch lane {
        case "risk": theme.warn
        case "experimental": theme.accent
        default: theme.positive
        }
    }

    private func parseAmount(_ value: String) -> Double {
        let cleaned = value.replacingOccurrences(of: "$", with: "")
            .replacingOccurrences(of: ",", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return Double(cleaned) ?? 0
    }

    private func saveCapitalPlan() {
        let amount = parseAmount(dailyAmount)
        guard amount > 0 else { return }
        isSavingCapital = true
        capitalMessage = nil
        Task {
            do {
                let script = store.root.appendingPathComponent("paper_lab.py")
                let process = Process()
                process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                process.currentDirectoryURL = store.root
                process.arguments = [script.path, "--daily-budget", String(format: "%.2f", amount)]
                try process.run()
                process.waitUntilExit()
                if process.terminationStatus != 0 {
                    throw CocoaError(.executableLoad)
                }
                await store.refreshNow()
                await MainActor.run {
                    capitalMessage = "Saved \(Fmt.plainMoney(amount)); paper lab reran."
                    isSavingCapital = false
                }
            } catch {
                await MainActor.run {
                    capitalMessage = "Could not save capital plan: \(error.localizedDescription)"
                    isSavingCapital = false
                }
            }
        }
    }
}
