// How the shell finds and starts the local server. Pure: the file system is passed in.

import Foundation

/// The command to run and where. `argv[0]` is an absolute path.
public struct LaunchSpec: Equatable, Sendable {
    public var argv: [String]
    public var workingDirectory: String
    /// Shown in the error view ("MEDIKA's files are in ..."). Never contains a secret.
    public var summary: String
}

public enum LaunchProblem: Error, Equatable, Sendable {
    /// The launcher the installer writes is missing or not executable.
    case launcherMissing(String)
}

/// `medika.conf` in the bundle's Resources: `key=value` lines, `#` comments.
/// Key: `launcher` (the installer's script that sets MEDIKA_HOME and runs the installed
/// environment). `server` is accepted as an older spelling.
public func parseConf(_ text: String) -> [String: String] {
    var out: [String: String] = [:]
    for line in text.split(whereSeparator: \.isNewline) {
        let s = line.trimmingCharacters(in: .whitespaces)
        guard !s.isEmpty, !s.hasPrefix("#"), let eq = s.firstIndex(of: "=") else { continue }
        let key = s[..<eq].trimmingCharacters(in: .whitespaces)
        let value = s[s.index(after: eq)...].trimmingCharacters(in: .whitespaces)
        if !key.isEmpty, !value.isEmpty { out[key] = value }
    }
    return out
}

public func expandTilde(_ path: String, home: String) -> String {
    if path == "~" { return home }
    if path.hasPrefix("~/") { return home + path.dropFirst(1) }
    return path
}

/// Where the installer puts its launcher when medika.conf names none.
public func defaultLauncher(home: String) -> String {
    "\(home)/Library/Application Support/\(Brand.appName)/bin/medika"
}

/// Order (design D56): `MEDIKA_DEV_SERVER_CMD` (run by /bin/sh -c), then `launcher` in
/// medika.conf, then the default launcher. The launcher runs as
/// `<launcher> serve --parent-pid <app pid>`: no uv, no network, no dev dependencies.
public func resolveLaunch(
    env: [String: String],
    conf: [String: String],
    home: String,
    isExecutable: (String) -> Bool,
    parentPid: Int32,
    sample: Bool = false
) -> Result<LaunchSpec, LaunchProblem> {
    // A sample window may never reuse a development command that could open the real home.
    if !sample, let cmd = env["MEDIKA_DEV_SERVER_CMD"], !cmd.trimmingCharacters(in: .whitespaces).isEmpty {
        return .success(LaunchSpec(argv: ["/bin/sh", "-c", cmd], workingDirectory: home,
                                   summary: "development command"))
    }
    let configured = (conf["launcher"] ?? conf["server"]).map { expandTilde($0, home: home) }
    let launcher = configured ?? defaultLauncher(home: home)
    guard launcher.hasPrefix("/"), isExecutable(launcher) else { return .failure(.launcherMissing(launcher)) }
    return .success(LaunchSpec(argv: [launcher, sample ? "demo" : "serve", "--parent-pid", String(parentPid)],
                               workingDirectory: home, summary: launcher))
}

/// The environment for the server: the app's own, plus a PATH that reaches Homebrew and uv
/// (Finder launches get only /usr/bin:/bin:/usr/sbin:/sbin), plus the launch secret.
public func serverEnvironment(base: [String: String], home: String, shellSecret: String,
                              docRead: String? = nil) -> [String: String] {
    var env = base
    // The bundled page-structure reader, unless the environment already names one (dev).
    if let docRead, env["MEDIKA_DOCREAD"] == nil { env["MEDIKA_DOCREAD"] = docRead }
    var path = (env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin").split(separator: ":").map(String.init)
    for extra in ["/opt/homebrew/bin", "/usr/local/bin", "\(home)/.local/bin"] where !path.contains(extra) {
        path.append(extra)
    }
    env["PATH"] = path.joined(separator: ":")
    env["PYTHONUNBUFFERED"] = "1"
    env["NO_COLOR"] = "1"
    env["UV_NO_PROGRESS"] = "1"
    env["MEDIKA_SHELL_SECRET"] = shellSecret
    // Never hand these to the server: they only steer the shell.
    for key in ["MEDIKA_DEV_SERVER_CMD", "MEDIKA_SELFTEST_JS", "MEDIKA_SELFTEST_OUT", "MEDIKA_PRINT_TO_PDF",
                "MEDIKA_SELFTEST_DOWNLOADS", "MEDIKA_SNAPSHOT_DIR"] {
        env.removeValue(forKey: key)
    }
    return env
}

/// The process-group watchdog. Runs as `/bin/sh -c WATCHDOG medika-watchdog DIR CMD...` with
/// the app's lifeline pipe on stdin. It starts the server in the background, then:
///  - the app quits or crashes (even SIGKILL): the lifeline hits EOF, so the whole process
///    group gets SIGTERM, then SIGKILL after a grace period;
///  - the server exits by itself: the watchdog cleans up and exits with its status.
/// The server gets /dev/null on stdin, so it never holds the lifeline.
public let watchdogScript = #"""
cd "$1" 2>/dev/null || { echo "MEDIKA could not open the folder $1" >&2; exit 126; }
shift
exec 3<&0
"$@" </dev/null 3<&- &
srv=$!
(
  trap '' TERM
  cat <&3 >/dev/null
  kill -TERM 0 2>/dev/null
  sleep 8
  kill -KILL 0 2>/dev/null
) &
watch=$!
exec 3<&-
trap ':' TERM INT HUP
status=0
while :; do
  wait "$srv"
  status=$?
  kill -0 "$srv" 2>/dev/null || break
done
pkill -KILL -P "$watch" 2>/dev/null
kill -KILL "$watch" 2>/dev/null
exit "$status"
"""#
