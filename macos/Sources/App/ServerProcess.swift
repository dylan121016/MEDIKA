// Starts `medika serve` as a child in its own process group, reads its MEDIKA_READY line, keeps
// a short redacted log for the error view, and stops the whole group on quit.

import AppKit
import Darwin

@MainActor
final class ServerProcess {
    enum Event {
        case ready(ReadyInfo)
        case exited(status: Int32)
    }

    private(set) var pid: pid_t = 0
    private var lifelineWrite: Int32 = -1
    private var exitSource: DispatchSourceProcess?
    private var readers: [FileHandle] = []
    private var stdoutBuffer = Data()
    private var stderrBuffer = Data()
    private var logLines: [String] = []
    private var secrets: [String]
    private var sawReady = false
    private var onEvent: (Event) -> Void
    private var stopWaiters: [() -> Void] = []

    var isRunning: Bool { pid > 0 }

    init(secrets: [String], onEvent: @escaping (Event) -> Void) {
        self.secrets = secrets
        self.onEvent = onEvent
    }

    /// The last lines the server wrote, with the token and launch secret hidden.
    var log: String { logLines.joined(separator: "\n") }

    func start(spec: LaunchSpec, environment: [String: String]) throws {
        precondition(pid == 0, "server already running")
        var lifeline: [Int32] = [-1, -1]
        var out: [Int32] = [-1, -1]
        var err: [Int32] = [-1, -1]
        guard pipe(&lifeline) == 0, pipe(&out) == 0, pipe(&err) == 0 else {
            throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        }
        // Our ends must never leak into the child (the lifeline's write end above all).
        for fd in [lifeline[1], out[0], err[0]] { _ = fcntl(fd, F_SETFD, FD_CLOEXEC) }

        var actions: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&actions)
        defer { posix_spawn_file_actions_destroy(&actions) }
        posix_spawn_file_actions_adddup2(&actions, lifeline[0], 0)
        posix_spawn_file_actions_adddup2(&actions, out[1], 1)
        posix_spawn_file_actions_adddup2(&actions, err[1], 2)

        var attr: posix_spawnattr_t?
        posix_spawnattr_init(&attr)
        defer { posix_spawnattr_destroy(&attr) }
        // Own process group (so one signal reaches uv, Python and anything they start),
        // close every other descriptor, and default signal handling in the child.
        posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_CLOEXEC_DEFAULT
                                              | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK))
        posix_spawnattr_setpgroup(&attr, 0)
        var all = sigset_t(); sigfillset(&all)
        var none = sigset_t(); sigemptyset(&none)
        posix_spawnattr_setsigdefault(&attr, &all)
        posix_spawnattr_setsigmask(&attr, &none)

        let argv = ["/bin/sh", "-c", watchdogScript, "medika-watchdog", spec.workingDirectory] + spec.argv
        let envp = environment.map { "\($0.key)=\($0.value)" }
        var child: pid_t = 0
        let rc = withCStrings(argv) { cargv in
            withCStrings(envp) { cenv in
                posix_spawn(&child, "/bin/sh", &actions, &attr, cargv, cenv)
            }
        }
        close(lifeline[0]); close(out[1]); close(err[1])
        guard rc == 0 else {
            close(lifeline[1]); close(out[0]); close(err[0])
            throw POSIXError(POSIXErrorCode(rawValue: rc) ?? .EIO)
        }
        pid = child
        lifelineWrite = lifeline[1]
        sawReady = false
        logLines = []
        stdoutBuffer = Data(); stderrBuffer = Data()
        appendLog("Starting \(Brand.appName) (\(spec.summary))")

        readers = [watch(fd: out[0], isStdout: true), watch(fd: err[0], isStdout: false)]

        // Delivered through the run loop rather than the main dispatch queue, so it still
        // arrives while AppKit waits for us during quit (which may itself run inside a
        // main-queue block, where the main queue cannot drain).
        let source = DispatchSource.makeProcessSource(identifier: child, eventMask: .exit,
                                                      queue: DispatchQueue(label: "medika.server.exit"))
        let onExit: @Sendable () -> Void = { [weak self] in
            onMainRunLoop { self?.reap() }
        }
        source.setEventHandler(handler: onExit)
        exitSource = source
        source.resume()
    }

    /// SIGTERM to the group and closing the lifeline; SIGKILL after `grace` seconds.
    func stop(grace: TimeInterval = 6, then done: @escaping () -> Void) {
        guard pid > 0 else { done(); return }
        stopWaiters.append(done)
        let group = pid
        if lifelineWrite >= 0 { close(lifelineWrite); lifelineWrite = -1 }
        killpg(group, SIGTERM)
        let timer = Timer(timeInterval: grace, repeats: false) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.pid == group else { return }
                killpg(group, SIGKILL)
            }
        }
        RunLoop.main.add(timer, forMode: .common)
    }

    /// Last resort at exit: nothing may outlive the app.
    func killNow() {
        guard pid > 0 else { return }
        if lifelineWrite >= 0 { close(lifelineWrite); lifelineWrite = -1 }
        killpg(pid, SIGKILL)
    }

    // MARK: - private

    private func reap() {
        guard pid > 0 else { return }
        var status: Int32 = 0
        let r = waitpid(pid, &status, WNOHANG)
        if r == 0 { return } // not yet
        let group = pid
        pid = 0
        exitSource?.cancel(); exitSource = nil
        if lifelineWrite >= 0 { close(lifelineWrite); lifelineWrite = -1 }
        // Anything left in the group (a stray grandchild) goes too.
        killpg(group, SIGKILL)
        let code: Int32 = (status & 0x7f) == 0 ? (status >> 8) & 0xff : 128 + (status & 0x7f)
        appendLog("The server stopped (status \(code)).")
        let waiters = stopWaiters
        stopWaiters = []
        onEvent(.exited(status: code))
        waiters.forEach { $0() }
    }

    private func watch(fd: Int32, isStdout: Bool) -> FileHandle {
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        handle.readabilityHandler = { [weak self] h in
            let data = h.availableData
            // EOF: stop watching here, on this queue, or the handler fires in a tight loop.
            if data.isEmpty { h.readabilityHandler = nil; return }
            DispatchQueue.main.async {
                MainActor.assumeIsolated { self?.consume(data, isStdout: isStdout) }
            }
        }
        return handle
    }

    private func consume(_ data: Data, isStdout: Bool) {
        if isStdout { stdoutBuffer.append(data) } else { stderrBuffer.append(data) }
        while true {
            let buffer = isStdout ? stdoutBuffer : stderrBuffer
            guard let nl = buffer.firstIndex(of: 0x0A) else { break }
            let lineData = buffer[buffer.startIndex..<nl]
            let rest = Data(buffer[buffer.index(after: nl)...])
            if isStdout { stdoutBuffer = rest } else { stderrBuffer = rest }
            let line = String(decoding: lineData, as: UTF8.self)
            if isStdout, !sawReady, let info = parseReadyLine(line) {
                sawReady = true
                secrets.append(info.token)
                appendLog("Ready on \(info.origin.baseURL.absoluteString)")
                onEvent(.ready(info))
            } else {
                appendLog(line)
            }
        }
        // A runaway line without a newline: keep memory bounded.
        if stdoutBuffer.count > 65536 { stdoutBuffer.removeAll() }
        if stderrBuffer.count > 65536 { stderrBuffer.removeAll() }
    }

    private func appendLog(_ line: String) {
        logLines.append(redact(line, secrets: secrets))
        if logLines.count > 300 { logLines.removeFirst(logLines.count - 300) }
    }
}

/// Run on the main thread from any thread, in every run-loop mode (including the modal one
/// AppKit uses while the app is quitting).
private func onMainRunLoop(_ block: @escaping @MainActor () -> Void) {
    let run: @Sendable () -> Void = { MainActor.assumeIsolated { block() } }
    CFRunLoopPerformBlock(CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue, run)
    CFRunLoopWakeUp(CFRunLoopGetMain())
}

private func withCStrings<R>(_ strings: [String], _ body: ([UnsafeMutablePointer<CChar>?]) -> R) -> R {
    var cstrings: [UnsafeMutablePointer<CChar>?] = strings.map { strdup($0) }
    cstrings.append(nil)
    defer { cstrings.forEach { free($0) } }
    return body(cstrings)
}
