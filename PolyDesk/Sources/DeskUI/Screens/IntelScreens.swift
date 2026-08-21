import SwiftUI
import DeskData
import DeskModel

// MARK: - Analyst

struct AnalystScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let note = store.snapshot.analyst.value {
                    HStack {
                        Label("PolyLLM analyst", systemImage: "brain")
                            .font(.title3.weight(.semibold))
                        Spacer()
                        Text(note.model).font(.caption).monospaced().foregroundStyle(.secondary)
                            .padding(.horizontal, 8).padding(.vertical, 3)
                            .background(.quaternary, in: Capsule())
                        StalenessBadge(store.snapshot.analyst.freshness())
                    }

                    if let tldr = note.tldr {
                        HStack(spacing: 10) {
                            Image(systemName: "quote.opening").foregroundStyle(theme.accent)
                            Text(tldr).font(.callout.italic())
                        }
                        .padding(12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(theme.accent.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
                    }

                    if note.sections.isEmpty {
                        // pre-v2 / fallback note: flat bullet card
                        VStack(alignment: .leading, spacing: 10) {
                            ForEach(note.bullets, id: \.self) { bullet in
                                HStack(alignment: .top, spacing: 8) {
                                    Circle().fill(theme.accent).frame(width: 5, height: 5).padding(.top, 6)
                                    Text(bullet).font(.callout)
                                }
                            }
                        }
                        .deskCard()
                    } else {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 320, maximum: 560), spacing: 12)],
                                  alignment: .leading, spacing: 12) {
                            ForEach(note.sections) { section in
                                sectionCard(section)
                            }
                        }
                    }

                    Text("Advisory only — outlooks are market-implied odds + what-to-watch, never trading advice; verdicts stay with trials.py.")
                        .font(.caption2).foregroundStyle(.secondary)
                } else {
                    ContentUnavailableView("No analyst note",
                                           systemImage: "brain",
                                           description: Text("analyst_note.txt is written by the 13:20 digest run via the PolyLLM shim."))
                }
            }
            .padding()
        }
    }

    private func sectionCard(_ section: AnalystNote.Section) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(section.title.capitalized, systemImage: sectionIcon(section.title))
                .font(.subheadline.weight(.semibold))
            ForEach(section.bullets, id: \.self) { bullet in
                HStack(alignment: .top, spacing: 8) {
                    Circle().fill(theme.accent).frame(width: 4, height: 4).padding(.top, 6)
                    Text(bullet).font(.callout)
                }
            }
            if let watch = section.watchLine {
                Label(watch, systemImage: "eye")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(theme.warn)
            }
        }
        .deskCard()
    }

    private func sectionIcon(_ title: String) -> String {
        switch title.uppercased() {
        case "OIL & ENERGY": "flame"
        case "EMPLOYMENT & US DATA": "briefcase"
        case "GEOPOLITICS": "globe"
        case "CENTRAL BANKS": "building.columns"
        case "DESK": "target"
        default: "text.alignleft"
        }
    }
}

// MARK: - Tripwires

struct TripwiresScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                ForEach(store.snapshot.tripwires) { wire in
                    HStack(spacing: 12) {
                        Image(systemName: wire.alert ? "bell.and.waves.left.and.right.fill" : "bell.slash")
                            .foregroundStyle(wire.alert ? theme.negative : theme.positive)
                            .font(.title3)
                        VStack(alignment: .leading, spacing: 3) {
                            HStack {
                                Text(wire.name).font(.headline)
                                Text(wire.alert ? "ALERT" : "QUIET")
                                    .font(.caption2.weight(.bold))
                                    .padding(.horizontal, 6).padding(.vertical, 2)
                                    .background((wire.alert ? theme.negative : theme.positive).opacity(0.15),
                                                in: Capsule())
                                    .foregroundStyle(wire.alert ? theme.negative : theme.positive)
                            }
                            Text(wire.line).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                        }
                        Spacer()
                    }
                    .deskCard()
                }
                Text("QUIET is the designed steady state — these only post to Discord when something real fires. The app notifies on the same transitions.")
                    .font(.caption2).foregroundStyle(.secondary)
            }
            .padding()
        }
    }
}

// MARK: - Movers (+ other mini briefs)

struct MoversScreen: View {
    @Environment(DeskStore.self) private var store

    private let columns = [GridItem(.adaptive(minimum: 340, maximum: 560), spacing: 12)]

    var body: some View {
        ScrollView {
            LazyVGrid(columns: columns, alignment: .leading, spacing: 12) {
                ForEach(store.snapshot.miniBriefs) { brief in
                    MiniBriefCard(brief)
                }
            }
            .padding()
        }
    }
}

// MARK: - Lessons

struct LessonsScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let lessons = store.snapshot.lessons.value {
                    if let tuition = lessons.range(of: #"Total paper losses logged: (\$[\-\d,.]+)"#,
                                                   options: .regularExpression)
                        .map({ String(lessons[$0]).replacingOccurrences(of: "Total paper losses logged: ", with: "") }) {
                        StatTile("Tuition paid", tuition,
                                 detail: "every paper loss, logged with its root cause",
                                 color: theme.negative)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    Text(LocalizedStringKey(lessons))    // lessons.md renders as markdown
                        .font(.callout)
                        .deskCard()
                        .textSelection(.enabled)
                } else {
                    ContentUnavailableView("No lessons file", systemImage: "book.closed")
                }
            }
            .padding()
        }
    }
}

// MARK: - Ops health

struct OpsHealthScreen: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Did every lane run today?").font(.title3.weight(.semibold))

                Text("launchd").font(.headline).padding(.top, 2)
                ForEach(store.snapshot.ops) { job in
                    HStack(spacing: 12) {
                        statusIcon(job.status)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(job.label).font(.callout.weight(.medium))
                            Text(statusText(job.status)).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                    }
                    .deskCard()
                }
                Text("Evidence: runlog `=== done ===` lines (scan uses scan_summary.txt mtime). Overdue = 45 min past the launchd slot with no run.")
                    .font(.caption2).foregroundStyle(.secondary)

                llmBudgetSection
                gatewaySection
            }
            .padding()
        }
    }

    /// Free-tier LLM burn. Refreshed by live_pulse.sh every 15 min, so unlike most of this
    /// screen it is genuinely live.
    @ViewBuilder
    private var llmBudgetSection: some View {
        if let llm = store.snapshot.radarBridge.value?.llmCapacity {
            Text("PolyLLM token budget").font(.headline).padding(.top, 6)
            if llm.ok {
                HStack(spacing: 18) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("CALLS TODAY").sectionHeader()
                        Text("\(llm.callsToday)").font(.callout.weight(.semibold)).monospacedDigit()
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        Text("TOKENS TODAY").sectionHeader()
                        Text(Fmt.compact(Double(llm.dailyTokensUsed)))
                            .font(.callout.weight(.semibold)).monospacedDigit()
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        Text("AGAINST CAPS").sectionHeader()
                        Text("\(Fmt.compact(Double(llm.dailyTokensUsedCapped))) / \(Fmt.compact(Double(llm.dailyTokenBudget)))")
                            .font(.callout.weight(.semibold)).monospacedDigit()
                    }
                    Spacer()
                }
                if llm.dailyTokenBudget > 0 {
                    ProgressView(value: min(Double(llm.dailyTokensUsedCapped) / Double(llm.dailyTokenBudget), 1.0))
                        .tint(theme.positive)
                }
                Text("Only providers declaring a provider-level daily cap count toward the bar; "
                     + "gemini and groq are capped per-model, so their burn shows in TOKENS TODAY only.")
                    .font(.caption2).foregroundStyle(.secondary)
            } else {
                Label(llm.error ?? "PolyLLM shim unreachable", systemImage: "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(theme.negative)
            }
        }
    }

    // MARK: - OpenClaw gateway (the desk's second scheduler)

    @ViewBuilder
    private var gatewaySection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text("OpenClaw gateway").font(.headline)
                StalenessBadge(store.snapshot.cronJobs.freshness())
            }
            Text("The desk's OTHER scheduler. These lanes feed the digest too — when they fail, the digest prints “⏳ stale”, which reads like the lane found nothing rather than never ran.")
                .font(.caption).foregroundStyle(.secondary)

            if let jobs = store.snapshot.cronJobs.value, !jobs.isEmpty {
                let failures = jobs.liveFailures
                let enabled = jobs.enabledJobs

                HStack(spacing: 12) {
                    StatTile("Enabled", "\(enabled.count)", detail: "of \(jobs.count) jobs")
                    StatTile("Failing", "\(failures.count)",
                             detail: failures.isEmpty ? "all green" : "last run errored",
                             color: failures.isEmpty ? theme.positive : theme.negative)
                }

                // The silent failures come FIRST — a green cron with a dead lane is worse than
                // a red one, because nothing else on the board will ever mention it.
                let silent = store.snapshot.silentCronFailures
                if !silent.isEmpty {
                    VStack(alignment: .leading, spacing: 5) {
                        Label("\(silent.count) cron(s) report ok but produced nothing",
                              systemImage: "eye.trianglebadge.exclamationmark")
                            .font(.callout.weight(.semibold)).foregroundStyle(theme.negative)
                        Text("`status: ok` means the agent replied, not that the work landed. These are judged on whether the artifact actually changed.")
                            .font(.caption2).foregroundStyle(.secondary)
                        ForEach(silent) { r in
                            if case .producedNothing(let staleBy) = r.outcome {
                                Text("\(r.jobName) — \(r.artifact ?? "?") is \(Int(staleBy / 3600))h older than the run that claimed success")
                                    .font(.caption).foregroundStyle(theme.negative)
                                    .lineLimit(2)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
                    .background(theme.negative.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(theme.negative.opacity(0.35)))
                }

                // Failures first — everything else is noise when something is down.
                ForEach(failures) { job in cronRow(job, failing: true) }
                ForEach(enabled.filter { !$0.isLiveFailure }) { job in cronRow(job, failing: false) }
            } else if let error = store.snapshot.cronJobs.error {
                Label(error, systemImage: "questionmark.circle")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Text("No gateway state found (~/.openclaw/state/openclaw.sqlite).")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .deskCard()
    }

    private func cronRow(_ job: CronJobHealth, failing: Bool) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: failing ? "xmark.circle.fill" : "checkmark.circle.fill")
                .foregroundStyle(failing ? theme.negative : theme.positive)
            VStack(alignment: .leading, spacing: 2) {
                Text(job.name).font(.callout.weight(.medium))
                HStack(spacing: 6) {
                    if let days = job.daysSinceRun() {
                        Text(days == 0 ? "ran today" : "\(days)d ago")
                            .font(.caption2).foregroundStyle(days > 2 ? theme.warn : .secondary)
                    }
                    if let schedule = job.scheduleExpr {
                        Text(schedule).font(.caption2.monospaced()).foregroundStyle(.secondary)
                            .lineLimit(1).truncationMode(.tail)
                    }
                }
                if failing, let error = job.shortError {
                    Text(error)
                        .font(.caption2).foregroundStyle(theme.negative)
                        .lineLimit(2).textSelection(.enabled)
                }
            }
            Spacer(minLength: 4)
        }
        .padding(.vertical, 3)
    }

    @ViewBuilder
    private func statusIcon(_ status: JobStatus) -> some View {
        switch status {
        case .ranToday:
            Image(systemName: "checkmark.circle.fill").foregroundStyle(theme.positive).font(.title3)
        case .expectedLater:
            Image(systemName: "clock").foregroundStyle(.secondary).font(.title3)
        case .overdue:
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(theme.warn).font(.title3)
        case .staleDays:
            Image(systemName: "zzz").foregroundStyle(.secondary).font(.title3)
        case .unknown:
            Image(systemName: "questionmark.circle").foregroundStyle(.secondary).font(.title3)
        }
    }

    private func statusText(_ status: JobStatus) -> String {
        switch status {
        case .ranToday(let doneAt): "ran today — done \(doneAt)"
        case .expectedLater(let at): "expected at \(at)"
        case .overdue(let scheduled): "OVERDUE — was scheduled \(scheduled)"
        case .staleDays(let days): "last ran \(days)d ago (auxiliary)"
        case .unknown: "no evidence found"
        }
    }
}
