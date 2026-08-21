import Foundation

/// A scheduled launchd job the Ops board watches.
public struct JobSpec: Equatable, Sendable, Identifiable {
    public enum Evidence: Equatable, Sendable {
        case runlog(String)     // runlog file name — read header date + last done-line
        case fileMtime(String)  // no runlog (scan) — use output file's mtime
    }

    public var id: String
    public var label: String
    /// Scheduled local time (hour, minute); nil = auxiliary job with no daily expectation.
    public var scheduledAt: (hour: Int, minute: Int)?
    public var evidence: Evidence

    public init(id: String, label: String, scheduledAt: (hour: Int, minute: Int)?, evidence: Evidence) {
        self.id = id
        self.label = label
        self.scheduledAt = scheduledAt
        self.evidence = evidence
    }

    public static func == (lhs: JobSpec, rhs: JobSpec) -> Bool {
        lhs.id == rhs.id && lhs.label == rhs.label && lhs.evidence == rhs.evidence
            && lhs.scheduledAt?.hour == rhs.scheduledAt?.hour
            && lhs.scheduledAt?.minute == rhs.scheduledAt?.minute
    }

    /// The desk's daily launchd lanes (re-verified against ~/Library/LaunchAgents 2026-08-17).
    ///
    /// These are only HALF the desk — the OpenClaw gateway runs a second fleet, tracked separately
    /// via `CronJobHealth`. See that type for why the split matters.
    public static let daily: [JobSpec] = [
        JobSpec(id: "scan", label: "Morning scan + calibration", scheduledAt: (8, 0),
                evidence: .fileMtime("scan_summary.txt")),
        JobSpec(id: "strategyv2", label: "Strategy v2 decide/resolve", scheduledAt: (11, 45),
                evidence: .runlog("strategy_v2.runlog")),
        JobSpec(id: "cbintel", label: "CB/powers doc intel", scheduledAt: (12, 45),
                evidence: .runlog("cb_intel.runlog")),
        JobSpec(id: "crypto-taker", label: "BTC-taker tripwire", scheduledAt: (13, 5),
                evidence: .runlog("crypto_taker_tripwire.runlog")),
        JobSpec(id: "nocarry", label: "NO-carry log + edge tripwire", scheduledAt: (14, 0),
                evidence: .runlog("no_carry_logger.runlog")),
        // 2026-08-14: moved 13:20 → 14:15. At 13:20 it ran BEFORE the 14:00 NO-carry job, so
        // `fresh()` (mtime date == today) never saw that day's file and the digest printed
        // "NO-carry ⏳ stale" every single day. Ordering bug, not a lane failure.
        JobSpec(id: "digest", label: "Daily digest + analyst", scheduledAt: (14, 15),
                evidence: .runlog("poly_digest.runlog")),
        // 2026-08-18: weekdays only, and deliberately AFTER the 16:00 close so the session's
        // 5m bars are final and can be replayed. It is the one lane that runs later than the
        // digest, which is why the digest's day-trade line always describes the prior session.
        JobSpec(id: "daytrade", label: "Day-trade lab + learning", scheduledAt: (16, 10),
                evidence: .runlog("day_trade.runlog")),
        // 2026-08-21: migrated off openclaw agent-relay crons, which reported `ok` for a full
        // day while both briefs sat 24h stale. They run via poly_lane_run.sh, which refuses to
        // repost a brief whose mtime did not advance.
        JobSpec(id: "lpreward", label: "LP-reward scan", scheduledAt: (9, 30),
                evidence: .runlog("lp_lane.runlog")),
        JobSpec(id: "toxicity", label: "Crypto toxicity measure", scheduledAt: (12, 30),
                evidence: .runlog("toxicity_lane.runlog")),
        // NOTE: live_pulse.sh is deliberately NOT here. `daily` means "lane with a daily
        // slot to be overdue against", an invariant CronHealthTests enforces. A 15-minute
        // lane has no such slot; its liveness shows up as the freshness of the files it
        // refreshes, and the cadence strip labels those lanes "live · every 15 min".
    ]
}

public enum JobStatus: Equatable, Sendable {
    case ranToday(doneAt: String)      // "14:01:25"
    case expectedLater(at: String)     // "14:00"
    case overdue(scheduled: String)
    case staleDays(Int)
    case unknown
}

public struct JobHealth: Equatable, Sendable, Identifiable {
    public var id: String
    public var label: String
    public var status: JobStatus

    public init(id: String, label: String, status: JobStatus) {
        self.id = id
        self.label = label
        self.status = status
    }
}
