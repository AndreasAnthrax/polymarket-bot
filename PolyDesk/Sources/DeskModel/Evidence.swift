import Foundation

/// "What is actually close to being real?"
///
/// The desk logs every verdict test to trials.db. That log already answers a question the briefs
/// do not: for each hypothesis family, is the sample still GROWING — or is the lane re-running the
/// same frozen sample every morning and re-emitting the same NO_EDGE?
///
/// A family whose `n` has not moved in weeks is not "close to an answer"; it is parked. It costs a
/// slot in the multiplicity budget (which taxes every other lane's bar) and returns nothing. This
/// file derives that read from `TrialsReport.rows` alone — no new I/O, no schema change.
public enum Evidence {

    /// How a hypothesis family is behaving over time.
    public enum Motion: Equatable, Sendable {
        /// Sample is growing. `perDay` is observations/day across the observed span.
        case accruing(perDay: Double)
        /// `n` unchanged for `days`, yet the lane keeps re-testing it.
        case stalled(days: Int)
        /// Only ever tested once — no trend to read yet.
        case single

        public var isStalled: Bool { if case .stalled = self { return true }; return false }
    }

    /// One (lane, test_id) hypothesis family, rolled up across all its recorded runs.
    public struct Family: Equatable, Sendable, Identifiable {
        public var lane: String
        public var testID: String
        public var runs: Int              // how many times this hypothesis was tested
        public var n: Int                 // latest sample size
        public var stat: Double           // latest test statistic (semantics vary per lane)
        public var verdict: String        // latest verdict
        public var firstSeen: Date?
        public var lastSeen: Date?
        public var motion: Motion
        /// Days since `n` last changed. Nil when there is only one run.
        public var daysSinceSampleGrew: Int?

        public var id: String { "\(lane)\u{1F}\(testID)" }
        public var isEdge: Bool { verdict.uppercased() == "EDGE" }

        /// Short label for the family — test_id minus the parameter soup, when there is one.
        public var shortTest: String {
            if let head = testID.split(separator: "|").first, head != testID[...] {
                return String(head)
            }
            return testID
        }

        /// Projected days until the sample reaches `target`, at the observed accrual rate.
        /// Nil when stalled (never), already there, or too few runs to estimate.
        public func daysTo(n target: Int) -> Int? {
            guard n < target, case .accruing(let perDay) = motion, perDay > 0 else { return nil }
            return Int((Double(target - n) / perDay).rounded(.up))
        }

        public init(lane: String, testID: String, runs: Int, n: Int, stat: Double, verdict: String,
                    firstSeen: Date?, lastSeen: Date?, motion: Motion, daysSinceSampleGrew: Int?) {
            self.lane = lane
            self.testID = testID
            self.runs = runs
            self.n = n
            self.stat = stat
            self.verdict = verdict
            self.firstSeen = firstSeen
            self.lastSeen = lastSeen
            self.motion = motion
            self.daysSinceSampleGrew = daysSinceSampleGrew
        }
    }

    /// Desk-wide multiplicity state. `N` is what `trials.py` charges every verdict against.
    public struct Budget: Equatable, Sendable {
        public var families: Int
        public var z: Double

        public init(families: Int) {
            self.families = families
            self.z = Wilson.deflatedZ(N: families)
        }

        /// The z the desk would face after adding `k` new hypothesis families.
        public func z(adding k: Int) -> Double { Wilson.deflatedZ(N: families + k) }

        /// What adding `k` families costs a lane sitting at `wins`/`n`, in Wilson-bound points.
        /// This is the number to look at before importing a pile of strategies: every new family
        /// raises the bar for every EXISTING lane too.
        public func boundCost(adding k: Int, wins: Int, n: Int) -> Double {
            let before = Wilson.lowerBound(wins: wins, n: n, z: z)
            let after = Wilson.lowerBound(wins: wins, n: n, z: z(adding: k))
            return before - after
        }
    }

    // MARK: - Derivation

    /// trials.py writes `datetime.now(timezone.utc).isoformat(timespec="seconds")`, i.e. a fixed
    /// `YYYY-MM-DDTHH:MM:SS+00:00`. Parsed by hand rather than with a stored ISO8601DateFormatter:
    /// formatters are reference types and not Sendable, so a `static let` one is a hard error under
    /// Swift 6 strict concurrency. This is also allocation-free and cannot drift with locale.
    public static func parseTS(_ s: String) -> Date? {
        let digits = s.prefix(19)                       // YYYY-MM-DDTHH:MM:SS
        guard digits.count == 19 else { return nil }
        let parts = digits.split(whereSeparator: { "-T:".contains($0) })
        guard parts.count == 6, let year = Int(parts[0]), let month = Int(parts[1]),
              let day = Int(parts[2]), let hour = Int(parts[3]), let minute = Int(parts[4]),
              let second = Int(parts[5]) else { return nil }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .gmt
        return calendar.date(from: DateComponents(year: year, month: month, day: day,
                                                  hour: hour, minute: minute, second: second))
    }

    /// Roll `TrialsReport` rows up into hypothesis families, newest-activity first.
    /// Rows are assumed to arrive in id order (TrialsDB reads `ORDER BY id`), so "latest" is last.
    public static func families(from report: TrialsReport, now: Date = .now,
                                calendar: Calendar = .current) -> [Family] {
        var grouped: [String: [TrialRow]] = [:]
        var order: [String] = []
        for row in report.rows {
            let key = "\(row.lane)\u{1F}\(row.testID)"
            if grouped[key] == nil { order.append(key) }
            grouped[key, default: []].append(row)
        }

        return order.compactMap { key -> Family? in
            guard let rows = grouped[key], let last = rows.last else { return nil }
            let firstTS = rows.first.flatMap { parseTS($0.ts) }
            let lastTS = parseTS(last.ts)

            // When did n last actually change? Walk back to the last row with a different n.
            var growthDate: Date?
            if rows.count > 1 {
                for row in rows.reversed() where row.n != last.n {
                    growthDate = parseTS(row.ts)
                    break
                }
                // n never changed across the whole history → date the stall from the first run.
                if growthDate == nil { growthDate = firstTS }
            }

            let daysSinceGrew: Int? = growthDate.flatMap { d in
                calendar.dateComponents([.day], from: calendar.startOfDay(for: d),
                                        to: calendar.startOfDay(for: now)).day
            }

            let motion: Motion
            if rows.count < 2 {
                motion = .single
            } else if let first = firstTS, let lastDate = lastTS, last.n > (rows.first?.n ?? 0) {
                let span = lastDate.timeIntervalSince(first) / 86_400
                let gained = Double(last.n - (rows.first?.n ?? 0))
                motion = span >= 1 ? .accruing(perDay: gained / span) : .accruing(perDay: gained)
            } else {
                motion = .stalled(days: daysSinceGrew ?? 0)
            }

            return Family(lane: last.lane, testID: last.testID, runs: rows.count, n: last.n,
                          stat: last.stat, verdict: last.verdict,
                          firstSeen: firstTS, lastSeen: lastTS,
                          motion: motion, daysSinceSampleGrew: daysSinceGrew)
        }
        .sorted { ($0.lastSeen ?? .distantPast) > ($1.lastSeen ?? .distantPast) }
    }

    /// The desk's current multiplicity budget: one slot per distinct family.
    public static func budget(from report: TrialsReport) -> Budget {
        var seen = Set<String>()
        for row in report.rows { seen.insert("\(row.lane)\u{1F}\(row.testID)") }
        return Budget(families: seen.count)
    }
}
