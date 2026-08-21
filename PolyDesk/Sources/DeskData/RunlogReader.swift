import Foundation

/// Tails a runlog cheaply (last 4 KB) and extracts the last run's date + done time.
/// Convention (verified): header `=== <name>: YYYY-MM-DD HH:MM:SS ===`, footer `=== done: HH:MM:SS ===`.
/// Bodies are never parsed (poly_digest.runlog contains raw Discord API dicts).
public enum RunlogReader {
    public struct LastRun: Equatable, Sendable {
        public var dateString: String   // "2026-07-16"
        public var doneTime: String?    // "14:01:25" — nil if the run hasn't finished

        public init(dateString: String, doneTime: String?) {
            self.dateString = dateString
            self.doneTime = doneTime
        }
    }

    /// 2026-08-18: raised 4 KB → 64 KB. A run's own stdout goes into the runlog between its
    /// header and its `=== done ===` line, so a chatty lane pushes its OWN header out of the
    /// window and the reader sees a done-line with no date — reported as "no evidence found",
    /// i.e. indistinguishable from a lane that never ran. It was hiding BOTH the day-trade
    /// lane (5 scripts per run) and the daily digest (190 KB runlog) at the same time.
    public static func lastRun(at url: URL, tailBytes: Int = 65_536) -> LastRun? {
        guard let handle = try? FileHandle(forReadingFrom: url) else { return nil }
        defer { try? handle.close() }
        let size = (try? handle.seekToEnd()) ?? 0
        let offset = size > UInt64(tailBytes) ? size - UInt64(tailBytes) : 0
        try? handle.seek(toOffset: offset)
        guard let data = try? handle.readToEnd(),
              let text = String(data: data, encoding: .utf8) else { return nil }

        var lastDate: String?
        var lastDone: String?
        for line in text.split(separator: "\n") {
            if let range = line.range(of: #"^=== .*: (\d{4}-\d{2}-\d{2}) \d{2}:\d{2}:\d{2} ==="#,
                                      options: .regularExpression) {
                if let dateRange = line[range].range(of: #"\d{4}-\d{2}-\d{2}"#, options: .regularExpression) {
                    lastDate = String(line[dateRange])
                    lastDone = nil      // new run started — reset until its done-line appears
                }
            } else if let range = line.range(of: #"^=== done: (\d{2}:\d{2}:\d{2}) ==="#,
                                             options: .regularExpression) {
                if let timeRange = line[range].range(of: #"\d{2}:\d{2}:\d{2}"#, options: .regularExpression) {
                    lastDone = String(line[timeRange])
                }
            }
        }
        guard let lastDate else { return nil }
        return LastRun(dateString: lastDate, doneTime: lastDone)
    }
}
