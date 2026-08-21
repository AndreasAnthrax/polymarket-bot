import Foundation

/// A `[RESULT] key=value … trailing prose` line (patterns/strategy_v2/smart_money briefs).
public struct ResultLine: Equatable, Sendable {
    public var fields: [String: String]
    public var trailing: String

    public init(fields: [String: String], trailing: String) {
        self.fields = fields
        self.trailing = trailing
    }
}

/// win_quality_brief.txt: `[GRADE] WEAK_EDGE` + `[WHY] …`.
public struct WinQuality: Equatable, Sendable {
    public var grade: String
    public var why: String

    public init(grade: String, why: String) {
        self.grade = grade
        self.why = why
    }
}

/// analyst_note.txt — the daily PolyLLM commentary. v2 notes carry themed `## ` sections
/// (oil/employment/geopolitics/central banks/desk); older or fallback notes have none and
/// render via the flat `bullets` list.
public struct AnalystNote: Equatable, Sendable {
    public struct Section: Equatable, Sendable, Identifiable {
        public var id: String { title }
        public var title: String
        public var bullets: [String]
        public var watchLine: String?

        public init(title: String, bullets: [String], watchLine: String?) {
            self.title = title
            self.bullets = bullets
            self.watchLine = watchLine
        }
    }

    public var dateString: String
    public var model: String
    public var body: String
    public var bullets: [String]
    public var sections: [Section]
    public var tldr: String?

    public init(dateString: String, model: String, body: String, bullets: [String],
                sections: [Section] = [], tldr: String?) {
        self.dateString = dateString
        self.model = model
        self.body = body
        self.bullets = bullets
        self.sections = sections
        self.tldr = tldr
    }
}

/// A QUIET/ALERT status file (crypto_taker_tripwire.txt, no_carry_edge.txt line 1).
public struct Tripwire: Equatable, Sendable, Identifiable {
    public var id: String       // stable key, e.g. "crypto_taker"
    public var name: String
    public var alert: Bool
    public var line: String

    public init(id: String, name: String, alert: Bool, line: String) {
        self.id = id
        self.name = name
        self.alert = alert
        self.line = line
    }
}

/// Parsed-lite card for the smaller briefs (scan summary, LP, movers, divergence, weather, patterns).
public struct MiniBrief: Equatable, Sendable, Identifiable {
    public var id: String
    public var title: String
    public var keyValues: [(String, String)]
    public var bullets: [String]
    public var rawText: String

    public init(id: String, title: String, keyValues: [(String, String)], bullets: [String], rawText: String) {
        self.id = id
        self.title = title
        self.keyValues = keyValues
        self.bullets = bullets
        self.rawText = rawText
    }

    public static func == (lhs: MiniBrief, rhs: MiniBrief) -> Bool {
        lhs.id == rhs.id && lhs.rawText == rhs.rawText
    }
}

/// Strategy v2 brief roll-up: the [RESULT] + [EXPLORE] machine lines.
public struct StrategyBriefSummary: Equatable, Sendable {
    public var result: ResultLine?
    public var exploreOpen: Int?
    public var exploreSettled: Int?
    public var explorePnl: Double?
    public var rawText: String

    public init(result: ResultLine?, exploreOpen: Int?, exploreSettled: Int?, explorePnl: Double?, rawText: String) {
        self.result = result
        self.exploreOpen = exploreOpen
        self.exploreSettled = exploreSettled
        self.explorePnl = explorePnl
        self.rawText = rawText
    }
}
