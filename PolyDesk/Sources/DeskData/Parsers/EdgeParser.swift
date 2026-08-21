import Foundation
import DeskModel

/// no_carry_edge.txt:
///   line 1: `QUIET no-carry edge watch — 2026-08-16 read=no edge (22/25 events above floor)`
///   line 2+ (2026-08-16 format, EVENT-clustered):
///     `[SPLIT] events=25 ev_win=88.0% w95lo=73.5% implied=93.2% read=no edge eta=~82 more
///      consecutive winning EVENTS to cross | legs=47 leg_win=93.6% biggest_event=22legs
///      | primary=88%/17 nonprimary=97%/30`
///   legacy (pre-2026-08-16, LEG-counted): `[SPLIT] n=47 win=93.6% w95lo=85.1% implied=92.8% …`
///
/// Both are accepted: `events`/`ev_win` win, `n`/`win` are the fallback, so historical files and
/// any not-yet-rerun writer keep parsing. Note `read` can be "no edge" — two words — so it is
/// extracted by range rather than by whitespace tokenizing.
public enum EdgeParser: BriefParser {
    public static let fileName = "no_carry_edge.txt"

    public static func parse(_ text: String) throws -> EdgeStatus {
        let lines = text.split(separator: "\n", omittingEmptySubsequences: true).map(String.init)
        guard let first = lines.first else { throw ParseError("empty edge file") }
        guard let splitLine = BriefText.markerLine("[SPLIT]", in: text) else {
            throw ParseError("no [SPLIT] line")
        }
        let payload = splitLine.dropFirst("[SPLIT]".count).trimmingCharacters(in: .whitespaces)

        // eta value contains spaces — cut it off first, then tokenize the rest.
        var head = payload
        var eta: String?
        if let etaRange = payload.range(of: "eta=") {
            eta = String(payload[etaRange.upperBound...])
            head = String(payload[..<etaRange.lowerBound])
        }
        // The 2026-08-16 line appends pipe-delimited sections after eta; keep only the eta clause.
        let etaClause = eta.map { String($0.split(separator: "|").first ?? "").trimmingCharacters(in: .whitespaces) }
        // Everything after the first pipe is still key=value data we want (legs=, biggest_event=).
        let tail: String = {
            guard let eta, let pipe = eta.firstIndex(of: "|") else { return "" }
            return String(eta[pipe...])
        }()

        let (headFields, _) = BriefText.keyValues(from: head)
        let (tailFields, _) = BriefText.keyValues(from: tail.replacingOccurrences(of: "|", with: " "))
        let fields = headFields.merging(tailFields) { a, _ in a }

        // read= may be multi-word ("no edge"); take everything between "read=" and " eta=".
        let read: String? = {
            guard let r = head.range(of: "read=") else { return fields["read"] }
            return String(head[r.upperBound...]).trimmingCharacters(in: .whitespaces)
        }()

        guard let n = (fields["events"] ?? fields["n"]).flatMap({ Int($0) }),
              let winRate = BriefText.percent(fields["ev_win"] ?? fields["win"]),
              let w95lo = BriefText.percent(fields["w95lo"]),
              let implied = BriefText.percent(fields["implied"]),
              let read, !read.isEmpty else {
            throw ParseError("incomplete [SPLIT] line: \(splitLine)")
        }

        let wins = Int((winRate * Double(n)).rounded())
        let etaParsed: Int? = etaClause.flatMap { text -> Int? in
            guard let range = text.range(of: #"~?(\d+)"#, options: .regularExpression) else { return nil }
            return Int(text[range].replacingOccurrences(of: "~", with: ""))
        }

        return EdgeStatus(alert: !first.hasPrefix("QUIET"),
                          headline: first,
                          read: read,
                          dateString: BriefText.headerDateString(in: first) ?? "",
                          n: n,
                          wins: wins,
                          winRate: winRate,
                          w95lo: w95lo,
                          implied: implied,
                          etaParsed: etaParsed,
                          legs: fields["legs"].flatMap { Int($0) },
                          biggestEvent: fields["biggest_event"].flatMap {
                              Int($0.replacingOccurrences(of: "legs", with: ""))
                          })
    }
}
