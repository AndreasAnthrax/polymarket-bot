import Foundation

/// Pure aggregation helpers over the ledgers — everything the charts plot.
public enum Derived {

    // MARK: Strategy v2 reason/risk diagnostics

    public struct DecisionReasonSummary: Equatable, Sendable, Identifiable {
        public var id: String { decision + reasonCode }
        public var decision: String
        public var reasonCode: String
        public var count: Int
        public var averageAbsDivergence: Double?
        public var averageLiquidity: Double?

        public init(decision: String, reasonCode: String, count: Int, averageAbsDivergence: Double?,
                    averageLiquidity: Double?) {
            self.decision = decision
            self.reasonCode = reasonCode
            self.count = count
            self.averageAbsDivergence = averageAbsDivergence
            self.averageLiquidity = averageLiquidity
        }
    }

    public static func decisionReasonSummaries(_ rows: [StrategyDecision]) -> [DecisionReasonSummary] {
        let keyed = Dictionary(grouping: rows) { row in
            (row.decision ?? "UNKNOWN") + "|" + (row.reason_code ?? "NO_REASON")
        }
        return keyed.map { key, group in
            let parts = key.split(separator: "|", maxSplits: 1).map(String.init)
            let divergences = group.compactMap(\.divergence_live).map(abs)
            let liquidities = group.compactMap(\.liquidity)
            return DecisionReasonSummary(
                decision: parts.first ?? "UNKNOWN",
                reasonCode: parts.count > 1 ? parts[1] : "NO_REASON",
                count: group.count,
                averageAbsDivergence: average(divergences),
                averageLiquidity: average(liquidities)
            )
        }
        .sorted {
            if $0.count == $1.count { return $0.reasonCode < $1.reasonCode }
            return $0.count > $1.count
        }
    }

    public struct ExitSimulation: Equatable, Sendable, Identifiable {
        public var id: String { slug + reason }
        public var slug: String
        public var question: String
        public var reason: String
        public var returnValue: Double?
        public var colorHint: String

        public init(slug: String, question: String, reason: String, returnValue: Double?, colorHint: String) {
            self.slug = slug
            self.question = question
            self.reason = reason
            self.returnValue = returnValue
            self.colorHint = colorHint
        }
    }

    public static func exitSimulations(_ rows: [StrategyDecision]) -> [ExitSimulation] {
        rows
            .filter { ($0.decision == "WATCH" || $0.status == "shadow" || $0.status == "shadow_settled") && $0.question != nil }
            .sorted { ($0.decided_at ?? "") > ($1.decided_at ?? "") }
            .prefix(10)
            .map { row in
                let ret = row.realized_return
                let reason: String
                let hint: String
                if let ret, ret >= 0.50 {
                    reason = "take-profit would have fired"
                    hint = "positive"
                } else if let ret, ret <= -0.30 {
                    reason = "stop-loss would have fired"
                    hint = "negative"
                } else if row.outcome != nil {
                    reason = "resolved inside the hold band"
                    hint = "quiet"
                } else if let horizon = row.horizon_days, horizon > 30 {
                    reason = "too long to hold cleanly"
                    hint = "warn"
                } else if row.decision == "WATCH" {
                    reason = "paper hold; needs live midprice"
                    hint = "accent"
                } else {
                    reason = "no exit trigger yet"
                    hint = "quiet"
                }
                return ExitSimulation(slug: row.slug ?? "?",
                                      question: row.question ?? "?",
                                      reason: reason,
                                      returnValue: ret,
                                      colorHint: hint)
            }
    }

    public struct SurfaceRiskRow: Equatable, Sendable, Identifiable {
        public var id: String { marketID }
        public var marketID: String
        public var question: String
        public var theme: String
        public var liquidity: Double
        public var yes: Double
        public var volume24h: Double
        public var oneDayChange: Double
        public var riskLabel: String
        public var imbalanceProxy: Double
        public var depthScore: Double
        public var tripFlag: Bool

        public init(marketID: String, question: String, theme: String, liquidity: Double, yes: Double,
                    volume24h: Double, oneDayChange: Double, riskLabel: String, imbalanceProxy: Double,
                    depthScore: Double, tripFlag: Bool) {
            self.marketID = marketID
            self.question = question
            self.theme = theme
            self.liquidity = liquidity
            self.yes = yes
            self.volume24h = volume24h
            self.oneDayChange = oneDayChange
            self.riskLabel = riskLabel
            self.imbalanceProxy = imbalanceProxy
            self.depthScore = depthScore
            self.tripFlag = tripFlag
        }
    }

    public static func surfaceRiskRows(_ markets: [PMXTReadOnlySnapshot.Market]) -> [SurfaceRiskRow] {
        markets.compactMap { market in
            guard let yes = market.yes else { return nil }
            let liquidity = market.liquidity ?? 0
            let volume24h = market.volume24h ?? 0
            let oneDayChange = market.oneDayChange ?? 0
            let depthScore = min(1, liquidity / 100_000)
            let velocity = liquidity > 0 ? min(1, volume24h / liquidity) : 1
            let moveStress = min(1, abs(oneDayChange) / 0.08)
            let tailStress = (0.05...0.25).contains(yes) ? 0.35 : 0
            let imbalanceProxy = max(-1, min(1, oneDayChange * 8 + (velocity - 0.25) * 0.5))
            let score = (1 - depthScore) * 0.45 + velocity * 0.25 + moveStress * 0.20 + tailStress
            let label: String
            if liquidity < 10_000 {
                label = "blocked: thin"
            } else if score >= 0.70 {
                label = "trip watch"
            } else if score >= 0.40 {
                label = "depth check"
            } else {
                label = "cleaner"
            }
            return SurfaceRiskRow(marketID: market.id,
                                  question: market.question,
                                  theme: market.theme,
                                  liquidity: liquidity,
                                  yes: yes,
                                  volume24h: volume24h,
                                  oneDayChange: oneDayChange,
                                  riskLabel: label,
                                  imbalanceProxy: imbalanceProxy,
                                  depthScore: depthScore,
                                  tripFlag: label == "trip watch" || liquidity < 10_000)
        }
        .sorted {
            if $0.tripFlag != $1.tripFlag { return $0.tripFlag && !$1.tripFlag }
            if $0.depthScore == $1.depthScore { return abs($0.imbalanceProxy) > abs($1.imbalanceProxy) }
            return $0.depthScore < $1.depthScore
        }
    }

    private static func average(_ values: [Double]) -> Double? {
        guard !values.isEmpty else { return nil }
        return values.reduce(0, +) / Double(values.count)
    }

    // MARK: Calibration

    /// One implied-vs-realized bucket with a two-sided Wilson interval.
    public struct CalibrationBucket: Equatable, Sendable, Identifiable {
        public var id: String { label + category }
        public var label: String       // band string or decile label
        public var category: String    // "all" when unfaceted
        public var n: Int
        public var implied: Double
        public var realized: Double
        public var wilson: ClosedRange<Double>

        public init(label: String, category: String, n: Int, implied: Double, realized: Double,
                    wilson: ClosedRange<Double>) {
            self.label = label
            self.category = category
            self.n = n
            self.implied = implied
            self.realized = realized
            self.wilson = wilson
        }
    }

    /// Buckets resolved calibration-ledger rows by their recorded band string.
    public static func calibrationBuckets(_ rows: [CalibrationRow], byCategory: Bool) -> [CalibrationBucket] {
        let resolved = rows.filter { $0.outcome != nil && $0.yes_price != nil }
        let keyed = Dictionary(grouping: resolved) { row in
            (row.band ?? "?") + "|" + (byCategory ? (row.category ?? "other") : "all")
        }
        return keyed.compactMap { _, group -> CalibrationBucket? in
            guard let first = group.first, !group.isEmpty else { return nil }
            let n = group.count
            let wins = group.reduce(0) { $0 + ($1.outcome ?? 0) }
            let implied = group.reduce(0.0) { $0 + ($1.yes_price ?? 0) } / Double(n)
            return CalibrationBucket(label: first.band ?? "?",
                                     category: byCategory ? (first.category ?? "other") : "all",
                                     n: n,
                                     implied: implied,
                                     realized: Double(wins) / Double(n),
                                     wilson: Wilson.interval(wins: wins, n: n))
        }
        .sorted { ($0.label, $0.category) < ($1.label, $1.category) }
    }

    /// Buckets guard-clean resolved brier rows into probability deciles of the crowd price.
    public static func brierDecileBuckets(_ rows: [BrierRow]) -> [CalibrationBucket] {
        let clean = rows.filter { $0.outcome != nil && $0.market_prob != nil && $0.quarantined != true }
        let keyed = Dictionary(grouping: clean) { row -> Int in
            min(9, max(0, Int((row.market_prob ?? 0) * 10)))
        }
        return keyed.compactMap { decile, group -> CalibrationBucket? in
            guard !group.isEmpty else { return nil }
            let n = group.count
            let wins = group.reduce(0) { $0 + ($1.outcome ?? 0) }
            let implied = group.reduce(0.0) { $0 + ($1.market_prob ?? 0) } / Double(n)
            let label = String(format: "%.1f–%.1f", Double(decile) / 10, Double(decile + 1) / 10)
            return CalibrationBucket(label: label, category: "all", n: n, implied: implied,
                                     realized: Double(wins) / Double(n),
                                     wilson: Wilson.interval(wins: wins, n: n))
        }
        .sorted { $0.label < $1.label }
    }

    // MARK: NO-carry

    public struct CurvePoint: Equatable, Sendable, Identifiable {
        public var id: String { dateString + "\(cumulative)" }
        public var dateString: String
        public var cumulative: Double
        public var isLoss: Bool

        public init(dateString: String, cumulative: Double, isLoss: Bool) {
            self.dateString = dateString
            self.cumulative = cumulative
            self.isLoss = isLoss
        }
    }

    /// Cumulative realized return over resolved NO-carry positions, in resolution order.
    public static func noCarryCurve(_ rows: [NoCarryPosition], minLiquidity: Double = 0) -> [CurvePoint] {
        let resolved = rows
            .filter { $0.status == "resolved" && $0.realized_return != nil && ($0.liquidity ?? 0) >= minLiquidity }
            .sorted { ($0.resolved_date ?? "") < ($1.resolved_date ?? "") }
        var cum = 0.0
        return resolved.map { row in
            cum += row.realized_return ?? 0
            return CurvePoint(dateString: row.resolved_date ?? "?", cumulative: cum,
                              isLoss: row.outcome == "yes")
        }
    }

    /// Liquidity-split summary mirroring the bot's LIQUIDITY SPLIT line.
    public struct LiquiditySplit: Equatable, Sendable {
        public var n: Int
        public var wins: Int
        public var implied: Double
        public var w95lo: Double
        public var meanReturn: Double

        public init(n: Int, wins: Int, implied: Double, w95lo: Double, meanReturn: Double) {
            self.n = n
            self.wins = wins
            self.implied = implied
            self.w95lo = w95lo
            self.meanReturn = meanReturn
        }
    }

    public static func liquiditySplit(_ rows: [NoCarryPosition], floor: Double) -> LiquiditySplit? {
        let resolved = rows.filter { $0.status == "resolved" && ($0.liquidity ?? 0) >= floor }
        guard !resolved.isEmpty else { return nil }
        let n = resolved.count
        let wins = resolved.filter { $0.outcome == "no" }.count
        let implied = resolved.reduce(0.0) { $0 + ($1.no_price ?? 0) } / Double(n)
        let mean = resolved.reduce(0.0) { $0 + ($1.realized_return ?? 0) } / Double(n)
        return LiquiditySplit(n: n, wins: wins, implied: implied,
                              w95lo: Wilson.lowerBound(wins: wins, n: n), meanReturn: mean)
    }

    /// Upcoming resolutions above the liquidity floor, grouped by end month ("2026-08").
    public static func resolutionCalendar(_ rows: [NoCarryPosition], floor: Double = 10_000) -> [(month: String, count: Int)] {
        let open = rows.filter { $0.status == "open" && ($0.liquidity ?? 0) >= floor }
        let keyed = Dictionary(grouping: open) { String(($0.end_date ?? "").prefix(7)) }
        return keyed.map { ($0.key, $0.value.count) }
            .filter { !$0.0.isEmpty }
            .sorted { $0.0 < $1.0 }
    }

    /// The k-th soonest upcoming end date above the floor — the earliest possible flip date.
    public static func earliestFlipDate(_ rows: [NoCarryPosition], winsNeeded: Int, floor: Double = 10_000) -> String? {
        guard winsNeeded > 0 else { return nil }
        let dates = rows
            .filter { $0.status == "open" && ($0.liquidity ?? 0) >= floor }
            .compactMap { $0.end_date }
            .sorted()
        guard dates.count >= winsNeeded else { return nil }
        return String(dates[winsNeeded - 1].prefix(10))
    }
}
