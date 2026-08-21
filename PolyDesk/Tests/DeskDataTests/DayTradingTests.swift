import Foundation
import Testing
import DeskModel

@Suite struct DayTradingTests {

    private func loadSummary() throws -> DayTradingSnapshot {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/day_trade_summary.json",
                                                 withExtension: nil))
        return try JSONDecoder().decode(DayTradingSnapshot.self, from: Data(contentsOf: url))
    }

    private func loadBacktest() throws -> DayBacktestSnapshot {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/day_trade_backtest.json",
                                                 withExtension: nil))
        return try JSONDecoder().decode(DayBacktestSnapshot.self, from: Data(contentsOf: url))
    }

    @Test func decodesDayTradeSummary() throws {
        let day = try loadSummary()
        #expect(day.mode == "day_trade_paper_lab")
        #expect(day.books.count == 4)
        #expect(day.laneGroups.count == 2)
        #expect(day.capitalPlan?.dailyAmount == 2000)
        #expect(day.session != nil)
    }

    @Test func splitsBooksByLaneGroup() throws {
        let day = try loadSummary()
        #expect(day.books(in: "intraday").count == 3)
        #expect(day.books(in: "swing").count == 1)
        // Intraday books are force-flat on the 15:55 bar, so they never carry exposure.
        #expect(day.books(in: "intraday").allSatisfy { $0.openCount == 0 })
    }

    /// Swing positions are the only ones that survive a session, and when one exists it must
    /// carry a coherent ATR stop and the gate reason that produced it.
    ///
    /// Flat is a VALID state — the gate closing force-exits everything — so this asserts the
    /// SHAPE of a position when there is one rather than demanding there be one. Pinning a
    /// count here would fail the suite every time the gate legitimately went defensive.
    @Test func openSwingPositionsAreWellFormed() throws {
        let day = try loadSummary()
        let macro = try #require(day.books.first { $0.id == "macro_gated" })
        #expect(macro.openCount == macro.openPositions.count)
        #expect(day.totalOpenPositions == day.books.reduce(0) { $0 + $1.openCount })

        for pos in macro.openPositions {
            #expect(pos.qty > 0)
            let stop = try #require(pos.stop)
            // The stop must sit on the losing side of entry for the direction held.
            if pos.side == "LONG" {
                #expect(stop < pos.entryPrice)
                if let t = pos.target { #expect(t > pos.entryPrice) }
            } else {
                #expect(stop > pos.entryPrice)
                if let t = pos.target { #expect(t < pos.entryPrice) }
            }
            #expect((pos.reason ?? "").contains("macro"))
        }
    }

    @Test func macroBookIsForwardOnly() throws {
        let day = try loadSummary()
        let macro = try #require(day.books.first { $0.id == "macro_gated" })
        #expect(macro.isForwardOnly)
        #expect(macro.laneGroup == "swing")
        #expect(day.books(in: "intraday").allSatisfy { !$0.isForwardOnly })
    }

    /// The verdict must be measured against each book's OWN breakeven win rate, not a flat
    /// 0.5 — that is the guard against high-win-rate/fat-tail-loss strategies. Asserting a
    /// particular numeric bar would just pin incidental data (it moves with the payoff
    /// ratio), so assert the property: the bar tracks the book's own payoff.
    @Test func verdictUsesBreakevenBarNotHalf() throws {
        let day = try loadSummary()
        let scored = day.books.filter { $0.bar != nil && $0.metrics.breakevenWinRate != nil }
        #expect(scored.count >= 2)
        for b in scored {
            #expect(b.bar == b.metrics.breakevenWinRate)   // the bar IS the book's breakeven
        }
        // Books with different payoff shapes must not share one hardcoded bar.
        #expect(Set(scored.compactMap(\.bar)).count > 1)

        let orb = try #require(day.books.first { $0.id == "orb_breakout" })
        #expect(try #require(orb.wilsonDeflated) < #require(orb.bar))
        #expect(orb.verdict == "NO_EDGE")
        #expect(orb.metrics.edgeOverBreakeven ?? 0 < 0)
    }

    @Test func ranksWorstBookFirst() throws {
        let day = try loadSummary()
        let ranked = day.rankedBooks
        #expect(ranked.count == day.books.count)
        for (a, b) in zip(ranked, ranked.dropFirst()) {
            #expect(a.metrics.realizedPnl <= b.metrics.realizedPnl)
        }
    }

    /// The number that previously required hand-querying the ledger: today's P&L, distinct
    /// from the all-time total the digest used to print under a session label.
    @Test func sessionTotalsAreScopedToOneSession() throws {
        let day = try loadSummary()
        let st = try #require(day.sessionTotals)
        #expect(st.session == day.session)
        #expect(st.trades > 0)
        #expect(st.trades < day.totals.trades)                 // session ⊂ all-time
        #expect(abs(st.realizedPnl) < abs(day.totals.realizedPnl))
        #expect(st.firstEntryAt != nil && st.lastExitAt != nil) // timestamped
    }

    @Test func reportsStopToTargetRatio() throws {
        let st = try #require(try loadSummary().sessionTotals)
        #expect(st.byExit["stop"] ?? 0 > 0)
        #expect(st.stopToTarget != "–")
    }

    /// Cost drag is set by stop width, not position size, so a book above the bar must be
    /// blocked from EDGE no matter what its win rate does.
    @Test func costDragBlocksEdge() throws {
        let day = try loadSummary()
        let orb = try #require(day.books.first { $0.id == "orb_breakout" })
        let drag = try #require(orb.metrics.costDrag)
        #expect(drag > 0.20)
        #expect(orb.costBlocked)
        #expect(orb.verdict != "EDGE")
        let gap = try #require(day.books.first { $0.id == "gap_fade" })
        #expect(!(gap.metrics.costDrag ?? 1.0 > 0.20))
        #expect(!gap.costBlocked)
    }

    @Test func decodesRadarBridgeContext() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/radar_bridge_snapshot.json",
                                                 withExtension: nil))
        let rb = try JSONDecoder().decode(RadarBridgeSnapshot.self, from: Data(contentsOf: url))
        #expect(rb.sec?.total ?? 0 > 0)
        #expect(rb.sec?.recent.first?.ticker != nil)
        #expect(!(rb.trendPulse?.rows.isEmpty ?? true))
    }

    @Test func decodesLLMTokenBudget() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/radar_bridge_snapshot.json",
                                                 withExtension: nil))
        let rb = try JSONDecoder().decode(RadarBridgeSnapshot.self, from: Data(contentsOf: url))
        let llm = try #require(rb.llmCapacity)
        #expect(llm.ok)
        #expect(llm.dailyTokenBudget > 0)
        // Providers capped per-MODEL (gemini, groq) are excluded from the capped subtotal, so
        // the all-provider figure must be >= it — this is what made the total read 0.
        #expect(llm.dailyTokensUsed >= llm.dailyTokensUsedCapped)
    }

    /// Accrual lanes must advertise themselves as such: an old timestamp on a calibration
    /// ledger is correct behaviour, and the UI has to say so.
    @Test func accrualLanesDeclareTheirCadence() throws {
        #expect(LaneID.calibration.isAccrual)
        #expect(LaneID.brier.isAccrual)
        #expect(LaneID.trials.isAccrual)
        #expect(!LaneID.marketSurface.isAccrual)
        #expect(!LaneID.dayDesk.isAccrual)
        for lane in LaneID.allCases {
            #expect(!lane.cadence.isEmpty)
        }
    }

    /// The newsflow surface reads DETECTED cards, not posted ones — a gated headline still
    /// proves the watch is alive, so the two counts must not be conflated.
    @Test func decodesNewsflowStream() throws {
        let url = try #require(Bundle.module.url(forResource: "Fixtures/radar_bridge_snapshot.json",
                                                 withExtension: nil))
        let rb = try JSONDecoder().decode(RadarBridgeSnapshot.self, from: Data(contentsOf: url))
        let nf = try #require(rb.newsflow)
        #expect(nf.available)
        #expect(nf.total == nf.counts.values.reduce(0, +))
        for item in nf.recent {
            #expect(["geo", "market", "official", "other"].contains(item.bucket))
        }
        // items(in:) must partition the stream, never duplicate across buckets
        let partitioned = ["geo", "market", "official", "other"]
            .flatMap { nf.items(in: $0) }.count
        #expect(partitioned == nf.recent.count)
    }

    /// Hysteresis: when the instantaneous read disagrees with the state in force, the gate
    /// is holding on purpose. Conflating the two is what let a one-day gold spike force-exit
    /// every swing position on 2026-08-19.
    @Test func gateSeparatesRawReadFromEffectiveState() throws {
        let gate = try #require(try loadSummary().gate)
        if let raw = gate.rawBias, raw != gate.bias {
            #expect(gate.isPending)
            // A pending state must never authorise trading on the unconfirmed read.
            #expect(gate.allow == (gate.bias == "risk_on" || gate.bias == "risk_off"))
        } else {
            #expect(!gate.isPending)
        }
        // allow must always agree with the EFFECTIVE bias, never the raw one
        #expect(gate.allow == ["risk_on", "risk_off"].contains(gate.bias ?? ""))
    }

    @Test func decodesBacktestAndKeepsFirewall() throws {
        let bt = try loadBacktest()
        #expect(bt.status == "hypothesis_only")
        #expect(bt.neverEvidence)
        #expect(bt.replayedBooks.count == 3)
        #expect(bt.refusedBooks.count == 1)
    }

    /// macro_gated must be refused outright, never replayed on a shortened window — the
    /// gate inputs postdate the bar range, and inventing them is how the Brier lane got
    /// contaminated.
    @Test func backtestRefusesForwardOnlyBook() throws {
        let bt = try loadBacktest()
        let refused = try #require(bt.refusedBooks.first)
        #expect(refused.id == "macro_gated")
        #expect(refused.metrics == nil)
        #expect((refused.reason ?? "").contains("invent"))
    }

    /// Costs, not signal, are what kill these books — the replay must keep gross and net
    /// separable so that stays visible.
    @Test func backtestSeparatesGrossFromCosts() throws {
        let bt = try loadBacktest()
        let orb = try #require(bt.replayedBooks.first { $0.id == "orb_breakout" })
        let m = try #require(orb.metrics)
        #expect(m.costs > 0)
        #expect(m.realizedPnl < m.grossPnl)
        #expect(!orb.clearsBreakeven)
    }
}
