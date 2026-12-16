import XCTest

// Drives the Chinese-localized sample app and writes README screenshots to /tmp/medika-cn-shots.
@MainActor
final class CNScreenshots: XCTestCase {
    private let app = XCUIApplication()
    private let out = "/tmp/medika-cn-shots"

    override func setUpWithError() throws {
        continueAfterFailure = false
        try? FileManager.default.createDirectory(atPath: out, withIntermediateDirectories: true)
    }

    private func tap(_ id: String) {
        let e = app.buttons[id]
        XCTAssertTrue(e.waitForExistence(timeout: 10), "\(id) not found")
        e.tap()
    }

    private func save(_ name: String) {
        let png = app.screenshot().pngRepresentation
        let path = (out as NSString).appendingPathComponent("\(name).png")
        try? png.write(to: URL(fileURLWithPath: path))
        NSLog("CN_SHOT \(name) -> \(path)")
    }

    func testCaptureCN() {
        app.launchArguments += ["-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh-Hans_CN"]
        app.launch()
        usleep(600_000)

        // iPhone library: search A1c by LOINC and open its detail page.
        // Launch directly into library tab to keep navigation deterministic.
        tap("library")
        let field = app.textFields["libraryQuery"]
        XCTAssertTrue(field.waitForExistence(timeout: 6))
        field.tap()
        field.typeText("4548-4")
        usleep(500_000)
        let guide = app.buttons["guide-Hemoglobin A1c"]
        if guide.waitForExistence(timeout: 5) { guide.tap(); usleep(500_000) }
        save("iphone-library")

        // Back out to welcome, into the sample overview.
        app.navigationBars.buttons.firstMatch.tap()
        app.navigationBars.buttons.firstMatch.tap()

        // iPhone result: sample A1c result with chart.
        tap("sample")
        let result = app.buttons["result-Hemoglobin A1c"]
        XCTAssertTrue(result.waitForExistence(timeout: 8))
        result.tap()
        usleep(600_000)
        save("iphone-result")

        // iPhone visit: visit copy page.
        app.navigationBars.buttons.firstMatch.tap()
        app.navigationBars.buttons.firstMatch.tap()
        tap("visit")
        tap("sampleVisit")
        XCTAssertTrue(app.buttons["closeVisit"].waitForExistence(timeout: 6))
        usleep(400_000)
        save("iphone-visit")
    }
}
