// Unit tests for the shell's pure rules (Sources/Core). Compiled with Core by run-tests.sh.
// The nonce test talks to macos/tests/stub_server.py when STUB_ORIGIN/STUB_TOKEN are set.

import Foundation

nonisolated(unsafe) var failures = 0
nonisolated(unsafe) var count = 0

func check(_ ok: Bool, _ name: String, line: Int = #line) {
    count += 1
    if ok { print("ok    \(name)") } else { failures += 1; print("FAIL  \(name) (line \(line))") }
}

let origin = ServerOrigin(host: "127.0.0.1", port: 51234)

// A folder selection grants no access to nested, linked or replaced files.
do {
    let fm = FileManager.default
    let tmp = fm.temporaryDirectory.appendingPathComponent("medika-folder-\(UUID().uuidString)")
    let chosen = tmp.appendingPathComponent("Inbox")
    try fm.createDirectory(at: chosen, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: tmp) }
    let local = chosen.appendingPathComponent("report.CSV")
    let outside = tmp.appendingPathComponent("private.csv")
    let hidden = chosen.appendingPathComponent(".ignore.csv")
    let bytes = Data("Test,Result\nFerritin,24".utf8)
    try bytes.write(to: outside)
    try bytes.write(to: hidden)
    try bytes.write(to: chosen.appendingPathComponent("ignore.plist"))
    try fm.createDirectory(at: chosen.appendingPathComponent("subfolder.pdf"), withIntermediateDirectories: false)
    try fm.createSymbolicLink(at: chosen.appendingPathComponent("soft.csv"), withDestinationURL: outside)
    try fm.linkItem(at: outside, to: chosen.appendingPathComponent("hard.csv"))
    let folder = try ReportFolder(chosen)
    check(try folder.entries().isEmpty, "inbox: skips hidden, unsupported, nested and linked files")
    try bytes.write(to: local)
    let listed = try folder.entries()
    check(listed.map(\.name) == ["report.CSV"], "inbox: finds newly arrived file")
    if let item = listed.first {
        check(try folder.read(item) == bytes, "inbox: selected bytes are preserved")
        try Data("different".utf8).write(to: local)
        check((try? folder.read(item)) == nil, "inbox: a changed file needs another selection")
        try fm.removeItem(at: local)
        try fm.createSymbolicLink(at: local, withDestinationURL: outside)
        check((try? folder.read(item)) == nil, "inbox: a replacement symlink isn't opened")
    }
    for name in ["../escape.pdf", "x\r\n.txt", "bad\".pdf", "a\u{202e}x.txt", "b\\c.json", ".DS_Store.pdf"] {
        check(!ReportFolder.supported(name), "inbox: refuses unsafe display and multipart names")
    }
    try fm.moveItem(at: chosen, to: tmp.appendingPathComponent("Old"))
    try fm.createDirectory(at: chosen, withIntermediateDirectories: false)
    check((try? folder.entries()) == nil, "inbox: refuses replaced directory")
    let req = NonceClient.reportRequest(origin: origin, token: "tok", memberId: "ID", filename: "a.csv", file: bytes)
    check(req?.url?.path == "/api/imports" && req?.httpBody?.range(of: bytes) != nil, "inbox: uploads bytes on loopback")
    check(NonceClient.reportRequest(origin: origin, token: "tok", memberId: "../", filename: "a.csv", file: bytes) == nil,
          "inbox: refuses unsafe profile")
} catch {
    check(false, "inbox fixture \(error)")
}

// MEDIKA_READY parsing
let ready = parseReadyLine("MEDIKA_READY http://127.0.0.1:51234/?token=abcDEF123_-")
check(ready?.origin == origin && ready?.token == "abcDEF123_-", "ready line parsed")
check(parseReadyLine("MEDIKA_READY http://0.0.0.0:51234/?token=x") == nil, "ready line: non-loopback host refused")
check(parseReadyLine("MEDIKA_READY http://localhost:51234/?token=x") == nil, "ready line: hostname refused")
check(parseReadyLine("MEDIKA_READY https://127.0.0.1:51234/?token=x") == nil, "ready line: https refused")
check(parseReadyLine("MEDIKA_READY http://127.0.0.1:51234/") == nil, "ready line: no token refused")
check(parseReadyLine("INFO: MEDIKA_READY http://127.0.0.1:1/?token=x") == nil, "ready line: must start the line")

// Origin
check(origin.contains(URL(string: "http://127.0.0.1:51234/records?x=1")!), "origin: same origin")
check(!origin.contains(URL(string: "http://127.0.0.1:51235/")!), "origin: other port")
check(!origin.contains(URL(string: "http://localhost:51234/")!), "origin: other host")
check(!origin.contains(URL(string: "http://user:pw@127.0.0.1:51234/")!), "origin: credentials")
check(origin.resolveSameOrigin("/api/visits/1/brief.html")?.absoluteString == "http://127.0.0.1:51234/api/visits/1/brief.html",
      "resolve: relative path")
check(origin.resolveSameOrigin("//example.com/x") == nil, "resolve: protocol-relative refused")
check(origin.resolveSameOrigin("https://example.com/") == nil, "resolve: other origin refused")

// Navigation
func nav(_ s: String, main: Bool = true, dl: Bool = false) -> NavigationDecision {
    decideNavigation(url: URL(string: s)!, origin: origin, isMainFrame: main, shouldDownload: dl)
}
check(nav("http://127.0.0.1:51234/?token=t") == .allow, "nav: server allowed")
check(nav("http://127.0.0.1:51234/export", dl: true) == .download, "nav: server download")
check(nav("https://example.com/") == .refuse, "nav: outside https refused")
check(nav("https://www.apache.org/licenses/LICENSE-2.0") == .openExternally(URL(string: "https://www.apache.org/licenses/LICENSE-2.0")!),
      "nav: allow-listed link opens outside")
check(nav("http://127.0.0.1:9/") == .refuse, "nav: other port refused")
check(nav("data:text/html,hi") == .refuse, "nav: data refused")
check(nav("javascript:alert(1)") == .refuse, "nav: javascript refused")
check(nav("about:blank") == .refuse, "nav: about:blank refused in main frame")
check(nav("about:blank", main: false) == .allow, "nav: about:blank allowed in a frame")
check(nav("blob:http://127.0.0.1:51234/abc", dl: true) == .download, "nav: own blob download")
check(nav("blob:http://evil.example/abc", dl: true) == .refuse, "nav: foreign blob refused")
check(nav("file:///Users/x/lab.pdf") == .importFile(URL(string: "file:///Users/x/lab.pdf")!), "nav: dropped file becomes import")
check(nav("file:///etc/passwd", main: false) == .refuse, "nav: file in frame refused")
check(decideNavigation(url: URL(string: "http://127.0.0.1:51234/")!, origin: nil, isMainFrame: true, shouldDownload: false) == .refuse,
      "nav: nothing allowed before the server is ready")

// External links
check(ExternalLinks.check("https://openfontlicense.org/") != nil, "links: trailing slash ok")
check(ExternalLinks.check("https://openfontlicense.org#faq") != nil, "links: fragment ok")
check(ExternalLinks.check("HTTPS://OPENFONTLICENSE.ORG") != nil, "links: case-insensitive scheme and host")
check(ExternalLinks.check("https://openfontlicense.org/../evil") == nil, "links: extra path refused")
check(ExternalLinks.check("https://openfontlicense.org.evil.example") == nil, "links: look-alike refused")
check(ExternalLinks.check("https://user@openfontlicense.org") == nil, "links: credentials refused")
check(ExternalLinks.check("https://www.nhs.uk/symptoms/fever-in-children/") != nil, "links: fever reference")
check(ExternalLinks.check("https://www.nhs.uk/pregnancy/common-symptoms/vomiting-and-morning-sickness/") != nil, "links: pregnancy nausea reference")
check(ExternalLinks.check("https://www.cdc.gov/hearher/maternal-warning-signs/index.html") != nil, "links: maternal warning signs")
check(ExternalLinks.check("https://www.cdc.gov/hearher/maternal-warning-signs/index.html?name=1") == nil, "links: no query on CDC guide")
check(ExternalLinks.check("https://www.cdc.gov/") == nil, "links: CDC landing page outside scope")
check(ExternalLinks.check("https://www.niddk.nih.gov/health-information/kidney-disease/keeping-kidneys-safe") != nil, "links: NSAIDs and kidneys source")
check(ExternalLinks.check("https://www.niddk.nih.gov/health-information/kidney-disease/other") == nil, "links: only selected NIDDK guide")
check(ExternalLinks.check("https://sps.nhs.uk/articles/advising-on-missed-or-delayed-doses-of-medicines/") != nil, "links: missed doses source")
check(ExternalLinks.check("https://sps.nhs.uk/articles/other/") == nil, "links: only the selected missed-dose guide")
check(ExternalLinks.check("https://www.nhs.uk/conditions/oedema/") != nil, "links: leg swelling reference")
check(ExternalLinks.check("https://www.nhs.uk/conditions/oedema/?x=1") == nil, "links: unexpected query refused")
check(ExternalLinks.check("https://www.nhs.uk/elsewhere/") == nil, "links: only the exact NHS guide")
check(ExternalLinks.check("https://medlineplus.gov/cholesterol.html") != nil, "links: MedlinePlus page")
check(ExternalLinks.check("https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=abc-123") != nil, "links: DailyMed label with query")
check(ExternalLinks.check("http://medlineplus.gov/x.html") == nil, "links: MedlinePlus over http refused")
check(ExternalLinks.check("https://evil.medlineplus.gov/x") == nil, "links: subdomain refused")
check(ExternalLinks.check("https://medlineplus.gov.evil.example/x") == nil, "links: look-alike host refused")
check(ExternalLinks.check("https://medlineplus.gov:8443/x") == nil, "links: explicit port refused")
check(ExternalLinks.check("https://user@dailymed.nlm.nih.gov/") == nil, "links: credentials on allowed host refused")
check(ExternalLinks.check("https://nlm.nih.gov/") == nil, "links: parent domain refused")

// Redaction
let line = "GET /?token=s3cr3tTOKENvalue&x=1 secret=launch-secret-1234"
let red = redact(line, secrets: ["launch-secret-1234"])
check(!red.contains("s3cr3tTOKENvalue") && !red.contains("launch-secret-1234") && red.contains("x=1"), "redact: token and secret hidden")

// Inputs
check(isPlausibleId("01JEXAMPLE0000000000000000"), "id: ULID ok")
check(!isPlausibleId("../etc"), "id: path refused")
check(!isPlausibleId(""), "id: empty refused")
check(!isPlausibleId("é"), "id: non-ascii refused")
check(cleanReason("  reset\nMom's passcode ", fallback: "x") == "reset Mom's passcode", "reason: one line")
check(cleanReason(nil, fallback: "fallback") == "fallback", "reason: fallback")
check(cleanReason(String(repeating: "a", count: 500), fallback: "").count == 161, "reason: capped")

// Config and launch
let conf = parseConf("# c\nlauncher = /Apps/MEDIKA/bin/medika\nbad line\n=nokey\n")
check(conf == ["launcher": "/Apps/MEDIKA/bin/medika"], "conf parsed")
let exes: Set<String> = ["/Apps/MEDIKA/bin/medika", "/home/Library/Application Support/MEDIKA/bin/medika"]
func launch(_ env: [String: String], _ conf: [String: String], _ exe: Set<String> = exes) -> Result<LaunchSpec, LaunchProblem> {
    resolveLaunch(env: env, conf: conf, home: "/home", isExecutable: { exe.contains($0) }, parentPid: 4242)
}
check(launch([:], conf).map(\.argv) == .success(["/Apps/MEDIKA/bin/medika", "serve", "--parent-pid", "4242"]),
      "launch: launcher from medika.conf")
check(launch([:], ["server": "/Apps/MEDIKA/bin/medika"]).map(\.argv).map { $0[0] } == .success("/Apps/MEDIKA/bin/medika"),
      "launch: server= accepted as launcher")
check(launch([:], [:]).map(\.argv).map { $0[0] } == .success("/home/Library/Application Support/MEDIKA/bin/medika"),
      "launch: default launcher")
check(launch([:], [:], []) == .failure(.launcherMissing("/home/Library/Application Support/MEDIKA/bin/medika")),
      "launch: missing launcher")
check(launch([:], ["launcher": "relative/medika"], ["relative/medika"]) == .failure(.launcherMissing("relative/medika")),
      "launch: relative launcher refused")
check(launch(["MEDIKA_DEV_SERVER_CMD": "make serve"], conf).map(\.argv) == .success(["/bin/sh", "-c", "make serve"]),
      "launch: dev command first")
check(resolveLaunch(env: ["MEDIKA_DEV_SERVER_CMD": "make serve"], conf: conf, home: "/home",
                    isExecutable: { exes.contains($0) }, parentPid: 4242, sample: true).map(\.argv) ==
      .success(["/Apps/MEDIKA/bin/medika", "demo", "--parent-pid", "4242"]),
      "launch: sample always uses the isolated launcher without installed models")
check((try? launch([:], conf).get().argv.contains { $0.hasSuffix("/uv") || $0 == "uv" }) == false, "launch: no uv anywhere")

// Drops
let isDir: (URL) -> Bool = { $0.path.hasSuffix("/CD") }
check(dropNeedsNativeHandling([URL(fileURLWithPath: "/x/a.pdf"), URL(fileURLWithPath: "/x/CD")], isDirectory: isDir),
      "drop: any folder means native")
check(!dropNeedsNativeHandling([URL(fileURLWithPath: "/x/a.pdf")], isDirectory: isDir), "drop: files go to the page")

let env = serverEnvironment(base: ["PATH": "/usr/bin:/bin", "MEDIKA_DEV_SERVER_CMD": "x", "MEDIKA_HOME": "/v"], home: "/home", shellSecret: "S")
check(env["PATH"] == "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin:/home/.local/bin", "env: PATH extended")
check(env["MEDIKA_SHELL_SECRET"] == "S" && env["MEDIKA_HOME"] == "/v" && env["MEDIKA_DEV_SERVER_CMD"] == nil, "env: secret in, shell switches out")
check(serverEnvironment(base: [:], home: "/h", shellSecret: "S", docRead: "/A/medika-docread")["MEDIKA_DOCREAD"] == "/A/medika-docread",
      "env: bundled medika-docread passed as MEDIKA_DOCREAD")
check(serverEnvironment(base: ["MEDIKA_DOCREAD": "/dev/x"], home: "/h", shellSecret: "S", docRead: "/A/medika-docread")["MEDIKA_DOCREAD"] == "/dev/x",
      "env: an explicit MEDIKA_DOCREAD wins")
check(serverEnvironment(base: [:], home: "/h", shellSecret: "S")["MEDIKA_DOCREAD"] == nil, "env: no helper, no variable")

// Nonce request shape
let lockRequest = NonceClient.lockProfilesRequest(origin: origin, token: "T")
check(lockRequest?.url?.absoluteString == "http://127.0.0.1:51234/api/profile-session"
      && lockRequest?.httpMethod == "POST"
      && lockRequest?.value(forHTTPHeaderField: "X-MEDIKA-Token") == "T", "sleep: authenticated local session")
let lockBody = lockRequest?.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: String] }
check(lockBody == ["action": "lock"], "sleep: lock without sending any identifiers")
let req = NonceClient.request(origin: origin, token: "T", shellSecret: "S", memberId: "01ABC")
check(req?.url?.absoluteString == "http://127.0.0.1:51234/api/members/01ABC/lock/reset-nonce", "nonce: URL")
check(req?.httpMethod == "POST" && req?.value(forHTTPHeaderField: "X-MEDIKA-Shell") == "S"
      && req?.value(forHTTPHeaderField: "X-MEDIKA-Token") == "T", "nonce: method and headers")
check(NonceClient.request(origin: origin, token: "T", shellSecret: "S", memberId: "../x") == nil, "nonce: bad id refused")
check(NonceClient.parse(Data(#"{"reset_nonce":"abc"}"#.utf8)) == "abc", "nonce: parse reset_nonce")
let del = NonceClient.removeLockRequest(origin: origin, token: "T", memberId: "01ABC", nonce: "N")
check(del?.httpMethod == "DELETE" && del?.url?.path == "/api/members/01ABC/lock"
      && (try? JSONSerialization.jsonObject(with: del?.httpBody ?? Data()) as? [String: String]) == ["reset_nonce": "N"],
      "remove lock: DELETE with reset_nonce")
let imp = NonceClient.importPathRequest(origin: origin, token: "T", path: "/Users/x/lab.pdf", memberId: "01M")
check(imp?.url?.path == "/api/imports/path"
      && (try? JSONSerialization.jsonObject(with: imp?.httpBody ?? Data()) as? [String: String]) == ["path": "/Users/x/lab.pdf", "member_id": "01M"],
      "import: path and member")
check(NonceClient.importPathRequest(origin: origin, token: "T", path: "relative", memberId: nil) == nil, "import: relative path refused")
check(NonceClient.importPathRequest(origin: origin, token: "T", path: "/x", memberId: "../m") == nil, "import: odd member refused")
check(NonceClient.parse(Data("[]".utf8)) == nil, "nonce: parse junk")
check(NonceClient.errorMessage(Data(#"{"error":{"code":"bad_request","message":"Choose another one."}}"#.utf8)) == "Choose another one.",
      "import: server reason read from the error body")

// Against the stub server (it checks X-MEDIKA-Shell against its MEDIKA_SHELL_SECRET).
let e = ProcessInfo.processInfo.environment
if let raw = e["STUB_READY"], let info = parseReadyLine(raw), let secret = e["STUB_SECRET"] {
    let sem = DispatchSemaphore(value: 0)
    nonisolated(unsafe) var good: String?
    nonisolated(unsafe) var bad: String?
    // Detached: top-level code holds the main actor while it waits.
    Task.detached {
        good = await NonceClient.fetch(origin: info.origin, token: info.token, shellSecret: secret, memberId: "01MEMBER")
        bad = await NonceClient.fetch(origin: info.origin, token: info.token, shellSecret: "wrong-secret", memberId: "01MEMBER")
        sem.signal()
    }
    sem.wait()
    check(good == "nonce-01MEMBER", "nonce: stub server gives a nonce with the right secret")
    check(bad == nil, "nonce: stub server refuses a wrong secret")
    let sem2 = DispatchSemaphore(value: 0)
    nonisolated(unsafe) var reset = false
    nonisolated(unsafe) var imported = 0
    Task.detached {
        reset = await NonceClient.resetPasscode(origin: info.origin, token: info.token, shellSecret: secret, memberId: "01MEMBER")
        imported = await NonceClient.importPaths(["/tmp/a.pdf", "/tmp/b.pdf"], memberId: nil, origin: info.origin, token: info.token).accepted
        sem2.signal()
    }
    sem2.wait()
    check(reset, "reset: nonce then DELETE lock against the stub")
    check(imported == 2, "import: both paths accepted by the stub")
} else {
    print("skip  nonce against stub server (run through run-tests.sh)")
}

print("\n\(count - failures)/\(count) passed")
exit(failures == 0 ? 0 : 1)
