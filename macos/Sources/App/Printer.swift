// Printing through the system dialog, which includes Save as PDF. Either the page on screen or
// a same-origin page (the visit brief) loaded offscreen first.

import AppKit
import WebKit

@MainActor
final class Printer: NSObject, WKNavigationDelegate {
    private var completion: ((Bool) -> Void)?
    private var offscreen: (window: NSWindow, view: WKWebView, parent: NSWindow)?
    private var busy = false
    private var target: URL?

    func print(webView: WKWebView, window: NSWindow, done: @escaping (Bool) -> Void) {
        guard !busy else { done(false); return }
        busy = true
        run(webView: webView, parent: window, done: done)
    }

    func print(url: URL, dataStore: WKWebsiteDataStore, window parent: NSWindow, done: @escaping (Bool) -> Void) {
        guard !busy else { done(false); return }
        busy = true
        let config = WKWebViewConfiguration()
        config.websiteDataStore = dataStore // same cookie, so the page's key works
        config.preferences.isFraudulentWebsiteWarningEnabled = false
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        // US Letter at 96 dpi; the print operation paginates to the chosen paper.
        let frame = NSRect(x: 0, y: 0, width: 816, height: 1056)
        let view = WKWebView(frame: frame, configuration: config)
        // WebKit only lays out and prints reliably inside a window; this one is never shown.
        let host = NSWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        host.isReleasedWhenClosed = false
        host.contentView = view
        view.navigationDelegate = self
        offscreen = (host, view, parent)
        completion = done
        target = url
        view.load(URLRequest(url: url))
        // Never leave the page waiting if the brief doesn't load.
        let timer = Timer(timeInterval: 20, repeats: false) { [weak self, weak view] _ in
            MainActor.assumeIsolated {
                guard let self, let view, self.offscreen?.view === view, self.completion != nil else { return }
                self.finishOffscreen(false)
            }
        }
        RunLoop.main.add(timer, forMode: .common)
    }

    // Offscreen page: only the URL we asked for, nothing else.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        let ok = action.targetFrame?.isMainFrame == true && action.request.url == target
        decisionHandler(ok ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let off = offscreen, let done = completion else { return }
        completion = nil
        // A beat for web fonts to settle before the page is measured.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
            MainActor.assumeIsolated {
                self?.run(webView: off.view, parent: off.parent) { ok in
                    self?.offscreen = nil
                    done(ok)
                }
            }
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        finishOffscreen(false)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        finishOffscreen(false)
    }

    private func finishOffscreen(_ ok: Bool) {
        let done = completion
        completion = nil
        offscreen = nil
        busy = false
        done?(ok)
    }

    private func run(webView: WKWebView, parent: NSWindow, done: @escaping (Bool) -> Void) {
        let info = (NSPrintInfo.shared.copy() as? NSPrintInfo) ?? NSPrintInfo()
        info.horizontalPagination = .fit
        info.verticalPagination = .automatic
        info.isHorizontallyCentered = false
        info.isVerticallyCentered = false
        info.topMargin = 36; info.bottomMargin = 36; info.leftMargin = 36; info.rightMargin = 36
        let test = SelfTest.current?.printToPDF
        if let test {
            info.jobDisposition = .save
            info.dictionary()[NSPrintInfo.AttributeKey.jobSavingURL] = test
        }
        let op = webView.printOperation(with: info)
        // Without a frame WebKit's print view can come out blank.
        op.view?.frame = webView.bounds
        op.showsPrintPanel = test == nil
        op.showsProgressPanel = test == nil
        op.jobTitle = webView.title.flatMap { $0.isEmpty ? nil : $0 } ?? Brand.appName
        pendingDone = done
        op.runModal(for: parent, delegate: self,
                    didRun: #selector(printOperationDidRun(_:success:contextInfo:)), contextInfo: nil)
    }

    private var pendingDone: ((Bool) -> Void)?

    /// AppKit may call this on its own thread (a print job without panels runs on one).
    @objc nonisolated private func printOperationDidRun(_ op: NSPrintOperation, success: Bool,
                                                        contextInfo: UnsafeMutableRawPointer?) {
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                self.busy = false
                let done = self.pendingDone
                self.pendingDone = nil
                done?(success)
            }
        }
    }
}
