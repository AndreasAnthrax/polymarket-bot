import Foundation

/// Per-lane mood inferred from the leading status emoji in a digest line.
public enum Mood: String, Sendable, CaseIterable {
    case good       // 🟢 ✅
    case watch      // 🟡 ⚠️
    case alarm      // 🔴 🚨
    case sleeping   // 💤 ⏳ ⚪
    case neutral
}

/// One emoji-prefixed lane line from poly_digest.txt.
public struct DigestLane: Equatable, Sendable, Identifiable {
    public var id: String       // lane emoji + name
    public var emoji: String
    public var name: String
    public var body: String
    public var mood: Mood

    public init(emoji: String, name: String, body: String, mood: Mood) {
        self.id = emoji + name
        self.emoji = emoji
        self.name = name
        self.body = body
        self.mood = mood
    }
}

/// Parsed poly_digest.txt.
public struct Digest: Equatable, Sendable {
    public var dateString: String
    public var lanes: [DigestLane]
    public var bottomLine: String

    public init(dateString: String, lanes: [DigestLane], bottomLine: String) {
        self.dateString = dateString
        self.lanes = lanes
        self.bottomLine = bottomLine
    }

    public var hasAlarm: Bool { bottomLine.contains("🚨") }
}

/// Lane-verdict rows from scoreboard.txt's trials-graded block.
public struct LaneVerdict: Equatable, Sendable, Identifiable {
    public var id: String { lane }
    public var lane: String
    public var verdict: String
    public var mood: Mood

    public init(lane: String, verdict: String, mood: Mood) {
        self.lane = lane
        self.verdict = verdict
        self.mood = mood
    }
}

public struct ScoreboardText: Equatable, Sendable {
    public var dateString: String
    public var verdicts: [LaneVerdict]
    public var rawText: String

    public init(dateString: String, verdicts: [LaneVerdict], rawText: String) {
        self.dateString = dateString
        self.verdicts = verdicts
        self.rawText = rawText
    }
}
