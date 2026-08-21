import Foundation

/// strategy_v2_decisions.jsonl — reason-coded gate decisions with shadow grading.
/// Every non-key field is Optional: rows omit trade detail on early rejects.
public struct StrategyDecision: Codable, Equatable, Sendable, Identifiable {
    public var id: String { (slug ?? "?") + (decided_at ?? "?") }
    public var decided_at: String?
    public var slug: String?
    public var question: String?
    public var forecast_prob: Double?
    public var ledger_market_prob: Double?
    public var live_market_prob: Double?
    public var divergence_live: Double?
    public var side: String?
    public var entry_price: Double?
    public var horizon_days: Double?
    public var liquidity: Double?
    public var category: String?
    public var decision: String?        // ENTER / WATCH / REJECT
    public var reason_code: String?
    public var status: String?
    public var outcome: Int?
    public var resolved_date: String?
    public var realized_return: Double?
}

/// strategy_v2_explore.jsonl — the experimental tiny-stake ledger (different key names by design).
public struct ExploreTrade: Codable, Equatable, Sendable, Identifiable {
    public var id: String { (question ?? "?") + (timestamp ?? "") }
    public var timestamp: String?
    public var question: String?
    public var side: String?
    public var entry_price: Double?
    public var paper_size: Double?
    public var status: String?
    public var outcome: Int?
    public var resolved_date: String?
    public var realized_return: Double?
    public var reason_code: String?
    public var category: String?
}

/// no_carry_ledger.jsonl — the forward NO-carry calibration book.
public struct NoCarryPosition: Codable, Equatable, Sendable, Identifiable {
    public var id: String { slug ?? question ?? UUID().uuidString }
    public var slug: String?
    public var question: String?
    public var no_price: Double?
    public var entry: Double?
    public var carry: Double?
    public var snapshot_date: String?
    public var end_date: String?
    public var days_at_entry: Double?
    public var liquidity: Double?
    public var status: String?          // open / resolved
    public var outcome: String?         // "no" / "yes"
    public var resolved_date: String?
    public var realized_return: Double?
}

/// calibration_ledger.jsonl — the unbiased mechanical band sample.
public struct CalibrationRow: Codable, Equatable, Sendable, Identifiable {
    public var id: String { slug ?? UUID().uuidString }
    public var slug: String?
    public var question: String?
    public var yes_price: Double?
    public var band: String?
    public var category: String?
    public var liquidity: Double?
    public var snapshot_date: String?
    public var end_date: String?
    public var days_to_end: Double?
    public var status: String?
    public var outcome: Int?
    public var resolved_date: String?
}

/// brier_ledger.jsonl — every logged forecast with the crowd price it was graded against.
/// `quarantined` is a string tag in the ledger (quarantine date/note), so any present,
/// non-empty, non-false value counts as quarantined.
public struct BrierRow: Codable, Equatable, Sendable {
    public var captured_at: String?
    public var forecasted_at: String?
    public var slug: String?
    public var question: String?
    public var market_prob: Double?
    public var forecast_prob: Double?
    public var forecast_source: String?
    public var end_date: String?
    public var outcome: Int?
    public var quarantined: Bool?

    enum CodingKeys: String, CodingKey {
        case captured_at, forecasted_at, slug, question, market_prob,
             forecast_prob, forecast_source, end_date, outcome, quarantined
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        captured_at = try container.decodeIfPresent(String.self, forKey: .captured_at)
        forecasted_at = try container.decodeIfPresent(String.self, forKey: .forecasted_at)
        slug = try container.decodeIfPresent(String.self, forKey: .slug)
        question = try container.decodeIfPresent(String.self, forKey: .question)
        market_prob = try container.decodeIfPresent(Double.self, forKey: .market_prob)
        forecast_prob = try container.decodeIfPresent(Double.self, forKey: .forecast_prob)
        forecast_source = try container.decodeIfPresent(String.self, forKey: .forecast_source)
        end_date = try container.decodeIfPresent(String.self, forKey: .end_date)
        outcome = try container.decodeIfPresent(Int.self, forKey: .outcome)
        if let flag = try? container.decodeIfPresent(Bool.self, forKey: .quarantined) {
            quarantined = flag
        } else if let tag = try? container.decodeIfPresent(String.self, forKey: .quarantined) {
            quarantined = !tag.isEmpty
        } else {
            quarantined = container.contains(.quarantined) ? true : nil
        }
    }
}
