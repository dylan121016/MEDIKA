// App lifecycle and menus.

import AppKit

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private(set) var controller: AppController!
    private var tour: AppController?
    private var endingTour = false
    private var front: AppController { if let tour, tour.window.isKeyWindow { return tour }; return controller }
    private var pendingOpen: [URL] = []
    private var signalSources: [DispatchSourceSignal] = []

    func applicationWillFinishLaunching(_ notification: Notification) {
        controller = AppController()
        controller.onOpenSample = { [weak self] in self?.showSample(nil) }
        controller.onClose = { [weak self] in self?.tour?.window.close() }
        NSApp.mainMenu = buildMenu()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        // kill, logout scripts and the like: quit properly so the server goes too.
        for sig in [SIGTERM, SIGINT, SIGHUP] {
            signal(sig, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            // Not NSApp.terminate directly: inside a main-queue block, the main queue can't
            // drain while AppKit waits for the server to stop (.terminateLater), and quit hangs.
            source.setEventHandler {
                NSApp.perform(#selector(NSApplication.terminate(_:)), with: nil, afterDelay: 0)
            }
            source.resume()
            signalSources.append(source)
        }
        // Debug only: SIGUSR1 writes a picture of the window (tests; screencapture may lack
        // Screen Recording permission).
        if AppEnvironment.debug, let dir = AppEnvironment.env["MEDIKA_SNAPSHOT_DIR"] {
            signal(SIGUSR1, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
            source.setEventHandler { [weak self] in self?.controller.writeSnapshot(to: dir) }
            source.resume()
            signalSources.append(source)
        }
        controller.showWindow()
        controller.start()
        if !pendingOpen.isEmpty { controller.enqueueOpened(pendingOpen); pendingOpen = [] }
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        if let controller { controller.enqueueOpened(urls) } else { pendingOpen += urls }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        controller.showWindow()
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        let group = DispatchGroup()
        for host in [controller, tour].compactMap({ $0 }) {
            group.enter()
            host.shutdown { group.leave() }
        }
        group.notify(queue: .main) { NSApp.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        tour?.killServerNow()
        controller.killServerNow()
    }

    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }

    // MARK: - Menu actions routed to the page

    @objc func showSample(_ sender: Any?) {
        guard !endingTour else { return }
        if let tour { tour.showWindow(); return }
        let host = AppController(sample: true)
        tour = host
        host.onClose = { [weak self, weak host] in
            guard let self, let host, !self.endingTour else { return }
            self.endingTour = true
            host.shutdown {
                self.tour = nil
                self.endingTour = false
            }
        }
        host.showWindow()
        host.start()
    }

    @objc func showSettings(_ sender: Any?) { front.sendCommand("settings") }
    @objc func addRecord(_ sender: Any?) { front.sendCommand("add-record") }
    @objc func focusAsk(_ sender: Any?) { front.sendCommand("ask") }
    @objc func lockProtected(_ sender: Any?) { controller.sendCommand("lock-profiles") }
    @objc func zoomIn(_ sender: Any?) { front.zoomIn(sender) }
    @objc func zoomOut(_ sender: Any?) { front.zoomOut(sender) }
    @objc func actualSize(_ sender: Any?) { front.actualSize(sender) }
    @objc func reloadPage(_ sender: Any?) { front.reloadPage(sender) }
    @objc func printPage(_ sender: Any?) { front.printPage(sender) }
    @objc func openHelp(_ sender: Any?) { front.openHelp(sender) }

    @objc func showAbout(_ sender: Any?) {
        let credits = NSAttributedString(
            string: "\(Brand.tagline)\nPrivate. On this Mac. Free and open source.",
            attributes: [.font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.secondaryLabelColor])
        NSApp.orderFrontStandardAboutPanel(options: [.credits: credits])
        NSApp.activate()
    }

    // MARK: - Menu

    private func buildMenu() -> NSMenu {
        let name = Brand.appName
        let main = NSMenu()

        func item(_ title: String, _ action: Selector?, _ key: String = "",
                  _ mods: NSEvent.ModifierFlags = .command, target: AnyObject? = nil) -> NSMenuItem {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
            i.keyEquivalentModifierMask = mods
            i.target = target
            return i
        }
        func submenu(_ title: String, _ items: [NSMenuItem]) -> NSMenu {
            let menu = NSMenu(title: title)
            items.forEach(menu.addItem)
            let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            holder.submenu = menu
            main.addItem(holder)
            return menu
        }

        let services = NSMenu(title: "Services")
        let servicesItem = NSMenuItem(title: "Services", action: nil, keyEquivalent: "")
        servicesItem.submenu = services
        NSApp.servicesMenu = services

        _ = submenu(name, [
            item("About \(name)", #selector(showAbout(_:)), target: self),
            .separator(),
            item("Settings…", #selector(showSettings(_:)), ",", target: self),
            item("Explore Sample Family", #selector(showSample(_:)), target: self),
            .separator(),
            servicesItem,
            .separator(),
            item("Hide \(name)", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            item("Show All", #selector(NSApplication.unhideAllApplications(_:))),
            .separator(),
            item("Quit \(name)", #selector(NSApplication.terminate(_:)), "q"),
        ])

        _ = submenu("File", [
            item("Add a Record…", #selector(addRecord(_:)), "n", target: self),
            item("Ask \(name)", #selector(focusAsk(_:)), "k", target: self),
            .separator(),
            item("Lock Protected Profiles", #selector(lockProtected(_:)), "l", target: self),
            item("Print…", #selector(printPage(_:)), "p", target: self),
            .separator(),
            item("Close Window", #selector(NSWindow.performClose(_:)), "w"),
        ])

        _ = submenu("Edit", [
            item("Undo", Selector(("undo:")), "z"),
            item("Redo", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Paste and Match Style", #selector(NSTextView.pasteAsPlainText(_:)), "v", [.command, .option, .shift]),
            item("Delete", #selector(NSText.delete(_:))),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
        ])

        let zoomInAlt = item("Zoom In", #selector(zoomIn(_:)), "=", target: self)
        zoomInAlt.isHidden = true
        zoomInAlt.allowsKeyEquivalentWhenHidden = true
        var viewItems: [NSMenuItem] = [
            item("Actual Size", #selector(actualSize(_:)), "0", target: self),
            item("Zoom In", #selector(zoomIn(_:)), "+", target: self),
            zoomInAlt,
            item("Zoom Out", #selector(zoomOut(_:)), "-", target: self),
        ]
        if AppEnvironment.showReload {
            viewItems += [.separator(), item("Reload Page", #selector(reloadPage(_:)), "r", target: self)]
        }
        viewItems += [.separator(), item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control])]
        _ = submenu("View", viewItems)

        let windowMenu = submenu("Window", [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:))),
            .separator(),
            item("Bring All to Front", #selector(NSApplication.arrangeInFront(_:))),
        ])
        NSApp.windowsMenu = windowMenu

        let helpMenu = submenu("Help", [
            item("\(name) Help", #selector(openHelp(_:)), "?", target: self),
        ])
        NSApp.helpMenu = helpMenu
        return main
    }
}
