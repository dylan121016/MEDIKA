import Foundation

func checkReadings() throws {
    let base: [String: Any] = [
        "resourceType": "Observation", "status": "corrected",
        "subject": ["display": "Must not cross", "reference": "Patient/Sensitive"],
        "performer": [["display": "Hospital"]], "identifier": [["value": "999-999"]],
        "note": [["text": "Unrelated medical history"]],
        "category": [["coding": [["code": "laboratory"]]]],
        "code": ["text": "Ferritin", "coding": [["system": "http://loinc.org", "code": "2276-4"]]],
        "effectiveDateTime": "2026-01-01T23:45:34.875-08:00",
        "valueQuantity": ["value": 10, "unit": "ng/mL"],
        "referenceRange": [["low": ["value": 15, "unit": "ng/mL"], "high": ["value": 150]]],
        "interpretation": [["coding": [["system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation", "code": "L"]]]],
    ]
    func parse(_ edits: [String: Any] = [:]) throws -> [HealthReading] {
        LabObservation.decode(try JSONSerialization.data(withJSONObject: base.merging(edits) { _, new in new }))
    }
    let reading = try parse()[0]
    require(reading.code == "2276-4" && reading.title == "Ferritin" && reading.date == "2026-01-01T23:45:34-08:00", "lab identity")
    require(reading.flag == .low && reading.low == 15 && reading.high == 150, "lab interval")
    require(reading.revision == .corrected, "lost corrected status")
    try require(parse(["status": "amended"])[0].revision == .amended, "lost amended status")
    try require(parse(["status": "final"])[0].revision == nil, "misclassified final status")
    require(!HealthReading(kind: .steps, date: "2026-08-10", value: 4, revision: .amended).valid, "lab status on steps")
    let wire = String(decoding: try HealthSnapshot(readings: [reading]).encoded(), as: UTF8.self)
    for privateValue in ["Hospital", "Patient/", "Must not", "999-999", "Unrelated", "subject", "identifier"] {
        require(!wire.contains(privateValue), "unexpected metadata")
    }
    let limits = try parse(["valueQuantity": ["value": 0.03, "unit": "ng/mL", "comparator": "<"]])[0]
    require(limits.value == nil && limits.text == "<0.03", "threshold changed to number")
    let mixedUnits = try parse(["referenceRange": [["low": ["value": 2, "unit": "mmol/L"]]]])[0]
    require(mixedUnits.low == nil, "different units compared")
    try require(parse(["referenceRange": [["low": ["value": 2]], ["high": ["value": 6]]]])[0].low == nil, "chose ambiguous interval")
    try require(parse(["referenceRange": [["low": ["value": 2], "age": [:]]]])[0].low == nil, "chose age-specific interval")
    try require(parse(["effectiveDateTime": "2020", "issued": "2025-01-01"])[0].date == nil, "invented collection date")
    try require(parse(["interpretation": ["coding": [["code": "HH"]]]])[0].flag == .criticalHigh, "lost STU3 interpretation")
    let parts = try parse(["component": [
        ["code": ["text": "Sample 2"], "valueString": "Negative"],
        ["code": ["text": "Sample 3"], "valueCodeableConcept": ["coding": [["display": "Detected"]]]],
        ["code": ["text": "Sample 4"], "dataAbsentReason": ["text": "No result"]]
    ]])
    require(parts.count == 3 && parts[1].text == "Negative" && parts[2].text == "Detected", "components")
    require(parts[1].flag == nil && parts[2].low == nil, "leaked parent flags or ranges")
    for status in ["preliminary", "cancelled", "entered-in-error", "registered", "unknown", ""] {
        try require(parse(["status": status]).isEmpty, "unconfirmed result")
    }
    for edit: [String: Any] in [
        ["resourceType": "DiagnosticReport"], ["category": ["coding": [["code": "vital-signs"]]]],
        ["modifierExtension": [[:]]], ["valueQuantity": ["value": true]],
        ["valueQuantity": ["value": 1, "comparator": "≈"]], ["valueString": "19"], ["dataAbsentReason": [:]]
    ] { try require(parse(edit).isEmpty, "incorrectly included lab") }
    require(LabObservation.decode(Data()).isEmpty, "bad FHIR")

    let fmt = ISO8601DateFormatter()
    let instant = { (s: String) in fmt.date(from: s)! }
    let window = ReadingWindow(days: 2, now: instant("2026-03-09T20:00:00Z"), zone: TimeZone(identifier: "America/Los_Angeles")!)
    require(window.day(window.start) == "2026-03-08", "incorrect calendar start")
    require(window.instant(window.start) == "2026-03-08T00:00:00-08:00", "incorrect offset")
    // The first night crosses spring daylight saving, with overlapping sources.
    let spans = [
        DateInterval(start: instant("2026-03-08T06:00:00Z"), end: instant("2026-03-08T12:00:00Z")),
        DateInterval(start: instant("2026-03-08T07:00:00Z"), end: instant("2026-03-08T13:00:00Z")),
        DateInterval(start: instant("2026-03-08T18:30:00Z"), end: instant("2026-03-08T20:00:00Z")),
        DateInterval(start: instant("2026-03-09T05:00:00Z"), end: instant("2026-03-09T13:00:00Z"))
    ]
    require(window.nights(spans.reversed()) == [
        HealthReading(kind: .sleep, date: "2026-03-08", value: 7.5),
        HealthReading(kind: .sleep, date: "2026-03-09", value: 9.0)
    ], "overnight grouping or duplicate hours")
    require(window.nights([]).isEmpty, "fabricated sleep")
    var batch = ReadingBatch()
    batch.include([reading, reading], for: .lab)
    batch.include([], for: .weight)
    require(batch.rows == [reading] && batch.notes.count == 1, "duplicate or empty")
    print("PASS  Health Records projection, limits, flags, privacy, sleep overlap and daylight saving")
}
