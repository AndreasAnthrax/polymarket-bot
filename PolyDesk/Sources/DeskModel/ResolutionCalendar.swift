import Foundation

/// resolution_calendar.json — forward supply of resolved samples.
///
/// The Evidence screen answers "how fast is each hypothesis accruing?". This is the other half:
/// "where does the next observation come from?" Every starved lane on this desk is waiting on
/// resolutions — NO-carry needs ~82 more events, calibration has ~300 rows open — and until now
/// nothing could say whether that supply existed at all.
///
/// Sports are counted but held separate: the desk blacklists sports/negRisk, and same-day sports
/// micro-markets outnumber everything else by roughly 6:1 in the first week.
public struct ResolutionCalendar: Codable, Equatable, Sendable {
    public struct Counts: Codable, Equatable, Sendable {
        public var scanned: Int
        public var nonSports: Int
        public var longLived21d: Int
        public var sportsExcluded: Int

        enum CodingKeys: String, CodingKey {
            case scanned
            case nonSports = "non_sports"
            case longLived21d = "long_lived_21d"
            case sportsExcluded = "sports_excluded"
        }
    }

    public struct Bucket: Codable, Equatable, Sendable {
        public var total: Int
        public var nonSports: Int
        public var longLived21d: Int
        public var liquidity: Double

        enum CodingKeys: String, CodingKey {
            case total, liquidity
            case nonSports = "non_sports"
            case longLived21d = "long_lived_21d"
        }
    }

    public struct Market: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var slug: String
        public var question: String
        public var liquidity: Double
        public var endDate: String?
        public var daysToResolution: Int
        public var lifetimeDays: Int?
        public var theme: String

        enum CodingKeys: String, CodingKey {
            case id, slug, question, liquidity, theme
            case endDate = "end_date"
            case daysToResolution = "days_to_resolution"
            case lifetimeDays = "lifetime_days"
        }
    }

    public var date: String
    public var generatedAt: String
    public var counts: Counts
    public var buckets: [String: Bucket]
    public var themes: [String: Int]
    public var supply: [Market]

    enum CodingKeys: String, CodingKey {
        case date, counts, buckets, themes, supply
        case generatedAt = "generated_at"
    }

    /// Buckets in display order — dictionary iteration order is not stable.
    public static let bucketOrder: [(key: String, title: String)] = [
        ("d0_7", "0–7d"), ("d8_14", "8–14d"), ("d15_30", "15–30d"),
    ]

    public var orderedBuckets: [(title: String, bucket: Bucket)] {
        Self.bucketOrder.compactMap { entry in
            buckets[entry.key].map { (entry.title, $0) }
        }
    }

    /// Usable forward supply: non-sports markets that lived long enough to be in NO-carry's regime.
    public var usableSupply: Int { counts.longLived21d }

    /// Days of runway implied by `needed` more observations at this 30-day supply rate.
    /// Nil when nothing qualifying is coming — which is itself the answer.
    public func daysToAccrue(_ needed: Int, horizonDays: Int = 30) -> Int? {
        guard usableSupply > 0, needed > 0 else { return nil }
        let perDay = Double(usableSupply) / Double(horizonDays)
        return Int((Double(needed) / perDay).rounded(.up))
    }
}
