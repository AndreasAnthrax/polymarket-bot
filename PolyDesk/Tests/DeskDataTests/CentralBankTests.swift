import Foundation
import Testing
@testable import DeskData
import DeskModel

@Suite struct CentralBankTests {
    private func reflexRoot() throws -> URL {
        try #require(Bundle.module.url(forResource: "Fixtures/reflex", withExtension: nil))
    }

    @Test func readsSnapshotsAndArtifacts() throws {
        let state = try #require(CentralBankReader(root: try reflexRoot()).read())
        #expect(state.snapshots.count == 8)
        #expect(state.guardians.count == 3)
        #expect(state.feeds.count == 5)

        let sept = try #require(state.guardians.first { $0.name == "cb_fed_sept_nochange" })
        #expect(sept.probability == 0.60)
        #expect(sept.displayName == "Fed September — no change")

        let wti = try #require(state.guardians.first { $0.name == "pw_oil_wti_mkt" })
        #expect(wti.isGuardian)
        #expect(wti.probability == 0.20)
        #expect(wti.displayName == "WTI $90 (rolls monthly)")
        let opec = try #require(state.feeds.first { $0.name == "pw_opec_gnews" })
        #expect(opec.displayName == "OPEC — output/quotas")
        #expect(!opec.isGuardian)

        #expect(state.artifacts.count == 1)
        let artifact = try #require(state.artifacts.first)
        #expect(artifact.watch == "cb_fed_sept_nochange")
        #expect(artifact.title.contains("September 2026"))
        #expect(artifact.oldValue == "0.56")
        #expect(artifact.newValue == "0.60")
        #expect(artifact.link?.contains("polymarket.com") == true)
        #expect(artifact.detected.hasPrefix("2026-07-16"))
    }

    @Test func missingRootReturnsNil() {
        let reader = CentralBankReader(root: URL(fileURLWithPath: "/nonexistent/path"))
        #expect(reader.read() == nil)
    }

    @Test func artifactParserTolIeratesMissingFields() {
        let minimal = "# PILOT Watch change — x\n- **watch:** cb_test\nno fences here"
        let artifact = CentralBankReader.parseArtifact(fileName: "f.md", text: minimal)
        #expect(artifact?.watch == "cb_test")
        #expect(artifact?.oldValue == "")
    }
}
