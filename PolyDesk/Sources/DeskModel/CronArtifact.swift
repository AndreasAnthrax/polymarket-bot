import Foundation

/// Cross-checks each gateway cron against the file it is supposed to produce.
///
/// A cron's `status` only reports whether the AGENT replied — not whether the work landed. Three
/// separate lanes have now lied this way: JARVIS returned empty text, smart_money detached with
/// `nohup … & disown`, and on 2026-08-21 both LP-reward and crypto-toxicity reported `ok` while
/// their briefs sat 32h and 29h stale. Running the toxicity script by hand took 4s and exited 0 —
/// the script was never the problem, the relay was.
///
/// So `ok` is not evidence. The evidence is: **did the artifact change after the run said it
/// succeeded?** That is the only check that catches this class rather than one lane at a time.
public enum CronArtifact {

    /// Cron display-name fragment → the file that run is supposed to refresh.
    ///
    /// Derived from the crons' own payloads, not guessed. Deliberately partial: a cron with no
    /// entry reports `.unmapped` (cannot verify) rather than being assumed healthy OR broken —
    /// inventing a mapping would manufacture false alarms, which is how a health board loses
    /// its credibility.
    public static let mapping: [(nameFragment: String, artifact: String)] = [
        ("LP-reward",        "lp_brief.txt"),
        ("crypto-toxicity",  "toxicity_brief.txt"),
        ("directional-news", "news_brief.txt"),
        ("morning brief",    "scan_summary.txt"),
        ("forecast loop",    "brier_ledger.jsonl"),
    ]

    public static func artifact(for jobName: String) -> String? {
        let lowered = jobName.lowercased()
        return mapping.first { lowered.contains($0.nameFragment.lowercased()) }?.artifact
    }

    /// What a cron is ACTUALLY doing, judged on output rather than on self-report.
    public enum Outcome: Equatable, Sendable {
        /// Ran, and the artifact moved with it.
        case healthy
        /// **The lie.** Cron says ok; the artifact predates the run that claimed success.
        case producedNothing(staleBy: TimeInterval)
        /// Cron itself reported an error — already visible without this correlation.
        case failing
        /// Mapped, ran, but the artifact does not exist at all.
        case artifactMissing
        /// No artifact mapping, or never ran — cannot judge. Not an accusation.
        case unverifiable

        public var isProblem: Bool {
            switch self {
            case .producedNothing, .failing, .artifactMissing: true
            case .healthy, .unverifiable: false
            }
        }

        /// True only for the failure this type exists to catch — a green cron with a dead lane.
        public var isSilentFailure: Bool {
            if case .producedNothing = self { return true }
            return false
        }
    }

    public struct Result: Equatable, Sendable, Identifiable {
        public var jobID: String
        public var jobName: String
        public var artifact: String?
        public var outcome: Outcome
        public var lastRun: Date?
        public var artifactModified: Date?

        public var id: String { jobID }

        public init(jobID: String, jobName: String, artifact: String?, outcome: Outcome,
                    lastRun: Date?, artifactModified: Date?) {
            self.jobID = jobID
            self.jobName = jobName
            self.artifact = artifact
            self.outcome = outcome
            self.lastRun = lastRun
            self.artifactModified = artifactModified
        }
    }

    /// Grace window subtracted from the run timestamp before comparing.
    ///
    /// `cron_run_logs.ts` is the run's END, while the artifact is written partway through, so the
    /// artifact is legitimately a little OLDER than the recorded timestamp. An hour is deliberately
    /// generous: the failure being hunted shows up as a 24h+ gap, so a wide grace costs nothing in
    /// detection and buys immunity from false alarms on slow scripts.
    public static let grace: TimeInterval = 3600

    public static func correlate(jobs: [CronJobHealth],
                                 artifactTimes: [String: Date],
                                 grace: TimeInterval = grace) -> [Result] {
        jobs.map { job in
            let file = artifact(for: job.name)
            let mtime = file.flatMap { artifactTimes[$0] }

            let outcome: Outcome
            if !job.enabled || job.status == nil {
                outcome = .unverifiable          // off, or never ran — nothing to judge
            } else if job.isError {
                outcome = .failing               // already loud; not this type's job
            } else if file == nil {
                outcome = .unverifiable          // unmapped
            } else if let lastRun = job.lastRunAt {
                if let mtime {
                    let gap = lastRun.timeIntervalSince(mtime)
                    outcome = gap > grace ? .producedNothing(staleBy: gap) : .healthy
                } else {
                    outcome = .artifactMissing
                }
            } else {
                outcome = .unverifiable
            }

            return Result(jobID: job.jobID, jobName: job.name, artifact: file,
                          outcome: outcome, lastRun: job.lastRunAt, artifactModified: mtime)
        }
    }
}

extension Array where Element == CronArtifact.Result {
    /// Green crons whose lane is actually dead — the whole point of this correlation.
    public var silentFailures: [CronArtifact.Result] { filter(\.outcome.isSilentFailure) }
    public var problems: [CronArtifact.Result] { filter(\.outcome.isProblem) }
}
