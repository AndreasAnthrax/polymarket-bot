import SwiftUI
import DeskData
import DeskModel

/// The Dashboard's live hero row: three `LiveMeter`s driven straight off the snapshot, so they
/// sweep whenever the FileWatcher or the 60s timer lands a new value.
///
/// Every input here is a typed model field — EdgeStatus, PaperLabSnapshot.Book, JobHealth — not a
/// number scraped back out of digest prose. That matters: the digest text is a rendering, and
/// re-parsing it would make the meters break the next time a line is reworded.
public struct MeterRow: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme

    private let columns = [GridItem(.adaptive(minimum: 190, maximum: 320), spacing: 12)]

    public init() {}

    public var body: some View {
        LazyVGrid(columns: columns, spacing: 12) {
            edgeMeter
            bookMeter
            opsMeter
        }
    }

    // MARK: - Edge: how far the Wilson bound has climbed toward what the market charges

    private var edgeMeter: some View {
        let edge = store.snapshot.edge.value
        let tint: Color = {
            guard let edge else { return theme.quiet }
            if edge.isEdge { return theme.positive }
            return edge.w95lo >= edge.implied ? theme.warn : theme.accent
        }()
        return LiveMeter(
            title: "W95↓ → hurdle",
            value: edge?.w95lo,
            range: 0...1,
            display: Fmt.pct(edge?.w95lo),
            caption: edge.map { e in
                if let legs = e.legs, let biggest = e.biggestEvent {
                    return "\(e.wins)/\(e.n) events · \(legs) legs, biggest \(biggest)"
                }
                return "\(e.wins)/\(e.n) events"
            } ?? "no edge file",
            threshold: edge.map { .init(value: $0.implied, label: Fmt.pct($0.implied)) },
            tint: tint
        )
    }

    // MARK: - Paper Lab: aggregate return across every book

    private var bookMeter: some View {
        let books = store.snapshot.paperLab.value?.books ?? []
        let started = books.reduce(0) { $0 + $1.startingBankroll }
        let now = books.reduce(0) { $0 + $1.bankroll }
        let pct: Double? = (books.isEmpty || started == 0) ? nil : (now - started) / started
        let tint: Color = {
            guard let pct else { return theme.quiet }
            if pct > 0.005 { return theme.positive }
            if pct < -0.005 { return theme.negative }
            return theme.quiet
        }()
        return LiveMeter(
            title: "Paper lab P&L",
            value: pct,
            range: -0.25...0.25,          // ±25% — beyond that the needle simply pins
            display: pct.map { String(format: "%+.2f%%", $0 * 100) } ?? "–",
            caption: books.isEmpty ? "no books" : "\(books.count) books · \(Fmt.plainMoney(now))",
            threshold: .init(value: 0, label: "breakeven"),
            tint: tint
        )
    }

    // MARK: - Ops: how much of the pipeline actually ran

    private var opsMeter: some View {
        let jobs = store.snapshot.ops
        let healthy = jobs.filter { job in
            switch job.status {
            case .ranToday, .expectedLater: true
            case .overdue, .staleDays, .unknown: false
            }
        }.count
        let pct: Double? = jobs.isEmpty ? nil : Double(healthy) / Double(jobs.count)
        let tint: Color = {
            guard let pct else { return theme.quiet }
            if pct >= 0.999 { return theme.positive }
            if pct >= 0.75 { return theme.warn }
            return theme.negative
        }()
        return LiveMeter(
            title: "Pipeline health",
            value: pct,
            range: 0...1,
            display: jobs.isEmpty ? "–" : "\(healthy)/\(jobs.count)",
            caption: jobs.isEmpty ? "no jobs known" : "jobs on schedule today",
            threshold: .init(value: 1, label: "all green"),
            tint: tint
        )
    }
}
