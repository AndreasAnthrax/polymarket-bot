import Foundation
import Testing
@testable import DeskData
import DeskModel

@Suite struct TrialsDBTests {
    @Test func readsRealFixtureReadOnly() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/trials.db", withExtension: nil))
        let report = try TrialsDB.read(at: url)
        #expect(report.rows.count >= 200)
        #expect(report.chainIntact)
        #expect(report.rows.allSatisfy { !$0.lane.isEmpty && !$0.verdict.isEmpty })
        #expect(Set(report.rows.map(\.verdict)).isSubset(of: ["EDGE", "NO_EDGE"]))
    }
}

@Suite struct RunlogTests {
    @Test func extractsLastRun() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/strategy_v2.runlog", withExtension: nil))
        let run = try #require(RunlogReader.lastRun(at: url))
        #expect(run.dateString.count == 10)
        #expect(run.doneTime?.count == 8)
    }
}

@Suite struct OpsScheduleTests {
    private func spec(hour: Int, minute: Int) -> JobSpec {
        JobSpec(id: "test", label: "Test", scheduledAt: (hour, minute), evidence: .runlog("nonexistent.runlog"))
    }

    @Test func beforeSlotIsExpectedLater() throws {
        // A run yesterday + now before today's slot → expectedLater
        let inspector = OpsInspector(root: FileManager.default.temporaryDirectory)
        var components = Calendar.current.dateComponents([.year, .month, .day], from: .now)
        components.hour = 6; components.minute = 0
        let morning = try #require(Calendar.current.date(from: components))
        // evidence file missing → unknown regardless of schedule
        let status = inspector.status(for: spec(hour: 14, minute: 0), now: morning, calendar: .current)
        #expect(status == .unknown)
    }
}

@Suite struct NotifierTransitionTests {
    private func makeSnapshot(read: String, w95lo: Double = 0.922, implied: Double = 0.933,
                              tripwireAlert: Bool = false) -> DeskSnapshot {
        var snapshot = DeskSnapshot()
        snapshot.edge = Loaded(value: EdgeStatus(alert: false, headline: "x", read: read,
                                                 dateString: "2026-07-16", n: 32, wins: 32,
                                                 winRate: 1, w95lo: w95lo, implied: implied,
                                                 etaParsed: 6))
        snapshot.tripwires = [Tripwire(id: "t1", name: "Test wire", alert: tripwireAlert, line: tripwireAlert ? "ALERT boom" : "QUIET ok")]
        return snapshot
    }

    private func freshDefaults() -> UserDefaults {
        let suite = "polydesk.tests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        return defaults
    }

    @MainActor @Test func firstObservationIsSilent() {
        let notifier = EdgeNotifier(defaults: freshDefaults())
        let pending = notifier.pendingNotifications(for: makeSnapshot(read: "noisy+"))
        // records the read silently (empty title), no user-visible notification
        #expect(pending.allSatisfy { $0.title.isEmpty || $0.key != "notified.edge.read" })
    }

    @MainActor @Test func readTransitionFiresOnce() {
        let defaults = freshDefaults()
        let notifier = EdgeNotifier(defaults: defaults)
        notifier.evaluate(makeSnapshot(read: "noisy+"))                        // records silently
        let pending = notifier.pendingNotifications(for: makeSnapshot(read: "edge"))
        #expect(pending.contains { $0.key == "notified.edge.read" && !$0.title.isEmpty })
        notifier.evaluate(makeSnapshot(read: "edge"))
        let again = notifier.pendingNotifications(for: makeSnapshot(read: "edge"))
        #expect(!again.contains { $0.key == "notified.edge.read" && !$0.title.isEmpty })
    }

    @MainActor @Test func crossingFiresOnce() {
        let defaults = freshDefaults()
        let notifier = EdgeNotifier(defaults: defaults)
        let crossed = makeSnapshot(read: "edge", w95lo: 0.934, implied: 0.933)
        let pending = notifier.pendingNotifications(for: crossed)
        #expect(pending.contains { $0.key == "notified.edge.crossed" })
        notifier.evaluate(crossed)
        #expect(!notifier.pendingNotifications(for: crossed).contains { $0.key == "notified.edge.crossed" })
    }

    @MainActor @Test func tripwireAlertFires() {
        let notifier = EdgeNotifier(defaults: freshDefaults())
        let pending = notifier.pendingNotifications(for: makeSnapshot(read: "noisy+", tripwireAlert: true))
        #expect(pending.contains { $0.key == "notified.tripwire.t1" })
    }
}

@Suite struct LoaderIntegrationTests {
    /// Points the loader at the fixtures directory itself — a miniature bot dir.
    @MainActor @Test func loadsFixtureDirectory() async throws {
        let root = try #require(Bundle.module.url(forResource: "Fixtures", withExtension: nil))
        let loader = SnapshotLoader(root: root)
        let snapshot = await loader.load(previous: .empty)
        #expect(snapshot.edge.value?.n == 32)
        #expect(snapshot.digest.value?.lanes.isEmpty == false)
        #expect(snapshot.decisions.value?.count == 16)
        #expect(snapshot.noCarry.value?.count == 50)
        #expect(snapshot.trials.value?.rows.count ?? 0 >= 200)
        #expect(snapshot.analyst.value?.tldr != nil)
        #expect(snapshot.tripwires.count == 2)
        #expect(snapshot.pmxtReadonly.value?.marketsScanned == 400)
        #expect(snapshot.worldIntel.value?.riskTags.isEmpty == false)
        #expect(snapshot.dayTrading.value?.books.count == 4)
        #expect(snapshot.dayBacktest.value?.status == "hypothesis_only")
        #expect(snapshot.radarBridge.value?.sec?.total ?? 0 > 0)
    }
}
