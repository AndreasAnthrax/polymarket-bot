import SwiftUI
import DeskData
import DeskModel

/// Daily roll-up above all scan lanes: candidate reads, REFLEX context, reasons, and vetoes.
struct DecisionLayerScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    private let columns = [GridItem(.adaptive(minimum: 260, maximum: 420), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header

                if let layer = store.snapshot.decisionLayer.value {
                    summary(layer)
                    trackRecord(layer)
                    timeline(layer.runTimeline ?? [])
                    context(layer.context)
                    researchNotes(layer.researchNotes ?? [])
                    candidateGrid(layer.candidates)
                    Text("Paper-only triage. This screen does not place orders; it records what each scan supports, vetoes, or needs to keep watching so later resolutions can grade the decision reasons.")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                } else {
                    ContentUnavailableView("No decision layer yet",
                                           systemImage: "list.clipboard",
                                           description: Text("daily_decision_layer.json is written by decision_layer.py during the digest run."))
                }
            }
            .padding()
        }
    }

    /// Persistence, flips, and withdrawals — the half this layer was missing.
    ///
    /// Until 2026-08-17 `daily_decision_layer.json` was overwritten every run, so a read that
    /// appeared one day and vanished the next left no trace. Real case: two LP candidates read
    /// "paper-test / 82" on 08-16 and by 08-17 the LP gate confirmed zero. That kind of move is
    /// the signal here.
    @ViewBuilder
    private func trackRecord(_ layer: DecisionLayer) -> some View {
        let history = layer.history
        let unstable = layer.unstableCandidates
        let dropped = history?.droppedSinceLastRun ?? []
        let flipped = history?.flippedToday ?? []

        VStack(alignment: .leading, spacing: 10) {
            Text("Track record").font(.headline)

            HStack(spacing: 12) {
                StatTile("Days tracked", "\(history?.daysTracked ?? 0)",
                         detail: "\(history?.rowsTotal ?? 0) ledger rows")
                StatTile("Flipped today", "\(flipped.count)",
                         detail: flipped.isEmpty ? "reads held" : "read changed",
                         color: flipped.isEmpty ? nil : theme.warn)
                StatTile("Withdrawn", "\(dropped.count)",
                         detail: dropped.isEmpty ? "none dropped" : "gone since last run",
                         color: dropped.isEmpty ? nil : theme.warn)
            }

            if (history?.daysTracked ?? 0) <= 1 {
                Text("Ledger just started — persistence and flip history build from here.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            ForEach(flipped) { flip in
                Label("\(flip.title) — \(flip.from) → \(flip.to)", systemImage: "arrow.triangle.swap")
                    .font(.caption).foregroundStyle(theme.warn)
                    .lineLimit(1).truncationMode(.middle)
            }
            ForEach(dropped) { drop in
                Label("\(drop.title) — was “\(drop.lastRead)” on \(drop.lastSeen), absent today",
                      systemImage: "minus.circle")
                    .font(.caption).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.middle)
            }
            if !unstable.isEmpty {
                Label("\(unstable.count) candidate(s) with an unstable read — treat as noise, not evidence",
                      systemImage: "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(theme.negative)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .deskCard()
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Daily decision layer").font(.title2.weight(.semibold))
                if let layer = store.snapshot.decisionLayer.value {
                    Text(layer.date).font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer()
            StalenessBadge(store.snapshot.decisionLayer.freshness())
        }
    }

    private func summary(_ layer: DecisionLayer) -> some View {
        LazyVGrid(columns: columns, alignment: .leading, spacing: 12) {
            StatTile("Candidates", "\(layer.candidates.count)",
                     detail: layer.generatedAt)
            StatTile("Paper tests", "\(layer.candidateCountsByRead["paper-test", default: 0])",
                     detail: "requires human approval",
                     color: theme.positive)
            StatTile("Vetoes", "\(layer.candidateCountsByRead["veto", default: 0])",
                     detail: "blocked by current evidence",
                     color: theme.negative)
            StatTile("Watch / stale", "\(layer.candidateCountsByRead["watch", default: 0] + layer.candidateCountsByRead["stale", default: 0])",
                     detail: "collect more data",
                     color: theme.warn)
        }
    }

    private func timeline(_ events: [DecisionLayer.TimelineEvent]) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Run timeline", systemImage: "clock.badge.checkmark")
                .font(.headline)
            if events.isEmpty {
                Text("No timeline metadata in this run yet.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(events.prefix(10)) { event in
                    HStack(alignment: .top, spacing: 10) {
                        Circle()
                            .fill(theme.accent)
                            .frame(width: 7, height: 7)
                            .padding(.top, 5)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(alignment: .firstTextBaseline) {
                                Text(event.label)
                                    .font(.caption.weight(.semibold))
                                Spacer()
                                Text(event.at)
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                                    .monospacedDigit()
                            }
                            Text(event.detail)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .deskCard()
    }

    private func context(_ context: DecisionLayer.Context) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("REFLEX and scan context", systemImage: "antenna.radiowaves.left.and.right")
                .font(.headline)
            ForEach(context.signals.prefix(8), id: \.self) { signal in
                Label(signal, systemImage: "checkmark.circle")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            ForEach(context.vetoThemes.prefix(8), id: \.self) { veto in
                Label(veto, systemImage: "exclamationmark.triangle")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(theme.warn)
            }
        }
        .deskCard()
    }

    @ViewBuilder
    private func researchNotes(_ notes: [DecisionLayer.ResearchNote]) -> some View {
        if notes.isEmpty {
            EmptyView()
        } else {
            VStack(alignment: .leading, spacing: 10) {
                Label("Paper research notes", systemImage: "chart.line.uptrend.xyaxis")
                    .font(.headline)
                ForEach(notes) { note in
                    VStack(alignment: .leading, spacing: 3) {
                        Text(note.title)
                            .font(.caption.weight(.semibold))
                        Text(note.note)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Label(note.guardrail, systemImage: "lock.shield")
                            .font(.caption2.weight(.medium))
                            .foregroundStyle(theme.warn)
                    }
                }
            }
            .deskCard()
        }
    }

    private func candidateGrid(_ candidates: [DecisionLayer.Candidate]) -> some View {
        LazyVGrid(columns: columns, alignment: .leading, spacing: 12) {
            ForEach(candidates) { candidate in
                candidateCard(candidate)
            }
        }
    }

    private func candidateCard(_ candidate: DecisionLayer.Candidate) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: icon(for: candidate.read))
                    .foregroundStyle(color(for: candidate.read))
                    .frame(width: 18)
                VStack(alignment: .leading, spacing: 3) {
                    Text(candidate.title)
                        .font(.headline)
                        .lineLimit(2)
                    Text(candidate.lane)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .monospaced()
                }
                Spacer()
                scoreBadge(candidate.score, read: candidate.read)
            }

            Text(candidate.action)
                .font(.caption.weight(.medium))
                .foregroundStyle(color(for: candidate.read))

            if let nextAction = candidate.nextAction, !nextAction.isEmpty {
                Label(nextAction, systemImage: "arrow.forward.circle")
                    .font(.caption)
                    .foregroundStyle(color(for: candidate.read))
            }

            sourceStrip(candidate.sourceDetails ?? [])

            if !candidate.reasons.isEmpty {
                DisclosureGroup {
                    ForEach(candidate.reasons.prefix(4), id: \.self) { reason in
                        Label(reason, systemImage: "plus.circle")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                } label: {
                    Text("Reasons").sectionHeader()
                }
            }

            if let evidence = candidate.evidence, !evidence.isEmpty {
                DisclosureGroup {
                    ForEach(evidence.prefix(6), id: \.self) { item in
                        Label(item, systemImage: "doc.text.magnifyingglass")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                } label: {
                    Text("Evidence").sectionHeader()
                }
            }

            if let notes = candidate.notes, !notes.isEmpty {
                DisclosureGroup {
                    ForEach(notes.prefix(6), id: \.self) { note in
                        Label(note, systemImage: "note.text")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                } label: {
                    Text("Notes").sectionHeader()
                }
            }

            if !candidate.vetoes.isEmpty {
                DisclosureGroup {
                    ForEach(candidate.vetoes.prefix(4), id: \.self) { veto in
                        Label(veto, systemImage: "xmark.octagon")
                            .font(.caption)
                            .foregroundStyle(theme.negative)
                    }
                } label: {
                    Text("Vetoes").sectionHeader()
                }
            }

            if !candidate.sources.isEmpty {
                DisclosureGroup {
                    ForEach(candidate.sourceDetails ?? [], id: \.name) { source in
                        sourceRow(source)
                    }
                    if candidate.sourceDetails?.isEmpty ?? true {
                        Text(candidate.sources.prefix(4).joined(separator: "  ·  "))
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                            .help(candidate.sources.joined(separator: "\n"))
                    }
                } label: {
                    Text("Source files").sectionHeader()
                }
            }
        }
        .deskCard()
    }

    private func sourceStrip(_ sources: [DecisionLayer.SourceDetail]) -> some View {
        let visible = sources.prefix(3)
        return HStack(spacing: 6) {
            ForEach(Array(visible), id: \.name) { source in
                HStack(spacing: 4) {
                    Image(systemName: source.fresh ? "checkmark.circle.fill" : "clock")
                    Text(source.name)
                        .lineLimit(1)
                    if let age = source.ageHours {
                        Text("\(age, specifier: "%.1f")h")
                            .monospacedDigit()
                    }
                }
                .font(.caption2)
                .padding(.horizontal, 7)
                .padding(.vertical, 3)
                .background((source.fresh ? theme.positive : theme.warn).opacity(0.12), in: Capsule())
                .foregroundStyle(source.fresh ? theme.positive : theme.warn)
                .help(source.path)
            }
        }
    }

    private func sourceRow(_ source: DecisionLayer.SourceDetail) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline) {
                Label(source.name, systemImage: source.fresh ? "checkmark.circle" : "clock")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(source.fresh ? theme.positive : theme.warn)
                Spacer()
                if let age = source.ageHours {
                    Text("\(age, specifier: "%.2f")h old")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
            }
            if let modifiedAt = source.modifiedAt {
                Text(modifiedAt)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
            Text(source.note)
                .font(.caption2)
                .foregroundStyle(.secondary)
            Text(source.path)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.middle)
                .help(source.path)
        }
    }

    private func scoreBadge(_ score: Int, read: String) -> some View {
        Text("\(score)")
            .font(.caption.weight(.bold))
            .monospacedDigit()
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(color(for: read).opacity(0.16), in: Capsule())
            .foregroundStyle(color(for: read))
    }

    private func icon(for read: String) -> String {
        switch read {
        case "paper-test": "checkmark.seal"
        case "watch": "eye"
        case "stale": "clock"
        case "veto": "hand.raised"
        default: "circle.dashed"
        }
    }

    private func color(for read: String) -> Color {
        switch read {
        case "paper-test": theme.positive
        case "watch": theme.accent
        case "stale": theme.warn
        case "veto": theme.negative
        default: theme.quiet
        }
    }
}
