import SwiftUI
import Charts
import DeskModel

/// Implied vs realized scatter with two-sided Wilson error bars and the perfect-calibration diagonal.
public struct CalibrationChart: View {
    @Environment(\.deskTheme) private var theme
    let buckets: [Derived.CalibrationBucket]
    var byCategory: Bool

    public init(buckets: [Derived.CalibrationBucket], byCategory: Bool) {
        self.buckets = buckets
        self.byCategory = byCategory
    }

    private struct DiagonalPoint: Identifiable {
        let id: Int
        let value: Double
    }

    private let diagonal = [DiagonalPoint(id: 0, value: 0), DiagonalPoint(id: 1, value: 1)]

    public var body: some View {
        Chart {
            diagonalContent
            bucketContent
        }
        .chartXScale(domain: 0...1)
        .chartYScale(domain: 0...1)
        .chartXAxisLabel("implied (price)")
        .chartYAxisLabel("realized")
        .chartLegend(byCategory ? .visible : .hidden)
        .chartPlotStyle { $0.aspectRatio(1, contentMode: .fit) }
    }

    private var diagonalContent: some ChartContent {
        ForEach(diagonal) { point in
            LineMark(x: .value("x", point.value), y: .value("y", point.value),
                     series: .value("ref", "diag"))
                .foregroundStyle(Color.secondary.opacity(0.4))
                .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 3]))
        }
    }

    private var bucketContent: some ChartContent {
        ForEach(buckets) { bucket in
            RuleMark(x: .value("Implied", bucket.implied),
                     yStart: .value("lo", bucket.wilson.lowerBound),
                     yEnd: .value("hi", bucket.wilson.upperBound))
                .foregroundStyle(by: .value("Category", byCategory ? bucket.category : "all"))
                .lineStyle(StrokeStyle(lineWidth: 1.5))
                .opacity(0.5)

            PointMark(x: .value("Implied", bucket.implied),
                      y: .value("Realized", bucket.realized))
                .symbolSize(by: .value("n", bucket.n))
                .foregroundStyle(by: .value("Category", byCategory ? bucket.category : "all"))
                .opacity(bucket.n < 3 ? 0.35 : 1)
        }
    }
}

/// Bankroll history from scoreboard.jsonl.
public struct BankrollChart: View {
    @Environment(\.deskTheme) private var theme
    let history: [ScoreboardSnapshot]

    public init(history: [ScoreboardSnapshot]) { self.history = history }

    private var points: [(date: String, bankroll: Double)] {
        history.compactMap { row in
            guard let date = row.date, let bankroll = row.bankroll else { return nil }
            return (date, bankroll)
        }
    }

    public var body: some View {
        Chart {
            ForEach(points, id: \.date) { point in
                AreaMark(x: .value("Date", point.date), y: .value("Bankroll", point.bankroll))
                    .foregroundStyle(theme.accent.opacity(0.15))
                    .interpolationMethod(.monotone)
                LineMark(x: .value("Date", point.date), y: .value("Bankroll", point.bankroll))
                    .foregroundStyle(theme.accent)
                    .interpolationMethod(.monotone)
            }
            RuleMark(y: .value("Start", 600))
                .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                .foregroundStyle(.secondary)
                .annotation(position: .topTrailing) {
                    Text("start $600").font(.caption2).foregroundStyle(.secondary)
                }
        }
        .chartYScale(domain: .automatic(includesZero: false))
        .chartXAxis {
            AxisMarks(values: .automatic(desiredCount: 5)) { _ in
                AxisGridLine(); AxisValueLabel()
            }
        }
    }
}

/// Cumulative NO-carry realized-return step curve; losses called out in red.
public struct NoCarryCurveChart: View {
    @Environment(\.deskTheme) private var theme
    let points: [Derived.CurvePoint]

    public init(points: [Derived.CurvePoint]) { self.points = points }

    public var body: some View {
        Chart {
            ForEach(points) { point in
                LineMark(x: .value("Resolved", point.dateString),
                         y: .value("Cumulative", point.cumulative))
                    .interpolationMethod(.stepEnd)
                    .foregroundStyle(theme.positive)
            }
            ForEach(points.filter(\.isLoss)) { loss in
                PointMark(x: .value("Resolved", loss.dateString),
                          y: .value("Cumulative", loss.cumulative))
                    .foregroundStyle(theme.negative)
                    .symbolSize(60)
                    .annotation(position: .bottom) {
                        Text("loss").font(.caption2).foregroundStyle(theme.negative)
                    }
            }
        }
        .chartXAxis {
            AxisMarks(values: .automatic(desiredCount: 5)) { _ in
                AxisGridLine(); AxisValueLabel()
            }
        }
        .chartYAxisLabel("Σ realized return (per $1 stakes)")
    }
}

/// Paired model-vs-crowd Brier bars per source (lower is better).
public struct BrierBarChart: View {
    @Environment(\.deskTheme) private var theme
    let sources: [String: ScoreboardSnapshot.SourceScore]

    public init(sources: [String: ScoreboardSnapshot.SourceScore]) { self.sources = sources }

    private struct Bar: Identifiable {
        var id: String { source + kind }
        let source: String
        let kind: String
        let value: Double
        let n: Int
    }

    private var bars: [Bar] {
        sources.flatMap { name, score -> [Bar] in
            var out: [Bar] = []
            if let brier = score.brier { out.append(Bar(source: name, kind: "model", value: brier, n: score.n ?? 0)) }
            if let crowd = score.crowd { out.append(Bar(source: name, kind: "crowd", value: crowd, n: score.n ?? 0)) }
            return out
        }
        .sorted { $0.source < $1.source }
    }

    public var body: some View {
        Chart(bars) { bar in
            BarMark(x: .value("Brier", bar.value), y: .value("Source", bar.source))
                .position(by: .value("Kind", bar.kind))
                .foregroundStyle(bar.kind == "model" ? theme.accent : Color.secondary.opacity(0.6))
                .annotation(position: .trailing) {
                    if bar.kind == "model" {
                        Text("n=\(bar.n)").font(.caption2).foregroundStyle(.secondary)
                    }
                }
        }
        .chartXAxisLabel("Brier score — lower is better")
        .chartLegend(position: .bottom)
    }
}
