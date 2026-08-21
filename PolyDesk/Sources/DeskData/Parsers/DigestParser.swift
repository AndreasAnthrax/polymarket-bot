import Foundation
import DeskModel

/// poly_digest.txt — emoji-prefixed lane lines + `**Bottom line:** …`.
/// Grapheme-safe: lane markers like ☣️ are multi-scalar; we operate on Characters and
/// treat ANY leading non-ASCII symbol as a lane emoji (forward-compatible with new lanes).
public enum DigestParser: BriefParser {
    public static let fileName = "poly_digest.txt"

    public static func parse(_ text: String) throws -> Digest {
        let lines = text.split(separator: "\n", omittingEmptySubsequences: true).map(String.init)
        guard lines.first?.contains("Polymarket Daily Digest") == true else {
            throw ParseError("not a digest")
        }
        var lanes: [DigestLane] = []
        var bottomLine = ""
        for line in lines.dropFirst() {
            if line.hasPrefix("**Bottom line:**") {
                bottomLine = line.replacingOccurrences(of: "**Bottom line:**", with: "")
                    .trimmingCharacters(in: .whitespaces)
                continue
            }
            guard let first = line.first, !first.isASCII, !line.hasPrefix("_") else { continue }
            // `📊 **Name:** body` — split on the bold-name convention.
            let afterEmoji = line.dropFirst().trimmingCharacters(in: .whitespaces)
            guard afterEmoji.hasPrefix("**"), let nameEnd = afterEmoji.range(of: ":**") else { continue }
            let name = String(afterEmoji[afterEmoji.index(afterEmoji.startIndex, offsetBy: 2)..<nameEnd.lowerBound])
            let body = String(afterEmoji[nameEnd.upperBound...]).trimmingCharacters(in: .whitespaces)
            lanes.append(DigestLane(emoji: String(first),
                                    name: name,
                                    body: body,
                                    mood: BriefText.mood(fromLeading: body.first)))
        }
        guard !lanes.isEmpty else { throw ParseError("digest had no lane lines") }
        return Digest(dateString: BriefText.headerDateString(in: lines.first ?? "") ?? "",
                      lanes: lanes, bottomLine: bottomLine)
    }
}

/// scoreboard.txt — extracts the trials-graded lane-verdict block.
public enum ScoreboardTextParser: BriefParser {
    public static let fileName = "scoreboard.txt"

    public static func parse(_ text: String) throws -> ScoreboardText {
        guard text.contains("Polymarket Scoreboard") else { throw ParseError("not a scoreboard") }
        var verdicts: [LaneVerdict] = []
        for rawLine in text.split(separator: "\n") {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            guard let first = line.first, !first.isASCII else { continue }
            // `🟢 no_carry: NO_EDGE` — verdict lines only (single word before/after colon).
            let rest = line.dropFirst().trimmingCharacters(in: .whitespaces)
            let parts = rest.split(separator: ":", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
            guard parts.count == 2, !parts[0].contains(" "),
                  parts[1].allSatisfy({ $0.isUppercase || $0 == "_" }), !parts[1].isEmpty else { continue }
            verdicts.append(LaneVerdict(lane: parts[0], verdict: parts[1],
                                        mood: BriefText.mood(fromLeading: first)))
        }
        return ScoreboardText(dateString: BriefText.headerDateString(in: text) ?? "",
                              verdicts: verdicts, rawText: text)
    }
}
