// The native view shown while the server starts, and the kind error view if it does not.
// Never a blank white window.

import AppKit

@MainActor
final class LaunchView: NSView {
    var onTryAgain: (() -> Void)?
    var copyText: (() -> String)?

    private let wordmark = NSTextField(labelWithString: Brand.wordmark)
    private let tagline = NSTextField(labelWithString: Brand.tagline)
    private let status = NSTextField(labelWithString: "")
    private let spinner = NSProgressIndicator()
    private let errorTitle = NSTextField(labelWithString: "")
    private let errorBody = NSTextField(wrappingLabelWithString: "")
    private let tryAgain = NSButton(title: "Try Again", target: nil, action: nil)
    private let copyButton = NSButton(title: "Copy Details", target: nil, action: nil)
    private let stack = NSStackView()
    private var timers: [Timer] = []

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        build()
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    /// Once the page is up the launch view never takes a click, even mid-fade (and even if
    /// AppKit never runs the fade's completion, as happens while the window is hidden).
    var passesClicksThrough = false

    override func hitTest(_ point: NSPoint) -> NSView? {
        passesClicksThrough ? nil : super.hitTest(point)
    }

    override var isFlipped: Bool { true }
    override var mouseDownCanMoveWindow: Bool { true }

    override func updateLayer() {
        layer?.backgroundColor = Theme.ivory.cgColor
    }
    override var wantsUpdateLayer: Bool { true }

    private func build() {
        wordmark.font = Theme.fraunces(size: 64, weight: 600)
        wordmark.textColor = Theme.forest
        wordmark.alignment = .center
        wordmark.setAccessibilityLabel(Brand.appName)

        tagline.font = Theme.fraunces(size: 20, weight: 400, italic: true)
        tagline.textColor = Theme.inkSoft
        tagline.alignment = .center

        status.font = .systemFont(ofSize: 13)
        status.textColor = Theme.inkSoft
        status.alignment = .center

        spinner.style = .spinning
        spinner.controlSize = .small
        spinner.isDisplayedWhenStopped = false

        errorTitle.font = Theme.fraunces(size: 24, weight: 500)
        errorTitle.textColor = Theme.ink
        errorTitle.alignment = .center

        errorBody.font = .systemFont(ofSize: 15)
        errorBody.textColor = Theme.inkSoft
        errorBody.alignment = .center
        errorBody.preferredMaxLayoutWidth = 440
        errorBody.widthAnchor.constraint(lessThanOrEqualToConstant: 440).isActive = true

        tryAgain.bezelStyle = .push
        tryAgain.controlSize = .large
        tryAgain.keyEquivalent = "\r"
        tryAgain.bezelColor = Theme.forest
        tryAgain.target = self
        tryAgain.action = #selector(tryAgainPressed)

        copyButton.bezelStyle = .push
        copyButton.controlSize = .large
        copyButton.target = self
        copyButton.action = #selector(copyPressed)

        let buttons = NSStackView(views: [copyButton, tryAgain])
        buttons.orientation = .horizontal
        buttons.spacing = 12

        let statusRow = NSStackView(views: [spinner, status])
        statusRow.orientation = .horizontal
        statusRow.spacing = 8

        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 10
        stack.setViews([wordmark, tagline, statusRow, errorTitle, errorBody, buttons], in: .center)
        stack.setCustomSpacing(36, after: tagline)
        stack.setCustomSpacing(10, after: errorTitle)
        stack.setCustomSpacing(24, after: errorBody)
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: centerYAnchor, constant: -24),
            stack.leadingAnchor.constraint(greaterThanOrEqualTo: leadingAnchor, constant: 40),
        ])
        showStarting()
    }

    /// Calm at first; words only if it takes a while, so a quick start is just the wordmark.
    func showStarting() {
        timers.forEach { $0.invalidate() }
        setError(visible: false)
        status.stringValue = ""
        status.isHidden = false
        spinner.stopAnimation(nil)
        schedule(after: 1.5) { [weak self] in
            self?.status.stringValue = "Getting things ready…"
            self?.spinner.startAnimation(nil)
        }
        schedule(after: 20) { [weak self] in
            self?.status.stringValue = "Getting things ready… This can take a little longer the first time."
        }
    }

    func showFailure(title: String, message: String) {
        timers.forEach { $0.invalidate() }
        timers = []
        spinner.stopAnimation(nil)
        status.isHidden = true
        errorTitle.stringValue = title
        errorBody.stringValue = message
        copyButton.title = "Copy Details"
        setError(visible: true)
        window?.makeFirstResponder(tryAgain)
    }

    private func setError(visible: Bool) {
        errorTitle.isHidden = !visible
        errorBody.isHidden = !visible
        tryAgain.superview?.isHidden = !visible
        tagline.isHidden = visible
    }

    private func schedule(after seconds: TimeInterval, _ block: @escaping @MainActor () -> Void) {
        let t = Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { _ in
            MainActor.assumeIsolated { block() }
        }
        timers.append(t)
    }

    @objc private func tryAgainPressed() { onTryAgain?() }

    @objc private func copyPressed() {
        let text = copyText?() ?? ""
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        copyButton.title = "Copied"
        schedule(after: 2) { [weak self] in self?.copyButton.title = "Copy Details" }
    }
}
