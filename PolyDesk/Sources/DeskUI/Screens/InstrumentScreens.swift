import SwiftUI
import DeskData
import DeskModel

// MARK: - Calibration

struct CalibrationScreen: View {
    @Environment(DeskStore.self) private var store
    @State private var source = 0        // 0 = mechanical calibration ledger, 1 = brier deciles
    @State private var byCategory = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Picker("Source", selection: $source) {
                Text("Mechanical sample (unbiased)").tag(0)
                Text("Brier ledger (agent-picked)").tag(1)
            }
            .pickerStyle(.segmented)
            .frame(maxWidth: 420)

            Toggle("Facet by category", isOn: $byCategory).toggleStyle(.checkbox)

            let buckets = source == 0
                ? Derived.calibrationBuckets(store.snapshot.calibration.value ?? [], byCategory: byCategory)
                : Derived.brierDecileBuckets(store.snapshot.brier.value ?? [])

            if buckets.isEmpty {
                ContentUnavailableView(
                    source == 0 ? "Nothing resolved yet" : "No clean resolved rows",
                    systemImage: "chart.dots.scatter",
                    description: Text(source == 0
                        ? "The calibration logger started 2026-07-15 — first resolutions land within days. This chart is the decisive test of the category-tilt hypothesis."
                        : "Guard-clean resolved brier rows populate this view."))
            } else {
                CalibrationChart(buckets: buckets, byCategory: byCategory && source == 0)
                Text("Points above the diagonal = YES resolved more often than the price implied. Error bars are two-sided Wilson 95%. Hollow/faint points: n < 3. Descriptive only — edges are declared by trials.py, never by a chart.")
                    .font(.caption2).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
        .padding()
    }
}

// MARK: - Brier / forecasts

struct BrierScreen: View {
    @Environment(DeskStore.self) private var store

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let latest = store.snapshot.scoreboardHistory.value?.last,
                   let sources = latest.forecasts?.sources, !sources.isEmpty {
                    GroupBox("Model vs crowd Brier by source — lower is better") {
                        BrierBarChart(sources: sources)
                            .frame(height: CGFloat(sources.count) * 44 + 40)
                            .padding(4)
                    }
                    Text("Every source is currently behind the crowd — this chart is why the forecast lanes stay paper-only. `ollama:qwen3:8b` leads descriptively at n=5 (too small to mean anything).")
                        .font(.caption2).foregroundStyle(.secondary)
                }

                if let history = store.snapshot.scoreboardHistory.value, history.count > 2 {
                    GroupBox("Arb paper bankroll history (frozen book)") {
                        BankrollChart(history: history)
                            .frame(height: 160)
                            .padding(4)
                    }
                }

                if let verdicts = store.snapshot.scoreboardText.value?.verdicts, !verdicts.isEmpty {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Lane verdicts (trials-graded)").sectionHeader()
                        ForEach(verdicts) { verdict in
                            HStack {
                                Text(verdict.lane).font(.callout).monospaced()
                                Spacer()
                                VerdictPill(verdict.verdict)
                            }
                        }
                    }
                    .deskCard()
                }
            }
            .padding()
        }
    }
}

// MARK: - Trials

struct TrialsScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme
    @State private var sortOrder = [KeyPathComparator(\TrialRow.id, order: .reverse)]
    @State private var laneFilter = "all"

    private var report: TrialsReport? { store.snapshot.trials.value }

    private var lanes: [String] {
        ["all"] + Array(Set(report?.rows.map(\.lane) ?? [])).sorted()
    }

    private var rows: [TrialRow] {
        let all = report?.rows ?? []
        return laneFilter == "all" ? all : all.filter { $0.lane == laneFilter }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Picker("Lane", selection: $laneFilter) {
                    ForEach(lanes, id: \.self) { Text($0).tag($0) }
                }
                .frame(maxWidth: 260)
                Spacer()
                if let report {
                    Label(report.chainIntact ? "hash chain intact (\(report.rows.count) rows)" : "HASH CHAIN BROKEN",
                          systemImage: report.chainIntact ? "checkmark.seal.fill" : "xmark.seal.fill")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(report.chainIntact ? theme.positive : theme.negative)
                }
            }

            Table(rows.sorted(using: sortOrder), sortOrder: $sortOrder) {
                TableColumn("#", value: \.id) { row in
                    Text("\(row.id)").monospacedDigit().font(.caption)
                }
                .width(40)
                TableColumn("When", value: \.ts) { row in
                    Text(String(row.ts.prefix(16))).monospaced().font(.caption)
                }
                .width(120)
                TableColumn("Lane", value: \.lane) { row in
                    Text(row.lane).font(.caption)
                }
                .width(110)
                TableColumn("Test", value: \.testID) { row in
                    Text(row.testID).font(.caption).lineLimit(1).help(row.testID)
                }
                TableColumn("n", value: \.n) { row in
                    Text("\(row.n)").monospacedDigit().font(.caption)
                }
                .width(50)
                TableColumn("Verdict", value: \.verdict) { row in
                    VerdictPill(row.verdict)
                }
                .width(90)
            }

            Text("trials.db is the authoritative, tamper-evident verdict log — every EDGE/NO_EDGE call the desk has ever made, Bonferroni-deflated.")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .padding()
    }
}
