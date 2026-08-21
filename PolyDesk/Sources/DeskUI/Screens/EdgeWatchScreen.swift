import SwiftUI
import DeskData
import DeskModel

/// THE hero screen: distance to the NO-carry edge flip, streak, calendar, and the pilot plan.
struct EdgeWatchScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let edge = store.snapshot.edge.value {
                    heroCard(edge)
                    HStack(alignment: .top, spacing: 12) {
                        streakCard(edge)
                        calendarCard(edge)
                    }
                    pilotPlanCard
                } else {
                    ContentUnavailableView("No edge data",
                                           systemImage: "target",
                                           description: Text("no_carry_edge.txt appears after the 14:00 launchd run."))
                }
            }
            .padding()
        }
    }

    private func heroCard(_ edge: EdgeStatus) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(edge.isEdge ? "EDGE — pilot decision time" : "Distance to edge flip")
                        .font(.title2.weight(.semibold))
                        .foregroundStyle(edge.isEdge ? theme.positive : .primary)
                    Text("NO-carry book, ≥$10k liquidity · \(edge.dateString)")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                if let wins = edge.winsToCross, !edge.isEdge {
                    VStack(alignment: .trailing, spacing: 0) {
                        Text("\(wins)").font(.system(size: 42, weight: .bold, design: .rounded))
                            .foregroundStyle(theme.accent).monospacedDigit()
                        // 2026-08-16: the countdown counts EVENTS, not legs.
                        Text("consecutive winning events to cross")
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                }
                StalenessBadge(store.snapshot.edge.freshness())
            }

            HStack(alignment: .center, spacing: 14) {
                LiveMeter(
                    title: "W95↓ → hurdle",
                    value: edge.w95lo,
                    range: 0...1,
                    display: Fmt.pct(edge.w95lo),
                    caption: "market pays \(Fmt.pct(edge.implied))",
                    threshold: .init(value: edge.implied, label: Fmt.pct(edge.implied)),
                    tint: edge.isEdge ? theme.positive
                        : (edge.w95lo >= edge.implied ? theme.warn : theme.accent)
                )
                .frame(width: 210)

                CountdownGauge(edge: edge)
            }

            HStack(spacing: 12) {
                StatTile("Record", "\(edge.wins)/\(edge.n)",
                         detail: edge.legs.map { "events above the floor (\($0) legs)" }
                             ?? "events resolved NO above the floor",
                         color: theme.positive)
                StatTile("Wilson 95% ↓", Fmt.pct(edge.w95lo),
                         detail: "the bound that must clear the price")
                StatTile("Implied (price paid)", Fmt.pct(edge.implied),
                         detail: "mean NO price of the book")
                StatTile("Read", edge.read,
                         detail: edge.isEdge ? "CROSSED" : "noisy+ = above price, not yet provable",
                         color: theme.color(forVerdict: edge.isEdge ? "EDGE" : "WEAK_EDGE"))
            }
        }
        .deskCard()
    }

    private func streakCard(_ edge: EdgeStatus) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Win streak").sectionHeader()
            StreakDots(wins: edge.wins, losses: edge.n - edge.wins, needed: edge.winsToCross ?? 0)
            Text("● resolved NO · ○ wins still needed — one loss resets the math hard")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .deskCard()
    }

    private func calendarCard(_ edge: EdgeStatus) -> some View {
        let rows = store.snapshot.noCarry.value ?? []
        let calendar = Derived.resolutionCalendar(rows)
        let flipDate = Derived.earliestFlipDate(rows, winsNeeded: edge.winsToCross ?? 0)
        return VStack(alignment: .leading, spacing: 10) {
            Text("Upcoming resolutions (≥$10k)").sectionHeader()
            if calendar.isEmpty {
                Text("no open positions above the floor").font(.caption).foregroundStyle(.secondary)
            }
            ForEach(calendar.prefix(6), id: \.month) { entry in
                HStack {
                    Text(entry.month).font(.caption).monospaced()
                    Spacer()
                    Text("\(entry.count)").font(.caption.weight(.semibold)).monospacedDigit()
                }
            }
            if let flipDate {
                Divider()
                Label("earliest possible flip: \(flipDate)", systemImage: "flag.checkered")
                    .font(.caption.weight(.medium)).foregroundStyle(theme.accent)
            }
        }
        .deskCard()
    }

    private var pilotPlanCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Pre-agreed pilot plan (on flip)", systemImage: "list.clipboard")
                .font(.headline)
            Text("""
                 $100–150 total · $5/position · liquidity ≥ $10k · NO 0.88–0.97 · one position per \
                 event cluster · kill rule: any loss → pause and re-run the math. Human go required — \
                 nothing trades automatically. Scale only if the trials-deflated gate agrees later.
                 """)
                .font(.caption)
                .foregroundStyle(.secondary)
            Text("Watch #poly-tripwires for the flip alert; this screen and the menu bar mirror it.")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .deskCard()
    }
}
