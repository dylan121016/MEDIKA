// window.webkit.messageHandlers.medika: the page's way to reach native features (design §13 L7).
// Every call returns a promise. Calls are accepted only from the main frame of the local server.

import AppKit
import LocalAuthentication
import WebKit

@MainActor
final class Bridge: NSObject, WKScriptMessageHandlerWithReply {
    private weak var controller: AppController?
    private var receiveSheet: ReceiveHealthSheet?
    private var folderSheet: FolderSheet?
    private var visitSheet: SendVisitSheet?
    private var chooser: NSOpenPanel?

    func cancelReceive() {
        receiveSheet?.cancel()
        chooser?.cancel(nil)
        chooser = nil
        folderSheet?.cancel()
        visitSheet?.cancel()
    }

    init(controller: AppController) {
        self.controller = controller
    }

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage,
                               replyHandler: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        guard let controller, let origin = controller.ready?.origin else {
            replyHandler(nil, "MEDIKA isn’t ready yet.")
            return
        }
        let frame = message.frameInfo
        let sec = frame.securityOrigin
        guard frame.isMainFrame, sec.protocol == "http", sec.host == origin.host, sec.port == origin.port else {
            controller.noteRefused("bridge call from another origin")
            replyHandler(nil, "Not allowed.")
            return
        }
        guard let body = message.body as? [String: Any], let type = body["type"] as? String else {
            replyHandler(nil, "A request needs a type.")
            return
        }
        // A tour is independent of the real window. In particular it has no
        // file pickers, device authentication, external handoff or transfer authority.
        if controller.sample && !["closeSample", "clearTransfers", "openExternal", "print", "takeOpenedFiles"].contains(type) {
            replyHandler(nil, "Unavailable in the sample family.")
            return
        }
        switch type {
        case "openSample" where !controller.sample:
            controller.onOpenSample?()
            replyHandler(true, nil)
        case "closeSample" where controller.sample:
            replyHandler(true, nil)
            controller.window.performClose(nil)
        case "clearTransfers":
            cancelReceive()
            replyHandler(nil, nil)
        case "sendVisit":
            guard let ready = controller.ready, visitSheet == nil, controller.window.attachedSheet == nil,
                  let request = VisitSelection(body, ready: ready) else {
                replyHandler(["error": "Choose 1 to 8 saved readings from one unlocked profile."], nil)
                return
            }
            let sheet = SendVisitSheet(selection: request)
            visitSheet = sheet
            sheet.present(on: controller.window) { [weak self] result in
                self?.visitSheet = nil
                replyHandler(result, nil)
            }
        case "reportFolder":
            guard let id = Self.memberId(body), isPlausibleId(id), let ready = controller.ready,
                  chooser == nil, folderSheet == nil, controller.window.attachedSheet == nil else {
                replyHandler(["error": "Choose an unlocked profile and close any other sheets."], nil)
                return
            }
            let panel = NSOpenPanel()
            chooser = panel
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.resolvesAliases = false
            panel.allowsMultipleSelection = false
            panel.prompt = "Check folder"
            panel.message = "Choose a local folder for incoming reports. You’ll select files before MEDIKA reads them."
            controller.runPanel(panel) { [weak self, weak controller] urls in
                guard let self, self.chooser === panel else { replyHandler(nil, nil); return }
                self.chooser = nil
                guard let controller, let url = urls?.first, controller.ready == ready else {
                    replyHandler(nil, nil)
                    return
                }
                guard let folder = try? ReportFolder(url) else {
                    replyHandler(["error": ReportFolder.Problem.unavailable.message], nil)
                    return
                }
                let sheet = FolderSheet(folder: folder, memberId: id, ready: ready)
                self.folderSheet = sheet
                sheet.present(on: controller.window) { [weak self] result in
                    self?.folderSheet = nil
                    replyHandler(result, nil)
                }
            }
        case "receiveHealth":
            guard let id = Self.memberId(body), isPlausibleId(id), let ready = controller.ready,
                  receiveSheet == nil, controller.window.attachedSheet == nil else {
                replyHandler(["error": "Choose an unlocked profile and close any other sheets."], nil)
                return
            }
            let sheet = ReceiveHealthSheet(memberId: id, ready: ready, shellSecret: controller.shellSecret)
            receiveSheet = sheet
            sheet.present(on: controller.window) { [weak self] result in
                self?.receiveSheet = nil
                replyHandler(result, nil)
            }
        case "openFiles":
            openFiles(controller, memberId: Self.memberId(body), reply: replyHandler)
        case "print":
            printPage(controller, origin: origin, url: body["url"] as? String, reply: replyHandler)
        case "authenticate":
            let reason = cleanReason(body["reason"] as? String, fallback: "unlock this profile")
            Task { @MainActor in replyHandler(await Self.authenticate(reason: reason), nil) }
        case "resetPasscode":
            resetPasscode(controller, body: body, reply: replyHandler)
        case "takeOpenedFiles":
            replyHandler(["paths": controller.takeOpenedFiles()], nil)
        case "revealInFinder":
            replyHandler(revealInFinder(body["path"] as? String), nil)
        case "openExternal":
            let raw = body["url"] as? String ?? ""
            if let url = ExternalLinks.check(raw) {
                controller.openExternally(url)
                replyHandler(true, nil)
            } else {
                controller.noteRefused("openExternal: " + redact(raw, secrets: []))
                replyHandler(false, nil)
            }
        case let t where t.hasPrefix("debug") && AppEnvironment.debugBridge:
            controller.debugCall(t, body: body) { replyHandler($0, nil) }
        default:
            replyHandler(nil, "Unknown request.")
        }
    }

    // MARK: - Calls

    /// `member_id` (as the web sends it) or `memberId`.
    private static func memberId(_ body: [String: Any]) -> String? {
        (body["member_id"] as? String) ?? (body["memberId"] as? String)
    }

    /// Native open panel; the shell hands the chosen paths to the importers itself
    /// (POST /api/imports/path, with the member if the page gave one). Resolves
    /// `{paths, imported, refused: [{path, message}]}`, the message in the server's words;
    /// progress reaches the page through the imports event stream.
    private func openFiles(_ controller: AppController, memberId: String?,
                           reply: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        if let memberId, !isPlausibleId(memberId) { reply(nil, "That profile isn’t known."); return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = true
        panel.prompt = "Add"
        panel.message = "Choose the files or folders to add to \(Brand.appName)."
        controller.runPanel(panel) { urls in
            let paths = (urls ?? []).map(\.path)
            guard !paths.isEmpty, let ready = controller.ready else {
                reply(["paths": paths, "imported": 0, "refused": [] as [Any]], nil)
                return
            }
            Task { @MainActor in
                let r = await NonceClient.importPaths(paths, memberId: memberId, origin: ready.origin, token: ready.token)
                reply(["paths": paths, "imported": r.accepted,
                       "refused": r.refused.map { ["path": $0.path, "message": $0.message] }], nil)
            }
        }
    }

    private func printPage(_ controller: AppController, origin: ServerOrigin, url raw: String?,
                           reply: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        guard let raw, !raw.isEmpty else {
            controller.printer.print(webView: controller.webView, window: controller.window) { reply($0, nil) }
            return
        }
        guard let url = origin.resolveSameOrigin(raw) else {
            controller.noteRefused("print: " + redact(raw, secrets: []))
            reply(false, nil)
            return
        }
        controller.printer.print(url: url, dataStore: controller.dataStore, window: controller.window) { reply($0, nil) }
    }

    /// Touch ID, or the Mac password when Touch ID isn't available.
    static func authenticate(reason: String) async -> Bool {
        let context = LAContext()
        context.localizedCancelTitle = "Cancel"
        var error: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else { return false }
        do {
            return try await context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason)
        } catch {
            return false
        }
    }

    /// Forgotten profile passcode: prove it's the Mac's owner, then the shell removes the
    /// passcode itself with a one-time nonce (the launch secret and the nonce never reach the
    /// page). Resolves true when the passcode is gone.
    private func resetPasscode(_ controller: AppController, body: [String: Any],
                               reply: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        guard let memberId = Self.memberId(body), isPlausibleId(memberId),
              let ready = controller.ready else {
            reply(nil, "That profile isn’t known.")
            return
        }
        let reason = cleanReason(body["reason"] as? String, fallback: "remove the passcode on this profile")
        let secret = controller.shellSecret
        Task { @MainActor in
            guard await Self.authenticate(reason: reason) else { reply(false, nil); return }
            let ok = await NonceClient.resetPasscode(origin: ready.origin, token: ready.token,
                                                     shellSecret: secret, memberId: memberId)
            reply(ok, nil)
        }
    }

    private func revealInFinder(_ raw: String?) -> Bool {
        guard let raw, raw.hasPrefix("/"), raw.count < 4096 else { return false }
        let url = URL(fileURLWithPath: raw).standardizedFileURL
        guard FileManager.default.fileExists(atPath: url.path) else { return false }
        controller?.revealed.append(url.path)
        if SelfTest.current == nil { NSWorkspace.shared.activateFileViewerSelecting([url]) }
        return true
    }
}
