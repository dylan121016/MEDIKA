import Charts
import SwiftUI

/// Discrete dots for labs (methods and providers can differ), paired dots
/// for blood pressure, and bars or lines for daily HealthKit summaries.
struct ReadingChart: View {
    let series: ReviewSeries
    @Binding var selected: Int
    var compact = false
    var hero = false
    @State private var cursor: Date?

    private var values: [ReviewSeries.Point] { series.points }
    private var supportsLine: Bool {
        guard series.canCompare, series.kind.isDaily else { return false }
        let dates = values.map(\.date)
        return zip(dates, dates.dropFirst()).allSatisfy { abs($0.timeIntervalSince($1)) <= 25 * 3600 }
    }
    private var bars: Bool { [.steps, .walkingDistance, .exerciseMinutes, .sleep].contains(series.kind) }
    private var lineColor: Color { hero ? Color(red: 0.44, green: 0.91, blue: 0.8) : Paper.teal }

    private var extent: ClosedRange<Double> {
        let all = values.map(\.value) + series.rows.compactMap(\.diastolic)
        let lo = all.min() ?? 0, hi = all.max() ?? 1
        let space = max(max(abs(lo), abs(hi)) * 0.025, (hi - lo) * 0.22, 0.0000001)
        let floor = bars ? 0 : lo >= 0 ? max(0, lo - space) : lo - space
        return floor...(hi + space)
    }

    @ChartContentBuilder
    private func marks(_ p: ReviewSeries.Point, line: Bool) -> some ChartContent {
        let row = series.rows[p.index]
        let picked = !compact && !hero && p.index == selected
        if picked {
            RuleMark(x: .value("Date", p.date))
                .lineStyle(StrokeStyle(lineWidth: 1, dash: [3, 4]))
                .foregroundStyle(Paper.quiet.opacity(0.65))
                .accessibilityHidden(true)
        }
        if bars {
            BarMark(x: .value("Date", p.date, unit: .day), y: .value("Reading", p.value))
                .foregroundStyle(lineColor.opacity(compact || picked ? 1 : 0.48))
                .cornerRadius(3)
                .accessibilityLabel(row.dateLabel)
                .accessibilityValue(row.displayValue)
        } else {
            if line {
                LineMark(x: .value("Date", p.date), y: .value("Reading", p.value))
                    .foregroundStyle(lineColor).lineStyle(StrokeStyle(lineWidth: compact ? 1.8 : 2.4))
                    .accessibilityHidden(true)
            }
            if let bottom = row.diastolic {
                PointMark(x: .value("Date", p.date), y: .value("Lower number", bottom))
                    .foregroundStyle(Paper.quiet)
                    .symbolSize(compact ? 9 : picked ? 62 : 32)
                    .accessibilityHidden(true)
            }
            PointMark(x: .value("Date", p.date), y: .value("Reading", p.value))
                .foregroundStyle(row.isMarked ? (hero ? Color(red: 1, green: 0.75, blue: 0.53) : Paper.clay) : lineColor)
                .symbol(row.isMarked ? BasicChartSymbolShape.diamond : .circle)
                .symbolSize(compact ? (p.index == 0 ? 34 : 20) : picked ? 120 : hero ? 82 : 50)
                .accessibilityLabel(row.dateLabel)
                .accessibilityValue([row.displayValue, row.flag?.label, row.revision?.label].compactMap { $0 }.joined(separator: ", "))
        }
    }

    var body: some View {
        let line = supportsLine
        let plot = Chart(values.reversed()) { point in marks(point, line: line) }
            .chartYScale(domain: extent)
            .chartXScale(range: .plotDimension(startPadding: compact ? 4 : 12, endPadding: compact ? 4 : 12))
            .chartYAxis {
                if !compact {
                    AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) { _ in
                        AxisGridLine().foregroundStyle(hero ? Color.white.opacity(0.17) : Paper.line)
                        AxisValueLabel().foregroundStyle(hero ? Color.white.opacity(0.8) : Paper.quiet)
                    }
                }
            }
            .chartXAxis {
                if !compact {
                    AxisMarks(values: .automatic(desiredCount: 3)) { _ in
                        AxisValueLabel(format: .dateTime.month(.abbreviated).day())
                            .foregroundStyle(hero ? Color.white.opacity(0.8) : Paper.quiet)
                    }
                }
            }
        if compact || hero {
            plot.accessibilityHidden(true)
        } else {
            plot.chartXSelection(value: $cursor)
                .onChange(of: cursor) { _, date in
                    guard let date else { return }
                    if let hit = values.min(by: { abs($0.date.timeIntervalSince(date)) < abs($1.date.timeIntervalSince(date)) }) {
                        selected = hit.index
                    }
                }
                .accessibilityLabel("\(series.title) over time")
        }
    }
}
