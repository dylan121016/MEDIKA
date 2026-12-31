import Foundation

func checkReview() throws {
    let data = try Data(contentsOf: URL(fileURLWithPath: "MEDIKA/LabGlossary.json"))
    let terms = try JSONDecoder().decode([LabGlossary.Definition].self, from: data)
    require(terms.count == 107 && Set(terms.map(\.title)).count == terms.count, "duplicate term")
    for name in ["A1c", "  4548-4 ", "Average blood sugar"] {
        require(LabGlossary.search(name, in: terms).contains { $0.title == "Hemoglobin A1c" }, "missed keyword \(name)")
    }
    for name in ["Ferritin", "  ferritin   123 ng/mL", "FERRITIN: ≤99", "Ferritin<3"] {
        require(LabGlossary.scannedTitle(name, in: terms) == "Ferritin", "missed printed label")
    }
    require(LabGlossary.scannedTitle("Hemoglobin A1c 6.1%", in: terms) == "Hemoglobin A1c", "nested name")
    for line in ["", "K", "mg", "Ferritin panel", "Ferritin\nIron", "Alex Free", "Urinary ferritin",
                 "xxFerritin123", "urine Glucose bla", "A1c123", "12 mg", String(repeating: "x", count: 241)] {
        require(LabGlossary.scannedTitle(line, in: terms) == nil, "recognized ambiguous line")
    }
    let demo = SampleReadings.make().rows
    require(demo.allSatisfy(\.valid), "invalid example")
    let groups = ReviewSeries.make(demo)
    require(groups.count == 10 && groups.first?.kind == .lab, "grouping or order")
    let a1c = groups.first!
    require(a1c.latest.code == "4548-4", "flagged reading should be visible first")
    require(LabGlossary.meaning(for: a1c.latest, in: terms)?.contains("Average blood sugar") == true, "missing glossary")
    require(terms.compactMap(\.guide).allSatisfy { $0.url.hasPrefix("https://medlineplus.gov/lab-tests/") },
            "unrecognized guide source")
    require(LabGlossary.entry(for: a1c.latest, in: terms)?.guide?.insight.contains("glucose") == true,
            "missing A1c context")
    require(a1c.difference(at: 0)?.contains("0.1 percentage points lower") == true, "misleading percent change")
    require(a1c.difference(at: 4) == nil && a1c.difference(at: -1) == nil, "out-of-bounds difference")
    var item = a1c.latest
    item.revision = .amended
    let updated = ReviewSeries.make([item, a1c.rows[1]])[0]
    require(!updated.canCompare && updated.difference(at: 0) == nil, "assumed an earlier copy was comparable")
    require(updated.visitQuestion(at: 0).contains("version"), "missing revision question")
    item = a1c.latest
    item.code = "99999-1"
    require(LabGlossary.meaning(for: item, in: terms) == nil, "unknown code guessed by title")
    item.code = nil
    require(LabGlossary.meaning(for: item, in: terms) != nil, "missing name match")
    item = a1c.latest
    item.unit = "mmol/mol"
    require(ReviewSeries.make(a1c.rows + [item]).count == 2, "mixed units")
    item = a1c.latest
    item.value = 6.0
    require(!ReviewSeries.make(a1c.rows + [item])[0].canCompare, "duplicated measurement date")
    item.date = nil
    require(!ReviewSeries.make(a1c.rows + [item])[0].canCompare, "missing date")
    item.date = "2019-07-20"
    item.value = nil
    item.text = "<5"
    let mixed = ReviewSeries.make(a1c.rows + [item])[0]
    require(!mixed.canCompare && mixed.points.count == 5 && mixed.rows.count == 6, "limit used as a number")
    print("PASS  Offline glossary, demo readings, chart eligibility and percentage points")
}
