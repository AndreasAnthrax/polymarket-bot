import Foundation
import Testing
import DeskModel

@Suite struct PaperLabTests {
    @Test func decodesPaperLabSummary() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/paper_lab_summary.json", withExtension: nil))
        let data = try Data(contentsOf: url)
        let snapshot = try JSONDecoder().decode(PaperLabSnapshot.self, from: data)

        #expect(snapshot.books.count == 2)
        #expect(snapshot.capitalPlan?.dailyAmount == 1000)
        #expect(snapshot.periods?.first?.label == "Today")
        #expect(snapshot.periods?.first?.plannedCapital == 1000)
        #expect(snapshot.periods?.first?.openStake == 10)
        #expect(snapshot.periods?.first?.livePnl == 0.3)
        #expect(snapshot.laneGroups?.map(\.id) == ["core", "risk"])
        #expect(snapshot.laneGroups?.first?.dailyAllocation == 700)
        #expect(snapshot.scanSources?.map(\.id).contains("world_intel") == true)
        #expect(snapshot.factorForces?.first?.id == "vol_tail")
        #expect(snapshot.factorForces?.first?.status == "dominant")
        #expect(snapshot.watchProfiles?.first?.handle == "0xAAAAA")
        #expect(snapshot.watchProfiles?.first?.status == "quarantined_watch")
        #expect(snapshot.activeBooks.map(\.id) == ["tail_risk_5_25"])
        #expect(snapshot.totalOpenStake == 10)
        #expect(snapshot.totalUnrealizedPnl == 0.3)
        #expect(snapshot.totalLivePnl == 0.3)
        #expect(snapshot.rankedBooks.first?.verdict == "learning")
        #expect(snapshot.rankedBooks.first?.openPositions.first?.side == "YES")
        #expect(snapshot.rankedBooks.first?.openPositions.first?.unrealizedPnl == 0.1515)
        #expect(snapshot.rankedBooks.first?.dailyAllocation == 500)
        #expect(snapshot.rankedBooks.first?.laneGroup == "core")
    }

    @Test func decodesReflexTrendPulse() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/reflex_trend_pulse.json", withExtension: nil))
        let data = try Data(contentsOf: url)
        let snapshot = try JSONDecoder().decode(ReflexTrendPulseSnapshot.self, from: data)

        #expect(snapshot.status == "ok")
        #expect(snapshot.rows.count == 2)
        #expect(snapshot.count(state: "active") == 1)
        #expect(snapshot.rankedRows.first?.ticker == "SKYY")
        #expect(snapshot.topMovers.first?.ticker == "SKYY")
        #expect(snapshot.rows.first?.movementLabel == "state-change")
        #expect(snapshot.rows.last?.movementLabel == "coiling")
    }
}
