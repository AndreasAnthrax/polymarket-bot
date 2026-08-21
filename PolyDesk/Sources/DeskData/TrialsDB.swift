import Foundation
import SQLite3
import DeskModel

/// Read-only reader for trials.db — the hash-chained verdict log. The DB is WAL-mode with a
/// live writer at cron times: open with `mode=ro` via URI (NOT immutable=1, which would ignore
/// the WAL and read stale/corrupt state), set a busy timeout, and let the caller reuse the
/// previous report on SQLITE_BUSY.
public enum TrialsDB {
    public static func read(at url: URL) throws -> TrialsReport {
        var db: OpaquePointer?
        let uri = "file:\(url.path)?mode=ro"
        guard sqlite3_open_v2(uri, &db, SQLITE_OPEN_READONLY | SQLITE_OPEN_URI, nil) == SQLITE_OK,
              let db else {
            defer { sqlite3_close(db) }
            throw ParseError("cannot open trials.db read-only")
        }
        defer { sqlite3_close(db) }
        sqlite3_busy_timeout(db, 500)

        let sql = "SELECT id, ts, lane, test_id, n, stat, verdict, note, prev_hash, row_hash FROM trials ORDER BY id"
        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK, let stmt else {
            throw ParseError("trials.db: prepare failed (\(String(cString: sqlite3_errmsg(db))))")
        }
        defer { sqlite3_finalize(stmt) }

        func text(_ column: Int32) -> String {
            sqlite3_column_text(stmt, column).map { String(cString: $0) } ?? ""
        }

        var rows: [TrialRow] = []
        var chainIntact = true
        var previousHash: String?
        while true {
            let step = sqlite3_step(stmt)
            if step == SQLITE_ROW {
                let prevHash = text(8)
                let rowHash = text(9)
                if let previousHash, prevHash != previousHash { chainIntact = false }
                previousHash = rowHash
                rows.append(TrialRow(id: Int(sqlite3_column_int64(stmt, 0)),
                                     ts: text(1), lane: text(2), testID: text(3),
                                     n: Int(sqlite3_column_int64(stmt, 4)),
                                     stat: sqlite3_column_double(stmt, 5),
                                     verdict: text(6), note: text(7)))
            } else if step == SQLITE_DONE {
                break
            } else {
                throw ParseError("trials.db busy/error (step=\(step))")
            }
        }
        return TrialsReport(rows: rows, chainIntact: chainIntact)
    }
}
