import Foundation
import Testing
@testable import DeskData
import DeskModel

@Suite struct MarketSurfaceTests {
    @Test func decodesPMXTReadOnlySnapshot() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/pmxt_readonly_snapshot.json", withExtension: nil))
        let data = try Data(contentsOf: url)
        let snapshot = try JSONDecoder().decode(PMXTReadOnlySnapshot.self, from: data)

        #expect(snapshot.marketsScanned == 400)
        #expect(snapshot.allMarkets.count == 2)
        #expect(snapshot.themeSummaries.first?.theme == "trump_politics")
        #expect(snapshot.liquidTailRiskMarkets.map(\.id) == ["665369"])
    }

    @Test func surfaceRiskRowsSortThinAndStressedMarketsFirst() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/pmxt_readonly_snapshot.json", withExtension: nil))
        let data = try Data(contentsOf: url)
        let snapshot = try JSONDecoder().decode(PMXTReadOnlySnapshot.self, from: data)
        let rows = Derived.surfaceRiskRows(snapshot.allMarkets)

        #expect(rows.count == 2)
        #expect(rows.first?.riskLabel == "depth check")
        #expect(rows.first?.theme == "iran_war")
        #expect(rows.allSatisfy { (-1...1).contains($0.imbalanceProxy) })
    }

    @Test func decodesWorldIntelSnapshot() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/world_intel_snapshot.json", withExtension: nil))
        let data = try Data(contentsOf: url)
        let snapshot = try JSONDecoder().decode(WorldIntelSnapshot.self, from: data)

        #expect(snapshot.riskTags == ["safe-haven bid: gold +3.72%"])
        #expect(snapshot.sortedQuotes.map(\.key) == ["vix", "gold"])
    }
}
