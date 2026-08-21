import SwiftUI
import DeskData
import DeskModel

/// The digest, rendered natively: one mood-colored card per lane + the bottom line.
struct DashboardScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    private let columns = [GridItem(.adaptive(minimum: 300, maximum: 460), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header

                // Above everything: is the desk even running? A "⏳ stale" lane card below reads
                // as "found nothing", so a dead scheduler has to announce itself here or it stays
                // invisible for weeks.
                if store.snapshot.lanesDown > 0 { lanesDownBanner }

                // Live meters sit above the digest: the digest is a once-a-day snapshot, these
                // move whenever the underlying files do.
                MeterRow()

                if let digest = store.snapshot.digest.value {
                    if digest.hasAlarm {
                        bottomLineBanner(digest.bottomLine, alarm: true)
                    }
                    LazyVGrid(columns: columns, spacing: 12) {
                        ForEach(digest.lanes) { lane in
                            laneCard(lane)
                        }
                    }
                    if !digest.hasAlarm, !digest.bottomLine.isEmpty {
                        bottomLineBanner(digest.bottomLine, alarm: false)
                    }
                } else {
                    ContentUnavailableView("No digest yet",
                                           systemImage: "square.grid.2x2",
                                           description: Text("poly_digest.txt appears after the 13:20 launchd run."))
                }
            }
            .padding()
        }
    }

    /// Names the dead lanes across BOTH schedulers, and says which scheduler each belongs to —
    /// the triage path differs (`launchctl list` vs `openclaw cron show <id>`).
    private var lanesDownBanner: some View {
        let overdue = store.snapshot.overdueJobs
        let failing = store.snapshot.failingCronJobs
        return VStack(alignment: .leading, spacing: 6) {
            Label("\(store.snapshot.lanesDown) lane\(store.snapshot.lanesDown == 1 ? "" : "s") did not produce today",
                  systemImage: "exclamationmark.triangle.fill")
                .font(.callout.weight(.semibold))
                .foregroundStyle(theme.negative)
            ForEach(overdue) { job in
                Text("launchd · \(job.label) — overdue")
                    .font(.caption).foregroundStyle(.secondary)
            }
            ForEach(failing) { job in
                Text("gateway · \(job.name) — \(job.shortError ?? "last run errored")")
                    .font(.caption).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.tail)
            }
            Text("A dead lane and a quiet lane look identical in the digest. See Intel → Ops Health.")
                .font(.caption2).foregroundStyle(.secondary).padding(.top, 1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(theme.negative.opacity(0.10), in: RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(theme.negative.opacity(0.35)))
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Daily digest").font(.title2.weight(.semibold))
                if let digest = store.snapshot.digest.value {
                    Text(digest.dateString).font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer()
            StalenessBadge(store.snapshot.digest.freshness())
        }
    }

    private func laneCard(_ lane: DigestLane) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Text(lane.emoji).font(.title3)
            VStack(alignment: .leading, spacing: 3) {
                Text(lane.name).font(.subheadline.weight(.semibold))
                Text(cleanMarkdown(lane.body))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(3)
            }
            Spacer(minLength: 0)
            Circle().fill(theme.color(for: lane.mood)).frame(width: 8, height: 8)
                .padding(.top, 5)
        }
        .deskCard()
    }

    private func bottomLineBanner(_ text: String, alarm: Bool) -> some View {
        HStack(spacing: 10) {
            Image(systemName: alarm ? "exclamationmark.triangle.fill" : "text.alignleft")
                .foregroundStyle(alarm ? theme.negative : theme.accent)
            Text(cleanMarkdown(text)).font(.callout)
            Spacer()
        }
        .padding(12)
        .background((alarm ? theme.negative : theme.accent).opacity(0.1),
                    in: RoundedRectangle(cornerRadius: 10))
    }
}

/// Strips the digest's markdown bold/italic markers for native display.
func cleanMarkdown(_ text: String) -> String {
    text.replacingOccurrences(of: "**", with: "")
        .replacingOccurrences(of: "_(", with: "(")
        .replacingOccurrences(of: ")_", with: ")")
}
