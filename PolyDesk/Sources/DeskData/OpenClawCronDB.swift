import Foundation
import SQLite3
import DeskModel

/// Read-only reader for the OpenClaw gateway's cron state (`~/.openclaw/state/openclaw.sqlite`).
///
/// Same discipline as `TrialsDB`: open `mode=ro` via URI (NOT `immutable=1` — the gateway is a live
/// WAL writer, and ignoring the WAL would read stale or torn state), set a busy timeout, and let the
/// caller keep the previous value on SQLITE_BUSY.
///
/// This DB belongs to another application. It is read defensively and treated as optional: a
/// missing file, a schema change, or a busy writer must degrade to "no cron data" and never break
/// the rest of the app.
public enum OpenClawCronDB {
    /// `~/.openclaw/state/openclaw.sqlite`, overridable for tests via POLYDESK_OPENCLAW_STATE.
    public static func defaultURL(
        environment: [String: String] = ProcessInfo.processInfo.environment
    ) -> URL {
        if let override = environment["POLYDESK_OPENCLAW_STATE"], !override.isEmpty {
            return URL(fileURLWithPath: (override as NSString).expandingTildeInPath)
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".openclaw/state/openclaw.sqlite")
    }

    /// Latest run per job, joined onto the job definition. Correlated subqueries rather than a
    /// window function: they ride `idx_cron_run_logs_job_status` and keep this cheap on every
    /// 60s refresh.
    private static let sql = """
    SELECT j.job_id, j.name, j.enabled, j.schedule_expr, j.next_run_at_ms,
           (SELECT r.status     FROM cron_run_logs r
             WHERE r.store_key = j.store_key AND r.job_id = j.job_id
             ORDER BY r.ts DESC LIMIT 1),
           (SELECT r.ts         FROM cron_run_logs r
             WHERE r.store_key = j.store_key AND r.job_id = j.job_id
             ORDER BY r.ts DESC LIMIT 1),
           (SELECT r.error      FROM cron_run_logs r
             WHERE r.store_key = j.store_key AND r.job_id = j.job_id
             ORDER BY r.ts DESC LIMIT 1),
           (SELECT r.model      FROM cron_run_logs r
             WHERE r.store_key = j.store_key AND r.job_id = j.job_id
             ORDER BY r.ts DESC LIMIT 1),
           (SELECT r.duration_ms FROM cron_run_logs r
             WHERE r.store_key = j.store_key AND r.job_id = j.job_id
             ORDER BY r.ts DESC LIMIT 1)
    FROM cron_jobs j
    ORDER BY j.name
    """

    public static func read(at url: URL) throws -> [CronJobHealth] {
        guard FileManager.default.fileExists(atPath: url.path) else {
            throw ParseError("no OpenClaw state DB at \(url.path)")
        }
        var db: OpaquePointer?
        guard sqlite3_open_v2("file:\(url.path)?mode=ro", &db,
                              SQLITE_OPEN_READONLY | SQLITE_OPEN_URI, nil) == SQLITE_OK,
              let db else {
            defer { sqlite3_close(db) }
            throw ParseError("cannot open openclaw.sqlite read-only")
        }
        defer { sqlite3_close(db) }
        sqlite3_busy_timeout(db, 500)

        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK, let stmt else {
            // A gateway upgrade that renames these tables lands here — degrade, don't crash.
            throw ParseError("openclaw cron: prepare failed (\(String(cString: sqlite3_errmsg(db))))")
        }
        defer { sqlite3_finalize(stmt) }

        func text(_ column: Int32) -> String? {
            sqlite3_column_type(stmt, column) == SQLITE_NULL
                ? nil : sqlite3_column_text(stmt, column).map { String(cString: $0) }
        }
        func int(_ column: Int32) -> Int? {
            sqlite3_column_type(stmt, column) == SQLITE_NULL
                ? nil : Int(sqlite3_column_int64(stmt, column))
        }
        /// Gateway stores epoch MILLIseconds.
        func date(_ column: Int32) -> Date? {
            int(column).map { Date(timeIntervalSince1970: Double($0) / 1000) }
        }

        var jobs: [CronJobHealth] = []
        while true {
            let step = sqlite3_step(stmt)
            if step == SQLITE_ROW {
                jobs.append(CronJobHealth(
                    jobID: text(0) ?? "",
                    name: text(1) ?? "(unnamed)",
                    enabled: (int(2) ?? 0) != 0,
                    status: text(5),
                    lastRunAt: date(6),
                    nextRunAt: date(4),
                    error: text(7),
                    scheduleExpr: text(3),
                    model: text(8),
                    durationMS: int(9)))
            } else if step == SQLITE_DONE {
                break
            } else {
                throw ParseError("openclaw cron: busy/error (step=\(step))")
            }
        }
        return jobs
    }
}
