import Foundation

/// pmxt_readonly_snapshot.json — public prediction-market rows normalized by the local scanner.
public struct PMXTReadOnlySnapshot: Codable, Equatable, Sendable {
    public struct Market: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var question: String
        public var slug: String?
        public var theme: String
        public var yes: Double?
        public var liquidity: Double?
        public var volume: Double?
        public var volume24h: Double?
        public var oneDayChange: Double?
        public var oneWeekChange: Double?
        public var endDate: String?
        public var link: String?

        enum CodingKeys: String, CodingKey {
            case id, question, slug, theme, yes, liquidity, volume, link
            case volume24h = "volume_24h"
            case oneDayChange = "one_day_change"
            case oneWeekChange = "one_week_change"
            case endDate = "end_date"
        }
    }

    public struct ThemeSummary: Equatable, Sendable, Identifiable {
        public var id: String { theme }
        public var theme: String
        public var markets: Int
        public var liquidity: Double
        public var volume24h: Double
        public var tailRisk: Int
        public var maxMove: Double?
    }

    public var contextTags: [String]
    public var date: String
    public var generatedAt: String
    public var marketsScanned: Int
    public var mode: String
    public var sourceNote: String
    public var themes: [String: [Market]]

    enum CodingKeys: String, CodingKey {
        case date, mode, themes
        case contextTags = "context_tags"
        case generatedAt = "generated_at"
        case marketsScanned = "markets_scanned"
        case sourceNote = "source_note"
    }

    public var allMarkets: [Market] {
        themes.values.flatMap { $0 }
            .sorted {
                if ($0.liquidity ?? 0) == ($1.liquidity ?? 0) { return $0.question < $1.question }
                return ($0.liquidity ?? 0) > ($1.liquidity ?? 0)
            }
    }

    public var tailRiskMarkets: [Market] {
        allMarkets.filter { market in
            guard let yes = market.yes else { return false }
            return yes >= 0.05 && yes <= 0.25
        }
    }

    public var liquidTailRiskMarkets: [Market] {
        tailRiskMarkets.filter { ($0.liquidity ?? 0) >= 100_000 }
    }

    public var themeSummaries: [ThemeSummary] {
        themes.map { theme, markets in
            let liquidity = markets.reduce(0) { $0 + ($1.liquidity ?? 0) }
            let volume24h = markets.reduce(0) { $0 + ($1.volume24h ?? 0) }
            let tailRisk = markets.filter { market in
                guard let yes = market.yes else { return false }
                return yes >= 0.05 && yes <= 0.25
            }.count
            let maxMove = markets.compactMap(\.oneDayChange).max { abs($0) < abs($1) }
            return ThemeSummary(theme: theme, markets: markets.count, liquidity: liquidity,
                                volume24h: volume24h, tailRisk: tailRisk, maxMove: maxMove)
        }
        .sorted {
            if $0.liquidity == $1.liquidity { return $0.theme < $1.theme }
            return $0.liquidity > $1.liquidity
        }
    }
}

/// world_intel_snapshot.json — read-only macro/commodity context beside market candidates.
public struct WorldIntelSnapshot: Codable, Equatable, Sendable {
    public struct Quote: Codable, Equatable, Sendable, Identifiable {
        public var id: String { key }
        public var key: String
        public var label: String
        public var ok: Bool
        public var prevClose: Double?
        public var price: Double?
        public var symbol: String
        public var changePct: Double?

        enum CodingKeys: String, CodingKey {
            case key, label, ok, price, symbol
            case prevClose = "prev_close"
            case changePct = "change_pct"
        }
    }

    public var date: String
    public var generatedAt: String
    public var mode: String
    public var quotes: [Quote]
    public var riskTags: [String]
    public var sourceNote: String

    enum CodingKeys: String, CodingKey {
        case date, mode, quotes
        case generatedAt = "generated_at"
        case riskTags = "risk_tags"
        case sourceNote = "source_note"
    }

    public var sortedQuotes: [Quote] {
        let order = ["vix", "dxy", "tnx", "gold", "wti", "btc", "spx", "nasdaq", "silver", "natgas"]
        return quotes.sorted { lhs, rhs in
            let left = order.firstIndex(of: lhs.key) ?? Int.max
            let right = order.firstIndex(of: rhs.key) ?? Int.max
            if left == right { return lhs.label < rhs.label }
            return left < right
        }
    }
}
