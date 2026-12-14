// Compiled directly by tests.sh so the protocol is testable without signing
// or access to HealthKit. All observations are synthetic.
import Foundation

func require(_ condition: @autoclosure () throws -> Bool, _ message: String) rethrows {
    if try !condition() { fatalError(message) }
}

func rejects<Result>(_ message: String, _ operation: () throws -> Result) {
    do {
        _ = try operation()
        fatalError("Accepted \(message)")
    } catch { }
}

let sample = HealthSnapshot(readings: [
    HealthReading(kind: .lab, date: "2025-02-07", value: 12, title: "Ferritin", code: "2276-4",
                  unit: "ng/mL", low: 15, high: 150, flag: .low),
    HealthReading(kind: .lab, date: "2026-01-02", title: "Glucose", text: "<5", unit: "mmol/L"),
    HealthReading(kind: .bloodPressure, date: "2026-01-03T08:00:00-08:00", value: 119, diastolic: 79),
    HealthReading(kind: .steps, date: "2026-01-03", value: 8123)
])

@main struct TransferTests {
    static func main() async throws {
        if CommandLine.arguments.contains("--vault") {
            try await checkVault()
            return
        }
        if CommandLine.arguments.contains("--visit") {
            try await checkSelectedReport()
            return
        }
        try checkReadings()
        try checkReview()
        try checkVisitCrypto()
        try checkScans()
        try await checkDeviceCopy()
        #if LINK_TESTS
        try await checkScanDelivery(.saved)
        try await checkScanDelivery(.declined)
        print("PASS  One-time paper report, approval and decline on 127.0.0.1")
        try await checkVisitDelivery(approve: true)
        try await checkVisitDelivery(approve: false)
        print("PASS  One-time Mac to phone approval, decline and delivery on 127.0.0.1")
        #endif
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let mac = ReceiveKey(now: now)
        let other = ReceiveKey(now: now)
        let qr = mac.invitation.qrText
        let phone = try Invitation(scanning: qr, now: now)
        require(phone.service == mac.invitation.service, "discovery mismatch")
        require(phone.checkNumber == mac.invitation.checkNumber, "confirmation mismatch")
        require(phone.service != other.invitation.service, "reused invitation")
        require(!qr.contains("Ferritin") && !qr.contains("http"), "QR must not contain a record or network address")
        let (packet, phoneKey) = try phone.seal(sample, now: now)
        let (second, _) = try phone.seal(sample, now: now)
        require(packet != second && packet.count == second.count, "per-packet secrecy")
        require(packet.range(of: Data("Ferritin".utf8)) == nil && packet.range(of: Data("Glucose".utf8)) == nil,
                "plaintext on the wire")
        let size = try LinkFrame.length(packet.prefix(LinkFrame.headerSize))
        let body = Data(packet.dropFirst(LinkFrame.headerSize))
        require(size == body.count && size == 4096 + 48, "framing")
        let (result, key) = try mac.open(body, now: now)
        require(result == sample && result.groups.count == 3, "records changed")
        require(result.readings[1].displayValue == "<5 mmol/L", "lost comparator")
        try require(phoneKey.verify(key.sign(.saved)) == .saved, "missing receipt")
        try require(phoneKey.verify(key.sign(.declined)) == .declined, "lost decline")
        var receipt = key.sign(.declined)
        receipt[0] = Receipt.saved.rawValue
        rejects("forged acknowledgement") { try phoneKey.verify(receipt) }
        rejects("stale acknowledgement") { try phoneKey.verify(mac.open(Data(second.dropFirst(4)), now: now).1.sign(.saved)) }
        rejects("another receiver") { try other.open(body, now: now) }
        rejects("malformed invitation") { try Invitation(scanning: qr + ".hello", now: now) }
        rejects("URL invitation") { try Invitation(scanning: "https://example.invalid", now: now) }
        rejects("old code") { try Invitation(scanning: qr, now: now.addingTimeInterval(181)) }
        rejects("far future") { try Invitation(scanning: qr, now: now.addingTimeInterval(-3_600)) }
        rejects("expired on arrival") { try mac.open(body, now: now.addingTimeInterval(181)) }
        rejects("oversize") { try LinkFrame.length(Data(repeating: 255, count: 4)) }
        rejects("short header") { try LinkFrame.length(Data(repeating: 0, count: 3)) }
        rejects("truncated data") { try mac.open(Data(body.dropLast()), now: now) }
        for pos in [0, 31, 32, body.count / 2, body.count - 1] {
            var corrupted = body
            corrupted[pos] ^= 0x80
            rejects("tampering at \(pos)") { try mac.open(corrupted, now: now) }
        }
        var fields = qr.components(separatedBy: ".")
        fields[3] = other.invitation.qrText.components(separatedBy: ".")[3]
        let impostor = try Invitation(scanning: fields.joined(separator: "."), now: now)
        let forged = try impostor.seal(sample, now: now).0
        rejects("valid public key without authenticating secret") { try mac.open(Data(forged.dropFirst(4)), now: now) }
        rejects("empty packet") { try HealthSnapshot(readings: []).encoded() }
        rejects("too many rows") { try HealthSnapshot(readings: Array(repeating: sample.readings[0], count: 5_001)).encoded() }
        for invalid in [
            HealthReading(kind: .steps, value: 1),
            HealthReading(kind: .sleep, date: "2026-02-29", value: 4),
            HealthReading(kind: .steps, date: "2026-01-01", value: -1),
            HealthReading(kind: .weight, date: "2026-01-01", value: .infinity),
            HealthReading(kind: .lab, value: 1, title: "spoof\nheading"),
            HealthReading(kind: .lab, value: 1, title: "A", text: "<1"),
            HealthReading(kind: .lab, value: 1, title: "A", low: 4, high: 1),
            HealthReading(kind: .bloodPressure, date: "2026-01-01", value: 115)
        ] {
            rejects("invalid reading") { try HealthSnapshot(readings: [invalid]).encoded() }
        }
        print("PASS  One-time pairing, authenticated encryption, receipts, frame limits and reading validation")
        #if LINK_TESTS
        for status: Receipt in [.saved, .declined, .failed] { try await roundTrip(status) }
        print("PASS  Encrypted TCP round trips on 127.0.0.1, including decline and failed save")
        #endif
    }

    #if LINK_TESTS
    @MainActor
    private static func roundTrip(_ status: Receipt) async throws {
        let receiver = TransferHost()
        let sender = TransferClient()
        var finished = false
        var received = 0
        var sent = false
        var problem: LinkProblem?
        receiver.start { state in
            switch state {
            case .ready(let invitation):
                let scanned = try! Invitation(scanning: invitation.qrText)
                sender.testLoopback(.readings(sample), invitation: scanned, port: receiver.port!) { event in
                    switch event {
                    case .failure(let issue): problem = issue; finished = true
                    case .awaitingApproval: sent = true
                    case .saved: finished = true
                    default: break
                    }
                }
            case .scan, .request, .opened: fatalError("wrong transfer direction")
            case .preview(let snapshot):
                require(snapshot == sample, "different data received")
                require(receiver.port == nil, "stayed open after receiving data")
                received += 1
                receiver.finish(status)
            case .failure(let issue):
                problem = issue
                finished = true
            }
        }
        for _ in 0..<400 where !finished { try await Task.sleep(for: .milliseconds(25)) }
        sender.cancel()
        receiver.finish(.failed)
        require(finished && sent && received == 1, "transfer did not complete: \(String(describing: problem))")
        switch status {
        case .reportFollows, .opened: fatalError("wrong receipt mode")
        case .saved: require(problem == nil, "save acknowledgement")
        case .declined: require(problem == .denied, "decline acknowledgement")
        case .failed: require(problem == .notSaved, "failure acknowledgement")
        }
    }
    #endif
}
