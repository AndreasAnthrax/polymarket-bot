import Foundation

/// Merged view of no_carry_edge.txt (lines 1–2) and no_carry_edge_state.json.
/// This is the app's hero datum: the ≥$10k NO-carry book's distance to the edge flip.
public struct EdgeStatus: Equatable, Sendable {
    public var alert: Bool          // line 1 first word != "QUIET"
    public var headline: String     // full first line
    public var read: String         // "edge" | "noisy+" | "no edge"
    public var dateString: String   // "2026-07-16"
    public var n: Int
    public var wins: Int
    public var winRate: Double      // 0...1
    public var w95lo: Double        // 0...1
    public var implied: Double      // 0...1
    public var etaParsed: Int?      // from "eta=~82 more consecutive winning EVENTS to cross"
    /// 2026-08-16: n/wins became EVENT counts (legs are not independent trials — 47 legs were
    /// 25 events, one of them 22 legs of the same World Cup). These carry the leg-level context.
    public var legs: Int?
    public var biggestEvent: Int?

    public init(alert: Bool, headline: String, read: String, dateString: String,
                n: Int, wins: Int, winRate: Double, w95lo: Double, implied: Double,
                etaParsed: Int?, legs: Int? = nil, biggestEvent: Int? = nil) {
        self.alert = alert
        self.headline = headline
        self.read = read
        self.dateString = dateString
        self.n = n
        self.wins = wins
        self.winRate = winRate
        self.w95lo = w95lo
        self.implied = implied
        self.etaParsed = etaParsed
        self.legs = legs
        self.biggestEvent = biggestEvent
    }

    public var etaComputed: Int? {
        Wilson.winsToCross(wins: wins, n: n, implied: implied)
    }

    public var winsToCross: Int? { etaParsed ?? etaComputed }

    public var isEdge: Bool { read == "edge" }
}

/// Codable mirror of no_carry_edge_state.json.
///
/// 2026-08-16: the writer switched from leg counts (`n`/`wins`) to event counts
/// (`events`/`event_wins`, plus `legs`/`leg_wins`/`leg_implied`). Both shapes decode — the old
/// required-key struct silently failed `try?` in SnapshotLoader, which cost the authoritative
/// `read` override without any visible error.
/// Decode-only: the app never writes this file, and the dual-schema CodingKeys below have no
/// stored property to encode back to.
public struct EdgeStateFile: Decodable, Equatable, Sendable {
    public var last_read: String
    public var date: String
    public var n: Int
    public var wins: Int
    public var w95lo: Double
    public var implied: Double
    public var legs: Int?

    private enum CodingKeys: String, CodingKey {
        case last_read, date, n, wins, w95lo, implied
        case events, event_wins, legs
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        last_read = try c.decode(String.self, forKey: .last_read)
        date = try c.decode(String.self, forKey: .date)
        w95lo = try c.decode(Double.self, forKey: .w95lo)
        implied = try c.decode(Double.self, forKey: .implied)
        legs = try c.decodeIfPresent(Int.self, forKey: .legs)
        // Prefer the event-clustered counts; fall back to the legacy leg counts.
        n = try c.decodeIfPresent(Int.self, forKey: .events)
            ?? c.decode(Int.self, forKey: .n)
        wins = try c.decodeIfPresent(Int.self, forKey: .event_wins)
            ?? c.decode(Int.self, forKey: .wins)
    }
}
