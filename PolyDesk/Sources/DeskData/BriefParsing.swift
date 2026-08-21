import Foundation
import DeskModel

public struct ParseError: Error, CustomStringConvertible {
    public let message: String
    public init(_ message: String) { self.message = message }
    public var description: String { message }
}

/// Every .txt brief parser: pure text in, typed value out. Throws on files that fail shape
/// validation (empty, torn mid-write) so the loader can keep the last-good value.
public protocol BriefParser: Sendable {
    associatedtype Output: Sendable
    static var fileName: String { get }
    static func parse(_ text: String) throws -> Output
}

/// Shared helpers for the marker conventions the bot's briefs use.
public enum BriefText {
    /// Extracts the `— YYYY-MM-DD` header date (em-dash convention, every brief carries one).
    public static func headerDate(in text: String) -> Date? {
        guard let range = text.range(of: #"— (\d{4}-\d{2}-\d{2})"#, options: .regularExpression) else {
            return nil
        }
        let match = String(text[range].dropFirst(2)).trimmingCharacters(in: .whitespaces)
        return dateFormatter.date(from: match)
    }

    public static func headerDateString(in text: String) -> String? {
        guard let range = text.range(of: #"— (\d{4}-\d{2}-\d{2})"#, options: .regularExpression) else {
            return nil
        }
        return String(text[range].dropFirst(2)).trimmingCharacters(in: .whitespaces)
    }

    /// Finds the last `[KEY] …` line, e.g. marker "[RESULT]".
    public static func markerLine(_ marker: String, in text: String) -> String? {
        text.split(separator: "\n", omittingEmptySubsequences: true)
            .last { $0.trimmingCharacters(in: .whitespaces).hasPrefix(marker) }
            .map { $0.trimmingCharacters(in: .whitespaces) }
    }

    /// Tokenizes `key=value key2=value2 — trailing prose` payloads.
    /// Values run until the next ` key=` token; the tail after the last value is `trailing`.
    public static func keyValues(from payload: String) -> (fields: [String: String], trailing: String) {
        var fields: [String: String] = [:]
        var trailing: [String] = []
        for token in payload.split(separator: " ") {
            if let eq = token.firstIndex(of: "="), token.distance(from: token.startIndex, to: eq) > 0,
               trailing.isEmpty {
                let key = String(token[..<eq])
                let value = String(token[token.index(after: eq)...])
                fields[key] = value
            } else if !fields.isEmpty {
                trailing.append(String(token))
            }
        }
        return (fields, trailing.joined(separator: " "))
    }

    /// Leading status emoji → Mood. Strips U+FE0F variation selectors before matching.
    public static func mood(fromLeading character: Character?) -> Mood {
        guard let character else { return .neutral }
        let stripped = String(character.unicodeScalars.filter { $0.value != 0xFE0F })
        switch stripped {
        case "🟢", "✅": return .good
        case "🟡", "⚠": return .watch
        case "🔴", "🚨": return .alarm
        case "💤", "⏳", "⚪": return .sleeping
        default: return .neutral
        }
    }

    public static let dateFormatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        f.timeZone = .current
        f.locale = Locale(identifier: "en_US_POSIX")
        return f
    }()

    public static func percent(_ token: String?) -> Double? {
        guard let token else { return nil }
        return Double(token.replacingOccurrences(of: "%", with: "")).map { $0 / 100 }
    }
}
