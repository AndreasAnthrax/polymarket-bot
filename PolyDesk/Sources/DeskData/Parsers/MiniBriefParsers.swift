import Foundation
import DeskModel

/// Parsed-lite handling for the smaller briefs: pull `Key: value` pairs and bullet lines,
/// keep the raw text as the fallback view. Never throws for shape — a MiniBrief is best-effort.
public enum MiniBriefParser {
    public static func parse(id: String, title: String, text: String) -> MiniBrief {
        var keyValues: [(String, String)] = []
        var bullets: [String] = []
        for rawLine in text.split(separator: "\n", omittingEmptySubsequences: true) {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            if line.hasPrefix("-") || line.hasPrefix("•") || line.hasPrefix("↑") || line.hasPrefix("↓") {
                bullets.append(line.trimmingCharacters(in: CharacterSet(charactersIn: "-• ")))
            } else if let colon = line.firstIndex(of: ":"),
                      line.distance(from: line.startIndex, to: colon) < 28,
                      !line.hasPrefix("**"), !line.contains("http") {
                let key = String(line[..<colon]).trimmingCharacters(in: .whitespaces)
                let value = String(line[line.index(after: colon)...]).trimmingCharacters(in: .whitespaces)
                if !key.isEmpty, !value.isEmpty, !key.contains("=") {
                    keyValues.append((key, value))
                }
            }
        }
        return MiniBrief(id: id, title: title,
                         keyValues: Array(keyValues.prefix(10)),
                         bullets: Array(bullets.prefix(12)),
                         rawText: text)
    }
}
