// A deliberately small projection of HealthKit. There is no general file,
// arbitrary metadata, patient ID, address, account or raw clinical resource.
import Foundation

enum HealthMeasure: String, Codable, CaseIterable, Sendable, Identifiable {
    case lab, bloodPressure, restingHeartRate, weight, steps, sleep, exerciseMinutes
    case walkingDistance, oxygenSaturation, respiratoryRate, heartRateVariability, bloodGlucose

    var id: String { rawValue }
    var title: String {
        switch self {
        case .lab: "Lab results"
        case .bloodPressure: "Blood pressure"
        case .restingHeartRate: "Resting heart rate"
        case .weight: "Weight"
        case .steps: "Steps"
        case .sleep: "Time asleep"
        case .exerciseMinutes: "Exercise"
        case .walkingDistance: "Walking and running"
        case .oxygenSaturation: "Oxygen saturation"
        case .respiratoryRate: "Breathing rate"
        case .heartRateVariability: "Heart rate variability"
        case .bloodGlucose: "Blood glucose"
        }
    }

    var unit: String {
        switch self {
        case .bloodPressure: "mmHg"
        case .restingHeartRate: "bpm"
        case .weight: "kg"
        case .sleep: "h"
        case .exerciseMinutes: "min"
        case .walkingDistance: "km"
        case .oxygenSaturation: "%"
        case .respiratoryRate: "breaths/min"
        case .heartRateVariability: "ms"
        case .bloodGlucose: "mg/dL"
        case .lab, .steps: ""
        }
    }

    var symbol: String {
        switch self {
        case .lab: "testtube.2"
        case .bloodPressure: "gauge.with.needle"
        case .restingHeartRate: "heart"
        case .weight: "scalemass"
        case .steps: "shoeprints.fill"
        case .sleep: "bed.double"
        case .exerciseMinutes: "figure.run"
        case .walkingDistance: "figure.walk"
        case .oxygenSaturation: "drop"
        case .respiratoryRate: "lungs"
        case .heartRateVariability: "waveform.path.ecg"
        case .bloodGlucose: "drop.circle"
        }
    }

    var detail: String {
        switch self {
        case .lab: "Results from connected health records"
        case .bloodPressure: "Paired readings"
        case .weight, .bloodGlucose: "Individual readings"
        case .steps, .exerciseMinutes, .walkingDistance: "Daily totals"
        case .sleep: "Hours asleep, grouped by night"
        default: "Daily averages"
        }
    }

    var isDaily: Bool {
        ![Self.lab, .weight, .bloodPressure, .bloodGlucose].contains(self)
    }
}

enum ReadingFlag: String, Codable, Sendable {
    case normal, high, low, abnormal, criticalHigh = "critical_high", criticalLow = "critical_low"

    var label: String {
        switch self {
        case .normal: "Marked normal"
        case .high: "High"
        case .low: "Low"
        case .abnormal: "Flagged"
        case .criticalHigh: "Critically high"
        case .criticalLow: "Critically low"
        }
    }
}

// Preserve source revisions through both previews. A correction does not
// identify which earlier row, if any, it replaces in another record system.
enum ResultRevision: String, Codable, Sendable {
    case corrected, amended, unknown
    var label: String {
        switch self {
        case .corrected: "Corrected result"
        case .amended: "Amended result"
        case .unknown: "Final status unknown"
        }
    }
}

struct HealthReading: Codable, Sendable, Hashable {
    let kind: HealthMeasure
    var date: String?
    var value: Double?
    var diastolic: Double?
    // Lab-only fields. Limits ("<5") and qualitative results are text, never an exact number.
    var title: String?
    var code: String?
    var text: String?
    var unit: String?
    var low: Double?
    var high: Double?
    var range: String?
    var flag: ReadingFlag?
    var revision: ResultRevision?

    var name: String { title ?? kind.title }
    var displayUnit: String { unit ?? kind.unit }
    var displayValue: String {
        let label = text ?? value.map(Self.number) ?? "—"
        let pair = diastolic.map { "/" + Self.number($0) } ?? ""
        let u = displayUnit
        return label + pair + (u.isEmpty || label.hasSuffix(u) ? "" : (u == "%" ? "" : " ") + u)
    }

    static func number(_ n: Double) -> String {
        n.formatted(.number.precision(.significantDigits(1...12)))
    }

    var displayedRange: String? {
        if let range { return range }
        switch (low, high) {
        case let (lo?, hi?): return "\(Self.number(lo))–\(Self.number(hi))"
        case let (lo?, nil): return "≥ \(Self.number(lo))"
        case let (nil, hi?): return "≤ \(Self.number(hi))"
        default: return nil
        }
    }

    var day: String { date.map { String($0.prefix(10)) } ?? "" }

    var dateLabel: String {
        guard let date = Self.calendarDate(day) else { return "Date unknown" }
        return date.formatted(date: .abbreviated, time: .omitted)
    }

    static func calendarDate(_ day: String) -> Date? {
        let parts = day.split(separator: "-")
        guard day.count == 10, parts.count == 3, parts[0].count == 4, parts[1].count == 2,
              parts[2].count == 2, let y = Int(parts[0]), let m = Int(parts[1]), let d = Int(parts[2]),
              (1900...2200).contains(y), (1...12).contains(m), (1...31).contains(d) else { return nil }
        let cal = Calendar(identifier: .gregorian)
        let result = cal.date(from: DateComponents(year: y, month: m, day: d, hour: 12))
        guard let result, cal.component(.day, from: result) == d else { return nil }
        return result
    }

    var valid: Bool {
        if let date {
            guard Self.calendarDate(day) != nil else { return false }
            if date != day {
                guard !kind.isDaily, date.count <= 35,
                      ISO8601DateFormatter().date(from: date) != nil else { return false }
            }
        } else if kind != .lab { return false }
        guard [value, diastolic, low, high].compactMap({ $0 }).allSatisfy({ $0.isFinite && abs($0) < 1e15 })
        else { return false }
        if kind == .lab {
            guard revision != .unknown, let title, Self.clean(title, limit: 90), (text == nil) != (value == nil), diastolic == nil else { return false }
            if let text, !Self.clean(text, limit: 120) { return false }
            if let unit, !Self.clean(unit, limit: 48) { return false }
            if let range, !Self.clean(range, limit: 140) { return false }
            if let code, code.range(of: #"^[0-9]{1,7}-[0-9]$"#, options: .regularExpression) == nil { return false }
            if let low, let high, low > high { return false }
            return true
        }
        guard let value, value >= 0, title == nil, code == nil, text == nil, unit == nil,
              low == nil, high == nil, range == nil, flag == nil, revision == nil else { return false }
        if kind == .bloodPressure { return value > 0 && (diastolic ?? 0) > 0 }
        return diastolic == nil
    }

    private static func clean(_ s: String, limit: Int) -> Bool {
        !s.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && s.count <= limit &&
        s.rangeOfCharacter(from: .controlCharacters) == nil
    }
}

struct HealthSnapshot: Codable, Sendable, Equatable {
    static let maxReadings = 5_000
    static let maxBytes = 2 * 1024 * 1024
    let version: Int
    let readings: [HealthReading]

    init(readings: [HealthReading]) {
        self.version = 1
        self.readings = readings
    }

    func validated() throws -> HealthSnapshot {
        guard version == 1, !readings.isEmpty else { throw LinkProblem.invalid }
        guard readings.count <= Self.maxReadings else { throw LinkProblem.size }
        guard readings.allSatisfy(\.valid) else { throw LinkProblem.invalid }
        return self
    }

    func encoded() throws -> Data {
        let data = try JSONEncoder().encode(validated())
        guard data.count <= Self.maxBytes else { throw LinkProblem.size }
        return data
    }

    var groups: [(kind: HealthMeasure, rows: [HealthReading])] {
        let byKind = Dictionary(grouping: readings, by: \.kind)
        return HealthMeasure.allCases.compactMap { kind in
            guard let rows = byKind[kind] else { return nil }
            return (kind, rows.sorted { ($0.date ?? "") > ($1.date ?? "") })
        }
    }
}

enum LinkProblem: Error, LocalizedError, Sendable {
    case invalid, size, expired, pairing, network, timeout, denied, notSaved, profile, busy, unconfirmed
    case scanSize, scanPage
    var errorDescription: String? {
        switch self {
        case .scanSize: "Scan up to four pages from a single report, up to 12 MB in total. Try fewer pages at a time."
        case .scanPage: "Haven couldn’t read this page. Scan the report again in good light."
        case .invalid: "The readings couldn’t be verified. Check both apps for updates and try again."
        case .size: "Select fewer categories or a shorter period. A transfer can hold up to 5,000 readings and 2 MB."
        case .expired: "This code expired. Open a new receive window on the Mac."
        case .pairing: "The code didn’t match this connection. Start again with a new code."
        case .network: "Check that both devices are on the same local network and that Haven has Local Network access."
        case .timeout: "The connection timed out. Check the Mac before retrying."
        case .denied: "The transfer was declined on the Mac."
        case .notSaved: "Haven couldn’t confirm the import. Check the Mac before sending again."
        case .profile: "This profile is no longer available. Unlock it and start a new transfer."
        case .busy: "A transfer is already in progress."
        case .unconfirmed: "Couldn’t confirm delivery. Check the other device before trying again."
        }
    }
}
