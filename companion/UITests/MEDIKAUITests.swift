import XCTest

// No test enables HealthKit, a camera or a real network transfer.
@MainActor
final class MEDIKAUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    private func tap(_ id: String) {
        let element = app.buttons[id]
        XCTAssertTrue(element.waitForExistence(timeout: 8), "\(id) not found")
        element.tap()
    }

    private func save(_ name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    func testExampleAndPermissions() {
        app.launch()
        XCTAssertTrue(app.buttons["sample"].waitForExistence(timeout: 12))
        save("Welcome")
        tap("sample")
        XCTAssertTrue(app.buttons["result-Hemoglobin A1c"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["Choose what to send"].exists)
        save("Sample")
        tap("result-Hemoglobin A1c")
        XCTAssertTrue(app.staticTexts["readingValue"].waitForExistence(timeout: 6))
        XCTAssertTrue(app.staticTexts["readingValue"].label.contains("5.7"))
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS[c] 'Average blood sugar'")).firstMatch.exists)
        save("Reading")
        let source = app.buttons["Background and source"]
        app.swipeUp()
        XCTAssertTrue(source.waitForExistence(timeout: 5))
        source.tap()
        let attribution = app.staticTexts.containing(NSPredicate(format: "label CONTAINS[c] 'MedlinePlus guide'")).firstMatch
        XCTAssertTrue(attribution.waitForExistence(timeout: 4))
        save("Guide")
        app.navigationBars.buttons.firstMatch.tap()
        app.buttons["Measurements (4)"].tap()
        XCTAssertTrue(app.buttons["result-Steps"].waitForExistence(timeout: 5))
        save("Measurements")
        tap("useHealth")
        XCTAssertTrue(app.buttons["readHealth"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["readHealth"].isEnabled)
        tap("category-lab")
        XCTAssertTrue(app.buttons["readHealth"].isEnabled)
        save("Choose")
        tap("category-lab")
        XCTAssertFalse(app.buttons["readHealth"].isEnabled)
    }

    func testLibraryWithoutHealthAccess() {
        app.launch()
        tap("library")
        let field = app.textFields["libraryQuery"]
        XCTAssertTrue(field.waitForExistence(timeout: 6))
        save("Library")
        field.tap()
        field.typeText("4548-4")
        tap("guide-Hemoglobin A1c")
        XCTAssertTrue(app.staticTexts["A question to ask"].waitForExistence(timeout: 4))
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS[c] 'Average blood sugar'")).firstMatch.exists)
        save("Lookup")
        app.navigationBars.buttons.firstMatch.tap()
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        tap("Clear search")
        field.tap()
        field.typeText("zzzzz")
        XCTAssertTrue(app.staticTexts["No matches"].waitForExistence(timeout: 5))
    }

    func testVisitWithoutOpeningHealthOrCamera() {
        app.launch()
        tap("visit")
        XCTAssertTrue(app.buttons["scanVisit"].waitForExistence(timeout: 6))
        save("Visit")
        tap("sampleVisit")
        XCTAssertTrue(app.buttons["closeVisit"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["Keep for 7 days"].exists)
        tap("visit-question-0")
        XCTAssertTrue(app.staticTexts["1 of 3"].waitForExistence(timeout: 4))
        save("VisitCopy")
        app.swipeUp()
        let reading = app.staticTexts.containing(NSPredicate(format: "label CONTAINS[c] 'ng/mL'")).firstMatch
        XCTAssertTrue(reading.waitForExistence(timeout: 6))
        save("VisitResults")
        tap("closeVisit")
        tap("sampleVisit")
        XCTAssertTrue(app.staticTexts["0 of 3"].waitForExistence(timeout: 5))
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) ||
                      app.state == .runningBackgroundSuspended)
        app.activate()
        XCTAssertTrue(app.buttons["sample"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["closeVisit"].exists)
    }

    func testPaperReviewWithoutCameraOrTransfer() {
        app.launchArguments += ["-MEDIKAPaperTest"]
        app.launch()
        tap("scan")
        XCTAssertTrue(app.buttons["scanDocument"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["scanDocument"].isEnabled)
        save("Paper")
        tap("sampleScan")
        XCTAssertTrue(app.buttons["pairScan"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["pairScan"].isEnabled)
        XCTAssertTrue(app.staticTexts["Page 1 of 2"].exists)
        save("PaperReview")
        tap("zoomScan-0")
        XCTAssertTrue(app.buttons["closeScanPage"].waitForExistence(timeout: 5))
        save("PaperZoom")
        tap("closeScanPage")
        tap("removeScan-0")
        XCTAssertTrue(app.staticTexts["Page 1 of 1"].waitForExistence(timeout: 5))
        tap("discardScan")
        XCTAssertTrue(app.buttons["sampleScan"].waitForExistence(timeout: 4))
        XCTAssertFalse(app.buttons["pairScan"].exists)
        tap("sampleScan")
        XCTAssertTrue(app.buttons["pairScan"].waitForExistence(timeout: 6))
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) ||
                      app.state == .runningBackgroundSuspended)
        app.activate()
        XCTAssertTrue(app.buttons["sample"].waitForExistence(timeout: 6))
        tap("scan")
        XCTAssertTrue(app.buttons["scanDocument"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["pairScan"].exists)
    }

    func testClearsInBackground() {
        app.launch()
        tap("sample")
        XCTAssertTrue(app.buttons["result-Hemoglobin A1c"].waitForExistence(timeout: 6))
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) ||
                      app.state == .runningBackgroundSuspended)
        app.activate()
        XCTAssertTrue(app.buttons["sample"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["result-Hemoglobin A1c"].exists)
    }
}
