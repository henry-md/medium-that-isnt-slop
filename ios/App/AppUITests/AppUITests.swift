import XCTest

final class AppUITests: XCTestCase {
    @MainActor
    func testWebContent() {
        let app = XCUIApplication()
        app.launch()
        defer {
            let image = XCTAttachment(data: XCUIScreen.main.screenshot().pngRepresentation,
                                      uniformTypeIdentifier: "public.png")
            image.name = "WebView.png"
            image.lifetime = .keepAlways
            add(image)
        }
        let heading = app.webViews.staticTexts["Hello, world!"].firstMatch
        XCTAssertTrue(heading.waitForExistence(timeout: 20), "WebView heading did not load")
        XCTAssertTrue(heading.isHittable, "WebView heading is off screen or covered")
    }
}
