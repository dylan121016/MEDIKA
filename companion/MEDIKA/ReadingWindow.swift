import Foundation

/// Calendar-day boundaries in the device time zone. Dates from lab resources
/// are kept as printed, including their offset when it was supplied.
struct ReadingWindow: Sendable {
    let calendar: Calendar
    let start: Date
    let end: Date
    let days: Int

    init(days: Int, now: Date = Date(), zone: TimeZone = .current) {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        self.calendar = calendar
        self.days = max(1, min(365, days))
        self.start = calendar.date(byAdding: .day, value: 1 - self.days, to: calendar.startOfDay(for: now))!
        self.end = now
    }

    func day(_ date: Date) -> String {
        let v = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", v.year!, v.month!, v.day!)
    }

    func instant(_ date: Date) -> String {
        let fmt = ISO8601DateFormatter()
        fmt.timeZone = calendar.timeZone
        return fmt.string(from: date)
    }

    func noon(_ date: Date) -> Date {
        calendar.date(bySettingHour: 12, minute: 0, second: 0, of: date)!
    }

    var firstEvening: Date { calendar.date(byAdding: .day, value: -1, to: noon(start))! }

    /// Include only asleep stages, already filtered by HealthKit. Count
    /// overlapping time once across sources, grouping nights noon-to-noon.
    func nights(_ intervals: [DateInterval]) -> [HealthReading] {
        let tail = min(noon(end), end)
        var last = firstEvening
        var seconds: [String: TimeInterval] = [:]
        for span in intervals.sorted(by: { $0.start < $1.start }) {
            var left = max(last, span.start)
            let right = min(span.end, tail)
            while left < right {
                let mid = noon(left)
                let boundary = left < mid ? mid : calendar.date(byAdding: .day, value: 1, to: mid)!
                let cut = min(right, boundary)
                guard cut > left else { break }
                seconds[day(boundary), default: 0] += cut.timeIntervalSince(left)
                left = cut
                last = cut
            }
        }
        return seconds.keys.sorted().compactMap { date in
            let hours = (seconds[date]! / 36).rounded() / 100
            return hours > 0 ? HealthReading(kind: .sleep, date: date, value: hours) : nil
        }
    }
}

struct ReadingBatch: Sendable {
    var rows: [HealthReading] = []
    var notes: [String] = []

    mutating func include(_ values: [HealthReading], for kind: HealthMeasure) {
        var seen: Set<HealthReading> = []
        let valid = values.filter { $0.valid && seen.insert($0).inserted }
        if valid.isEmpty {
            notes.append(String(format: NSLocalizedString("%@ · No readable results for this period. Check Health access or try a longer period.", comment: ""), kind.title))
        } else if valid.count > HealthSnapshot.maxReadings {
            notes.append(String(format: NSLocalizedString("%@ · Too many readings. Try a shorter period.", comment: ""), kind.title))
        } else {
            rows.append(contentsOf: valid)
        }
    }
}
