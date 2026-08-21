import SwiftUI
import DeskData
import DeskModel

/// "What is actually close to real?"
///
/// The briefs report each lane's verdict in isolation. This screen reads trials.db as one desk and
/// asks two questions the briefs cannot:
///
///  1. Which hypotheses are still GATHERING evidence, and which are parked — re-tested every
///     morning against a sample that has not moved in weeks?
///  2. What does the multiplicity budget cost? Every distinct hypothesis family raises the
///     Bonferroni-deflated bar for *every other lane*, so adding paper books is not free.
struct EvidenceScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    private var report: TrialsReport? { store.snapshot.trials.value }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let report {
                    let families = Evidence.families(from: report)
                    let budget = Evidence.budget(from: report)

                    budgetCard(budget)
                    supplyCard

                    let moving = families.filter { if case .accruing = $0.motion { return true }; return false }
                    let parked = families.filter(\.motion.isStalled)
                    let fresh = families.filter { $0.motion == .single }

                    section("Accruing", systemImage: "arrow.up.right",
                            caption: "sample still growing — these can still change their verdict",
                            families: moving.sorted { ($0.daysTo(n: 100) ?? .max) < ($1.daysTo(n: 100) ?? .max) })

                    section("Parked", systemImage: "pause.circle",
                            caption: "re-tested on schedule, but the sample has not moved — costing a multiplicity slot and returning nothing",
                            families: parked.sorted { ($0.daysSinceSampleGrew ?? 0) > ($1.daysSinceSampleGrew ?? 0) })

                    if !fresh.isEmpty {
                        section("Tested once", systemImage: "circle.dashed",
                                caption: "no trend yet",
                                families: fresh)
                    }
                } else {
                    ContentUnavailableView("No trials data",
                                           systemImage: "checkmark.seal",
                                           description: Text("trials.db is written by the bot's verdict lanes."))
                }
            }
            .padding()
        }
        .navigationTitle("Evidence")
    }

    // MARK: - Multiplicity budget

    private func budgetCard(_ budget: Evidence.Budget) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Multiplicity budget").font(.title3.weight(.semibold))
                    Text("every distinct hypothesis family raises the bar for all of them")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                StalenessBadge(store.snapshot.trials.freshness())
            }

            HStack(spacing: 12) {
                StatTile("Families (N)", "\(budget.families)",
                         detail: "distinct lane × test")
                StatTile("Deflated z", String(format: "%.3f", budget.z),
                         detail: "vs 1.645 undeflated",
                         color: budget.z > 3 ? theme.warn : nil)
            }

            // Priced against the live NO-carry book so the cost is concrete, not abstract.
            VStack(alignment: .leading, spacing: 6) {
                Text("Cost of adding paper books")
                    .font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                Text("What NO-carry's Wilson bound (22/25 events) loses as N grows:")
                    .font(.caption2).foregroundStyle(.secondary)
                ForEach([1, 10, 30, 118], id: \.self) { added in
                    HStack {
                        Text("+\(added) famil\(added == 1 ? "y" : "ies")")
                            .font(.caption).monospacedDigit()
                        Spacer()
                        Text("z \(String(format: "%.3f", budget.z(adding: added)))")
                            .font(.caption).foregroundStyle(.secondary).monospacedDigit()
                        Text("−\(String(format: "%.4f", budget.boundCost(adding: added, wins: 22, n: 25)))")
                            .font(.caption.weight(.medium))
                            .foregroundStyle(added >= 100 ? theme.negative : theme.warn)
                            .monospacedDigit()
                            .frame(width: 70, alignment: .trailing)
                    }
                }
            }
            .padding(10)
            .background(theme.cardFill, in: RoundedRectangle(cornerRadius: 8))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .deskCard()
    }

    // MARK: - Forward supply

    /// The sections above measure how fast evidence is arriving. This one measures whether any is
    /// COMING — the question the desk could not previously answer while telling itself it needed
    /// ~82 more NO-carry events.
    @ViewBuilder
    private var supplyCard: some View {
        if let calendar = store.snapshot.resolutionCalendar.value {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Forward supply").font(.title3.weight(.semibold))
                        Text("resolutions coming in the next 30 days — where new n comes from")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    StalenessBadge(store.snapshot.resolutionCalendar.freshness())
                }

                HStack(spacing: 12) {
                    StatTile("Usable", "\(calendar.usableSupply)",
                             detail: "non-sports, ≥21d life",
                             color: calendar.usableSupply > 0 ? theme.positive : theme.warn)
                    StatTile("Scanned", "\(calendar.counts.scanned)",
                             detail: "\(calendar.counts.sportsExcluded) sports excluded")
                    // NO-carry's live gap, priced against this supply rate.
                    if let days = calendar.daysToAccrue(82) {
                        StatTile("82 events", "~\(days)d",
                                 detail: "at this supply rate")
                    }
                }

                VStack(alignment: .leading, spacing: 4) {
                    ForEach(calendar.orderedBuckets, id: \.title) { entry in
                        HStack {
                            Text(entry.title).font(.caption.monospaced())
                                .frame(width: 60, alignment: .leading)
                            Text("\(entry.bucket.longLived21d) usable")
                                .font(.caption.weight(.medium))
                            Text("of \(entry.bucket.total)")
                                .font(.caption2).foregroundStyle(.secondary)
                            Spacer()
                            Text(Fmt.compact(entry.bucket.liquidity))
                                .font(.caption2).foregroundStyle(.secondary).monospacedDigit()
                        }
                    }
                }
                .padding(10)
                .background(theme.cardFill, in: RoundedRectangle(cornerRadius: 8))

                Text("Supply is not evidence — these still have to resolve, and the lane has to actually capture them. A healthy pipeline next to a parked family means the collector is the problem, not the market.")
                    .font(.caption2).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .deskCard()
        }
    }

    // MARK: - Family sections

    @ViewBuilder
    private func section(_ title: String, systemImage: String, caption: String,
                         families: [Evidence.Family]) -> some View {
        if !families.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Label(title, systemImage: systemImage).font(.headline)
                    Text("\(families.count)").font(.caption).foregroundStyle(.secondary).monospacedDigit()
                }
                Text(caption).font(.caption).foregroundStyle(.secondary)
                ForEach(families) { family in
                    familyRow(family)
                    if family.id != families.last?.id { Divider() }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .deskCard()
        }
    }

    private func familyRow(_ family: Evidence.Family) -> some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(family.lane).font(.subheadline.weight(.semibold))
                    VerdictPill(family.verdict)
                }
                Text(family.shortTest)
                    .font(.caption2.monospaced())
                    .foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.middle)
                    .help(family.testID)
                motionLabel(family)
            }
            Spacer(minLength: 8)
            VStack(alignment: .trailing, spacing: 3) {
                Text("n \(family.n)")
                    .font(.subheadline.weight(.semibold)).monospacedDigit()
                Text("\(family.runs) run\(family.runs == 1 ? "" : "s")")
                    .font(.caption2).foregroundStyle(.secondary).monospacedDigit()
                if let days = family.daysTo(n: 100) {
                    Text("~\(days)d to n=100")
                        .font(.caption2).foregroundStyle(theme.accent).monospacedDigit()
                }
            }
        }
        .padding(.vertical, 2)
    }

    @ViewBuilder
    private func motionLabel(_ family: Evidence.Family) -> some View {
        switch family.motion {
        case .accruing(let perDay):
            Label(String(format: "+%.2f obs/day", perDay), systemImage: "arrow.up.right")
                .font(.caption2).foregroundStyle(theme.positive)
        case .stalled(let days):
            // The number that matters: runs burned against a sample that never moved.
            Label("sample frozen \(days)d · \(family.runs) re-tests since",
                  systemImage: "pause.circle")
                .font(.caption2).foregroundStyle(theme.warn)
        case .single:
            Label("tested once", systemImage: "circle.dashed")
                .font(.caption2).foregroundStyle(.secondary)
        }
    }
}
