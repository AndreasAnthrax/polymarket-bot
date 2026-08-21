import Foundation

/// reflex_health.json — fleet health for the REFLEX variants.
///
/// The reflex fleet is six always-on collectors feeding the desk, and PolyDesk had no view of any
/// of them: a variant could go blind for a week and the only symptom would be a lane quietly
/// reporting nothing. This surfaces the two DIFFERENT ways a collector fails, which must not be
/// conflated:
///
///  - **DEGRADED** — the fetch itself failed. The watch is broken.
///  - **quiet** — the fetch succeeded but nothing has changed in `quietDaysThreshold` days. The
///    watch works and is pointed at something that does not move. That is a targeting problem,
///    not a fault, and "fixing" it like an error would be wrong.
public struct ReflexHealth: Codable, Equatable, Sendable {
    public struct Totals: Codable, Equatable, Sendable {
        public var cycles: Int
        public var checked: Int
        public var changed: Int
        public var degraded: Int
        public var unchanged: Int
        public var firstSeen: Int?

        enum CodingKeys: String, CodingKey {
            case cycles, checked, changed, degraded, unchanged
            case firstSeen = "first_seen"
        }
    }

    public struct QuietWatch: Codable, Equatable, Sendable, Identifiable {
        public var watch: String
        /// Null when the watch has NEVER changed since tracking began — not "0 days".
        public var days: Int?
        public var lastChange: String?

        public var id: String { watch }

        enum CodingKeys: String, CodingKey {
            case watch, days
            case lastChange = "last_change"
        }
    }

    public struct Variant: Codable, Equatable, Sendable, Identifiable {
        public var variant: String
        public var watches: Int
        public var totals: Totals
        public var quiet: [QuietWatch]
        /// watch name → (error text → count)
        public var errorsByWatch: [String: [String: Int]]
        public var unattributedErrors: Int?

        public var id: String { variant }

        enum CodingKeys: String, CodingKey {
            case variant, watches, totals, quiet
            case errorsByWatch = "errors_by_watch"
            case unattributedErrors = "unattributed_errors"
        }

        /// Share of fetches that failed. The honest health number — raw DEGRADED counts favour
        /// whichever variant has simply run the longest.
        public var errorRate: Double {
            totals.checked > 0 ? Double(totals.degraded) / Double(totals.checked) : 0
        }

        /// Share of watches pointed at something that has stopped moving.
        public var quietShare: Double {
            watches > 0 ? Double(quiet.count) / Double(watches) : 0
        }

        /// Flattened failing watches, worst first.
        public var failingWatches: [(watch: String, count: Int, error: String)] {
            errorsByWatch.flatMap { watch, errors in
                errors.map { (watch: watch, count: $0.value, error: $0.key) }
            }
            .sorted { $0.count > $1.count }
        }

        /// A collector worth looking at: failing often, or mostly watching still water.
        public var needsAttention: Bool { errorRate > 0.02 || quietShare > 0.5 }
    }

    public var generatedAt: String
    public var mode: String?
    public var quietDaysThreshold: Int?
    public var variants: [Variant]

    enum CodingKeys: String, CodingKey {
        case mode, variants
        case generatedAt = "generated_at"
        case quietDaysThreshold = "quiet_days_threshold"
    }

    public var totalCycles: Int { variants.reduce(0) { $0 + $1.totals.cycles } }
    public var totalDegraded: Int { variants.reduce(0) { $0 + $1.totals.degraded } }
    public var variantsNeedingAttention: [Variant] { variants.filter(\.needsAttention) }
}
