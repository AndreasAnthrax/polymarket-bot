import Foundation
import DeskModel

/// Extracts the trailing `[RESULT] key=value …` machine line shared by several briefs.
enum ResultLineExtractor {
    static func resultLine(in text: String) throws -> ResultLine {
        guard let line = BriefText.markerLine("[RESULT]", in: text) else {
            throw ParseError("no [RESULT] line")
        }
        let payload = line.dropFirst("[RESULT]".count).trimmingCharacters(in: .whitespaces)
        let (fields, trailing) = BriefText.keyValues(from: payload)
        guard !fields.isEmpty else { throw ParseError("empty [RESULT] payload") }
        return ResultLine(fields: fields, trailing: trailing)
    }
}

/// strategy_v2_brief.txt → [RESULT] + [EXPLORE] roll-up.
public enum StrategyBriefParser: BriefParser {
    public static let fileName = "strategy_v2_brief.txt"

    public static func parse(_ text: String) throws -> StrategyBriefSummary {
        let result = try? ResultLineExtractor.resultLine(in: text)
        var open: Int?, settled: Int?, pnl: Double?
        if let explore = BriefText.markerLine("[EXPLORE]", in: text) {
            let payload = explore.dropFirst("[EXPLORE]".count).trimmingCharacters(in: .whitespaces)
            let (fields, _) = BriefText.keyValues(from: payload)
            open = fields["open"].flatMap { Int($0) }
            settled = fields["settled"].flatMap { Int($0) }
            pnl = fields["pnl"].flatMap { Double($0.replacingOccurrences(of: "+", with: "")) }
        }
        if result == nil, open == nil { throw ParseError("no machine lines in strategy brief") }
        return StrategyBriefSummary(result: result, exploreOpen: open, exploreSettled: settled,
                                    explorePnl: pnl, rawText: text)
    }
}

/// win_quality_brief.txt → [GRADE]/[WHY].
public enum WinQualityParser: BriefParser {
    public static let fileName = "win_quality_brief.txt"

    public static func parse(_ text: String) throws -> WinQuality {
        guard let gradeLine = BriefText.markerLine("[GRADE]", in: text) else {
            throw ParseError("no [GRADE] line")
        }
        let grade = gradeLine.dropFirst("[GRADE]".count).trimmingCharacters(in: .whitespaces)
        let why = BriefText.markerLine("[WHY]", in: text)?
            .dropFirst("[WHY]".count).trimmingCharacters(in: .whitespaces) ?? ""
        return WinQuality(grade: grade, why: why)
    }
}

/// patterns_brief.txt / smart_money_brief.txt — briefs whose only machine line is [RESULT];
/// shown as mini cards with the raw text attached.
public enum ResultBrief {
    public static func miniBrief(id: String, title: String, text: String) -> MiniBrief {
        var keyValues: [(String, String)] = []
        if let result = try? ResultLineExtractor.resultLine(in: text) {
            keyValues = result.fields.sorted { $0.key < $1.key }
        }
        return MiniBrief(id: id, title: title, keyValues: keyValues, bullets: [], rawText: text)
    }
}
