// A narrow, local projection of a HealthKit labResultRecord, never a FHIR
// document viewer. It accepts observations and their components, not notes,
// resource references, subjects, providers, accessions, reports or addresses.
import Foundation
import CoreFoundation

enum LabObservation {
    typealias Object = [String: Any]

    static func decode(_ data: Data) -> [HealthReading] {
        guard data.count <= HealthSnapshot.maxBytes,
              let source = try? JSONSerialization.jsonObject(with: data) as? Object,
              source["resourceType"] as? String == "Observation",
              let status = source["status"] as? String, ["final", "corrected", "amended"].contains(status),
              source["modifierExtension"] == nil else { return [] }
        let categories = objects(source["category"]).flatMap { objects($0["coding"]) }.compactMap { $0["code"] as? String }
        guard categories.isEmpty || categories.contains("laboratory") else { return [] }
        let period = source["effectivePeriod"] as? Object
        // Never substitute an import, last-modified, or result-release date.
        let date = timestamp(source["effectiveDateTime"] ?? source["effectiveInstant"] ?? period?["start"])
        let components = objects(source["component"])
        guard components.count <= HealthSnapshot.maxReadings else { return [] }
        let revision = ResultRevision(rawValue: status)
        return ([source] + components).compactMap { reading($0, date: date, revision: revision) }
    }

    private static func objects(_ input: Any?) -> [Object] {
        if let array = input as? [Object] { return array }
        if let obj = input as? Object { return [obj] }
        return []
    }

    private static func timestamp(_ raw: Any?) -> String? {
        guard let text = raw as? String, text.count <= 48, text.count >= 10,
              HealthReading.calendarDate(String(text.prefix(10))) != nil else { return nil }
        if text.count == 10 { return text }
        let stamp = text.replacingOccurrences(of: #"\.[0-9]+(?=Z|[+-][0-9]{2}:[0-9]{2}$)"#, with: "", options: .regularExpression)
        guard stamp.range(of: #"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(Z|[+-]\d\d:\d\d)$"#, options: .regularExpression) != nil,
              ISO8601DateFormatter().date(from: stamp) != nil else { return nil }
        return stamp
    }

    private static func clean(_ input: Any?) -> String? {
        guard let text = input as? String else { return nil }
        let value = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return value.isEmpty ? nil : value
    }

    private static func number(_ input: Any?) -> Double? {
        guard let n = input as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(), n.doubleValue.isFinite else { return nil }
        return n.doubleValue
    }

    private static func label(_ concept: Object) -> String? {
        clean(concept["text"]) ?? objects(concept["coding"]).compactMap { clean($0["display"]) }.first
    }

    private static func unit(_ quantity: Object) -> String? {
        clean(quantity["unit"]) ?? clean(quantity["code"])
    }

    private static func reading(_ obj: Object, date: String?, revision: ResultRevision?) -> HealthReading? {
        guard obj["dataAbsentReason"] == nil, obj["modifierExtension"] == nil,
              let concept = obj["code"] as? Object else { return nil }
        let loinc = objects(concept["coding"]).first {
            ["http://loinc.org", "https://loinc.org", "urn:oid:2.16.840.1.113883.6.1"].contains($0["system"] as? String ?? "")
        }
        var result = HealthReading(kind: .lab, date: date, revision: revision)
        if let code = clean(loinc?["code"]), code.range(of: #"^[0-9]{1,7}-[0-9]$"#, options: .regularExpression) != nil {
            result.code = code
        }
        result.title = label(concept) ?? result.code.map { "LOINC \($0)" }
        guard obj.keys.filter({ $0.hasPrefix("value") }).count == 1 else { return nil }
        if let q = obj["valueQuantity"] as? Object, let value = number(q["value"]) {
            result.unit = unit(q)
            if let comparator = q["comparator"] {
                guard let sign = comparator as? String, ["<", "<=", ">=", ">"].contains(sign) else { return nil }
                // Swift's shortest round-trip decimal avoids binary artifacts
                // such as <0.029999999999999999 from NSNumber.stringValue.
                let digits = String(value)
                result.text = sign + (digits.hasSuffix(".0") ? String(digits.dropLast(2)) : digits)
            } else {
                result.value = value
            }
        } else if let coded = obj["valueCodeableConcept"] as? Object {
            result.text = label(coded)
        } else if let text = clean(obj["valueString"]) {
            result.text = text
        } else if let integer = number(obj["valueInteger"]), integer.rounded() == integer {
            result.value = integer
        } else { return nil }
        result.flag = interpretation(obj["interpretation"])
        let ranges = objects(obj["referenceRange"])
        // Do not choose between age-, sex-, method- or population-specific bands.
        if ranges.count == 1, let ref = ranges.first,
           ref["age"] == nil, ref["appliesTo"] == nil, ref["meaning"] == nil, ref["modifierExtension"] == nil {
            let type = objects((ref["type"] as? Object)?["coding"]).compactMap { clean($0["code"]) }
            if ref["type"] == nil || type == ["normal"] {
                let lower = ref["low"] as? Object, upper = ref["high"] as? Object
                let compatible = [lower, upper].compactMap { $0 }.allSatisfy {
                    $0["comparator"] == nil && (unit($0) == nil || unit($0) == result.unit) && number($0["value"]) != nil
                }
                if compatible {
                    result.low = number(lower?["value"])
                    result.high = number(upper?["value"])
                    if let text = clean(ref["text"]), text.count <= 140 { result.range = text }
                }
            }
        }
        return result.valid ? result : nil
    }

    private static func interpretation(_ input: Any?) -> ReadingFlag? {
        let values: [String: ReadingFlag] = [
            "H": .high, "L": .low, "HH": .criticalHigh, "LL": .criticalLow,
            "A": .abnormal, "AA": .abnormal, "N": .normal
        ]
        let flags = Set(objects(input).flatMap { objects($0["coding"]) }.compactMap { coding -> ReadingFlag? in
            if let system = coding["system"] as? String,
               !system.hasSuffix("/v3-ObservationInterpretation") && !system.hasSuffix("/v3/ObservationInterpretation") { return nil }
            return values[coding["code"] as? String ?? ""]
        })
        if flags.contains(.criticalHigh) && !flags.contains(.criticalLow) { return .criticalHigh }
        if flags.contains(.criticalLow) && !flags.contains(.criticalHigh) { return .criticalLow }
        return flags.count == 1 ? flags.first : flags.isEmpty ? nil : .abnormal
    }
}
