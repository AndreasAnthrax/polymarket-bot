import Foundation

/// day_trade_summary.json — paper-only equity/ETF day-trading books.
///
/// Two lane groups: `intraday` (5m bars, flat by the 15:55 ET bar) and `swing` (daily
/// bars, macro-gated). Verdicts here come from `trials.py`'s multiplicity-deflated Wilson
/// bound measured against each book's own breakeven win rate — never a raw win rate.
public struct DayTradingSnapshot: Codable, Equatable, Sendable {

    public struct CapitalPlan: Codable, Equatable, Sendable {
        public var dailyAmount: Double
        public var updatedAt: String?
        public var note: String?
        public var allocationMode: String?

        enum CodingKeys: String, CodingKey {
            case note
            case dailyAmount = "daily_amount"
            case updatedAt = "updated_at"
            case allocationMode = "allocation_mode"
        }
    }

    /// The macro read that gates the swing book, assembled from the central-bank and
    /// world-intel lanes the bot already runs.
    public struct Gate: Codable, Equatable, Sendable {
        public var allow: Bool
        public var bias: String?
        /// What the tags/VIX say RIGHT NOW, before hysteresis. When this disagrees with
        /// `bias`, the gate is deliberately holding its previous state until the new read
        /// confirms — a one-day gold spike previously force-exited every swing position.
        public var rawBias: String?
        public var date: String?
        public var vix: Double?
        public var reasons: [String]
        public var riskTags: [String]
        public var guardians: [String: Double]
        public var sources: [String: Bool]
        /// Newsflow artifact counts (geo / mkt / official) over the last 24h. CONTEXT ONLY —
        /// never consulted by the allow/bias decision, and banked so the claim that headline
        /// volume predicts anything becomes testable rather than assumed.
        public var newsPressure: [String: Int]

        enum CodingKeys: String, CodingKey {
            case allow, bias, date, vix, reasons, guardians, sources
            case rawBias = "raw_bias"
            case riskTags = "risk_tags"
            case newsPressure = "news_pressure"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            allow = try c.decodeIfPresent(Bool.self, forKey: .allow) ?? false
            bias = try c.decodeIfPresent(String.self, forKey: .bias)
            rawBias = try c.decodeIfPresent(String.self, forKey: .rawBias)
            date = try c.decodeIfPresent(String.self, forKey: .date)
            vix = try c.decodeIfPresent(Double.self, forKey: .vix)
            reasons = try c.decodeIfPresent([String].self, forKey: .reasons) ?? []
            riskTags = try c.decodeIfPresent([String].self, forKey: .riskTags) ?? []
            guardians = try c.decodeIfPresent([String: Double].self, forKey: .guardians) ?? [:]
            sources = try c.decodeIfPresent([String: Bool].self, forKey: .sources) ?? [:]
            newsPressure = try c.decodeIfPresent([String: Int].self, forKey: .newsPressure) ?? [:]
        }

        public var summary: String {
            let head = allow ? "OPEN" : "CLOSED"
            guard let bias, allow else { return head }
            return "\(head) · \(bias.replacingOccurrences(of: "_", with: "-"))"
        }

        /// True while the instantaneous read disagrees with the state actually in force.
        public var isPending: Bool {
            guard let rawBias else { return false }
            return rawBias != bias
        }
    }

    public struct LaneGroup: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var label: String
        public var allocationPct: Double
        public var description: String?
        public var bookCount: Int
        public var realizedPnl: Double
        public var trades: Int

        enum CodingKeys: String, CodingKey {
            case id, label, description, trades
            case allocationPct = "allocation_pct"
            case bookCount = "book_count"
            case realizedPnl = "realized_pnl"
        }
    }

    /// TradeMaster-style evaluation set. Displayed in full; only `winRate` vs
    /// `breakevenWinRate` feeds the verdict.
    public struct Metrics: Codable, Equatable, Sendable {
        public var n: Int
        public var wins: Int
        public var losses: Int
        public var winRate: Double?
        public var avgWin: Double?
        public var avgLoss: Double?
        public var expectancy: Double?
        public var profitFactor: Double?
        public var breakevenWinRate: Double?
        public var grossPnl: Double
        public var costs: Double
        public var realizedPnl: Double
        public var returnPct: Double
        public var maxDrawdown: Double
        public var sharpe: Double?
        /// Share of one risk unit handed to fees: 2·bps / stop_width_pct, independent of
        /// position size. Above ~0.20 no win rate can rescue the book.
        public var costDrag: Double?
        public var stopWidthPct: Double?

        enum CodingKeys: String, CodingKey {
            case n, wins, losses, costs, expectancy, sharpe
            case costDrag = "cost_drag"
            case stopWidthPct = "stop_width_pct"
            case winRate = "win_rate"
            case avgWin = "avg_win"
            case avgLoss = "avg_loss"
            case profitFactor = "profit_factor"
            case breakevenWinRate = "breakeven_win_rate"
            case grossPnl = "gross_pnl"
            case realizedPnl = "realized_pnl"
            case returnPct = "return_pct"
            case maxDrawdown = "max_drawdown"
        }

        /// How far the win rate sits above (or below) the rate this book needs to break
        /// even at its own payoff ratio. Negative means it loses even when it "wins often".
        public var edgeOverBreakeven: Double? {
            guard let winRate, let breakevenWinRate else { return nil }
            return winRate - breakevenWinRate
        }
    }

    public struct Position: Codable, Equatable, Sendable, Identifiable {
        public var ticket: String
        public var symbol: String
        public var side: String
        public var entryPrice: Double
        public var qty: Double
        public var stop: Double?
        public var target: Double?
        public var reason: String?

        public var id: String { ticket }

        enum CodingKeys: String, CodingKey {
            case ticket, symbol, side, qty, stop, target, reason
            case entryPrice = "entry_price"
        }
    }

    public struct Book: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var label: String
        public var laneGroup: String
        public var timeframe: String?
        public var strategy: String?
        public var backtestable: Bool
        public var startingBankroll: Double
        public var bankroll: Double
        public var dailyAllocation: Double?
        public var openCount: Int
        public var openPositions: [Position]
        public var tradedThisSession: Int
        public var configHash: String?
        public var retuned: Bool
        public var note: String?
        public var metrics: Metrics
        public var verdict: String
        public var costBlocked: Bool
        public var wilson: Double?
        public var wilsonDeflated: Double?
        public var trialsN: Int?
        public var testId: String?
        /// The breakeven win rate the deflated Wilson bound must clear.
        public var bar: Double?

        enum CodingKeys: String, CodingKey {
            case id, label, timeframe, strategy, backtestable, bankroll, metrics
            case verdict, wilson, note, bar, retuned
            case costBlocked = "cost_blocked"
            case laneGroup = "lane_group"
            case startingBankroll = "starting_bankroll"
            case dailyAllocation = "daily_allocation"
            case openCount = "open_count"
            case openPositions = "open_positions"
            case tradedThisSession = "traded_this_session"
            case configHash = "config_hash"
            case wilsonDeflated = "wilson_deflated"
            case trialsN = "trials_n"
            case testId = "test_id"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            label = try c.decodeIfPresent(String.self, forKey: .label) ?? id
            laneGroup = try c.decodeIfPresent(String.self, forKey: .laneGroup) ?? "intraday"
            timeframe = try c.decodeIfPresent(String.self, forKey: .timeframe)
            strategy = try c.decodeIfPresent(String.self, forKey: .strategy)
            backtestable = try c.decodeIfPresent(Bool.self, forKey: .backtestable) ?? true
            startingBankroll = try c.decodeIfPresent(Double.self, forKey: .startingBankroll) ?? 0
            bankroll = try c.decodeIfPresent(Double.self, forKey: .bankroll) ?? 0
            dailyAllocation = try c.decodeIfPresent(Double.self, forKey: .dailyAllocation)
            openCount = try c.decodeIfPresent(Int.self, forKey: .openCount) ?? 0
            openPositions = try c.decodeIfPresent([Position].self, forKey: .openPositions) ?? []
            tradedThisSession = try c.decodeIfPresent(Int.self, forKey: .tradedThisSession) ?? 0
            configHash = try c.decodeIfPresent(String.self, forKey: .configHash)
            retuned = try c.decodeIfPresent(Bool.self, forKey: .retuned) ?? false
            note = try c.decodeIfPresent(String.self, forKey: .note)
            metrics = try c.decode(Metrics.self, forKey: .metrics)
            verdict = try c.decodeIfPresent(String.self, forKey: .verdict) ?? "COLD"
            costBlocked = try c.decodeIfPresent(Bool.self, forKey: .costBlocked) ?? false
            wilson = try c.decodeIfPresent(Double.self, forKey: .wilson)
            wilsonDeflated = try c.decodeIfPresent(Double.self, forKey: .wilsonDeflated)
            trialsN = try c.decodeIfPresent(Int.self, forKey: .trialsN)
            testId = try c.decodeIfPresent(String.self, forKey: .testId)
            bar = try c.decodeIfPresent(Double.self, forKey: .bar)
        }

        /// Forward-only books cannot be replayed — their gate inputs postdate the bar
        /// window, so a backtest would have to invent them.
        public var isForwardOnly: Bool { !backtestable }
    }

    /// One session's cut, from day_trade_daily.jsonl. `Totals` above is all-time; this is
    /// today. The two were conflated in the digest until 2026-08-18.
    public struct SessionTotals: Codable, Equatable, Sendable {
        public var session: String?
        public var trades: Int
        public var wins: Int
        public var losses: Int
        public var grossPnl: Double
        public var costs: Double
        public var realizedPnl: Double
        public var firstEntryAt: String?
        public var lastExitAt: String?
        public var generatedAt: String?
        public var byExit: [String: Int]

        enum CodingKeys: String, CodingKey {
            case session, trades, wins, losses, costs
            case grossPnl = "gross_pnl"
            case realizedPnl = "realized_pnl"
            case firstEntryAt = "first_entry_at"
            case lastExitAt = "last_exit_at"
            case generatedAt = "generated_at"
            case byExit = "by_exit"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            session = try c.decodeIfPresent(String.self, forKey: .session)
            trades = try c.decodeIfPresent(Int.self, forKey: .trades) ?? 0
            wins = try c.decodeIfPresent(Int.self, forKey: .wins) ?? 0
            losses = try c.decodeIfPresent(Int.self, forKey: .losses) ?? 0
            grossPnl = try c.decodeIfPresent(Double.self, forKey: .grossPnl) ?? 0
            costs = try c.decodeIfPresent(Double.self, forKey: .costs) ?? 0
            realizedPnl = try c.decodeIfPresent(Double.self, forKey: .realizedPnl) ?? 0
            firstEntryAt = try c.decodeIfPresent(String.self, forKey: .firstEntryAt)
            lastExitAt = try c.decodeIfPresent(String.self, forKey: .lastExitAt)
            generatedAt = try c.decodeIfPresent(String.self, forKey: .generatedAt)
            byExit = try c.decodeIfPresent([String: Int].self, forKey: .byExit) ?? [:]
        }

        /// Stops vs targets — the shape that exposed the cost/stop-width mismatch.
        public var stopToTarget: String {
            let s = byExit["stop"] ?? 0, t = byExit["target"] ?? 0
            guard t > 0 else { return s > 0 ? "\(s):0" : "–" }
            return String(format: "%.1f:1", Double(s) / Double(t))
        }
    }

    public struct Totals: Codable, Equatable, Sendable {
        public var realizedPnl: Double
        public var trades: Int
        public var books: Int
        public var edgeBooks: Int

        enum CodingKeys: String, CodingKey {
            case trades, books
            case realizedPnl = "realized_pnl"
            case edgeBooks = "edge_books"
        }
    }

    public var date: String
    public var generatedAt: String?
    public var mode: String?
    public var dryRun: Bool
    public var session: String?
    public var sourceNote: String?
    public var capitalPlan: CapitalPlan?
    public var gate: Gate?
    public var laneGroups: [LaneGroup]
    public var books: [Book]
    public var totals: Totals
    public var sessionTotals: SessionTotals?

    enum CodingKeys: String, CodingKey {
        case date, mode, session, gate, books, totals
        case sessionTotals = "session_totals"
        case generatedAt = "generated_at"
        case dryRun = "dry_run"
        case sourceNote = "source_note"
        case capitalPlan = "capital_plan"
        case laneGroups = "lane_groups"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        date = try c.decodeIfPresent(String.self, forKey: .date) ?? ""
        generatedAt = try c.decodeIfPresent(String.self, forKey: .generatedAt)
        mode = try c.decodeIfPresent(String.self, forKey: .mode)
        dryRun = try c.decodeIfPresent(Bool.self, forKey: .dryRun) ?? false
        session = try c.decodeIfPresent(String.self, forKey: .session)
        sourceNote = try c.decodeIfPresent(String.self, forKey: .sourceNote)
        capitalPlan = try c.decodeIfPresent(CapitalPlan.self, forKey: .capitalPlan)
        gate = try c.decodeIfPresent(Gate.self, forKey: .gate)
        laneGroups = try c.decodeIfPresent([LaneGroup].self, forKey: .laneGroups) ?? []
        books = try c.decodeIfPresent([Book].self, forKey: .books) ?? []
        totals = try c.decodeIfPresent(Totals.self, forKey: .totals)
            ?? Totals(realizedPnl: 0, trades: 0, books: 0, edgeBooks: 0)
        sessionTotals = try c.decodeIfPresent(SessionTotals.self, forKey: .sessionTotals)
    }

    // MARK: - Derived

    public func books(in laneGroup: String) -> [Book] {
        books.filter { $0.laneGroup == laneGroup }
    }

    /// Books with something open right now (only swing books hold overnight).
    public var openBooks: [Book] { books.filter { $0.openCount > 0 } }

    public var totalOpenPositions: Int { books.reduce(0) { $0 + $1.openCount } }

    /// Worst-first, so the screen leads with what needs attention.
    public var rankedBooks: [Book] {
        books.sorted { $0.metrics.realizedPnl < $1.metrics.realizedPnl }
    }

    /// A book that has been retuned has started a new hypothesis family — its prior
    /// record does not carry over, and the UI should say so.
    public var retunedBooks: [Book] { books.filter(\.retuned) }
}

/// day_trade_backtest.json — firewalled replay. Never evidence.
public struct DayBacktestSnapshot: Codable, Equatable, Sendable {
    public struct Book: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var label: String
        public var refused: Bool
        public var reason: String?
        public var sessions: Int?
        public var symbols: [String]?
        public var exitReasons: [String: Int]?
        public var metrics: DayTradingSnapshot.Metrics?
        public var clearsBreakeven: Bool

        enum CodingKeys: String, CodingKey {
            case id, label, refused, reason, sessions, symbols, metrics
            case exitReasons = "exit_reasons"
            case clearsBreakeven = "clears_breakeven"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            label = try c.decodeIfPresent(String.self, forKey: .label) ?? id
            refused = try c.decodeIfPresent(Bool.self, forKey: .refused) ?? false
            reason = try c.decodeIfPresent(String.self, forKey: .reason)
            sessions = try c.decodeIfPresent(Int.self, forKey: .sessions)
            symbols = try c.decodeIfPresent([String].self, forKey: .symbols)
            exitReasons = try c.decodeIfPresent([String: Int].self, forKey: .exitReasons)
            metrics = try c.decodeIfPresent(DayTradingSnapshot.Metrics.self, forKey: .metrics)
            clearsBreakeven = try c.decodeIfPresent(Bool.self, forKey: .clearsBreakeven) ?? false
        }
    }

    public var status: String
    public var neverEvidence: Bool
    public var date: String
    public var range: String?
    public var interval: String?
    public var warning: String?
    public var errors: [String]
    public var books: [Book]

    enum CodingKeys: String, CodingKey {
        case status, date, range, interval, warning, errors, books
        case neverEvidence = "never_evidence"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? "hypothesis_only"
        neverEvidence = try c.decodeIfPresent(Bool.self, forKey: .neverEvidence) ?? true
        date = try c.decodeIfPresent(String.self, forKey: .date) ?? ""
        range = try c.decodeIfPresent(String.self, forKey: .range)
        interval = try c.decodeIfPresent(String.self, forKey: .interval)
        warning = try c.decodeIfPresent(String.self, forKey: .warning)
        errors = try c.decodeIfPresent([String].self, forKey: .errors) ?? []
        books = try c.decodeIfPresent([Book].self, forKey: .books) ?? []
    }

    public var refusedBooks: [Book] { books.filter(\.refused) }
    public var replayedBooks: [Book] { books.filter { !$0.refused } }
}
