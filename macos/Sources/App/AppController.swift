// Each window has its own server, token and in-memory browser store. Owns the server
// process and every rule about where the web view may go.

import AppKit
import WebKit

@MainActor
final class AppController: NSObject {
    let window: NSWindow
    let sample: Bool
    var onClose: (() -> Void)?
    var onOpenSample: (() -> Void)?
    private let launchView: LaunchView
    private let dragStrip: TitlebarDragView
    private(set) var webView: MEDIKAWebView!
    private var bridge: Bridge!
    let dataStore = WKWebsiteDataStore.nonPersistent()
    let printer = Printer()

    private var server: ServerProcess?
    private(set) var ready: ReadyInfo?
    /// Per-launch secret the server needs to mint passcode-reset nonces (design §13 L5).
    let shellSecret: String = {
        var bytes = [UInt8](repeating: 0, count: 32)
        _ = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        return Data(bytes).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }()

    private var pageLoaded = false
    private var readyTimeout: Timer?
    private var lastProblemLog = ""
    private var openedFiles: [String] = []
    private var shuttingDown = false
    private var selfTestRan = false
    /// Debug/self-test record of what the shell refused or opened.
    private(set) var refused: [String] = []
    private(set) var openedExternally: [String] = []
    var revealed: [String] = []

    init(sample: Bool = false) {
        self.sample = sample
        let frame = NSRect(x: 0, y: 0, width: 1200, height: 800)
        window = NSWindow(contentRect: frame,
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        launchView = LaunchView(frame: frame)
        dragStrip = TitlebarDragView(frame: .zero)
        super.init()
        bridge = Bridge(controller: self)
        webView = MEDIKAWebView.make(bridge: bridge, dataStore: dataStore, sample: sample)
        setUpWindow()
        for name in [NSWorkspace.willSleepNotification, NSWorkspace.screensDidSleepNotification,
                     NSWorkspace.sessionDidResignActiveNotification] {
            NSWorkspace.shared.notificationCenter.addObserver(
                self, selector: #selector(protectProfiles(_:)), name: name, object: nil)
        }
    }

    /// Send the lock directly to the vault even when WebKit suspends the
    /// page. The UI also hides cached details and cancels any open transfer.
    @objc private func protectProfiles(_ notification: Notification) {
        guard !shuttingDown else { return }
        bridge.cancelReceive()
        if let ready, let request = NonceClient.lockProfilesRequest(origin: ready.origin, token: ready.token) {
            Task { _ = await NonceClient.send(request) }
        }
        if pageLoaded {
            webView.evaluateJavaScript("window.dispatchEvent(new Event('medika:screen-sleep'))",
                                       completionHandler: nil)
        }
    }

    // MARK: - Window

    private func setUpWindow() {
        window.title = sample ? "MEDIKA · Sample family" : Brand.appName
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = false
        window.backgroundColor = Theme.ivory
        window.minSize = NSSize(width: 800, height: 600)
        window.tabbingMode = .disallowed
        window.collectionBehavior.insert(.fullScreenPrimary)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.center()
        if sample { window.isRestorable = false }
        else { window.setFrameAutosaveName("MEDIKAMainWindow") }

        let content = NSView(frame: window.contentLayoutRect)
        content.autoresizingMask = [.width, .height]
        window.contentView = content

        webView.frame = content.bounds
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.onNativeDrop = { [weak self] urls in self?.enqueueOpened(urls) }
        webView.isHidden = true
        content.addSubview(webView)

        launchView.frame = content.bounds
        launchView.autoresizingMask = [.width, .height]
        launchView.onTryAgain = { [weak self] in self?.restart() }
        launchView.copyText = { [weak self] in self?.detailsForCopy() ?? "" }
        content.addSubview(launchView)

        dragStrip.frame = NSRect(x: 0, y: content.bounds.height - TitlebarDragView.height,
                                 width: content.bounds.width, height: TitlebarDragView.height)
        dragStrip.autoresizingMask = [.width, .minYMargin]
        content.addSubview(dragStrip)

        webView.pageZoom = CGFloat(UserDefaults.standard.object(forKey: "pageZoom") as? Double ?? 1.0)
    }

    func showWindow() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    // MARK: - Server lifecycle

    func start() {
        bridge.cancelReceive()
        pageLoaded = false
        ready = nil
        webView.isHidden = true
        launchView.passesClicksThrough = false
        launchView.alphaValue = 1
        launchView.isHidden = false
        launchView.showStarting()

        let env = AppEnvironment.env
        let confURL = Bundle.main.url(forResource: "medika", withExtension: "conf")
        let conf = confURL.flatMap { try? String(contentsOf: $0, encoding: .utf8) }.map(parseConf) ?? [:]
        let fm = FileManager.default
        let spec: LaunchSpec
        switch resolveLaunch(env: env, conf: conf, home: AppEnvironment.home,
                             isExecutable: { fm.isExecutableFile(atPath: $0) },
                             parentPid: getpid(), sample: sample) {
        case .success(let s):
            spec = s
        case .failure(.launcherMissing(let path)):
            lastProblemLog = "MEDIKA’s server launcher was not found at: \(path)"
            fail(title: "MEDIKA can’t find its files",
                 message: "Something moved or removed the files MEDIKA runs from. Installing MEDIKA again will put them back. Your records are safe.")
            return
        }

        let process = ServerProcess(secrets: [shellSecret]) { [weak self] event in
            self?.serverEvent(event)
        }
        server = process
        do {
            let docRead = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/medika-docread").path
            try process.start(spec: spec, environment: serverEnvironment(
                base: env, home: AppEnvironment.home, shellSecret: shellSecret,
                docRead: fm.isExecutableFile(atPath: docRead) ? docRead : nil))
        } catch {
            lastProblemLog = "Could not start the server: \(error)"
            fail(title: "MEDIKA couldn’t start", message: Self.genericMessage)
            return
        }
        readyTimeout?.invalidate()
        readyTimeout = Timer.scheduledTimer(withTimeInterval: 180, repeats: false) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.ready == nil, !self.shuttingDown else { return }
                self.server?.stop { }
                self.fail(title: "MEDIKA is taking too long to start",
                          message: "It usually opens in a few seconds. Try again, and if it keeps happening, copy the details for whoever helps you with your Mac. Your records are safe.")
            }
        }
    }

    private static let genericMessage =
        "Something stopped MEDIKA from opening. Your records are safe. Try again, and if it keeps happening, copy the details for whoever helps you with your Mac."

    private func serverEvent(_ event: ServerProcess.Event) {
        switch event {
        case .ready(let info):
            readyTimeout?.invalidate()
            ready = info
            webView.load(URLRequest(url: info.url))
        case .exited(let status):
            bridge.cancelReceive()
            readyTimeout?.invalidate()
            guard !shuttingDown else { return }
            lastProblemLog = server?.log ?? ""
            let wasRunning = ready != nil
            ready = nil
            if wasRunning {
                fail(title: "MEDIKA stopped unexpectedly",
                     message: "Your records are safe. Try again to open MEDIKA where you left off.")
            } else if status == 81 {
                fail(title: "MEDIKA couldn’t access its key",
                     message: "Unlock your login Keychain and allow MEDIKA to use its vault key. Try again when access is available. MEDIKA won’t open your records without encryption.")
            } else if status == 82 {
                fail(title: "MEDIKA needs encryption support",
                     message: "Install MEDIKA again to restore its encryption software. Keep your MEDIKA folder in place so your records stay together.")
            } else if status == 83 {
                fail(title: "MEDIKA couldn’t unlock the vault",
                     message: "Keep the MEDIKA folder intact. Check that you’re using the original Mac account and its login Keychain. If you moved computers, use a MEDIKA backup on a fresh installation.")
            } else {
                fail(title: "MEDIKA couldn’t start", message: Self.genericMessage)
            }
        }
    }

    private func fail(title: String, message: String) {
        pageLoaded = false
        launchView.passesClicksThrough = false
        launchView.isHidden = false
        launchView.alphaValue = 1
        webView.isHidden = true
        launchView.showFailure(title: title, message: message)
    }

    private func restart() {
        if let server, server.isRunning {
            server.stop { [weak self] in self?.start() }
        } else {
            start()
        }
    }

    private func detailsForCopy() -> String {
        let log = server?.log ?? ""
        let body = log.isEmpty ? lastProblemLog : log
        let header = "\(Brand.appName) \(AppEnvironment.version), macOS \(ProcessInfo.processInfo.operatingSystemVersionString)"
        return redact(header + "\n\n" + body, secrets: [shellSecret] + (ready.map { [$0.token] } ?? []))
    }

    /// Quit: stop the server group, then let the app go.
    func shutdown(_ done: @escaping () -> Void) {
        shuttingDown = true
        NSWorkspace.shared.notificationCenter.removeObserver(self)
        bridge.cancelReceive()
        readyTimeout?.invalidate()
        guard let server, server.isRunning else { done(); return }
        server.stop(grace: 6, then: done)
    }

    func killServerNow() { server?.killNow() }

    // MARK: - The page

    private func pageDidLoad() {
        guard !pageLoaded else { return }
        pageLoaded = true
        webView.isHidden = false
        launchView.passesClicksThrough = true
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? 0 : 0.22
            ctx.timingFunction = CAMediaTimingFunction(name: .easeOut)
            launchView.animator().alphaValue = 0
        })
        // Hide it on a timer, not in the animation's completion handler: that handler does not
        // run while the window is hidden (locked screen, other Space).
        let timer = Timer(timeInterval: 0.3, repeats: false) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.pageLoaded else { return }
                self.launchView.isHidden = true
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        window.makeFirstResponder(webView)
        if window.styleMask.contains(.fullScreen) { setFullScreenFlag(true) }
        notifyFilesWaiting()
        runSelfTestIfAsked()
    }

    /// ⌘, ⌘N ⌘K: a cancelable `medika:command` event; if the page doesn't take it, a hash route.
    func sendCommand(_ command: String) {
        guard pageLoaded else { return }
        let fallback = ["settings": "#/settings", "add-record": "#/add", "ask": "#/ask"][command] ?? ""
        let js = """
        const ev = new CustomEvent("medika:command", { detail: { command }, cancelable: true });
        const handled = !window.dispatchEvent(ev);
        if (!handled && fallback) { window.location.hash = fallback; }
        return handled;
        """
        webView.callAsyncJavaScript(js, arguments: ["command": command, "fallback": fallback],
                                    in: nil, in: .page, completionHandler: nil)
    }

    /// Files opened with MEDIKA (Open With, the Dock icon, a folder dropped on the window, a
    /// file dropped outside the page's drop zone) wait here for the page: it hears
    /// `medika:files-waiting` (and lands on Add a record), and takes them with
    /// `takeOpenedFiles` (then imports them for the person it chooses).
    func enqueueOpened(_ urls: [URL]) {
        let paths = urls.filter(\.isFileURL).map(\.path)
        guard !paths.isEmpty else { return }
        openedFiles.append(contentsOf: paths.filter { !openedFiles.contains($0) })
        showWindow()
        if pageLoaded { notifyFilesWaiting() }
    }

    func takeOpenedFiles() -> [String] {
        defer { openedFiles = [] }
        return openedFiles
    }

    /// Tell the page files are waiting. The event is cancelable: if the page doesn't take it
    /// (preventDefault), the shell opens Add a record itself, where the waiting list lives.
    /// ("add-record" is not used for this: it opens the add menu, D57.)
    private func notifyFilesWaiting() {
        guard !openedFiles.isEmpty else { return }
        let js = """
        const ev = new CustomEvent("medika:files-waiting", { cancelable: true });
        if (window.dispatchEvent(ev) && window.location.hash !== "#/add") { window.location.hash = "#/add"; }
        """
        webView.callAsyncJavaScript(js, arguments: [:], in: nil, in: .page, completionHandler: nil)
    }

    private func setFullScreenFlag(_ on: Bool) {
        dragStrip.isHidden = on
        guard pageLoaded else { return }
        let js = on ? "document.documentElement.dataset.fullscreen = 'true'"
                    : "delete document.documentElement.dataset.fullscreen"
        webView.evaluateJavaScript(js)
    }

    func openExternally(_ url: URL) {
        openedExternally.append(url.absoluteString)
        if SelfTest.current == nil { NSWorkspace.shared.open(url) }
    }

    func noteRefused(_ what: String) {
        refused.append(what)
        if AppEnvironment.debug { NSLog("MEDIKA refused: %@", what) }
    }

    // MARK: - Menu actions

    @objc func zoomIn(_ sender: Any?) { setZoom(webView.pageZoom * 1.1) }
    @objc func zoomOut(_ sender: Any?) { setZoom(webView.pageZoom / 1.1) }
    @objc func actualSize(_ sender: Any?) { setZoom(1.0) }
    @objc func reloadPage(_ sender: Any?) { if pageLoaded { webView.reload() } }
    @objc func printPage(_ sender: Any?) {
        guard pageLoaded else { return }
        printer.print(webView: webView, window: window) { _ in }
    }

    private func setZoom(_ z: CGFloat) {
        let clamped = min(max(z, 0.5), 3.0)
        webView.pageZoom = abs(clamped - 1) < 0.02 ? 1.0 : clamped
        UserDefaults.standard.set(Double(webView.pageZoom), forKey: "pageZoom")
    }

    /// The README that came with the installed app; the project's page if it isn't there.
    @objc func openHelp(_ sender: Any?) {
        let appDir = expandTilde(AppEnvironment.env["MEDIKA_APP_SRC"]
            ?? "\(AppEnvironment.home)/Library/Application Support/\(Brand.appName)/app", home: AppEnvironment.home)
        let readme = URL(fileURLWithPath: appDir).appendingPathComponent("README.md")
        if FileManager.default.fileExists(atPath: readme.path) {
            NSWorkspace.shared.open(readme)
        } else if let url = ExternalLinks.check(ExternalLinks.repository + "#readme") {
            openExternally(url)
        } else {
            NSSound.beep()
        }
    }

    /// An open panel as a sheet; in the self-test, the preset choice instead.
    func runPanel(_ panel: NSOpenPanel, done: @escaping @MainActor ([URL]?) -> Void) {
        if let test = SelfTest.current {
            done(test.pick.isEmpty ? nil : test.pick)
            return
        }
        panel.beginSheetModal(for: window) { response in
            done(response == .OK ? panel.urls : nil)
        }
    }

    // MARK: - Debug bridge (MEDIKA_DEBUG=1 with a snapshot folder or the self-test)

    func debugCall(_ type: String, body: [String: Any], reply: @escaping @MainActor (Any?) -> Void) {
        switch type {
        case "debugSnapshot":
            guard let dir = AppEnvironment.env["MEDIKA_SNAPSHOT_DIR"] else { reply(false); return }
            let raw = body["name"] as? String ?? "snapshot"
            let name = String(raw.filter { $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" }.prefix(60))
            writeSnapshot(to: dir, name: name.isEmpty ? nil : name) { reply(true) }
        case "debugCommand":
            sendCommand(body["command"] as? String ?? "")
            reply(true)
        case "debugKey":
            // A real key press through AppKit: the web view sees it first, then the menus.
            let key = body["key"] as? String ?? ""
            let keyCode = UInt16(body["keyCode"] as? Int ?? 0)
            let mods = body["modifiers"] as? [String] ?? ["cmd"]
            var flags: NSEvent.ModifierFlags = []
            if mods.contains("cmd") { flags.insert(.command) }
            if mods.contains("shift") { flags.insert(.shift) }
            if mods.contains("option") { flags.insert(.option) }
            if mods.contains("control") { flags.insert(.control) }
            for type in [NSEvent.EventType.keyDown, .keyUp] {
                if let ev = NSEvent.keyEvent(with: type, location: .zero, modifierFlags: flags,
                                             timestamp: ProcessInfo.processInfo.systemUptime,
                                             windowNumber: window.windowNumber, context: nil,
                                             characters: key, charactersIgnoringModifiers: key,
                                             isARepeat: false, keyCode: keyCode) {
                    NSApp.sendEvent(ev)
                }
            }
            reply(true)
        case "debugMenu":
            // A menu-bar item chosen by title (e.g. "Add a Record…"), as a click on it would.
            let title = body["title"] as? String ?? ""
            func find(_ menu: NSMenu?) -> (NSMenu, Int)? {
                guard let menu else { return nil }
                for (i, item) in menu.items.enumerated() {
                    if item.title == title { return (menu, i) }
                    if let hit = find(item.submenu) { return hit }
                }
                return nil
            }
            if let (menu, index) = find(NSApp.mainMenu) {
                menu.performActionForItem(at: index)
                reply(true)
            } else {
                reply(false)
            }
        case "debugResize":
            let w = body["width"] as? Double ?? Double(window.frame.width)
            let h = body["height"] as? Double ?? Double(window.frame.height)
            var frame = window.frame
            frame.size = NSSize(width: w, height: h)
            window.setFrame(frame, display: true)
            reply(["width": Double(window.frame.width), "height": Double(window.frame.height),
                   "minWidth": Double(window.minSize.width), "minHeight": Double(window.minSize.height)])
        case "debugGestureClick":
            // Debug only: click an element as if the person did. Scripts run through the public
            // evaluateJavaScript count as a user gesture (file choosers need one).
            let selector = body["selector"] as? String ?? ""
            let js = "(() => { const el = document.querySelector(\(String(reflecting: selector))); if (!el) return false; el.click(); return true; })()"
            webView.evaluateJavaScript(js) { result, _ in
                MainActor.assumeIsolated { reply((result as? Bool) == true ? "clicked" : "missing") }
            }
        case "debugNote":
            // Written at once (a page reload would lose the self-test's final report).
            guard let test = SelfTest.current else { reply(false); return }
            let line = (try? JSONSerialization.data(withJSONObject: ["note": body["note"] ?? NSNull()])) ?? Data()
            let url = test.output.appendingPathExtension("notes")
            if let h = try? FileHandle(forWritingTo: url) {
                h.seekToEndOfFile(); h.write(line + Data("\n".utf8)); try? h.close()
            } else {
                try? (line + Data("\n".utf8)).write(to: url)
            }
            reply(true)
        case "debugDrop":
            // The same path a folder dropped on the window takes (MEDIKAWebView.onNativeDrop).
            let paths = body["paths"] as? [String] ?? []
            enqueueOpened(paths.map { URL(fileURLWithPath: $0) })
            reply(true)
        case "debugAppearance":
            switch body["mode"] as? String {
            case "dark": NSApp.appearance = NSAppearance(named: .darkAqua)
            case "light": NSApp.appearance = NSAppearance(named: .aqua)
            default: NSApp.appearance = nil
            }
            reply(true)
        default:
            reply(nil)
        }
    }

    // MARK: - Self-test (debug only)

    private var snapshotCount = 0

    /// The window as the person sees it: page (or launch view) plus the traffic lights.
    func writeSnapshot(to dir: String, name: String? = nil, done: (() -> Void)? = nil) {
        snapshotCount += 1
        let n = snapshotCount
        let file = name.map { "\($0).png" } ?? "snapshot-\(n).png"
        let size = window.frame.size
        func cache(_ view: NSView) -> NSBitmapImageRep? {
            guard let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
            view.cacheDisplay(in: view.bounds, to: rep)
            return rep
        }
        let finish: (NSImage?) -> Void = { [weak self] page in
            guard let self, let content = self.window.contentView else { done?(); return }
            let image = NSImage(size: size)
            image.lockFocus()
            if let page {
                page.draw(in: NSRect(origin: .zero, size: size))
            } else if let rep = cache(content) {
                rep.draw(in: NSRect(origin: .zero, size: size))
            }
            for kind in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] {
                if let button = self.window.standardWindowButton(kind), let rep = cache(button) {
                    rep.draw(in: button.convert(button.bounds, to: nil))
                }
            }
            image.unlockFocus()
            guard let tiff = image.tiffRepresentation, let bmp = NSBitmapImageRep(data: tiff),
                  let png = bmp.representation(using: .png, properties: [:]) else { done?(); return }
            try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent(file))
            done?()
        }
        if pageLoaded && !webView.isHidden {
            webView.takeSnapshot(with: nil) { image, _ in
                MainActor.assumeIsolated { finish(image) }
            }
        } else {
            finish(nil)
        }
    }

    private func runSelfTestIfAsked() {
        guard let test = SelfTest.current, !selfTestRan else { return }
        #if !DEBUG
        guard !sample else { return }
        #endif
        selfTestRan = true
        guard let js = try? String(contentsOf: test.script, encoding: .utf8) else { return }
        webView.callAsyncJavaScript(js, arguments: [:], in: nil, in: .page) { [weak self] result in
            MainActor.assumeIsolated {
                guard let self else { return }
                var report: [String: Any] = [
                    "refused": self.refused,
                    "openedExternally": self.openedExternally,
                    "revealed": self.revealed,
                    "pageURL": self.webView.url.map { redact($0.absoluteString, secrets: []) } ?? "",
                ]
                switch result {
                case .success(let value): report["page"] = value
                case .failure(let error): report["error"] = String(describing: error)
                }
                let data = (try? JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys]))
                    ?? Data("{\"error\":\"unserializable\"}".utf8)
                try? data.write(to: self.sample ? test.output.appendingPathExtension("sample") : test.output)
            }
        }
    }
}

// MARK: - Navigation, windows, downloads

extension AppController: WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 preferences: WKWebpagePreferences,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy, WKWebpagePreferences) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel, preferences); return }
        let mainFrame = action.targetFrame?.isMainFrame ?? true
        switch decideNavigation(url: url, origin: ready?.origin, isMainFrame: mainFrame,
                                shouldDownload: action.shouldPerformDownload) {
        case .allow:
            decisionHandler(.allow, preferences)
        case .download:
            decisionHandler(.download, preferences)
        case .importFile(let file):
            decisionHandler(.cancel, preferences)
            enqueueOpened([file])
        case .openExternally(let link):
            decisionHandler(.cancel, preferences)
            if action.navigationType == .linkActivated || action.targetFrame == nil {
                openExternally(link)
            } else {
                noteRefused(link.absoluteString)
            }
        case .refuse:
            decisionHandler(.cancel, preferences)
            noteRefused(redact(url.absoluteString, secrets: []))
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        let http = response.response as? HTTPURLResponse
        let disposition = http?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased() ?? ""
        if disposition.hasPrefix("attachment") || !response.canShowMIMEType {
            decisionHandler(.download)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let url = webView.url, let origin = ready?.origin, origin.contains(url) else { return }
        pageDidLoad()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loadFailed(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        loadFailed(error)
    }

    private func loadFailed(_ error: Error) {
        let ns = error as NSError
        // Cancelled navigations (ours, or a download taking over) are not failures.
        if ns.domain == NSURLErrorDomain && ns.code == NSURLErrorCancelled { return }
        if ns.domain == "WebKitErrorDomain" && (ns.code == 102 || ns.code == 204) { return }
        guard !pageLoaded, !shuttingDown, ready != nil else { return }
        lastProblemLog = (server?.log ?? "") + "\nThe page did not load: \(ns.domain) \(ns.code)"
        fail(title: "MEDIKA couldn’t open", message: Self.genericMessage)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard ready != nil, !shuttingDown else { return }
        webView.reload()
    }

    /// target=_blank and window.open: never a new window. Allowed outside links open in the
    /// browser; anything else is refused.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            if let ok = ExternalLinks.check(url.absoluteString), action.navigationType == .linkActivated {
                openExternally(ok)
            } else {
                noteRefused("new window: " + redact(url.absoluteString, secrets: []))
            }
        }
        return nil
    }

    // <input type="file"> needs a native panel in WKWebView on the Mac.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor ([URL]?) -> Void) {
        guard !sample else { completionHandler(nil); return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        runPanel(panel) { completionHandler($0) }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    // MARK: WKDownloadDelegate: every download goes through a save panel (the vault export).

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping @MainActor (URL?) -> Void) {
        let name = (suggestedFilename as NSString).lastPathComponent
        if let dir = SelfTest.current?.downloadDir {
            let dest = dir.appendingPathComponent(name.isEmpty ? "download" : name)
            try? FileManager.default.removeItem(at: dest)
            completionHandler(dest)
            return
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = name.isEmpty ? "\(Brand.appName) export" : name
        panel.canCreateDirectories = true
        panel.isExtensionHidden = false
        panel.beginSheetModal(for: window) { response in
            guard response == .OK, let url = panel.url else { completionHandler(nil); return }
            // The panel already asked about replacing; WebKit refuses an existing file.
            try? FileManager.default.removeItem(at: url)
            completionHandler(url)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        let ns = error as NSError
        if ns.domain == NSURLErrorDomain && ns.code == NSURLErrorCancelled { return }
        let alert = NSAlert()
        alert.messageText = "The file couldn’t be saved"
        alert.informativeText = "Please try again, and choose a folder you can write to."
        alert.beginSheetModal(for: window)
    }
}

// MARK: - Window delegate

extension AppController: NSWindowDelegate {
    func windowWillClose(_ notification: Notification) { onClose?() }
    func windowDidEnterFullScreen(_ notification: Notification) { setFullScreenFlag(true) }
    func windowWillExitFullScreen(_ notification: Notification) { setFullScreenFlag(false) }
}
