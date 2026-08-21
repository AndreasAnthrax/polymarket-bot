import Foundation

/// radar_bridge_snapshot.json — RADAR-layer scans mirrored into the bot.
///
/// The RADAR lanes (`handlers/sec.py`, `handlers/trend_pulse.py`) already post to
/// #sec-filings and #market-trends; nothing on the bot side read them until 2026-08-18.
/// This is read-only context: deliberately NOT wired into the macro gate, because the
/// day-trade universe is broad ETFs and a single-name 8-K is context, not a signal.
public struct RadarBridgeSnapshot: Codable, Equatable, Sendable {

    public struct Filing: Codable, Equatable, Sendable, Identifiable {
        public var dedupeKey: String
        public var accession: String?
        public var ts: String?
        public var filedDate: String?
        public var ticker: String?
        public var title: String?
        public var items: [String]
        public var link: String?

        public var id: String { dedupeKey }

        enum CodingKeys: String, CodingKey {
            case accession, ts, ticker, title, items, link
            case dedupeKey = "dedupe_key"
            case filedDate = "filed_date"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            dedupeKey = try c.decode(String.self, forKey: .dedupeKey)
            accession = try c.decodeIfPresent(String.self, forKey: .accession)
            ts = try c.decodeIfPresent(String.self, forKey: .ts)
            filedDate = try c.decodeIfPresent(String.self, forKey: .filedDate)
            ticker = try c.decodeIfPresent(String.self, forKey: .ticker)
            title = try c.decodeIfPresent(String.self, forKey: .title)
            items = try c.decodeIfPresent([String].self, forKey: .items) ?? []
            link = try c.decodeIfPresent(String.self, forKey: .link)
        }
    }

    public struct SecSection: Codable, Equatable, Sendable {
        public var total: Int
        public var newThisRun: Int
        public var recent: [Filing]

        enum CodingKeys: String, CodingKey {
            case total, recent
            case newThisRun = "new_this_run"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            total = try c.decodeIfPresent(Int.self, forKey: .total) ?? 0
            newThisRun = try c.decodeIfPresent(Int.self, forKey: .newThisRun) ?? 0
            recent = try c.decodeIfPresent([Filing].self, forKey: .recent) ?? []
        }
    }

    public struct PulseRow: Codable, Equatable, Sendable, Identifiable {
        public var ticker: String
        public var sector: String?
        public var state: String?
        public var combinedScore: Double?
        public var dayChangePct: Double?

        public var id: String { ticker }

        enum CodingKeys: String, CodingKey {
            case ticker, sector, state
            case combinedScore = "combined_score"
            case dayChangePct = "day_change_pct"
        }
    }

    public struct Pulse: Codable, Equatable, Sendable {
        public var generatedAt: String?
        public var status: String?
        public var counts: [String: Int]
        public var rows: [PulseRow]

        enum CodingKeys: String, CodingKey {
            case status, counts, rows
            case generatedAt = "generated_at"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            generatedAt = try c.decodeIfPresent(String.self, forKey: .generatedAt)
            status = try c.decodeIfPresent(String.self, forKey: .status)
            counts = try c.decodeIfPresent([String: Int].self, forKey: .counts) ?? [:]
            rows = try c.decodeIfPresent([PulseRow].self, forKey: .rows) ?? []
        }
    }

    /// PolyLLM free-tier token burn. The router tracked this all along; it had no HTTP
    /// surface until 2026-08-18, so nothing outside the MCP tool could see the budget.
    public struct LLMCapacity: Codable, Equatable, Sendable {
        public var ok: Bool
        public var error: String?
        public var dailyTokenBudget: Int
        public var dailyTokensUsed: Int
        public var dailyTokensUsedCapped: Int
        public var dailyPct: Double?
        public var lifetimeBudget: Int
        public var lifetimeUsed: Int
        public var callsToday: Int

        enum CodingKeys: String, CodingKey {
            case ok, error
            case dailyTokenBudget = "daily_token_budget"
            case dailyTokensUsed = "daily_tokens_used"
            case dailyTokensUsedCapped = "daily_tokens_used_capped"
            case dailyPct = "daily_pct"
            case lifetimeBudget = "lifetime_budget"
            case lifetimeUsed = "lifetime_used"
            case callsToday = "calls_today"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? false
            error = try c.decodeIfPresent(String.self, forKey: .error)
            dailyTokenBudget = try c.decodeIfPresent(Int.self, forKey: .dailyTokenBudget) ?? 0
            dailyTokensUsed = try c.decodeIfPresent(Int.self, forKey: .dailyTokensUsed) ?? 0
            dailyTokensUsedCapped = try c.decodeIfPresent(Int.self, forKey: .dailyTokensUsedCapped) ?? 0
            dailyPct = try c.decodeIfPresent(Double.self, forKey: .dailyPct)
            lifetimeBudget = try c.decodeIfPresent(Int.self, forKey: .lifetimeBudget) ?? 0
            lifetimeUsed = try c.decodeIfPresent(Int.self, forKey: .lifetimeUsed) ?? 0
            callsToday = try c.decodeIfPresent(Int.self, forKey: .callsToday) ?? 0
        }
    }

    /// Headlines detected by the `newsflow` REFLEX variant. Read from the pilot's artifact
    /// cards, not from what RADAR posted — a gated item still proves the watch is alive, and
    /// counting only posted cards would make a healthy-but-quiet lane look dead.
    public struct Newsflow: Codable, Equatable, Sendable {
        public struct Item: Codable, Equatable, Sendable, Identifiable {
            public var watch: String
            public var bucket: String
            public var title: String
            public var link: String?
            public var detected: String?
            public var id: String { watch + (detected ?? "") + title }
        }

        public var total: Int
        public var available: Bool
        public var counts: [String: Int]
        public var recent: [Item]

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            total = try c.decodeIfPresent(Int.self, forKey: .total) ?? 0
            available = try c.decodeIfPresent(Bool.self, forKey: .available) ?? false
            counts = try c.decodeIfPresent([String: Int].self, forKey: .counts) ?? [:]
            recent = try c.decodeIfPresent([Item].self, forKey: .recent) ?? []
        }

        public func items(in bucket: String) -> [Item] { recent.filter { $0.bucket == bucket } }
    }

    public var generatedAt: String?
    public var mode: String?
    public var sourceNote: String?
    public var sec: SecSection?
    public var trendPulse: Pulse?
    public var llmCapacity: LLMCapacity?
    public var newsflow: Newsflow?

    enum CodingKeys: String, CodingKey {
        case mode, sec, newsflow
        case llmCapacity = "llm_capacity"
        case generatedAt = "generated_at"
        case sourceNote = "source_note"
        case trendPulse = "trend_pulse"
    }

    /// Sector ETFs the trend-pulse lane rates `active` — the closest thing the scans give
    /// the day desk to a regime read on its own asset class.
    public var activeSectors: [PulseRow] {
        (trendPulse?.rows ?? []).filter { $0.state == "active" }
    }
}
