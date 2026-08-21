import Foundation
import Testing
@testable import DeskData
import DeskModel

func fixture(_ name: String) throws -> String {
    let url = try #require(Bundle.module.url(forResource: "Fixtures/\(name)", withExtension: nil))
    return try String(contentsOf: url, encoding: .utf8)
}

func fixtureData(_ name: String) throws -> Data {
    let url = try #require(Bundle.module.url(forResource: "Fixtures/\(name)", withExtension: nil))
    return try Data(contentsOf: url)
}

@Suite struct EdgeParserTests {
    @Test func parsesRealEdgeFile() throws {
        let edge = try EdgeParser.parse(try fixture("no_carry_edge.txt"))
        #expect(edge.alert == false)
        #expect(edge.read == "noisy+")
        #expect(edge.n == 32)
        #expect(edge.wins == 32)
        #expect(abs(edge.w95lo - 0.922) < 0.001)
        #expect(abs(edge.implied - 0.933) < 0.001)
        #expect(edge.etaParsed == 6)
        #expect(edge.dateString == "2026-07-16")
    }

    /// 2026-08-16: the writer switched to EVENT clustering — `n=`→`events=`, `win=`→`ev_win=`,
    /// a two-word `read=no edge`, and pipe-delimited leg/primary sections after eta. The old
    /// parser threw "incomplete [SPLIT] line" on this, which silently emptied Edge Watch and the
    /// menu-bar countdown. Legacy files must keep working too (parsesRealEdgeFile above).
    @Test func parsesEventClusteredFormat() throws {
        let text = """
        QUIET no-carry edge watch — 2026-08-16 read=no edge (22/25 events above floor)
        [SPLIT] events=25 ev_win=88.0% w95lo=73.5% implied=93.2% read=no edge \
        eta=~82 more consecutive winning EVENTS to cross | legs=47 leg_win=93.6% \
        biggest_event=22legs | primary=88%/17 nonprimary=97%/30
        """
        let edge = try EdgeParser.parse(text)
        #expect(edge.alert == false)
        #expect(edge.read == "no edge")          // two words, not truncated to "no"
        #expect(edge.isEdge == false)
        #expect(edge.n == 25)                    // events, not the 47 legs
        #expect(edge.wins == 22)
        #expect(abs(edge.w95lo - 0.735) < 0.001)
        #expect(abs(edge.implied - 0.932) < 0.001)
        #expect(edge.etaParsed == 82)            // not 47 from the legs= section
        #expect(edge.legs == 47)
        #expect(edge.biggestEvent == 22)
        #expect(edge.dateString == "2026-08-16")
    }

    @Test func parsesAlertVariant() throws {
        let edge = try EdgeParser.parse(try fixture("edge_alert.txt"))
        #expect(edge.alert == true)
        #expect(edge.read == "edge")
        #expect(edge.isEdge)
        #expect(edge.n == 54)
    }

    @Test func throwsOnEmpty() throws {
        #expect(throws: (any Error).self) { try EdgeParser.parse(try fixture("empty.txt")) }
    }

    @Test func stateFileDecodes() throws {
        let state = try JSONDecoder().decode(EdgeStateFile.self, from: try fixtureData("no_carry_edge_state.json"))
        #expect(state.n == 32)
        #expect(state.last_read == "noisy+")
    }

    @Test func tornStateFails() throws {
        #expect(throws: (any Error).self) {
            try JSONDecoder().decode(EdgeStateFile.self, from: try fixtureData("torn_state.json"))
        }
    }
}

@Suite struct MarkerBriefTests {
    @Test func strategyBrief() throws {
        let brief = try StrategyBriefParser.parse(try fixture("strategy_v2_brief.txt"))
        #expect(brief.result?.fields["n"] != nil)
        #expect(brief.exploreSettled == 3)
        #expect(brief.explorePnl != nil)
    }

    @Test func winQuality() throws {
        let quality = try WinQualityParser.parse(try fixture("win_quality_brief.txt"))
        #expect(!quality.grade.isEmpty)
        #expect(quality.grade.allSatisfy { $0.isUppercase || $0 == "_" })
    }

    @Test func analystNote() throws {
        // pre-v2 flat note — must keep parsing (fallback path renders bullets)
        let note = try AnalystParser.parse(try fixture("analyst_note.txt"))
        #expect(note.model.contains("/") || note.model == "?")
        #expect(note.tldr?.isEmpty == false)
        #expect(!note.bullets.isEmpty)
    }

    @Test func analystNoteThemedSections() throws {
        let note = try AnalystParser.parse(try fixture("analyst_note_sections.txt"))
        #expect(note.sections.count == 5)
        #expect(note.sections.map(\.title) == ["OIL & ENERGY", "EMPLOYMENT & US DATA",
                                               "GEOPOLITICS", "CENTRAL BANKS", "DESK"])
        let oil = try #require(note.sections.first)
        #expect(!oil.bullets.isEmpty)
        #expect(oil.watchLine?.isEmpty == false)
        #expect(note.tldr?.contains("WTI") == true)
    }

    @Test func tripwireQuiet() throws {
        let wire = try TripwireParser.parse(id: "crypto_taker", name: "BTC-taker",
                                            text: try fixture("crypto_taker_tripwire.txt"))
        #expect(wire.alert == false)
    }

    @Test func patternsResultLine() throws {
        let mini = ResultBrief.miniBrief(id: "patterns", title: "Patterns",
                                         text: try fixture("patterns_brief.txt"))
        #expect(mini.keyValues.contains { $0.0 == "supply" })
    }
}

@Suite struct DigestScoreboardTests {
    @Test func digestLanes() throws {
        let digest = try DigestParser.parse(try fixture("poly_digest.txt"))
        #expect(digest.lanes.count >= 10)
        #expect(!digest.bottomLine.isEmpty)
        #expect(digest.dateString == "2026-07-16")
        // the ☣️ toxicity lane exercises multi-scalar emoji handling
        #expect(digest.lanes.contains { $0.name.lowercased().contains("toxicity") })
        // the NO-carry line added 2026-07-16
        #expect(digest.lanes.contains { $0.name.contains("NO-carry") })
    }

    @Test func scoreboardVerdicts() throws {
        let board = try ScoreboardTextParser.parse(try fixture("scoreboard.txt"))
        #expect(!board.verdicts.isEmpty)
        #expect(board.verdicts.allSatisfy { !$0.verdict.isEmpty })
    }
}

@Suite struct DecisionLayerTests {
    @Test func decodesDailyDecisionLayer() throws {
        let layer = try JSONDecoder().decode(DecisionLayer.self, from: try fixtureData("daily_decision_layer.json"))
        #expect(layer.date == "2026-08-09")
        #expect(layer.candidates.count == 5)
        #expect(layer.candidateCountsByRead["stale"] == 2)
        #expect(layer.candidateCountsByRead["veto"] == 2)
        #expect(layer.topCandidate?.id == "no_carry_edge_watch")
        #expect(layer.context.vetoThemes.first?.contains("stale guardian") == true)
        #expect(layer.runTimeline?.isEmpty == false)
        #expect(layer.researchNotes?.contains { $0.title == "Paper Lab stock-engine scope" } == true)
        #expect(layer.topCandidate?.sourceDetails?.isEmpty == false)
        #expect(layer.topCandidate?.nextAction?.isEmpty == false)
    }
}
