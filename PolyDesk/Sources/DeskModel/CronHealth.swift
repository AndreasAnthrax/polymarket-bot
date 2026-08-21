import Foundation

/// The desk runs on TWO schedulers, and PolyDesk could only see one of them.
///
/// launchd owns scan/strategyv2/digest/nocarry/cbintel/backfill — those the Ops board already
/// watched via runlogs. The OpenClaw gateway owns a second fleet (LP-reward, crypto-toxicity,
/// climate-baseline, arb-monitor, directional-news, the morning brief). When that fleet broke in
/// August — a dead model fallback chain took out every job inheriting the default — nothing in the
/// app noticed. The digest just printed "⏳ stale" for the affected lanes, which reads as "the lane
/// found nothing" rather than "the lane never ran".
///
/// Those stale lines map 1:1 onto gateway-driven lanes. This type closes that blind spot by
/// reading the gateway's own run log, so a lane that DIDN'T RUN is visually distinct from a lane
/// that ran and found nothing.
public struct CronJobHealth: Equatable, Sendable, Identifiable {
    public var jobID: String
    public var name: String
    public var enabled: Bool
    /// Last run's status as the gateway recorded it — "ok", "error", or nil if it never ran.
    public var status: String?
    public var lastRunAt: Date?
    public var nextRunAt: Date?
    public var error: String?
    public var scheduleExpr: String?
    public var model: String?
    public var durationMS: Int?

    public var id: String { jobID }

    public var isError: Bool { (status?.lowercased() ?? "") == "error" }
    public var isOK: Bool { (status?.lowercased() ?? "") == "ok" }
    /// Disabled jobs keep whatever status they had when they were switched off. That is history,
    /// not a live failure, so the board must not raise it as one.
    public var isLiveFailure: Bool { enabled && isError }

    /// First line of the error, trimmed — gateway errors often carry a multi-line tail.
    public var shortError: String? {
        guard let error, !error.isEmpty else { return nil }
        let line = error.split(separator: "\n").first.map(String.init) ?? error
        return line.trimmingCharacters(in: .whitespaces)
    }

    public func daysSinceRun(now: Date = .now, calendar: Calendar = .current) -> Int? {
        guard let lastRunAt else { return nil }
        return calendar.dateComponents([.day], from: calendar.startOfDay(for: lastRunAt),
                                       to: calendar.startOfDay(for: now)).day
    }

    public init(jobID: String, name: String, enabled: Bool, status: String?,
                lastRunAt: Date?, nextRunAt: Date?, error: String?,
                scheduleExpr: String?, model: String?, durationMS: Int?) {
        self.jobID = jobID
        self.name = name
        self.enabled = enabled
        self.status = status
        self.lastRunAt = lastRunAt
        self.nextRunAt = nextRunAt
        self.error = error
        self.scheduleExpr = scheduleExpr
        self.model = model
        self.durationMS = durationMS
    }
}

extension Array where Element == CronJobHealth {
    /// Enabled jobs whose last run failed — the only ones that warrant attention.
    public var liveFailures: [CronJobHealth] { filter(\.isLiveFailure) }
    public var enabledJobs: [CronJobHealth] { filter(\.enabled) }
}
