import Foundation

/// paper_lab_summary.json - isolated paper-only books by market type.
public struct PaperLabSnapshot: Codable, Equatable, Sendable {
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

    public struct Period: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var label: String
        public var days: Int?
        public var plannedCapital: Double
        public var allocated: Double
        public var openStake: Double
        public var realizedPnl: Double
        public var unrealizedPnl: Double?
        public var livePnl: Double?
        public var generated: Double
        public var returnPct: Double
        public var opened: Int
        public var settled: Int

        enum CodingKeys: String, CodingKey {
            case id, label, days, allocated, generated, opened, settled
            case plannedCapital = "planned_capital"
            case openStake = "open_stake"
            case realizedPnl = "realized_pnl"
            case unrealizedPnl = "unrealized_pnl"
            case livePnl = "live_pnl"
            case returnPct = "return_pct"
        }
    }

    public struct LaneGroup: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var label: String
        public var allocationPct: Double
        public var dailyAllocation: Double
        public var description: String?
        public var bookCount: Int
        public var openStake: Double
        public var realizedPnl: Double
        public var unrealizedPnl: Double
        public var livePnl: Double

        enum CodingKeys: String, CodingKey {
            case id, label, description
            case allocationPct = "allocation_pct"
            case dailyAllocation = "daily_allocation"
            case bookCount = "book_count"
            case openStake = "open_stake"
            case realizedPnl = "realized_pnl"
            case unrealizedPnl = "unrealized_pnl"
            case livePnl = "live_pnl"
        }
    }

    public struct ScanSource: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var label: String
        public var file: String
        public var exists: Bool
        public var modifiedAt: String?

        enum CodingKeys: String, CodingKey {
            case id, label, file, exists
            case modifiedAt = "modified_at"
        }
    }

    public struct FactorForce: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var label: String
        public var score: Double
        public var status: String
        public var openStake: Double
        public var realizedPnl: Double
        public var driverBooks: [String]
        public var evidence: [String]

        enum CodingKeys: String, CodingKey {
            case id, label, score, status, evidence
            case openStake = "open_stake"
            case realizedPnl = "realized_pnl"
            case driverBooks = "driver_books"
        }
    }

    public struct WatchProfile: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var bookID: String
        public var handle: String
        public var address: String?
        public var profileURL: String?
        public var style: String
        public var tier: String?
        public var observedVolume: Double
        public var observedPnl: Double
        public var roiProxy: Double?
        public var guardrail: String
        public var status: String

        enum CodingKeys: String, CodingKey {
            case id, handle, address, style, tier, guardrail, status
            case bookID = "book_id"
            case profileURL = "profile_url"
            case observedVolume = "observed_volume"
            case observedPnl = "observed_pnl"
            case roiProxy = "roi_proxy"
        }
    }

    public struct Position: Codable, Equatable, Sendable, Identifiable {
        public var id: String { key ?? slug ?? question }
        public var bookID: String?
        public var entryPrice: Double
        public var key: String?
        public var liquidity: Double?
        public var openedAt: String?
        public var openedDate: String?
        public var question: String
        public var reason: String?
        public var side: String
        public var slug: String?
        public var source: String?
        public var stake: Double
        public var status: String
        public var theme: String?
        public var currentPrice: Double?
        public var currentValue: Double?
        public var unrealizedPnl: Double?
        public var unrealizedReturn: Double?
        public var liveChangePct: Double?
        public var markedAt: String?

        enum CodingKeys: String, CodingKey {
            case key, liquidity, question, reason, side, slug, source, stake, status, theme
            case bookID = "book_id"
            case entryPrice = "entry_price"
            case openedAt = "opened_at"
            case openedDate = "opened_date"
            case currentPrice = "current_price"
            case currentValue = "current_value"
            case unrealizedPnl = "unrealized_pnl"
            case unrealizedReturn = "unrealized_return"
            case liveChangePct = "live_change_pct"
            case markedAt = "marked_at"
        }
    }

    public struct Book: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var label: String
        public var bankroll: Double
        public var startingBankroll: Double
        public var realizedPnl: Double
        public var unrealizedPnl: Double
        public var livePnl: Double
        public var returnPct: Double
        public var maxDrawdown: Double
        public var openCount: Int
        public var openStake: Double
        public var currentValue: Double
        public var settledCount: Int
        public var wins: Int
        public var losses: Int
        public var winRate: Double?
        public var dailyAllocation: Double?
        public var laneGroup: String?
        public var openedToday: Int
        public var settledToday: Int
        public var verdict: String
        public var lastAction: String
        public var openPositions: [Position]

        enum CodingKeys: String, CodingKey {
            case id, label, bankroll, wins, losses, verdict
            case startingBankroll = "starting_bankroll"
            case realizedPnl = "realized_pnl"
            case unrealizedPnl = "unrealized_pnl"
            case livePnl = "live_pnl"
            case returnPct = "return_pct"
            case maxDrawdown = "max_drawdown"
            case openCount = "open_count"
            case openStake = "open_stake"
            case currentValue = "current_value"
            case settledCount = "settled_count"
            case winRate = "win_rate"
            case dailyAllocation = "daily_allocation"
            case laneGroup = "lane_group"
            case openedToday = "opened_today"
            case settledToday = "settled_today"
            case lastAction = "last_action"
            case openPositions = "open_positions"
        }

        public init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            id = try container.decode(String.self, forKey: .id)
            label = try container.decode(String.self, forKey: .label)
            bankroll = try container.decode(Double.self, forKey: .bankroll)
            startingBankroll = try container.decode(Double.self, forKey: .startingBankroll)
            realizedPnl = try container.decode(Double.self, forKey: .realizedPnl)
            unrealizedPnl = try container.decodeIfPresent(Double.self, forKey: .unrealizedPnl) ?? 0
            livePnl = try container.decodeIfPresent(Double.self, forKey: .livePnl) ?? realizedPnl + unrealizedPnl
            returnPct = try container.decode(Double.self, forKey: .returnPct)
            maxDrawdown = try container.decode(Double.self, forKey: .maxDrawdown)
            openCount = try container.decode(Int.self, forKey: .openCount)
            openStake = try container.decode(Double.self, forKey: .openStake)
            currentValue = try container.decodeIfPresent(Double.self, forKey: .currentValue) ?? openStake
            settledCount = try container.decode(Int.self, forKey: .settledCount)
            wins = try container.decode(Int.self, forKey: .wins)
            losses = try container.decode(Int.self, forKey: .losses)
            winRate = try container.decodeIfPresent(Double.self, forKey: .winRate)
            dailyAllocation = try container.decodeIfPresent(Double.self, forKey: .dailyAllocation)
            laneGroup = try container.decodeIfPresent(String.self, forKey: .laneGroup)
            openedToday = try container.decode(Int.self, forKey: .openedToday)
            settledToday = try container.decode(Int.self, forKey: .settledToday)
            verdict = try container.decode(String.self, forKey: .verdict)
            lastAction = try container.decode(String.self, forKey: .lastAction)
            openPositions = try container.decode([Position].self, forKey: .openPositions)
        }

        public func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            try container.encode(id, forKey: .id)
            try container.encode(label, forKey: .label)
            try container.encode(bankroll, forKey: .bankroll)
            try container.encode(startingBankroll, forKey: .startingBankroll)
            try container.encode(realizedPnl, forKey: .realizedPnl)
            try container.encode(unrealizedPnl, forKey: .unrealizedPnl)
            try container.encode(livePnl, forKey: .livePnl)
            try container.encode(returnPct, forKey: .returnPct)
            try container.encode(maxDrawdown, forKey: .maxDrawdown)
            try container.encode(openCount, forKey: .openCount)
            try container.encode(openStake, forKey: .openStake)
            try container.encode(currentValue, forKey: .currentValue)
            try container.encode(settledCount, forKey: .settledCount)
            try container.encode(wins, forKey: .wins)
            try container.encode(losses, forKey: .losses)
            try container.encodeIfPresent(winRate, forKey: .winRate)
            try container.encodeIfPresent(dailyAllocation, forKey: .dailyAllocation)
            try container.encodeIfPresent(laneGroup, forKey: .laneGroup)
            try container.encode(openedToday, forKey: .openedToday)
            try container.encode(settledToday, forKey: .settledToday)
            try container.encode(verdict, forKey: .verdict)
            try container.encode(lastAction, forKey: .lastAction)
            try container.encode(openPositions, forKey: .openPositions)
        }
    }

    public var books: [Book]
    public var date: String
    public var dryRun: Bool
    public var generatedAt: String
    public var mode: String
    public var sourceNote: String
    public var capitalPlan: CapitalPlan?
    public var laneGroups: [LaneGroup]?
    public var periods: [Period]?
    public var scanSources: [ScanSource]?
    public var factorForces: [FactorForce]?
    public var watchProfiles: [WatchProfile]?

    enum CodingKeys: String, CodingKey {
        case books, date, mode
        case dryRun = "dry_run"
        case generatedAt = "generated_at"
        case sourceNote = "source_note"
        case capitalPlan = "capital_plan"
        case laneGroups = "lane_groups"
        case scanSources = "scan_sources"
        case factorForces = "factor_forces"
        case watchProfiles = "watch_profiles"
        case periods
    }

    public var activeBooks: [Book] {
        books.filter { $0.openCount > 0 || $0.settledCount > 0 || $0.openedToday > 0 }
    }

    public var rankedBooks: [Book] {
        books.sorted {
            if $0.verdict == $1.verdict {
                if $0.openStake == $1.openStake { return $0.label < $1.label }
                return $0.openStake > $1.openStake
            }
            return verdictRank($0.verdict) > verdictRank($1.verdict)
        }
    }

    public var totalOpenStake: Double {
        books.reduce(0) { $0 + $1.openStake }
    }

    public var totalRealizedPnl: Double {
        books.reduce(0) { $0 + $1.realizedPnl }
    }

    public var totalUnrealizedPnl: Double {
        books.reduce(0) { $0 + $1.unrealizedPnl }
    }

    public var totalLivePnl: Double {
        books.reduce(0) { $0 + $1.livePnl }
    }
}

private func verdictRank(_ verdict: String) -> Int {
    switch verdict.lowercased() {
    case "promising": 3
    case "learning": 2
    case "cold": 1
    case "veto": 0
    default: 1
    }
}
