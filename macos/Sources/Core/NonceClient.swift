// Requests the shell makes to the server itself, with the per-launch token:
//  - importing files chosen in the open panel or opened with MEDIKA (POST /api/imports/path);
//  - the passcode reset (design §13 L5, D28/D29/D51). After Touch ID or the Mac password, the
//    shell gets a one-time nonce (only the shell can: the request carries the launch secret)
//    and removes the passcode with it. Neither the secret nor the nonce reaches page JS.

import Foundation

// No request bearing a launch token or private data may follow a redirect.
private final class LoopbackSession: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

public enum NonceClient {
    public static let shellHeader = "X-MEDIKA-Shell"
    public static let tokenHeader = "X-MEDIKA-Token"

    private static func request(_ method: String, _ path: String, origin: ServerOrigin, token: String,
                                json: [String: Any]?) -> URLRequest? {
        guard let url = URL(string: path, relativeTo: origin.baseURL)?.absoluteURL, origin.contains(url) else {
            return nil
        }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: 30)
        req.httpMethod = method
        req.setValue(token, forHTTPHeaderField: tokenHeader)
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let json {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: json)
        }
        return req
    }

    public static func request(origin: ServerOrigin, token: String, shellSecret: String, memberId: String) -> URLRequest? {
        guard isPlausibleId(memberId),
              var req = request("POST", "api/members/\(memberId)/lock/reset-nonce", origin: origin, token: token, json: [:])
        else { return nil }
        req.setValue(shellSecret, forHTTPHeaderField: shellHeader)
        return req
    }

    public static func lockProfilesRequest(origin: ServerOrigin, token: String) -> URLRequest? {
        request("POST", "api/profile-session", origin: origin, token: token, json: ["action": "lock"])
    }

    public static func removeLockRequest(origin: ServerOrigin, token: String, memberId: String, nonce: String) -> URLRequest? {
        guard isPlausibleId(memberId) else { return nil }
        return request("DELETE", "api/members/\(memberId)/lock", origin: origin, token: token,
                       json: ["reset_nonce": nonce])
    }

    public static func importPathRequest(origin: ServerOrigin, token: String, path: String, memberId: String?) -> URLRequest? {
        guard path.hasPrefix("/") else { return nil }
        var body: [String: Any] = ["path": path]
        if let memberId {
            guard isPlausibleId(memberId) else { return nil }
            body["member_id"] = memberId
        }
        return request("POST", "api/imports/path", origin: origin, token: token, json: body)
    }

    /// The transfer UI resolves the destination itself, independent of the page.
    public static func receivingProfile(origin: ServerOrigin, token: String, memberId: String) async -> String? {
        guard isPlausibleId(memberId),
              let req = request("GET", "api/members/\(memberId)", origin: origin, token: token, json: nil),
              let (status, data) = await send(req), status == 200,
              let member = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              member["id"] as? String == memberId,
              member["locked"] as? Bool == false || member["unlocked"] as? Bool == true,
              member["archived_at"] == nil || member["archived_at"] is NSNull,
              let name = member["name"] as? String, !name.isEmpty else { return nil }
        return name
    }

    /// Ask for exactly the authorized readings again when the person clicks
    /// Send. The native sheet never takes report values from the web page.
    static func visitRequest(origin: ServerOrigin, token: String, memberId: String, recordIds: [String],
                             includeName: Bool, includeProvider: Bool) -> URLRequest? {
        guard isPlausibleId(memberId), (1...8).contains(recordIds.count),
              Set(recordIds).count == recordIds.count, recordIds.allSatisfy(isPlausibleId) else { return nil }
        return request("POST", "api/members/\(memberId)/lab-report", origin: origin, token: token,
                       json: ["record_ids": recordIds, "include_name": includeName, "include_provider": includeProvider])
    }

    /// Send bytes from the verified open descriptor to the existing upload
    /// endpoint. A pathname would let a later replacement change the import.
    static func reportRequest(origin: ServerOrigin, token: String, memberId: String,
                              filename: String, file: Data) -> URLRequest? {
        guard isPlausibleId(memberId), ReportFolder.supported(filename),
              !file.isEmpty, file.count <= ReportFolder.maxBytes,
              var req = request("POST", "api/imports", origin: origin, token: token, json: nil) else { return nil }
        let boundary = "medika-" + UUID().uuidString
        var body = Data()
        body.append(contentsOf: "--\(boundary)\r\nContent-Disposition: form-data; name=\"member_id\"\r\n\r\n\(memberId)\r\n".utf8)
        body.append(contentsOf: "--\(boundary)\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"\(filename)\"\r\n".utf8)
        body.append(contentsOf: "Content-Type: application/octet-stream\r\n\r\n".utf8)
        body.append(file)
        body.append(contentsOf: "\r\n--\(boundary)--\r\n".utf8)
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        req.timeoutInterval = 120
        return req
    }

    public static func healthRequest(origin: ServerOrigin, token: String, shellSecret: String,
                                     memberId: String, body: Data) -> URLRequest? {
        guard isPlausibleId(memberId), !shellSecret.isEmpty, !body.isEmpty,
              var req = request("POST", "api/imports/iphone?member_id=\(memberId)",
                                origin: origin, token: token, json: nil) else { return nil }
        req.setValue(shellSecret, forHTTPHeaderField: shellHeader)
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        return req
    }

    /// Accepts `{"nonce": "..."}` or `{"reset_nonce": "..."}`.
    public static func parse(_ data: Data) -> String? {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        let value = (obj["nonce"] ?? obj["reset_nonce"]) as? String
        guard let value, !value.isEmpty, value.count < 512 else { return nil }
        return value
    }

    /// Status and body, or nil if the server could not be reached.
    public static func send(_ req: URLRequest) async -> (Int, Data)? {
        guard let url = req.url, let port = url.port, port > 0, port <= 65535,
              ServerOrigin(host: "127.0.0.1", port: port).contains(url) else { return nil }
        let config = URLSessionConfiguration.ephemeral
        // Shell traffic only ever goes to the server we launched.
        config.connectionProxyDictionary = [:]
        config.urlCredentialStorage = nil
        config.httpCookieStorage = nil
        config.urlCache = nil
        config.httpShouldSetCookies = false
        let session = URLSession(configuration: config, delegate: LoopbackSession(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        guard let (data, response) = try? await session.data(for: req),
              let http = response as? HTTPURLResponse else { return nil }
        return (http.statusCode, data)
    }

    /// nil on any failure.
    public static func fetch(origin: ServerOrigin, token: String, shellSecret: String, memberId: String) async -> String? {
        guard let req = request(origin: origin, token: token, shellSecret: shellSecret, memberId: memberId),
              let (status, data) = await send(req), (200..<300).contains(status) else { return nil }
        return parse(data)
    }

    /// The whole reset after authentication: nonce, then DELETE the lock with it.
    public static func resetPasscode(origin: ServerOrigin, token: String, shellSecret: String, memberId: String) async -> Bool {
        guard let nonce = await fetch(origin: origin, token: token, shellSecret: shellSecret, memberId: memberId),
              let req = removeLockRequest(origin: origin, token: token, memberId: memberId, nonce: nonce),
              let (status, _) = await send(req) else { return false }
        return (200..<300).contains(status)
    }

    /// The server's plain-words reason from `{"error": {"message": ...}}`.
    public static func errorMessage(_ data: Data) -> String? {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let err = obj["error"] as? [String: Any] else { return nil }
        return err["message"] as? String
    }

    /// Hand each path to the importers. Returns how many the server accepted, and for each
    /// one it refused, the server's reason (shown to the person as is).
    public static func importPaths(_ paths: [String], memberId: String?, origin: ServerOrigin,
                                   token: String) async -> (accepted: Int, refused: [(path: String, message: String)]) {
        var accepted = 0
        var refused: [(path: String, message: String)] = []
        for path in paths {
            guard let req = importPathRequest(origin: origin, token: token, path: path, memberId: memberId) else {
                refused.append((path, "MEDIKA can’t add this file."))
                continue
            }
            guard let (status, data) = await send(req) else {
                refused.append((path, "MEDIKA isn’t answering. Please try again."))
                continue
            }
            if (200..<300).contains(status) {
                accepted += 1
            } else {
                refused.append((path, errorMessage(data) ?? "MEDIKA couldn’t add this file."))
            }
        }
        return (accepted, refused)
    }
}
