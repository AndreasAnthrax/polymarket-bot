import Foundation
import DeskModel

/// analyst_note.txt:
///   `ANALYST NOTE — 2026-07-16 (model: openai/gpt-oss-120b)` + bullet body + final `TLDR: …`.
public enum AnalystParser: BriefParser {
    public static let fileName = "analyst_note.txt"

    public static func parse(_ text: String) throws -> AnalystNote {
        guard text.hasPrefix("ANALYST NOTE") else { throw ParseError("not an analyst note") }
        let model = text.range(of: #"\(model: ([^)]+)\)"#, options: .regularExpression)
            .map { String(text[$0].dropFirst("(model: ".count).dropLast()) } ?? "?"
        let lines = text.split(separator: "\n", omittingEmptySubsequences: true).map(String.init)
        let bullets = lines
            .filter { $0.trimmingCharacters(in: .whitespaces).hasPrefix("-") || $0.trimmingCharacters(in: .whitespaces).hasPrefix("•") }
            .map { $0.trimmingCharacters(in: CharacterSet(charactersIn: "-• ")).trimmingCharacters(in: .whitespaces) }
        let tldr = lines.last { $0.hasPrefix("TLDR:") }
            .map { $0.dropFirst("TLDR:".count).trimmingCharacters(in: .whitespaces) }
        let body = lines.dropFirst().filter { !$0.hasPrefix("TLDR:") }.joined(separator: "\n")

        // v2 themed sections: split on `## ` headers; each holds -/• bullets + optional Watch: line.
        var sections: [AnalystNote.Section] = []
        var current: (title: String, bullets: [String], watch: String?)?
        for line in lines {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed.hasPrefix("## ") {
                if let section = current {
                    sections.append(AnalystNote.Section(title: section.title,
                                                        bullets: section.bullets,
                                                        watchLine: section.watch))
                }
                current = (String(trimmed.dropFirst(3)).trimmingCharacters(in: .whitespaces), [], nil)
            } else if current != nil, trimmed.hasPrefix("-") || trimmed.hasPrefix("•") {
                current?.bullets.append(trimmed.trimmingCharacters(in: CharacterSet(charactersIn: "-• "))
                    .trimmingCharacters(in: .whitespaces))
            } else if current != nil, trimmed.hasPrefix("Watch:") {
                current?.watch = trimmed.dropFirst("Watch:".count).trimmingCharacters(in: .whitespaces)
            }
        }
        if let section = current {
            sections.append(AnalystNote.Section(title: section.title,
                                                bullets: section.bullets,
                                                watchLine: section.watch))
        }

        return AnalystNote(dateString: BriefText.headerDateString(in: text) ?? "",
                           model: model, body: body, bullets: bullets,
                           sections: sections, tldr: tldr)
    }
}

/// crypto_taker_tripwire.txt and friends — single status line, first word QUIET or ALERT-ish.
public enum TripwireParser {
    public static func parse(id: String, name: String, text: String) throws -> Tripwire {
        guard let first = text.split(separator: "\n", omittingEmptySubsequences: true).first else {
            throw ParseError("empty tripwire file")
        }
        let line = String(first)
        return Tripwire(id: id, name: name, alert: !line.hasPrefix("QUIET"), line: line)
    }
}
