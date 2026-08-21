import Foundation

/// Tolerant JSONL decoding: blank lines skipped, invalid lines counted and skipped (a torn
/// trailing line during a live append must never sink the whole ledger).
public enum JSONL {
    public static func decode<T: Decodable>(_ type: T.Type, from data: Data) -> (rows: [T], skipped: Int) {
        let decoder = JSONDecoder()
        var rows: [T] = []
        var skipped = 0
        var start = data.startIndex
        while start < data.endIndex {
            let end = data[start...].firstIndex(of: UInt8(ascii: "\n")) ?? data.endIndex
            let line = data[start..<end]
            start = end < data.endIndex ? data.index(after: end) : data.endIndex
            guard !line.isEmpty else { continue }
            if let row = try? decoder.decode(T.self, from: Data(line)) {
                rows.append(row)
            } else {
                skipped += 1
            }
        }
        return (rows, skipped)
    }
}
