// A personal copy, never an authoritative result. Intentionally separate
// from HealthSnapshot so these values cannot flow back into a chart.
import Foundation

struct VisitCopy: Codable, Equatable, Sendable {
    struct Report: Codable, Equatable, Sendable {
        let name: String?
        let readings: [Entry]
    }

    enum Flag: String, Codable, Sendable {
        case low, high, normal, abnormal
        case criticalLow = "critical_low", criticalHigh = "critical_high"

        var label: String {
            switch self {
            case .low: NSLocalizedString("Low", comment: "")
            case .high: NSLocalizedString("High", comment: "")
            case .normal: NSLocalizedString("In range", comment: "")
            case .abnormal: NSLocalizedString("Flagged", comment: "")
            case .criticalHigh: NSLocalizedString("Critical high", comment: "")
            case .criticalLow: NSLocalizedString("Critical low", comment: "")
            }
        }
    }

    struct Entry: Codable, Equatable, Sendable {
        let title: String
        let date: String?
        let value: String
        let unit: String?
        let reference: String?
        let flag: Flag?
        let provider: String?
        let loinc: String?
        var revision: ResultRevision?

        var displayValue: String {
            guard let unit, !value.lowercased().hasSuffix(unit.lowercased()) else { return value }
            return value + (unit == "%" ? "" : " ") + unit
        }

        var valid: Bool {
            guard clean(title, 240), clean(value, 1_024) else { return false }
            if let date, HealthReading.calendarDate(date) == nil { return false }
            if let unit, !clean(unit, 100) { return false }
            if let reference, !clean(reference, 500) { return false }
            if let provider, !clean(provider, 240) { return false }
            if let loinc, loinc.range(of: #"^[0-9]{1,7}-[0-9]$"#, options: .regularExpression) == nil { return false }
            return true
        }
    }

    static let maxBytes = 64 * 1024
    static let maxQuestions = 8
    let version: Int
    let report: Report
    let questions: [String]

    init(report: Report, questions: [String]) {
        version = 1
        self.report = report
        self.questions = questions
    }

    static func validQuestions(_ lines: [String]) -> Bool {
        lines.count <= maxQuestions && lines.allSatisfy { clean($0, 500) }
    }

    private static func clean(_ text: String, _ limit: Int) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty &&
        text.count <= limit && text.rangeOfCharacter(from: .controlCharacters) == nil
    }

    func validated() throws -> VisitCopy {
        guard version == 1, (1...8).contains(report.readings.count),
              report.readings.allSatisfy(\.valid), Self.validQuestions(questions),
              report.name.map({ Self.clean($0, 160) }) ?? true else { throw LinkProblem.invalid }
        return self
    }

    func encoded() throws -> Data {
        let data = try JSONEncoder().encode(validated())
        guard data.count <= Self.maxBytes else { throw LinkProblem.size }
        return data
    }

    static func decode(_ data: Data) throws -> VisitCopy {
        guard data.count <= maxBytes, let value = try? JSONDecoder().decode(Self.self, from: data)
        else { throw LinkProblem.invalid }
        return try value.validated()
    }
}
