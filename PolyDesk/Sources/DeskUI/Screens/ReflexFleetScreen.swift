import SwiftUI
import DeskData
import DeskModel

/// The six always-on REFLEX collectors that feed the desk.
///
/// These had no surface in PolyDesk at all — a variant could go blind for a week and the only
/// symptom would be some lane quietly reporting nothing, which is indistinguishable from a calm
/// market. The screen keeps the two failure modes visually separate on purpose:
///
///  - **DEGRADED** — the fetch failed. Broken, fix it.
///  - **quiet** — the fetch worked, nothing moved. Pointed at still water. A targeting decision,
///    not a fault; treating it as an error would be the wrong repair.
struct ReflexFleetScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let health = store.snapshot.reflexHealth.value {
                    header(health)
                    ForEach(health.variants.sorted { $0.errorRate > $1.errorRate }) { variant in
                        variantCard(variant, threshold: health.quietDaysThreshold ?? 7)
                    }
                } else {
                    ContentUnavailableView("No reflex health data",
                                           systemImage: "antenna.radiowaves.left.and.right",
                                           description: Text("reflex_health.json is written by the reflex health lane."))
                }
            }
            .padding()
        }
        .navigationTitle("Reflex Fleet")
    }

    private func header(_ health: ReflexHealth) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Collector fleet").font(.title3.weight(.semibold))
                    Text("the lanes that gather the desk's raw evidence")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                StalenessBadge(store.snapshot.reflexHealth.freshness())
            }
            HStack(spacing: 12) {
                StatTile("Variants", "\(health.variants.count)", detail: "collectors")
                StatTile("Cycles", Fmt.compact(Double(health.totalCycles)), detail: "all time")
                let attention = health.variantsNeedingAttention.count
                StatTile("Need a look", "\(attention)",
                         detail: attention == 0 ? "fleet healthy" : "failing or idle",
                         color: attention == 0 ? theme.positive : theme.warn)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .deskCard()
    }

    private func variantCard(_ v: ReflexHealth.Variant, threshold: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(v.variant).font(.headline)
                if v.needsAttention {
                    Image(systemName: "exclamationmark.triangle.fill")
                        .font(.caption).foregroundStyle(theme.warn)
                }
                Spacer()
                Text("\(v.watches) watch\(v.watches == 1 ? "" : "es")")
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }

            HStack(spacing: 14) {
                metric("cycles", "\(v.totals.cycles)", nil)
                metric("changed", "\(v.totals.changed)", nil)
                metric("error rate", pct(v.errorRate),
                       v.errorRate > 0.02 ? theme.negative : theme.positive)
                metric("quiet", "\(v.quiet.count)/\(v.watches)",
                       v.quietShare > 0.5 ? theme.warn : nil)
            }

            if v.quietShare > 0.5 {
                Text("Most watches have not moved in \(threshold)+ days — the collector works, but it is aimed at still water. Re-target rather than repair.")
                    .font(.caption2).foregroundStyle(theme.warn)
            }

            let failing = v.failingWatches.prefix(3)
            if !failing.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Top failing watches").font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                    ForEach(Array(failing), id: \.watch) { row in
                        HStack(spacing: 6) {
                            Text("\(row.count)×").font(.caption2.weight(.bold))
                                .foregroundStyle(theme.negative).monospacedDigit()
                            Text(row.watch).font(.caption2.monospaced())
                            Text(row.error).font(.caption2).foregroundStyle(.secondary)
                                .lineLimit(1).truncationMode(.tail)
                        }
                    }
                }
                .padding(8)
                .background(theme.cardFill, in: RoundedRectangle(cornerRadius: 6))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .deskCard()
    }

    private func metric(_ label: String, _ value: String, _ color: Color?) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(value).font(.subheadline.weight(.semibold))
                .foregroundStyle(color ?? .primary).monospacedDigit()
            Text(label).font(.caption2).foregroundStyle(.secondary)
        }
    }

    private func pct(_ v: Double) -> String { String(format: "%.1f%%", v * 100) }
}
