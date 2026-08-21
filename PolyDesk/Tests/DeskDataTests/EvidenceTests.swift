import Foundation
import Testing
@testable import DeskData
import DeskModel

/// The deflation math is a PORT of trials.py, not a reimplementation with license to drift:
/// the bot computes the verdicts, PolyDesk only displays them. If these anchors move, the app is
/// showing a different bar than the one the desk actually gates on.
@Suite struct DeflatedZTests {
    @Test func matchesTrialsPyAnchors() {
        // Values quoted in trials.py:deflated_z's own docstring.
        #expect(abs(Wilson.deflatedZ(N: 1) - 1.6448536) < 1e-4)
        #expect(abs(Wilson.deflatedZ(N: 10) - 2.5758293) < 1e-4)
        #expect(abs(Wilson.deflatedZ(N: 40) - 3.0233407) < 1e-4)
        #expect(abs(Wilson.deflatedZ(N: 200) - 3.4807564) < 1e-4)
    }

    @Test func matchesLiveDeskState() {
        // N=12 families as of 2026-08-17; python trials.deflated_z(12) == 2.638
        #expect(abs(Wilson.deflatedZ(N: 12) - 2.638) < 1e-3)
    }

    @Test func guardsDegenerateN() {
        #expect(Wilson.deflatedZ(N: 0) == Wilson.deflatedZ(N: 1))
        #expect(Wilson.deflatedZ(N: -5) == Wilson.deflatedZ(N: 1))
    }

    @Test func deflationOnlyRaisesTheBar() {
        // More hypotheses can never make a lane's bound easier.
        let plain = Wilson.lowerBoundDeflated(wins: 22, n: 25, N: 1)
        let taxed = Wilson.lowerBoundDeflated(wins: 22, n: 25, N: 130)
        #expect(taxed < plain)
        // Pinned to the live NO-carry book (22/25 events) at today's N.
        #expect(abs(Wilson.lowerBoundDeflated(wins: 22, n: 25, N: 12) - 0.6245) < 1e-3)
    }
}

@Suite struct EvidenceFamilyTests {
    private func row(_ id: Int, _ day: Int, lane: String, test: String, n: Int,
                     verdict: String = "NO_EDGE") -> TrialRow {
        TrialRow(id: id, ts: String(format: "2026-08-%02dT12:00:00+00:00", day),
                 lane: lane, testID: test, n: n, stat: 0.5, verdict: verdict, note: "")
    }

    private func now(_ day: Int) -> Date {
        Evidence.parseTS(String(format: "2026-08-%02dT18:00:00+00:00", day))!
    }

    @Test func detectsStalledSample() {
        // Re-tested daily for 6 days, n frozen at 5 — the qwen3:8b shape.
        let rows = (1...6).map { row($0, $0 + 10, lane: "brier", test: "src=ollama", n: 5) }
        let families = Evidence.families(from: TrialsReport(rows: rows, chainIntact: true),
                                         now: now(16))
        let family = try! #require(families.first)
        #expect(family.runs == 6)
        #expect(family.n == 5)
        #expect(family.motion.isStalled)
        // n never moved, so the stall dates from the first run (Aug 11) to now (Aug 16).
        #expect(family.daysSinceSampleGrew == 5)
        #expect(family.daysTo(n: 100) == nil)   // stalled never arrives
    }

    @Test func measuresAccrualAndProjects() {
        // n climbs 10 → 20 over 10 days = 1/day.
        let rows = (0...10).map { row($0 + 1, $0 + 1, lane: "no_carry", test: "band", n: 10 + $0) }
        let families = Evidence.families(from: TrialsReport(rows: rows, chainIntact: true),
                                         now: now(11))
        let family = try! #require(families.first)
        #expect(family.n == 20)
        if case .accruing(let perDay) = family.motion {
            #expect(abs(perDay - 1.0) < 0.01)
        } else {
            Issue.record("expected accruing, got \(family.motion)")
        }
        #expect(family.daysTo(n: 50) == 30)
    }

    @Test func singleRunHasNoTrend() {
        let families = Evidence.families(from: TrialsReport(rows: [row(1, 5, lane: "x", test: "y", n: 3)],
                                                            chainIntact: true), now: now(6))
        #expect(families.first?.motion == .single)
        #expect(families.first?.daysTo(n: 10) == nil)
    }

    @Test func shortTestStripsParameterSoup() {
        let rows = [row(1, 1, lane: "no_carry", test: "band=0.85-0.97|lookback=14.0|window=3.0", n: 9)]
        let family = try! #require(Evidence.families(from: TrialsReport(rows: rows, chainIntact: true)).first)
        #expect(family.shortTest == "band=0.85-0.97")
    }

    @Test func budgetCountsDistinctFamiliesNotRuns() {
        // Same hypothesis 5×, plus one other → N must be 2, not 6.
        var rows = (1...5).map { row($0, $0, lane: "brier", test: "a", n: 10) }
        rows.append(row(6, 6, lane: "brier", test: "b", n: 4))
        let budget = Evidence.budget(from: TrialsReport(rows: rows, chainIntact: true))
        #expect(budget.families == 2)
        #expect(abs(budget.z - Wilson.deflatedZ(N: 2)) < 1e-9)
    }

    @Test func budgetPricesNewFamilies() {
        let budget = Evidence.Budget(families: 12)
        // Adding families can only cost the existing lanes, never pay them.
        #expect(budget.boundCost(adding: 10, wins: 22, n: 25) > 0)
        #expect(budget.boundCost(adding: 118, wins: 22, n: 25)
                > budget.boundCost(adding: 10, wins: 22, n: 25))
        #expect(budget.z(adding: 0) == budget.z)
    }
}

@Suite struct EvidenceAgainstRealTrialsTests {
    @Test func derivesFamiliesFromTheShippedFixture() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/trials.db", withExtension: nil))
        let report = try TrialsDB.read(at: url)
        let families = Evidence.families(from: report)
        let budget = Evidence.budget(from: report)

        #expect(!families.isEmpty)
        #expect(budget.families == families.count)   // one slot per distinct family
        #expect(budget.z > Wilson.oneSided95)        // any real desk is already paying a tax
        // Every family must roll up at least one run and carry the latest verdict forward.
        #expect(families.allSatisfy { $0.runs >= 1 && !$0.verdict.isEmpty })
        #expect(families.reduce(0) { $0 + $1.runs } == report.rows.count)
    }
}

@Suite struct DecisionLedgerTests {
    /// Built by decoding rather than by memberwise init: `DecisionLayer.Candidate` has no public
    /// memberwise initializer across module boundaries, and decoding is the path the app uses.
    private func candidate(id: String, read: String, flips: Int?, churn: String?) -> DecisionLayer.Candidate {
        var fields: [String] = [
            "\"id\":\"\(id)\"", "\"title\":\"\(id)\"", "\"lane\":\"lp_rewards\"",
            "\"read\":\"\(read)\"", "\"action\":\"a\"", "\"score\":80",
            "\"reasons\":[]", "\"vetoes\":[]", "\"sources\":[]",
            "\"first_seen\":\"2026-08-10\"", "\"days_seen\":5", "\"read_prev\":\"watch\"",
        ]
        if let flips { fields.append("\"read_flips\":\(flips)") }
        if let churn { fields.append("\"churn\":\"\(churn)\"") }
        let json = "{\(fields.joined(separator: ","))}".data(using: .utf8)!
        return try! JSONDecoder().decode(DecisionLayer.Candidate.self, from: json)
    }

    @Test func flippedOrFrequentlyChangingReadsAreUnstable() {
        #expect(candidate(id: "a", read: "paper-test", flips: 0, churn: "flipped").isUnstable)
        #expect(candidate(id: "b", read: "paper-test", flips: 3, churn: "stable").isUnstable)
        #expect(!candidate(id: "c", read: "paper-test", flips: 1, churn: "stable").isUnstable)
        // Fields absent (pre-ledger fixtures) must never read as unstable.
        #expect(!candidate(id: "d", read: "paper-test", flips: nil, churn: nil).isUnstable)
    }

    @Test func decodesLedgerFieldsFromPythonSnakeCase() throws {
        let json = """
        {"date":"2026-08-17","generated_at":"2026-08-17T14:15:00","mode":"paper_only_decision_layer",
         "thesis":"t","context":{"signals":[],"veto_themes":[],"fresh":{}},
         "history":{"rows_total":9,"appended_today":4,"days_tracked":2,
           "dropped_since_last_run":[{"id":"x","title":"Iran","lane":"lp_rewards",
             "last_read":"paper-test","last_seen":"2026-08-16"}],
           "flipped_today":[{"id":"y","title":"US invade Iran","from":"paper-test","to":"watch"}]},
         "candidates":[{"id":"y","title":"US invade Iran","lane":"lp_rewards","read":"watch",
           "action":"a","score":45,"reasons":[],"vetoes":[],"sources":[],
           "first_seen":"2026-08-10","days_seen":6,"read_prev":"paper-test","read_flips":4,
           "churn":"flipped"}]}
        """.data(using: .utf8)!
        let layer = try JSONDecoder().decode(DecisionLayer.self, from: json)

        #expect(layer.history?.daysTracked == 2)
        #expect(layer.history?.droppedSinceLastRun?.first?.lastRead == "paper-test")
        #expect(layer.history?.flippedToday?.first?.to == "watch")
        let candidate = try #require(layer.candidates.first)
        #expect(candidate.readPrev == "paper-test")
        #expect(candidate.readFlips == 4)
        #expect(candidate.churn == "flipped")
        #expect(candidate.isUnstable)
        #expect(layer.unstableCandidates.count == 1)
    }

    @Test func preLedgerPayloadStillDecodes() throws {
        // The shipped fixture predates the ledger: absent history/churn keys must decode cleanly.
        let json = """
        {"date":"2026-08-01","generated_at":"x","mode":"m","thesis":"t",
         "context":{"signals":[],"veto_themes":[],"fresh":{}},
         "candidates":[{"id":"a","title":"a","lane":"l","read":"watch","action":"a","score":1,
           "reasons":[],"vetoes":[],"sources":[]}]}
        """.data(using: .utf8)!
        let layer = try JSONDecoder().decode(DecisionLayer.self, from: json)
        #expect(layer.history == nil)
        #expect(layer.candidates.first?.churn == nil)
        #expect(layer.unstableCandidates.isEmpty)
    }
}

@Suite struct ResolutionCalendarTests {
    private func decode() throws -> ResolutionCalendar {
        let json = """
        {"date":"2026-08-17","generated_at":"2026-08-17T15:00:00",
         "counts":{"scanned":891,"non_sports":360,"long_lived_21d":281,"sports_excluded":531},
         "buckets":{"d0_7":{"total":567,"non_sports":74,"long_lived_21d":0,"liquidity":8324362.0},
                    "d8_14":{"total":209,"non_sports":171,"long_lived_21d":167,"liquidity":10015457.0},
                    "d15_30":{"total":115,"non_sports":115,"long_lived_21d":114,"liquidity":8948403.0}},
         "themes":{"other":185,"crypto":53},
         "supply":[{"id":"1","slug":"s","question":"Q","liquidity":863533.0,
                    "end_date":"2026-08-30T00:00:00Z","days_to_resolution":13,
                    "lifetime_days":40,"theme":"iran_war"}]}
        """.data(using: .utf8)!
        return try JSONDecoder().decode(ResolutionCalendar.self, from: json)
    }

    @Test func decodesLiveShape() throws {
        let calendar = try decode()
        #expect(calendar.counts.longLived21d == 281)
        #expect(calendar.counts.sportsExcluded == 531)
        #expect(calendar.usableSupply == 281)
        #expect(calendar.supply.first?.lifetimeDays == 40)
    }

    @Test func bucketsRenderInFixedOrder() throws {
        // Dictionary order is not stable; the display order must be.
        let titles = try decode().orderedBuckets.map(\.title)
        #expect(titles == ["0–7d", "8–14d", "15–30d"])
    }

    @Test func pricesTheNoCarryGapAgainstSupply() throws {
        let calendar = try decode()
        // 281 usable over 30 days ≈ 9.4/day, so 82 events is ~9 days of supply.
        let days = try #require(calendar.daysToAccrue(82))
        #expect(days == 9)
    }

    @Test func noSupplyMeansNoEstimate() throws {
        let json = """
        {"date":"d","generated_at":"g",
         "counts":{"scanned":10,"non_sports":0,"long_lived_21d":0,"sports_excluded":10},
         "buckets":{},"themes":{},"supply":[]}
        """.data(using: .utf8)!
        let calendar = try JSONDecoder().decode(ResolutionCalendar.self, from: json)
        // Refusing to estimate is the honest answer when nothing qualifying is coming.
        #expect(calendar.daysToAccrue(82) == nil)
        #expect(calendar.orderedBuckets.isEmpty)
    }
}

@Suite struct ReflexHealthTests {
    private func decode() throws -> ReflexHealth {
        let json = """
        {"generated_at":"2026-08-20T20:10:12+00:00","mode":"reflex_health_read_only",
         "quiet_days_threshold":7,
         "variants":[
          {"variant":"resolution","watches":25,
           "totals":{"cycles":133,"checked":3325,"changed":24,"degraded":27,"unchanged":3238,"first_seen":36},
           "quiet":[{"watch":"res_a","days":null,"last_change":null},
                    {"watch":"res_b","days":9,"last_change":"2026-08-11"}],
           "errors_by_watch":{"res_a":{"URLError: timed out":5},"res_b":{"HTTPError: 403":2}},
           "unattributed_errors":0},
          {"variant":"lpband","watches":3,
           "totals":{"cycles":145,"checked":435,"changed":6,"degraded":0,"unchanged":429,"first_seen":3},
           "quiet":[],"errors_by_watch":{},"unattributed_errors":0}]}
        """.data(using: .utf8)!
        return try JSONDecoder().decode(ReflexHealth.self, from: json)
    }

    @Test func decodesFleetShape() throws {
        let health = try decode()
        #expect(health.variants.count == 2)
        #expect(health.totalCycles == 278)
        #expect(health.totalDegraded == 27)
        let res = try #require(health.variants.first { $0.variant == "resolution" })
        #expect(res.totals.firstSeen == 36)
        // days:null means NEVER changed — must not silently become 0.
        #expect(res.quiet.first?.days == nil)
        #expect(res.quiet.last?.days == 9)
    }

    @Test func errorRateNormalisesByChecked() throws {
        let health = try decode()
        let res = try #require(health.variants.first { $0.variant == "resolution" })
        let lp = try #require(health.variants.first { $0.variant == "lpband" })
        // 27/3325 ≈ 0.8% — raw counts would wrongly rank the longest-running variant worst.
        #expect(abs(res.errorRate - 27.0 / 3325.0) < 1e-9)
        #expect(lp.errorRate == 0)
    }

    @Test func quietIsNotAnError() throws {
        let health = try decode()
        let res = try #require(health.variants.first { $0.variant == "resolution" })
        // 2 of 25 quiet — below the "aimed at still water" bar, and its error rate is under 2%,
        // so a variant that is merely slow must NOT be flagged as needing repair.
        #expect(abs(res.quietShare - 2.0 / 25.0) < 1e-9)
        #expect(!res.needsAttention)
    }

    @Test func flagsMostlyIdleCollector() throws {
        let json = """
        {"generated_at":"g","variants":[{"variant":"idle","watches":10,
          "totals":{"cycles":50,"checked":500,"changed":0,"degraded":0,"unchanged":500},
          "quiet":[{"watch":"w1"},{"watch":"w2"},{"watch":"w3"},{"watch":"w4"},
                   {"watch":"w5"},{"watch":"w6"}],
          "errors_by_watch":{}}]}
        """.data(using: .utf8)!
        let health = try JSONDecoder().decode(ReflexHealth.self, from: json)
        let v = try #require(health.variants.first)
        #expect(v.errorRate == 0)          // nothing is broken…
        #expect(v.quietShare > 0.5)        // …but 6/10 watches are still water
        #expect(v.needsAttention)          // worth a look, for targeting not repair
    }

    @Test func failingWatchesRankWorstFirst() throws {
        let health = try decode()
        let res = try #require(health.variants.first { $0.variant == "resolution" })
        let failing = res.failingWatches
        #expect(failing.count == 2)
        #expect(failing.first?.count == 5)
        #expect(failing.first?.watch == "res_a")
    }
}
