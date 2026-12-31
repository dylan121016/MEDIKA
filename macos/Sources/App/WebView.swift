// The web view: locked to the local server, no disk cache, no "search the web" items, and the
// small script that tells the page it runs inside the Mac app.

import AppKit
import WebKit

@MainActor
final class MEDIKAWebView: WKWebView {
    /// Context-menu items that would leave the app, open windows, or send text elsewhere.
    private static let removedItems: Set<String> = [
        "WKMenuItemIdentifierReload",
        "WKMenuItemIdentifierGoBack",
        "WKMenuItemIdentifierGoForward",
        "WKMenuItemIdentifierOpenLink",
        "WKMenuItemIdentifierOpenLinkInNewWindow",
        "WKMenuItemIdentifierDownloadLinkedFile",
        "WKMenuItemIdentifierCopyLink",
        "WKMenuItemIdentifierOpenImageInNewWindow",
        "WKMenuItemIdentifierDownloadImage",
        "WKMenuItemIdentifierCopyImage",
        "WKMenuItemIdentifierOpenFrameInNewWindow",
        "WKMenuItemIdentifierOpenMediaInNewWindow",
        "WKMenuItemIdentifierDownloadMedia",
        "WKMenuItemIdentifierSearchWeb",
        "WKMenuItemIdentifierTranslate",
        "WKMenuItemIdentifierShareMenu",
    ]

    /// Called with the paths of a drop the shell takes itself.
    var onNativeDrop: (([URL]) -> Void)?
    private var sample = false

    // A drop that contains a folder (an imaging CD, a portal download unzipped) is taken
    // natively even over the page's drop zone: the page would get an unusable File for a
    // folder. Plain files still reach the page's HTML drop handling.
    private func folderDrop(_ info: NSDraggingInfo) -> [URL]? {
        let urls = info.draggingPasteboard.readObjects(
            forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        return dropNeedsNativeHandling(urls, isDirectory: { url in
            (try? url.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true
        }) ? urls : nil
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        guard !sample else { return [] }
        let op = super.draggingEntered(sender)
        return folderDrop(sender) != nil ? .copy : op
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        guard !sample else { return [] }
        let op = super.draggingUpdated(sender)
        return folderDrop(sender) != nil ? .copy : op
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        guard !sample else { return false }
        if let urls = folderDrop(sender) {
            super.draggingExited(sender) // let the page clear any drop highlight
            onNativeDrop?(urls)
            return true
        }
        return super.performDragOperation(sender)
    }

    override func willOpenMenu(_ menu: NSMenu, with event: NSEvent) {
        super.willOpenMenu(menu, with: event)
        guard !AppEnvironment.debug else { return }
        for item in menu.items where Self.removedItems.contains(item.identifier?.rawValue ?? "") {
            menu.removeItem(item)
        }
        // Tidy separators left at the edges or doubled up.
        while let first = menu.items.first, first.isSeparatorItem { menu.removeItem(first) }
        while let last = menu.items.last, last.isSeparatorItem { menu.removeItem(last) }
        var previousWasSeparator = false
        for item in menu.items {
            if item.isSeparatorItem && previousWasSeparator { menu.removeItem(item) }
            previousWasSeparator = item.isSeparatorItem
        }
    }

    static func make(bridge: Bridge, dataStore: WKWebsiteDataStore, sample: Bool = false) -> MEDIKAWebView {
        let config = WKWebViewConfiguration()
        // Nothing the page shows is cached on disk; the token cookie lives only in memory.
        config.websiteDataStore = dataStore
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        // Safe Browsing look-ups would contact a remote service.
        config.preferences.isFraudulentWebsiteWarningEnabled = false
        config.preferences.isElementFullscreenEnabled = false
        config.defaultWebpagePreferences.allowsContentJavaScript = true
        config.suppressesIncrementalRendering = false
        config.applicationNameForUserAgent = "\(Brand.appName)/\(AppEnvironment.version)"

        let ucc = config.userContentController
        ucc.addUserScript(WKUserScript(source: shellScript(sample: sample), injectionTime: .atDocumentStart,
                                       forMainFrameOnly: true))
        ucc.addScriptMessageHandler(bridge, contentWorld: .page, name: "medika")

        let view = MEDIKAWebView(frame: .zero, configuration: config)
        view.sample = sample
        view.allowsBackForwardNavigationGestures = false
        view.allowsLinkPreview = false
        view.allowsMagnification = false
        view.setValue(false, forKey: "drawsBackground") // ivory shows through until first paint
        view.underPageBackgroundColor = Theme.ivory
        if AppEnvironment.debug { view.isInspectable = true }
        return view
    }

    private static func shellScript(sample: Bool) -> String {
        let capabilities = sample ? "closeSample: true" :
            "openSample: true, receiveHealth: true, reportFolder: true, sendVisit: true"
        let version = AppEnvironment.version.replacingOccurrences(of: "\"", with: "")
        return """
        (() => {
          const shell = Object.freeze({ version: "\(version)", platform: "macos", \(capabilities) });
          Object.defineProperty(window, "medikaShell", { value: shell, enumerable: true });
          document.documentElement.dataset.shell = "macos";
        })();
        """
    }
}

/// A strip across the top of the window, over the web view, that moves the window like a
/// title bar (WKWebView ignores -webkit-app-region). Double-click follows the system setting.
@MainActor
final class TitlebarDragView: NSView {
    static let height: CGFloat = 28

    override var mouseDownCanMoveWindow: Bool { true }

    override func mouseDown(with event: NSEvent) {
        guard let window else { return }
        if event.clickCount == 2 {
            let action = UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") ?? "Maximize"
            switch action {
            case "Minimize": window.performMiniaturize(nil)
            case "None": break
            default: window.performZoom(nil)
            }
            return
        }
        window.performDrag(with: event)
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}
