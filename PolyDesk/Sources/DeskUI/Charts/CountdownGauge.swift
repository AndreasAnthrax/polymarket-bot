import SwiftUI
import Charts
import DeskModel

/// The hero gauge: how far the Wilson lower bound has climbed toward the implied price,
/// with projection ticks showing exactly where each future consecutive win lands.
public struct CountdownGauge: View {
    @Environment(\.deskTheme) private var theme
    let edge: EdgeStatus
    var compact: Bool

    public init(edge: EdgeStatus, compact: Bool = false) {
        self.edge = edge
        self.compact = compact
    }

    private var domain: ClosedRange<Double> {
        let lo = min(edge.w95lo, edge.implied) - 0.02
        let hi = max(edge.w95lo, edge.implied) + 0.015
        return lo...hi
    }

    private var projections: [(win: Int, bound: Double)] {
        guard let toCross = edge.winsToCross, toCross > 0, toCross <= 40 else { return [] }
        return (1...toCross).map { k in
            (k, Wilson.projectedLowerBound(wins: edge.wins, n: edge.n, afterWins: k))
        }
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Chart {
                BarMark(xStart: .value("Floor", domain.lowerBound),
                        xEnd: .value("W95lo", edge.w95lo),
                        y: .value("Lane", "edge"))
                    .foregroundStyle(theme.heroGradient)
                    .cornerRadius(6)

                BarMark(xStart: .value("W95lo", edge.w95lo),
                        xEnd: .value("Implied", edge.implied),
                        y: .value("Lane", "edge"))
                    .foregroundStyle(.quaternary)
                    .cornerRadius(6)

                RuleMark(x: .value("Implied", edge.implied))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                    .foregroundStyle(theme.warn)
                    .annotation(position: .top, alignment: .trailing) {
                        if !compact {
                            Text("market pays \(Fmt.pct(edge.implied))")
                                .font(.caption2).foregroundStyle(theme.warn)
                        }
                    }

                ForEach(projections, id: \.win) { projection in
                    PointMark(x: .value("Projected", projection.bound),
                              y: .value("Lane", "edge"))
                        .symbol(.triangle)
                        .symbolSize(compact ? 20 : 36)
                        .foregroundStyle(theme.accent)
                }
            }
            .chartXScale(domain: domain)
            .chartYAxis(.hidden)
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: compact ? 3 : 6)) { value in
                    AxisGridLine()
                    AxisValueLabel {
                        if let number = value.as(Double.self) {
                            Text(Fmt.pct(number, digits: 1)).font(.caption2)
                        }
                    }
                }
            }
            .frame(height: compact ? 44 : 64)

            if !compact {
                Text("Each ▲ is where the Wilson bound lands after one more consecutive win.")
                    .font(.caption2).foregroundStyle(.secondary)
            }
        }
    }
}
