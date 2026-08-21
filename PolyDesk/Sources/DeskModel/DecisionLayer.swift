import Foundation

/// daily_decision_layer.json — the paper-only daily decision sheet built from all scan outputs.
public struct DecisionLayer: Codable, Equatable, Sendable {
    public struct SourceDetail: Codable, Equatable, Sendable, Identifiable {
        public var name: String
        public var path: String
        public var exists: Bool
        public var fresh: Bool
        public var modifiedAt: String?
        public var ageHours: Double?
        public var note: String

        public var id: String { name }

        enum CodingKeys: String, CodingKey {
            case name, path, exists, fresh, note
            case modifiedAt = "modified_at"
            case ageHours = "age_hours"
        }
    }

    public struct TimelineEvent: Codable, Equatable, Sendable, Identifiable {
        public var label: String
        public var at: String
        public var detail: String

        public var id: String { "\(label)-\(at)-\(detail)" }
    }

    public struct ResearchNote: Codable, Equatable, Sendable, Identifiable {
        public var title: String
        public var note: String
        public var guardrail: String

        public var id: String { title }
    }

    public struct Context: Codable, Equatable, Sendable {
        public var signals: [String]
        public var vetoThemes: [String]
        public var fresh: [String: Bool]

        enum CodingKeys: String, CodingKey {
            case signals, fresh
            case vetoThemes = "veto_themes"
        }
    }

    public struct Candidate: Codable, Equatable, Sendable, Identifiable {
        public var id: String
        public var title: String
        public var lane: String
        public var read: String
        public var action: String
        public var score: Int
        public var reasons: [String]
        public var vetoes: [String]
        public var sources: [String]
        public var notes: [String]?
        public var evidence: [String]?
        public var nextAction: String?
        public var sourceDetails: [SourceDetail]?
        /// Accrual fields, added 2026-08-17 alongside decision_ledger.jsonl. All optional — the
        /// shipped fixtures predate them, and a candidate written before the ledger existed has
        /// no history to report.
        public var firstSeen: String?
        public var daysSeen: Int?
        public var readPrev: String?
        public var readFlips: Int?
        /// "new" | "stable" | "flipped" | "returned"
        public var churn: String?

        enum CodingKeys: String, CodingKey {
            case id, title, lane, read, action, score, reasons, vetoes, sources, notes, evidence
            case churn
            case nextAction = "next_action"
            case sourceDetails = "source_details"
            case firstSeen = "first_seen"
            case daysSeen = "days_seen"
            case readPrev = "read_prev"
            case readFlips = "read_flips"
        }

        /// A read that oscillates is noise, not evidence — the failure mode that made
        /// smart_money's EDGE a false positive. Surfaced at triage time.
        public var isUnstable: Bool { (readFlips ?? 0) >= 3 || churn == "flipped" }
    }

    /// Roll-up of decision_ledger.jsonl — how much history the layer has, and what moved.
    public struct History: Codable, Equatable, Sendable {
        public struct Dropped: Codable, Equatable, Sendable, Identifiable {
            public var id: String
            public var title: String
            public var lane: String
            public var lastRead: String
            public var lastSeen: String

            enum CodingKeys: String, CodingKey {
                case id, title, lane
                case lastRead = "last_read"
                case lastSeen = "last_seen"
            }
        }

        public struct Flip: Codable, Equatable, Sendable, Identifiable {
            public var id: String
            public var title: String
            public var from: String
            public var to: String
        }

        public var rowsTotal: Int?
        public var appendedToday: Int?
        public var daysTracked: Int?
        public var droppedSinceLastRun: [Dropped]?
        public var flippedToday: [Flip]?

        enum CodingKeys: String, CodingKey {
            case rowsTotal = "rows_total"
            case appendedToday = "appended_today"
            case daysTracked = "days_tracked"
            case droppedSinceLastRun = "dropped_since_last_run"
            case flippedToday = "flipped_today"
        }
    }

    public var date: String
    public var generatedAt: String
    public var mode: String
    public var thesis: String
    public var context: Context
    public var candidates: [Candidate]
    public var runTimeline: [TimelineEvent]?
    public var researchNotes: [ResearchNote]?
    public var history: History?

    enum CodingKeys: String, CodingKey {
        case date, mode, thesis, context, candidates, history
        case generatedAt = "generated_at"
        case runTimeline = "run_timeline"
        case researchNotes = "research_notes"
    }

    /// Candidates whose read is not holding still.
    public var unstableCandidates: [Candidate] { candidates.filter(\.isUnstable) }

    public var candidateCountsByRead: [String: Int] {
        Dictionary(grouping: candidates, by: \.read).mapValues(\.count)
    }

    public var topCandidate: Candidate? {
        candidates.sorted { lhs, rhs in
            if lhs.score == rhs.score { return lhs.title < rhs.title }
            return lhs.score > rhs.score
        }.first
    }
}
