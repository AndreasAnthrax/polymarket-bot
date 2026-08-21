import Foundation

/// scoreboard.jsonl — one row per digest day; the app's only long history series.
public struct ScoreboardSnapshot: Codable, Equatable, Sendable, Identifiable {
    public struct SourceScore: Codable, Equatable, Sendable {
        public var brier: Double?
        public var crowd: Double?
        public var n: Int?
    }

    public struct Forecasts: Codable, Equatable, Sendable {
        public var logged: Int?
        public var resolved: Int?
        public var crowd_brier: Double?
        public var sources: [String: SourceScore]?
    }

    public var id: String { date ?? UUID().uuidString }
    public var date: String?
    public var bankroll: Double?
    public var cum_pnl: Double?
    public var pct: Double?
    public var wins: Int?
    public var losses: Int?
    public var forecasts: Forecasts?
    public var lanes: [String: String]?
    public var edge_flag: Bool?
}

/// trials.db row — the authoritative, hash-chained verdict log.
public struct TrialRow: Equatable, Sendable, Identifiable {
    public var id: Int
    public var ts: String
    public var lane: String
    public var testID: String
    public var n: Int
    public var stat: Double
    public var verdict: String
    public var note: String

    public init(id: Int, ts: String, lane: String, testID: String,
                n: Int, stat: Double, verdict: String, note: String) {
        self.id = id
        self.ts = ts
        self.lane = lane
        self.testID = testID
        self.n = n
        self.stat = stat
        self.verdict = verdict
        self.note = note
    }
}

public struct TrialsReport: Equatable, Sendable {
    public var rows: [TrialRow]
    public var chainIntact: Bool

    public init(rows: [TrialRow], chainIntact: Bool) {
        self.rows = rows
        self.chainIntact = chainIntact
    }
}
