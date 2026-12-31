// Entry point. One MEDIKA at a time: a second launch brings the first to the front and leaves.
// (Files opened through Finder or the Dock reach the running app through Launch Services.)

import AppKit

let others = NSRunningApplication.runningApplications(withBundleIdentifier: AppEnvironment.bundleIdentifier)
    .filter { $0.processIdentifier != getpid() && !$0.isTerminated }
if let first = others.first {
    first.unhide()
    first.activate()
    exit(0)
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.regular)
    withExtendedLifetime(delegate) { app.run() }
}
