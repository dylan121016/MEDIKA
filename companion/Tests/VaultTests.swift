import CoreImage
import Foundation

// The same QR renderer, keys, shell transport and schema as the two apps.
// Launched only by vault.py, with a new disposable server on loopback.
@MainActor
func checkVault() async throws {
    let env = ProcessInfo.processInfo.environment
    let origin = ServerOrigin(host: "127.0.0.1", port: Int(env["TEST_PORT"]!)!)
    let member = env["TEST_MEMBER"]!, token = env["TEST_TOKEN"]!, secret = env["TEST_SECRET"]!
    let name = await NonceClient.receivingProfile(origin: origin, token: token, memberId: member)
    require(name == "River", "profile not verified")
    require(NonceClient.healthRequest(origin: origin, token: token, shellSecret: secret, memberId: "../",
                                      body: Data([1])) == nil, "unsafe destination")
    let mac = ReceiveKey()
    let image = ReceiveHealthSheet.qrImage(mac.invitation)!
    let detector = CIDetector(ofType: CIDetectorTypeQRCode, context: nil, options: [CIDetectorAccuracy: CIDetectorAccuracyHigh])
    let features = detector?.features(in: CIImage(cgImage: image)) as? [CIQRCodeFeature]
    let code = try Invitation(scanning: features?.first?.messageString ?? "")
    require(code.checkNumber == mac.invitation.checkNumber, "could not round-trip the QR image")
    let (wire, sender) = try code.seal(sample)
    let (snapshot, receiver) = try mac.open(Data(wire.dropFirst(4)))
    let body = try snapshot.encoded()
    for (key, expected) in [("ignored", 403), (secret, 200), (secret, 200)] {
        let req = NonceClient.healthRequest(origin: origin, token: token, shellSecret: key, memberId: member, body: body)!
        let result = await NonceClient.send(req)
        require(result?.0 == expected, "unexpected status \(result?.0 ?? 0)")
    }
    try require(sender.verify(receiver.sign(.saved)) == .saved, "not saved")
    print("OK   Swift QR → encrypted snapshot → native request → MEDIKA API")

    let directory = FileManager.default.temporaryDirectory
        .appendingPathComponent("medika-test-\(UUID().uuidString)")
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: directory) }
    let folder = try ReportFolder(directory)
    let table = Data("Test,Result,Units,Date\nGlucose,90,mg/dL,2026-01-04\n".utf8)
    try table.write(to: directory.appendingPathComponent("Clinic export.csv"))
    guard let selected = try folder.entries().first,
          let request = NonceClient.reportRequest(origin: origin, token: token, memberId: member,
                                                   filename: selected.name, file: try folder.read(selected)) else {
        throw ReportFolder.Problem.unreadable
    }
    let result = await NonceClient.send(request)
    require(result?.0 == 202, "folder import status \(result?.0 ?? 0)")
    print("OK   Chosen folder → verified bytes → native multipart request → MEDIKA API")

    let scan = ReceiveHealthSheet.Package.scan(try sampleScan())
    let info = ReadyInfo(url: origin.baseURL, origin: origin, token: token)
    let scanned = try scan.request(info, secret: secret, member: member)!
    guard let (status, response) = await NonceClient.send(scanned),
          scan.confirmation(status: status, result: response, member: member) != nil
    else { fatalError("could not queue paper report") }
    print("OK   Scanned pages → PDF → correct profile in review queue")
}


@MainActor
func checkSelectedReport() async throws {
    let env = ProcessInfo.processInfo.environment
    let origin = ServerOrigin(host: "127.0.0.1", port: Int(env["TEST_PORT"]!)!)
    let info = ReadyInfo(url: origin.baseURL, origin: origin, token: env["TEST_TOKEN"]!)
    let id = env["TEST_READING"]!
    var payload: [String: Any] = ["member_id": env["TEST_MEMBER"]!, "record_ids": [id], "include_name": false,
                                  "include_provider": false, "questions": ["When should we check this again?"]]
    let selection = VisitSelection(payload, ready: info)!
    let result = await selection.resolve()
    if env["TEST_LOCKED"] != nil {
        require(result == nil, "sent from a locked profile")
        print("OK   Closed profile cannot send a visit report")
        return
    }
    guard let result else { fatalError("could not read selected lab") }
    let copy = result.copy
    let data = try copy.encoded()
    require(copy.report.readings.count == 1 && copy.report.readings.first?.value == "<5", "wrong report")
    require(result.name == "River" && copy.report.name == nil, "sent a name without opt-in")
    require(data.range(of: Data(id.utf8)) == nil && data.range(of: Data("River".utf8)) == nil, "private metadata")
    payload["include_name"] = true
    let named = await VisitSelection(payload, ready: info)?.resolve()
    require(named?.copy.report.name == "River", "lost requested profile name")
    for ids in [[], ["../"], [id, id], (0...8).map(String.init)] {
        payload["record_ids"] = ids
        require(VisitSelection(payload, ready: info) == nil, "accepted a bad record list")
    }
    print("OK   Selective visit copy, opt-in name, no chart identifiers, exact limits")
}
