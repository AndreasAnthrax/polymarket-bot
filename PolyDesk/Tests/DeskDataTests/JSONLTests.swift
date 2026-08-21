import Foundation
import Testing
@testable import DeskData
import DeskModel

@Suite struct JSONLTests {
    @Test func decisionsDecode() throws {
        let (rows, skipped) = JSONL.decode(StrategyDecision.self, from: try fixtureData("strategy_v2_decisions.jsonl"))
        #expect(rows.count == 16)
        #expect(skipped == 0)
        #expect(rows.contains { $0.decision == "REJECT" })
        #expect(rows.contains { $0.reason_code == "W_HORIZON" })
    }

    @Test func decisionReasonSummariesExplainDominantBlocks() throws {
        let (rows, _) = JSONL.decode(StrategyDecision.self, from: try fixtureData("strategy_v2_decisions.jsonl"))
        let summaries = Derived.decisionReasonSummaries(rows)

        #expect(summaries.first?.reasonCode == "R_DIVERGENCE")
        #expect(summaries.first?.count ?? 0 > 5)
        #expect(summaries.contains { $0.reasonCode == "W_HORIZON" && $0.decision == "WATCH" })
    }

    @Test func exitSimulationsClassifyResolvedAndOpenRows() throws {
        let (rows, _) = JSONL.decode(StrategyDecision.self, from: try fixtureData("strategy_v2_decisions.jsonl"))
        let exits = Derived.exitSimulations(rows)

        #expect(!exits.isEmpty)
        #expect(exits.contains { $0.reason.contains("paper hold") || $0.reason.contains("stop-loss") })
        #expect(exits.allSatisfy { !$0.question.isEmpty })
    }

    @Test func exploreDecodes() throws {
        let (rows, _) = JSONL.decode(ExploreTrade.self, from: try fixtureData("strategy_v2_explore.jsonl"))
        #expect(rows.count >= 8)
    }

    @Test func noCarryDecodes() throws {
        let (rows, skipped) = JSONL.decode(NoCarryPosition.self, from: try fixtureData("no_carry_ledger.jsonl"))
        #expect(rows.count == 50)
        #expect(skipped == 0)
        #expect(rows.allSatisfy { $0.no_price != nil })
    }

    @Test func calibrationDecodes() throws {
        let (rows, _) = JSONL.decode(CalibrationRow.self, from: try fixtureData("calibration_ledger.jsonl"))
        #expect(rows.count == 50)
        #expect(rows.allSatisfy { $0.band != nil })
    }

    @Test func brierDecodes() throws {
        let (rows, _) = JSONL.decode(BrierRow.self, from: try fixtureData("brier_ledger.jsonl"))
        #expect(rows.count == 50)
    }

    @Test func scoreboardHistoryDecodes() throws {
        let (rows, _) = JSONL.decode(ScoreboardSnapshot.self, from: try fixtureData("scoreboard.jsonl"))
        #expect(rows.count >= 29)
        let last = try #require(rows.last)
        #expect(last.bankroll != nil)
        #expect(last.forecasts?.sources?.isEmpty == false)
    }

    @Test func tornTrailingLineSkipped() throws {
        let (rows, skipped) = JSONL.decode(NoCarryPosition.self, from: try fixtureData("torn_ledger.jsonl"))
        #expect(rows.count == 3)
        #expect(skipped == 1)
    }
}

@Suite struct WilsonDerivedTests {
    @Test func matchesBotLowerBound() {
        // Locks the app's math to the bot's wilson_lower (one-sided 95%).
        #expect(abs(Wilson.lowerBound(wins: 32, n: 32) - 0.9220) < 0.0005)
    }

    @Test func winsToCrossMatchesBotEta() {
        #expect(Wilson.winsToCross(wins: 32, n: 32, implied: 0.9329) == 6)
    }

    @Test func projectionMonotone() {
        let a = Wilson.projectedLowerBound(wins: 32, n: 32, afterWins: 1)
        let b = Wilson.projectedLowerBound(wins: 32, n: 32, afterWins: 6)
        #expect(b > a)
        #expect(b > 0.9329)
    }

    @Test func noCarryCurveAndSplit() throws {
        let (rows, _) = JSONL.decode(NoCarryPosition.self, from: try fixtureData("no_carry_ledger.jsonl"))
        let curve = Derived.noCarryCurve(rows)
        let resolvedCount = rows.filter { $0.status == "resolved" }.count
        #expect(curve.count == resolvedCount)
        if let split = Derived.liquiditySplit(rows, floor: 10_000) {
            #expect(split.n <= resolvedCount)
            #expect(split.w95lo > 0)
        }
    }

    @Test func calibrationBuckets() throws {
        let (rows, _) = JSONL.decode(CalibrationRow.self, from: try fixtureData("calibration_ledger.jsonl"))
        // Fixture rows are all still open (logged 2026-07-15/16) — buckets need resolved rows.
        var resolved = rows
        for index in resolved.indices.prefix(10) {
            resolved[index].outcome = index % 3 == 0 ? 1 : 0
        }
        let buckets = Derived.calibrationBuckets(resolved, byCategory: false)
        #expect(!buckets.isEmpty)
        #expect(buckets.allSatisfy { $0.n > 0 && (0...1).contains($0.implied) })
    }
}
