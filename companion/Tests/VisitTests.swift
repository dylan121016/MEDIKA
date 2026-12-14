import Foundation

private let visit = VisitCopy(report: .init(name: nil, readings: [
    .init(title: "Ferritin", date: "2026-04-30", value: "<5.9", unit: "ng/mL", reference: "15–150", flag: .low,
          provider: nil, loinc: "2276-4")
]), questions: ["When should we repeat this test?"])

func checkVisitCrypto() throws {
    let now = Date(timeIntervalSince1970: 1_800_000_000)
    let mac = ReceiveKey(now: now, purpose: .request)
    let phone = ReceiveKey(now: now, purpose: .visit)
    let health = ReceiveKey(now: now)
    let code = mac.invitation.qrText
    let scanned = try Invitation(scanning: code, now: now, purpose: .request)
    require(!code.contains("Ferritin") && !code.contains("repeat"), "identifying data in QR")
    rejects("visit QR for health import") { try Invitation(scanning: code, now: now) }
    rejects("health QR for visit") { try Invitation(scanning: health.invitation.qrText, now: now, purpose: .request) }
    rejects("health as report") { try scanned.seal(sample, now: now) }
    rejects("offer as response") { try scanned.sealVisit(visit, now: now) }
    rejects("wrong requested direction") { try scanned.request(health.invitation, now: now) }
    let (request, status) = try scanned.request(phone.invitation, now: now)
    let requestBody = Data(request.dropFirst(LinkFrame.headerSize))
    require(requestBody.count == LinkFrame.requestSize, "request length")
    require(requestBody.range(of: Data(phone.invitation.qrText.utf8)) == nil, "exposed return address")
    let (returnKey, approval) = try mac.openRequest(requestBody, now: now)
    require(returnKey.checkNumber == phone.invitation.checkNumber, "numbers do not match")
    try require(approval.verify(status.sign(.reportFollows)) == .reportFollows, "response receipt")
    let (sealed, ack) = try returnKey.sealVisit(visit, now: now)
    var body = Data(sealed.dropFirst(LinkFrame.headerSize))
    require(body.range(of: Data("Ferritin".utf8)) == nil && body.range(of: Data("repeat".utf8)) == nil, "unencrypted content")
    let (result, key) = try phone.openVisit(body, now: now)
    require(result == visit && result.report.readings.first?.displayValue == "<5.9 ng/mL", "report or units changed")
    try require(ack.verify(key.sign(.opened)) == .opened, "opened receipt")
    rejects("receipt sent in opposite direction") { try approval.verify(key.sign(.opened)) }
    rejects("wrong iPhone") { try ReceiveKey(now: now, purpose: .visit).openVisit(body, now: now) }
    rejects("report used as request") { try mac.openRequest(body, now: now) }
    rejects("report used as health import") { try health.open(body, now: now) }
    rejects("expired report") { try phone.openVisit(body, now: now.addingTimeInterval(181)) }
    body[47] ^= 1
    rejects("altered report") { try phone.openVisit(body, now: now) }
    rejects("large report") { try VisitCopy.decode(Data(repeating: 32, count: VisitCopy.maxBytes + 1)) }
    rejects("empty report") { try VisitCopy(report: .init(name: "X", readings: []), questions: []).encoded() }
    rejects("extra results") {
        try VisitCopy(report: .init(name: nil, readings: Array(repeating: visit.report.readings[0], count: 9)), questions: []).encoded()
    }
    rejects("invisible question text") { try VisitCopy(report: visit.report, questions: ["check\u{202e}"]).encoded() }
    rejects("extra questions") { try VisitCopy(report: visit.report, questions: Array(repeating: "?", count: 9)).encoded() }
    print("PASS  Visit report limits, two-way authentication, direction separation, tamper and expiry")
}

#if LINK_TESTS
@MainActor
func checkVisitDelivery(approve: Bool) async throws {
    let host = TransferHost()
    let client = TransferClient()
    var code: String?, expected: String?, problem: LinkProblem?
    var received: VisitCopy?
    var opened = false
    host.start(purpose: .request) { event in
        switch event {
        case .ready(let invitation):
            let scanned = try! Invitation(scanning: invitation.qrText, purpose: .request)
            client.testLoopback(.requestVisit, invitation: scanned, port: host.port!) { step in
                switch step {
                case .failure(let error): problem = error
                case .comparing(let number): code = number
                case .report(let value): received = value
                case .saved: fatalError("health receipt instead of report")
                default: break
                }
            }
        case .request(let number): expected = number
        case .preview, .scan: fatalError("health import in report flow")
        case .opened: opened = true
        case .failure(let error): problem = error
        }
    }
    for _ in 0..<400 where (code == nil || expected == nil) && problem == nil {
        try await Task.sleep(for: .milliseconds(25))
    }
    require(code != nil && code == expected, "no matching challenge")
    require(host.port == nil && received == nil && !opened, "data shared before approval")
    if approve {
        host.sendVisit(visit)
        host.sendVisit(visit) // cannot reuse a one-shot approval
    } else { host.finish(.declined) }
    for _ in 0..<400 where (!opened || received == nil) && problem == nil {
        try await Task.sleep(for: .milliseconds(25))
    }
    client.cancel()
    host.finish(.failed)
    if approve {
        require(received == visit && opened && problem == nil, "report not acknowledged")
    } else {
        require(received == nil && !opened && problem == .denied, "decline leaked data")
    }
}
#endif

// Protocol tests never use a personal Keychain. The asynchronous storage
// actor is the only caller. This fixture also simulates a canceled unlock.
private final class TestVisitKeys: VisitKeys, @unchecked Sendable {
    private let lock = NSLock()
    private var data: Data?
    private var blocked = false

    func create(_ data: Data) throws {
        try lock.withLock {
            guard self.data == nil, !blocked else { throw VisitStorageError.unavailable }
            self.data = data
        }
    }

    func unlock() throws -> Data {
        try lock.withLock {
            guard let data, !blocked else { throw VisitStorageError.unlock }
            return data
        }
    }

    func block(_ value: Bool) { lock.withLock { blocked = value } }
    func remove() { lock.withLock { data = nil } }
}

private func shouldNotOpen(_ store: VisitStorage, now: Date) async {
    do {
        _ = try await store.open(now: { now })
        fatalError("Opened an unverified visit copy")
    } catch { }
}

func checkDeviceCopy() async throws {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: folder) }
    let keys = TestVisitKeys()
    let store = VisitStorage(folder: folder, keys: keys)
    let now = Date(timeIntervalSince1970: 1_800_000_000)
    let expiry = try await store.keep(visit, now: now)
    let path = folder.appendingPathComponent("visit.bin")
    let bytes = try Data(contentsOf: path)
    require(bytes.range(of: Data("Ferritin".utf8)) == nil && bytes.range(of: Data("repeat".utf8)) == nil,
            "visit written in plaintext")
    let status = await store.status(now: now)
    require(status == .saved(until: expiry) && expiry == now.addingTimeInterval(7 * 86400), "wrong expiry")
    keys.block(true)
    await shouldNotOpen(store, now: now)
    keys.block(false)
    let (opened, date) = try await store.open(now: { now })
    require(opened == visit && date == expiry, "copy changed while protected")
    do {
        _ = try await store.keep(visit, now: now)
        fatalError("overwrote the existing copy")
    } catch VisitStorageError.existing { }
    var envelope = try JSONSerialization.jsonObject(with: bytes) as! [String: Any]
    envelope["expiry"] = Int64(expiry.timeIntervalSince1970) + 86400
    try JSONSerialization.data(withJSONObject: envelope).write(to: path)
    await shouldNotOpen(store, now: now)
    try bytes.write(to: path)
    let elapsed = await store.status(now: expiry)
    require(elapsed == .empty && !FileManager.default.fileExists(atPath: path.path), "expired copy persisted")
    rejects("expired key") { try keys.unlock() }
    keys.block(true)
    do {
        _ = try await store.keep(visit, now: now)
        fatalError("saved without protected key")
    } catch { }
    require(!FileManager.default.fileExists(atPath: path.path), "file written despite unavailable key")
    keys.block(false)
    _ = try await store.keep(visit, now: now)
    try bytes.write(to: path)
    await shouldNotOpen(store, now: now)
    try await store.remove()
    rejects("deleted key") { try keys.unlock() }
    print("PASS  Temporary visit copy, expiry, user unlock failure, authenticated metadata and deletion")
}
