import Foundation
import SQLite3
import Testing
@testable import DeskData
import DeskModel

/// Builds a throwaway DB with the gateway's real `cron_jobs` / `cron_run_logs` shape, so the SQL
/// (including the latest-run-per-job correlated subqueries) is exercised for real without reading
/// the user's live gateway state.
private func makeFixtureDB() throws -> URL {
    let url = FileManager.default.temporaryDirectory
        .appendingPathComponent("polydesk-cron-\(UUID().uuidString).sqlite")
    var db: OpaquePointer?
    #expect(sqlite3_open(url.path, &db) == SQLITE_OK)
    defer { sqlite3_close(db) }

    let schema = """
    CREATE TABLE cron_jobs (store_key TEXT NOT NULL, job_id TEXT NOT NULL, name TEXT NOT NULL,
      enabled INTEGER NOT NULL, schedule_expr TEXT, next_run_at_ms INTEGER,
      PRIMARY KEY (store_key, job_id));
    CREATE TABLE cron_run_logs (store_key TEXT NOT NULL, job_id TEXT NOT NULL, seq INTEGER NOT NULL,
      ts INTEGER NOT NULL, status TEXT, error TEXT, model TEXT, duration_ms INTEGER,
      PRIMARY KEY (store_key, job_id, seq));

    INSERT INTO cron_jobs VALUES ('d','lp','MARKET LP-reward scan daily',1,'cron 30 9 * * *',null);
    INSERT INTO cron_jobs VALUES ('d','jarvis','JARVIS daily brief v3',1,'cron 0 7 * * *',null);
    INSERT INTO cron_jobs VALUES ('d','old','Polymarket daily digest',0,'cron 45 14 * * *',null);
    INSERT INTO cron_jobs VALUES ('d','never','Never run job',1,'cron 0 1 * * *',null);

    -- lp: failed once, then recovered. The reader must report the LATEST run, not the worst.
    INSERT INTO cron_run_logs VALUES ('d','lp',1,1000,'error','All models failed (3)','gpt',10);
    INSERT INTO cron_run_logs VALUES ('d','lp',2,2000,'ok',null,'gpt-5.5',20);
    -- jarvis: still failing, multi-line error
    INSERT INTO cron_run_logs VALUES ('d','jarvis',1,3000,'error',
      'Agent could not generate a response.
    Note: some tool actions may have run.','gpt-5.5',30);
    -- old: disabled, last run errored long ago -> history, NOT a live failure
    INSERT INTO cron_run_logs VALUES ('d','old',1,500,'error','job execution timed out','gpt',40);
    """
    var errmsg: UnsafeMutablePointer<CChar>?
    #expect(sqlite3_exec(db, schema, nil, nil, &errmsg) == SQLITE_OK)
    if let errmsg { Issue.record("fixture: \(String(cString: errmsg))"); sqlite3_free(errmsg) }
    return url
}

@Suite struct OpenClawCronDBTests {
    @Test func readsLatestRunPerJob() throws {
        let url = try makeFixtureDB()
        defer { try? FileManager.default.removeItem(at: url) }
        let jobs = try OpenClawCronDB.read(at: url)

        #expect(jobs.count == 4)
        let lp = try #require(jobs.first { $0.jobID == "lp" })
        // seq 2 (ok) supersedes seq 1 (error)
        #expect(lp.isOK)
        #expect(lp.error == nil)
        #expect(lp.model == "gpt-5.5")
        #expect(lp.scheduleExpr == "cron 30 9 * * *")
    }

    @Test func disabledJobWithOldErrorIsNotALiveFailure() throws {
        let url = try makeFixtureDB()
        defer { try? FileManager.default.removeItem(at: url) }
        let jobs = try OpenClawCronDB.read(at: url)

        let old = try #require(jobs.first { $0.jobID == "old" })
        #expect(old.isError)          // it did error…
        #expect(!old.isLiveFailure)   // …but it's switched off, so the board must stay quiet
        #expect(jobs.liveFailures.map(\.jobID) == ["jarvis"])
        #expect(jobs.enabledJobs.count == 3)
    }

    @Test func jobThatNeverRanHasNoStatus() throws {
        let url = try makeFixtureDB()
        defer { try? FileManager.default.removeItem(at: url) }
        let jobs = try OpenClawCronDB.read(at: url)

        let never = try #require(jobs.first { $0.jobID == "never" })
        #expect(never.status == nil)
        #expect(never.lastRunAt == nil)
        #expect(never.daysSinceRun() == nil)
        #expect(!never.isLiveFailure)   // never-run is not a failure
    }

    @Test func shortErrorTakesFirstLineOnly() throws {
        let url = try makeFixtureDB()
        defer { try? FileManager.default.removeItem(at: url) }
        let jobs = try OpenClawCronDB.read(at: url)

        let jarvis = try #require(jobs.first { $0.jobID == "jarvis" })
        let short = try #require(jarvis.shortError)
        #expect(short == "Agent could not generate a response.")
        #expect(!short.contains("\n"))
    }

    @Test func missingDatabaseDegradesToThrow() {
        // The gateway DB belongs to another app: absent must be a clean throw the loader can
        // swallow, never a crash.
        let missing = FileManager.default.temporaryDirectory
            .appendingPathComponent("definitely-not-here-\(UUID().uuidString).sqlite")
        #expect(throws: (any Error).self) { try OpenClawCronDB.read(at: missing) }
    }

    @Test func honoursEnvironmentOverride() {
        let overridden = OpenClawCronDB.defaultURL(environment: ["POLYDESK_OPENCLAW_STATE": "/tmp/x.sqlite"])
        #expect(overridden.path == "/tmp/x.sqlite")
        let fallback = OpenClawCronDB.defaultURL(environment: [:])
        #expect(fallback.path.hasSuffix(".openclaw/state/openclaw.sqlite"))
    }
}

@Suite struct OpsScheduleDriftTests {
    /// The digest moved 13:20 → 14:15 on 2026-08-14 so it runs AFTER the 14:00 NO-carry job.
    /// If this drifts back, the digest silently reports NO-carry as stale every day.
    @Test func digestRunsAfterNoCarry() throws {
        let digest = try #require(JobSpec.daily.first { $0.id == "digest" }?.scheduledAt)
        let noCarry = try #require(JobSpec.daily.first { $0.id == "nocarry" }?.scheduledAt)
        let digestMinutes = digest.hour * 60 + digest.minute
        let noCarryMinutes = noCarry.hour * 60 + noCarry.minute
        #expect(digestMinutes > noCarryMinutes)
    }

    @Test func everyDailySpecHasASlotAndEvidence() {
        for spec in JobSpec.daily {
            #expect(spec.scheduledAt != nil, "\(spec.id) has no slot")
            #expect(!spec.label.isEmpty)
        }
        #expect(JobSpec.daily.map(\.id).contains("cbintel"))
    }
}

@Suite struct DeskHealthSurfacingTests {
    private func job(_ id: String, _ status: JobStatus) -> JobHealth {
        JobHealth(id: id, label: id, status: status)
    }

    private func cron(_ id: String, enabled: Bool, status: String?) -> CronJobHealth {
        CronJobHealth(jobID: id, name: id, enabled: enabled, status: status,
                      lastRunAt: .now, nextRunAt: nil, error: status == "error" ? "boom" : nil,
                      scheduleExpr: nil, model: nil, durationMS: nil)
    }

    @Test func countsDownLanesAcrossBothSchedulers() {
        let snapshot = DeskSnapshot(
            ops: [job("scan", .ranToday(doneAt: "08:05")),
                  job("digest", .overdue(scheduled: "14:15"))],
            cronJobs: Loaded(value: [cron("a", enabled: true, status: "error"),
                                     cron("b", enabled: true, status: "ok"),
                                     cron("c", enabled: false, status: "error")]))
        // 1 overdue launchd + 1 live gateway failure. The disabled job must NOT count.
        #expect(snapshot.overdueJobs.count == 1)
        #expect(snapshot.failingCronJobs.count == 1)
        #expect(snapshot.lanesDown == 2)
    }

    @Test func healthyDeskReportsNothingDown() {
        let snapshot = DeskSnapshot(
            ops: [job("scan", .ranToday(doneAt: "08:05")),
                  job("nocarry", .expectedLater(at: "14:00"))],
            cronJobs: Loaded(value: [cron("a", enabled: true, status: "ok")]))
        #expect(snapshot.lanesDown == 0)
    }

    @Test func absentGatewayDataIsNotAFailure() {
        // No gateway DB (or a busy writer) must read as "unknown", never as lanes being down.
        let snapshot = DeskSnapshot(ops: [job("scan", .ranToday(doneAt: "08:05"))], cronJobs: .empty)
        #expect(snapshot.failingCronJobs.isEmpty)
        #expect(snapshot.lanesDown == 0)
    }
}

@Suite struct CronArtifactCorrelationTests {
    private func job(_ name: String, status: String?, ranHoursAgo: Double?,
                     enabled: Bool = true) -> CronJobHealth {
        CronJobHealth(jobID: name, name: name, enabled: enabled, status: status,
                      lastRunAt: ranHoursAgo.map { Date(timeIntervalSinceNow: -$0 * 3600) },
                      nextRunAt: nil, error: status == "error" ? "boom" : nil,
                      scheduleExpr: nil, model: nil, durationMS: nil)
    }
    private func ago(_ hours: Double) -> Date { Date(timeIntervalSinceNow: -hours * 3600) }

    @Test func catchesGreenCronWithDeadLane() {
        // The real 2026-08-21 case: LP-reward ran 8h ago reporting ok, lp_brief.txt was 32h old.
        let results = CronArtifact.correlate(
            jobs: [job("MARKET LP-reward scan daily", status: "ok", ranHoursAgo: 8)],
            artifactTimes: ["lp_brief.txt": ago(32)])
        let r = results[0]
        #expect(r.artifact == "lp_brief.txt")
        #expect(r.outcome.isSilentFailure)
        if case .producedNothing(let staleBy) = r.outcome {
            #expect(abs(staleBy - 24 * 3600) < 120)   // artifact 24h older than the run
        } else {
            Issue.record("expected producedNothing, got \(r.outcome)")
        }
        #expect(results.silentFailures.count == 1)
    }

    @Test func freshArtifactIsHealthy() {
        let results = CronArtifact.correlate(
            jobs: [job("MARKET crypto-toxicity measure daily", status: "ok", ranHoursAgo: 3)],
            artifactTimes: ["toxicity_brief.txt": ago(3.2)])
        #expect(results[0].outcome == .healthy)
        #expect(results.silentFailures.isEmpty)
    }

    @Test func graceAbsorbsWriteDuringRun() {
        // cron_run_logs.ts is the run END; the artifact is written partway through, so it is
        // legitimately a bit older. A slow script must not read as a silent failure.
        let results = CronArtifact.correlate(
            jobs: [job("MARKET LP-reward scan daily", status: "ok", ranHoursAgo: 1)],
            artifactTimes: ["lp_brief.txt": ago(1.4)])
        #expect(results[0].outcome == .healthy)
    }

    @Test func erroringCronIsNotReclassified() {
        // Already loud via failingCronJobs — this correlation must not double-count it.
        let results = CronArtifact.correlate(
            jobs: [job("MARKET LP-reward scan daily", status: "error", ranHoursAgo: 2)],
            artifactTimes: ["lp_brief.txt": ago(99)])
        #expect(results[0].outcome == .failing)
        #expect(results.silentFailures.isEmpty)
    }

    @Test func unmappedAndDisabledAreNotAccusations() {
        let results = CronArtifact.correlate(
            jobs: [job("Gateway error watchdog", status: "ok", ranHoursAgo: 1),
                   job("MARKET LP-reward scan daily", status: "ok", ranHoursAgo: 1, enabled: false),
                   job("MARKET LP-reward scan daily", status: nil, ranHoursAgo: nil)],
            artifactTimes: [:])
        #expect(results.allSatisfy { $0.outcome == .unverifiable })
        #expect(results.problems.isEmpty)
    }

    @Test func missingArtifactIsItsOwnState() {
        let results = CronArtifact.correlate(
            jobs: [job("MARKET LP-reward scan daily", status: "ok", ranHoursAgo: 1)],
            artifactTimes: [:])
        #expect(results[0].outcome == .artifactMissing)
        #expect(results[0].outcome.isProblem)
        #expect(!results[0].outcome.isSilentFailure)   // distinct from the ok-but-stale lie
    }

    @Test func mappingResolvesByNameFragment() {
        #expect(CronArtifact.artifact(for: "MARKET LP-reward scan daily") == "lp_brief.txt")
        #expect(CronArtifact.artifact(for: "MARKET crypto-toxicity measure daily") == "toxicity_brief.txt")
        #expect(CronArtifact.artifact(for: "CARETAKER weekly digest") == nil)
    }

    @Test func silentFailuresCountTowardLanesDown() {
        let snapshot = DeskSnapshot(
            cronJobs: Loaded(value: [job("MARKET LP-reward scan daily", status: "ok", ranHoursAgo: 8)]),
            artifactTimes: ["lp_brief.txt": ago(32)])
        // The cron is green, so failingCronJobs sees nothing — yet the lane IS down.
        #expect(snapshot.failingCronJobs.isEmpty)
        #expect(snapshot.silentCronFailures.count == 1)
        #expect(snapshot.lanesDown == 1)
    }
}
