// Pure rules for the shell: what the server said, where the web view may go, which links may
// leave the app, and how the server is started. No AppKit here, so tests can compile it alone
// (macos/tests/run-tests.sh).

import Foundation

public enum Brand {
    /// The one place the app's name lives in the shell (design §2: "APP_NAME per layer").
    public static let appName = "MEDIKA"
    public static let wordmark = "medika."
    public static let tagline = "Care begins at home."
    /// Internal handshake token, kept stable so a new shell still talks to an older server.
    public static let readyPrefix = "MEDIKA_READY "
}

// MARK: - The server's origin

/// The only place the web view may load from: `http://127.0.0.1:<port>`.
public struct ServerOrigin: Equatable, Sendable {
    public let host: String
    public let port: Int

    public init(host: String, port: Int) {
        self.host = host
        self.port = port
    }

    public var baseURL: URL { URL(string: "http://\(host):\(port)/")! }

    /// True for `http://127.0.0.1:<port>/...` exactly: same scheme, host and port. No
    /// credentials in the URL.
    public func contains(_ url: URL) -> Bool {
        guard let comps = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return false }
        return comps.scheme?.lowercased() == "http"
            && comps.host?.lowercased() == host
            && comps.port == port
            && comps.user == nil && comps.password == nil
    }

    /// Resolve a page-supplied URL ("/api/visits/1/brief.html" or an absolute one) and accept it
    /// only if it stays on this origin.
    public func resolveSameOrigin(_ raw: String) -> URL? {
        guard !raw.isEmpty, raw.count < 4096,
              let url = URL(string: raw, relativeTo: baseURL)?.absoluteURL,
              contains(url) else { return nil }
        return url
    }
}

/// What `medika serve` printed once it was listening (design D17).
public struct ReadyInfo: Equatable, Sendable {
    public let url: URL
    public let origin: ServerOrigin
    public let token: String
}

/// Parse `MEDIKA_READY http://127.0.0.1:PORT/?token=T`. Anything else, including a non-loopback
/// host, is rejected.
public func parseReadyLine(_ line: String) -> ReadyInfo? {
    let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
    guard trimmed.hasPrefix(Brand.readyPrefix) else { return nil }
    let raw = String(trimmed.dropFirst(Brand.readyPrefix.count))
    guard let url = URL(string: raw),
          let comps = URLComponents(url: url, resolvingAgainstBaseURL: false),
          comps.scheme == "http", comps.host == "127.0.0.1",
          let port = comps.port, port > 0, port < 65536,
          let token = comps.queryItems?.first(where: { $0.name == "token" })?.value,
          !token.isEmpty
    else { return nil }
    return ReadyInfo(url: url, origin: ServerOrigin(host: "127.0.0.1", port: port), token: token)
}

// MARK: - Keeping secrets out of logs

/// Hide every secret, and any `token=...` value, before a line is kept or copied.
public func redact(_ text: String, secrets: [String]) -> String {
    var out = text
    for secret in secrets where secret.count >= 8 {
        out = out.replacingOccurrences(of: secret, with: "[hidden]")
    }
    if let re = try? NSRegularExpression(pattern: "(token=)[^&\\s\"']+", options: [.caseInsensitive]) {
        let range = NSRange(out.startIndex..., in: out)
        out = re.stringByReplacingMatches(in: out, range: range, withTemplate: "$1[hidden]")
    }
    return out
}

// MARK: - Links that may leave the app

public enum ExternalLinks {
    /// The project's public home (the one place it is written in the shell).
    public static let repository = "https://github.com/dylan121016/MEDIKA"

    /// Exact https URLs the app itself shows (README, licences). Everything else is refused.
    public static var allowed: Set<String> {
        var set: Set<String> = [
            "https://developers.google.com/health-ai-developer-foundations/terms",
            "https://huggingface.co/ggml-org/medgemma-2-26B-A4B-it-GGUF",
            "https://huggingface.co/ggml-org/medgemma-2-E4B-it-GGUF",
            "https://huggingface.co/ggml-org/Qwen4-35B-A3B-GGUF",
            "https://www.apache.org/licenses/LICENSE-2.0",
            "https://opensource.org/license/mit",
            "https://openfontlicense.org",
            "https://www.niddk.nih.gov/health-information/kidney-disease/keeping-kidneys-safe",
            "https://sps.nhs.uk/articles/advising-on-missed-or-delayed-doses-of-medicines",
            "https://www.nhs.uk/conditions/oedema",
            "https://www.nhs.uk/medicines/ferrous-sulfate/how-and-when-to-take-ferrous-sulfate",
            "https://www.nhs.uk/symptoms/fever-in-children",
            "https://www.nhs.uk/pregnancy/common-symptoms/vomiting-and-morning-sickness",
            "https://www.cdc.gov/hearher/maternal-warning-signs/index.html",
        ]
        set.insert(repository)
        set.insert(repository + "/blob/main/README.md")
        set.insert(repository + "/blob/main/LICENSE")
        set.insert(repository + "/blob/main/DISCLAIMER.md")
        return set
    }

    /// Hosts whose pages the interface links to as sources (reference and medicine-label
    /// panels): any path and query on exactly these hosts, https only.
    public static let allowedHosts: Set<String> = [
        "medlineplus.gov",
        "dailymed.nlm.nih.gov",
    ]

    /// The URL to open, or nil if it is not allowed. Either an allowed host (any path and
    /// query), or an exact URL from `allowed` (a fragment is fine). Always https, no
    /// credentials, no port.
    public static func check(_ raw: String) -> URL? {
        guard raw.count < 2048,
              let comps = URLComponents(string: raw),
              comps.scheme?.lowercased() == "https",
              comps.user == nil, comps.password == nil, comps.port == nil,
              let host = comps.host?.lowercased(), !host.isEmpty
        else { return nil }
        if allowedHosts.contains(host) { return comps.url }
        guard comps.query == nil else { return nil }
        var bare = comps
        bare.fragment = nil
        bare.scheme = "https"
        bare.host = host
        guard var key = bare.string else { return nil }
        if key.hasSuffix("/") { key.removeLast() }
        guard allowed.contains(key) else { return nil }
        return comps.url
    }
}

// MARK: - Navigation

public enum NavigationDecision: Equatable, Sendable {
    case allow
    case download
    /// A file dragged onto the window outside the page's drop zone: import it instead.
    case importFile(URL)
    /// An allowed outside link: open it in the user's browser.
    case openExternally(URL)
    case refuse
}

/// The single rule for every navigation the web view attempts.
public func decideNavigation(
    url: URL, origin: ServerOrigin?, isMainFrame: Bool, shouldDownload: Bool
) -> NavigationDecision {
    let scheme = url.scheme?.lowercased() ?? ""
    if let origin, origin.contains(url) {
        return shouldDownload ? .download : .allow
    }
    switch scheme {
    case "about":
        // about:blank and about:srcdoc only; never a main-frame navigation away from the app.
        let s = url.absoluteString
        return (!isMainFrame && (s == "about:blank" || s == "about:srcdoc")) ? .allow : .refuse
    case "blob":
        // blob:http://127.0.0.1:PORT/uuid, made by the page itself (exports, previews).
        if let origin, let inner = URL(string: String(url.absoluteString.dropFirst(5))),
           origin.contains(inner) {
            return shouldDownload ? .download : .allow
        }
        return .refuse
    case "file":
        return (isMainFrame && url.isFileURL) ? .importFile(url) : .refuse
    case "https":
        if let ok = ExternalLinks.check(url.absoluteString) { return .openExternally(ok) }
        return .refuse
    default:
        return .refuse
    }
}

// MARK: - Bridge input checks

/// Member ids are ULIDs; accept a conservative superset and nothing that could change a path.
public func isPlausibleId(_ s: String) -> Bool {
    guard (1...64).contains(s.count) else { return false }
    return s.unicodeScalars.allSatisfy {
        CharacterSet.alphanumerics.contains($0) || $0 == "-" || $0 == "_"
    } && s.allSatisfy { $0.isASCII }
}

/// Text for the Touch ID / password sheet: one line, short, never empty.
public func cleanReason(_ raw: String?, fallback: String) -> String {
    let flat = (raw ?? "")
        .components(separatedBy: .newlines).joined(separator: " ")
        .trimmingCharacters(in: .whitespacesAndNewlines)
    if flat.isEmpty { return fallback }
    return flat.count > 160 ? String(flat.prefix(160)) + "…" : flat
}

/// A drop the shell handles itself: any file URL in it is a folder.
public func dropNeedsNativeHandling(_ urls: [URL], isDirectory: (URL) -> Bool) -> Bool {
    urls.contains { $0.isFileURL && isDirectory($0) }
}
