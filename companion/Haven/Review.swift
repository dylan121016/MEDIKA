import Foundation

enum LabGlossary {
    struct Guide: Decodable, Sendable {
        let title: String
        let insight: String
        let detail: String
        let question: String
        let url: String
        let checked: String
    }

    struct Definition: Decodable, Sendable, Identifiable {
        var id: String { title }
        let title: String
        let names: [String]
        let codes: [String]
        let what: String
        let guide: Guide?
    }

    static let definitions: [Definition] = {
        guard let url = Bundle.main.url(forResource: "LabGlossary", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let words = try? JSONDecoder().decode([Definition].self, from: data) else { return [] }
        return words.sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
    }()

    static func meaning(for row: HealthReading, in glossary: [Definition] = definitions) -> String? {
        entry(for: row, in: glossary)?.what
    }

    // No probabilistic match on clinical labels. An unknown LOINC code
    // overrides a title match and collisions are left unexplained.
    static func entry(for row: HealthReading, in glossary: [Definition] = definitions) -> Definition? {
        guard row.kind == .lab else { return nil }
        let matches = glossary.filter { entry in
            if let code = row.code { return entry.codes.contains(code) }
            return entry.names.contains { $0.caseInsensitiveCompare(row.name) == .orderedSame }
        }
        return matches.count == 1 ? matches[0] : nil
    }
}

extension HealthReading {
    var isMarked: Bool { flag != nil && flag != .normal }

    var dateAndTime: String {
        guard let date, date.count > 10, ISO8601DateFormatter().date(from: date) != nil else { return dateLabel }
        // Preserve the date on the report, even when viewing from a different zone.
        return dateLabel + " · " + String(date.dropFirst(11).prefix(5)) +
            (date.hasSuffix("Z") ? " UTC" : " " + String(date.suffix(6)))
    }

    var reference: String? {
        guard let display = displayedRange else { return nil }
        let suffix = displayUnit.isEmpty || range != nil ? "" : (displayUnit == "%" ? "" : " ") + displayUnit
        return String(format: NSLocalizedString("Report range %@", comment: ""), display + suffix)
    }

    var order: Double {
        guard let date else { return -.infinity }
        if date.count > 10, let instant = ISO8601DateFormatter().date(from: date) { return instant.timeIntervalSince1970 }
        return Self.calendarDate(day)?.timeIntervalSince1970 ?? -.infinity
    }
}

struct SeriesID: Hashable, Sendable {
    let kind: HealthMeasure
    let test: String?
    let name: String
    let unit: String

    init(_ row: HealthReading) {
        kind = row.kind
        test = row.code
        name = row.name
        unit = row.displayUnit
    }
}

struct ReviewSeries: Identifiable, Sendable {
    struct Point: Identifiable, Sendable {
        let date: Date
        let value: Double
        let index: Int
        var id: Int { index }
    }

    let id: SeriesID
    let rows: [HealthReading]
    let points: [Point]
    var latest: HealthReading { rows[0] }
    var title: String { latest.name }
    var kind: HealthMeasure { latest.kind }

    static func make(_ readings: [HealthReading]) -> [ReviewSeries] {
        let grouped = Dictionary(grouping: readings, by: { SeriesID($0) })
        let all = grouped.map { key, values -> ReviewSeries in
            let sorted = values.map { ($0, $0.order) }.sorted {
                $0.1 != $1.1 ? $0.1 > $1.1 : $0.0.displayValue < $1.0.displayValue
            }
            let rows = sorted.map(\.0)
            let points = sorted.enumerated().compactMap { index, pair -> Point? in
                guard let v = pair.0.value, pair.1.isFinite else { return nil }
                return Point(date: Date(timeIntervalSince1970: pair.1), value: v, index: index)
            }
            return ReviewSeries(id: key, rows: rows, points: points)
        }
        return all.sorted {
            if $0.latest.isMarked != $1.latest.isMarked { return $0.latest.isMarked }
            if $0.latest.day != $1.latest.day { return $0.latest.day > $1.latest.day }
            return $0.title.localizedStandardCompare($1.title) == .orderedAscending
        }
    }

    var canCompare: Bool {
        guard points.count > 1, rows.count == points.count else { return false }
        if kind == .lab {
            // HealthKit's lab projection omits facility and method. Show
            // discrete points only and never assume a common interval.
            return !id.unit.isEmpty && rows.allSatisfy { $0.revision == nil } &&
                Set(rows.map(\.day)).count == rows.count
        }
        return Set(points.map(\.date)).count == points.count
    }

    func difference(at index: Int) -> String? {
        guard kind == .lab, canCompare, rows.indices.contains(index), rows.indices.contains(index + 1),
              let newer = rows[index].value, let older = rows[index + 1].value else { return nil }
        let when = rows[index + 1].dateLabel
        guard let a = Decimal(string: String(newer), locale: Locale(identifier: "en_US_POSIX")),
              let b = Decimal(string: String(older), locale: Locale(identifier: "en_US_POSIX")) else { return nil }
        let delta = (a - b).magnitude
        if delta == 0 {
            return String(format: NSLocalizedString("Same value as %@.", comment: ""), when)
        }
        let change = HealthReading.number(NSDecimalNumber(decimal: delta).doubleValue)
        let unit = id.unit == "%"
            ? NSLocalizedString(delta == 1 ? "percentage point" : "percentage points", comment: "")
            : id.unit
        let direction = NSLocalizedString(newer > older ? "higher" : "lower", comment: "")
        return String(format: NSLocalizedString("%@ %@ %@ than %@.", comment: ""), change, unit, direction, when)
    }

    func visitQuestion(at index: Int) -> String {
        let item = rows[index]
        if item.revision != nil {
            return String(format: NSLocalizedString("Which version of my %@ report should we use for comparison?", comment: ""), item.name)
        }
        if item.kind == .lab, item.isMarked {
            return String(format: NSLocalizedString("My report flagged %@. What does that mean for me, and when should we follow up?", comment: ""), item.name)
        }
        if item.kind == .lab, canCompare {
            return String(format: NSLocalizedString("Are these %@ results comparable, and does the change matter for me?", comment: ""), item.name)
        }
        if item.kind == .lab {
            return String(format: NSLocalizedString("What does this %@ result tell us, and do I need another test?", comment: ""), item.name)
        }
        return String(format: NSLocalizedString("How should I track %@, and what changes should I tell you about?", comment: ""), item.name.lowercased())
    }
}

/// Deliberately self-contained. A demo cannot enter the transfer flow.
enum SampleReadings {
    static func make(now: Date = Date()) -> ReadingBatch {
        let calendar = ReadingWindow(days: 365, now: now)
        func day(_ ago: Int) -> String {
            calendar.day(calendar.calendar.date(byAdding: .day, value: -ago, to: now)!)
        }
        var values: [HealthReading] = []
        for (index, v) in [5.3, 5.6, 5.4, 5.8, 5.7].enumerated() {
            values.append(HealthReading(kind: .lab, date: day(364 - index * 90), value: v,
                                        title: "Hemoglobin A1c", code: "4548-4", unit: "%",
                                        low: 4.8, high: 5.6, flag: v > 5.6 ? .high : .normal))
        }
        for (index, v) in [26.0, 19, 12, 24, 38].enumerated() {
            values.append(HealthReading(kind: .lab, date: day(364 - index * 90), value: v,
                                        title: "Ferritin", code: "2276-4", unit: "ng/mL",
                                        low: 15, high: 150, flag: v < 15 ? .low : .normal))
        }
        values += [
            HealthReading(kind: .lab, date: day(4), value: 99, title: "LDL cholesterol", code: "13457-7",
                          unit: "mg/dL", high: 99, flag: .normal),
            HealthReading(kind: .lab, date: day(4), value: 13, title: "Hemoglobin", code: "718-7",
                          unit: "g/dL", low: 12, high: 16, flag: .normal),
            HealthReading(kind: .lab, date: day(4), value: 87, title: "Glucose", code: "2345-7",
                          unit: "mg/dL", low: 70, high: 99, flag: .normal),
            HealthReading(kind: .lab, date: day(4), title: "C-reactive protein", code: "1988-5",
                          text: "<0.3", unit: "mg/dL", high: 0.5, flag: .normal),
        ]
        let steps: [Double] = [5902, 8357, 7283, 5102, 6204, 9203, 12108, 8392, 6705, 6334, 10120, 9404, 7520, 8470]
        let sleep: [Double] = [7.1, 7.5, 6.8, 7.9, 7.3, 8, 6.9, 7.4, 6, 7, 7.5, 7.8, 7.4, 7.6]
        let pulse: [Double] = [66, 60, 65, 64, 66, 61, 62, 63, 59, 60, 63, 60, 61, 62]
        for i in steps.indices {
            let date = day(steps.count - i)
            values.append(HealthReading(kind: .steps, date: date, value: steps[i]))
            values.append(HealthReading(kind: .sleep, date: date, value: sleep[i]))
            values.append(HealthReading(kind: .restingHeartRate, date: date, value: pulse[i]))
        }
        values.append(HealthReading(kind: .bloodPressure, date: day(3), value: 118, diastolic: 76))
        return ReadingBatch(rows: values)
    }
}

extension LabGlossary {
    /// A keyword match only browses the library. Never use it to identify a
    /// reading or attach an explanation to an imported test.
    static func search(_ input: String, in terms: [Definition] = definitions) -> [Definition] {
        let query = input.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if query.isEmpty { return terms }
        let keywords = query.split(whereSeparator: \.isWhitespace)
        var exact: [Definition] = [], named: [Definition] = [], related: [Definition] = []
        for term in terms {
            let names = term.names.map { $0.lowercased() } + term.codes
            if names.contains(query) {
                exact.append(term)
            } else if names.contains(where: { $0.contains(query) }) {
                named.append(term)
            } else if query.count > 2 {
                let text = (names + [term.what.lowercased()]).joined(separator: " ")
                if keywords.allSatisfy({ text.contains($0) }) { related.append(term) }
            }
        }
        return exact + named + related
    }

    /// A tapped line suggests a dictionary entry, never a value. Keep the
    /// exact label before any result. Don't guess from substrings, units,
    /// very short symbols, ambiguous names or multiple lines.
    static func scannedTitle(_ input: String, in terms: [Definition] = definitions) -> String? {
        guard input.utf8.count <= 240, !input.contains(where: \.isNewline) else { return nil }
        let text = input.split(whereSeparator: \.isWhitespace).joined(separator: " ").lowercased()
        var matches = Set<String>()
        for entry in terms {
            for name in entry.names where name.filter({ $0.isLetter || $0.isNumber }).count >= 3 {
                let label = name.lowercased()
                guard text.hasPrefix(label) else { continue }
                let rest = text.dropFirst(label.count)
                if !rest.isEmpty {
                    guard let first = rest.first, " :<>=≤≥".contains(first) else { continue }
                    let value = rest.drop(while: { " :<>=≤≥".contains($0) })
                    if !value.isEmpty && value.first?.isNumber != true { continue }
                }
                matches.insert(entry.title)
            }
        }
        return matches.count == 1 ? matches.first : nil
    }
}
