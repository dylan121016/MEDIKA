// Process-wide facts: version, debug switches, and the debug-only self-test hooks.

import Foundation

enum AppEnvironment {
    static let env = ProcessInfo.processInfo.environment

    /// `HAVEN_DEBUG=1` turns on the web inspector, Reload and the full context menu.
    static let debug: Bool = env["HAVEN_DEBUG"] == "1"

    /// Reload is in the View menu in debug builds (`build.sh --debug`) or with HAVEN_DEBUG=1.
    static let showReload: Bool = {
        #if DEBUG
        return true
        #else
        return debug
        #endif
    }()

    static let version: String =
        Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0.0.0"

    static let bundleIdentifier: String = Bundle.main.bundleIdentifier ?? "org.haven.mac"

    static let home: String = NSHomeDirectory()
}

/// Debug-only automation, used by macos/tests/selftest.sh. Active only when `HAVEN_DEBUG=1`
/// and `HAVEN_SELFTEST_OUT` are both set. In this mode nothing leaves the app: allowed outside
/// links and Show in Finder are recorded instead of opened, printing writes a PDF, downloads
/// skip the save panel, and open panels answer with `HAVEN_SELFTEST_PICK`.
struct SelfTest {
    let script: URL
    let output: URL
    let printToPDF: URL?
    let downloadDir: URL?
    /// Stands in for the person's choice in every open panel (`:`-separated paths).
    let pick: [URL]

    static let current: SelfTest? = {
        let env = AppEnvironment.env
        guard env["HAVEN_DEBUG"] == "1", let out = env["HAVEN_SELFTEST_OUT"],
              let js = env["HAVEN_SELFTEST_JS"] else { return nil }
        return SelfTest(
            script: URL(fileURLWithPath: js),
            output: URL(fileURLWithPath: out),
            printToPDF: env["HAVEN_PRINT_TO_PDF"].map { URL(fileURLWithPath: $0) },
            downloadDir: env["HAVEN_SELFTEST_DOWNLOADS"].map { URL(fileURLWithPath: $0, isDirectory: true) },
            pick: (env["HAVEN_SELFTEST_PICK"] ?? "").split(separator: ":").map { URL(fileURLWithPath: String($0)) }
        )
    }()
}

extension AppEnvironment {
    /// The debug-only bridge calls (pictures, menu commands, keys, window size, appearance).
    static var debugBridge: Bool {
        debug && (env["HAVEN_SNAPSHOT_DIR"] != nil || SelfTest.current != nil)
    }
}
