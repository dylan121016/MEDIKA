import AppKit
import ImageIO

@MainActor
private func printed(_ row: String, width: Int, height: Int, type: String = "public.jpeg") -> Data {
    let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                        space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
    ctx.setFillColor(.white)
    ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(cgContext: ctx, flipped: false)
    for (i, text) in ["Sample Laboratory", "Collected on 2026-01-10", "Results", row].enumerated() {
        (text as NSString).draw(at: NSPoint(x: 64, y: height - 120 - 85 * i),
                                withAttributes: [.font: NSFont.systemFont(ofSize: 36), .foregroundColor: NSColor.black])
    }
    NSGraphicsContext.restoreGraphicsState()
    let data = NSMutableData()
    let target = CGImageDestinationCreateWithData(data, type as CFString, 1, nil)!
    CGImageDestinationAddImage(target, ctx.makeImage()!, nil)
    require(CGImageDestinationFinalize(target), "could not render paper fixture")
    return data as Data
}

@MainActor
func sampleScan() throws -> ScanPacket {
    try ScanPacket(pages: [
        printed("Cholesterol       170   mg/dL      120 - 200", width: 1200, height: 1600),
        printed("Glucose            95   mg/dL       70 - 100", width: 1600, height: 1200)
    ])
}

@MainActor
func checkScans() throws {
    let pages = try sampleScan()
    let page = pages.pages[0]
    rejects("empty scan") { try ScanPacket(pages: []) }
    rejects("too many pages") { try ScanPacket(pages: Array(repeating: page, count: 5)) }
    rejects("invalid PDF in scan") { try ScanPacket(pages: [Data("%PDF-1.5".utf8)]) }
    rejects("too many bytes") { try ScanPacket(pages: [Data(count: ScanPacket.maxBytes)]) }
    rejects("truncated JPEG") { try ScanPacket(pages: [page.dropLast()]) }
    rejects("wrong image type") { try ScanPacket(pages: [printed("PNG", width: 1200, height: 1400, type: "public.png")]) }
    rejects("dimensions") { try ScanPacket(pages: [printed("Wide", width: ScanPacket.maxSide + 1, height: 680)]) }
    rejects("short length field") { try ScanPacket.decode(Data([1, 1])) }
    rejects("oversize length") { try ScanPacket.decode(Data([1, 255, 255, 255, 255])) }
    rejects("zero length") { try ScanPacket.decode(Data([1, 0, 0, 0, 0])) }
    rejects("trailing data") { try ScanPacket.decode(pages.encoded() + Data([0x20, 0])) }
    rejects("excess padding") { try ScanPacket.decode(pages.encoded() + Data(repeating: 0x20, count: 4096)) }

    let key = ReceiveKey(purpose: .scan)
    let invite = try Invitation(scanning: key.invitation.qrText, purpose: .scan)
    let health = ReceiveKey()
    rejects("health transfer with page QR") { try Invitation(scanning: key.invitation.qrText) }
    rejects("page transfer with health QR") { try health.invitation.seal(pages) }
    rejects("health snapshot with scan QR") { try invite.seal(sample) }
    require(!LinkFrame.validLength(ScanPacket.maxBytes + 48), "increased ordinary frame limit")
    require(LinkFrame.validLength(ScanPacket.maxBytes + 48, purpose: .scan), "scan limit")
    require(!LinkFrame.validLength(ScanPacket.maxBytes + 48 + 4096, purpose: .scan), "missing scan limit")
    let (wire, phone) = try invite.seal(pages)
    var body = Data(wire.dropFirst(4))
    require(body.range(of: page) == nil, "unencrypted page")
    let (result, mac) = try key.openScan(body)
    try require(result == pages && phone.verify(mac.sign(.saved)) == .saved, "scan changed or not authenticated")
    try require(result.previews().count == 2, "missing preview")
    rejects("different Mac") { try ReceiveKey(purpose: .scan).openScan(body) }
    rejects("health decoding") { try key.open(body) }
    body[100] ^= 1
    rejects("tampered image") { try key.openScan(body) }
    let pdf = CGPDFDocument(CGDataProvider(data: try result.pdf() as CFData)!)!
    require(pdf.numberOfPages == 2, "invalid PDF page count")
    let first = pdf.page(at: 1)!.getBoxRect(.mediaBox), second = pdf.page(at: 2)!.getBoxRect(.mediaBox)
    require(first.height > first.width && second.width > second.height && second.width == first.height,
            "report does not preserve page aspect ratio")
    let upload = ReceiveHealthSheet.Package.scan(pages)
    let response = Data(#"[{"member_id":"a","id":"new","source":"pdf","status":"queued"}]"#.utf8)
    require(upload.confirmation(status: 202, result: response, member: "b") == nil, "acknowledged wrong person")
    require(upload.confirmation(status: 403, result: response, member: "a") == nil, "acknowledged refusal")
    print("PASS  Paper scan limits, encrypted directions, page order, PDF orientation and profile acknowledgement")
}

#if LINK_TESTS
@MainActor
func checkScanDelivery(_ action: Receipt) async throws {
    let host = TransferHost(), phone = TransferClient()
    let scan = try sampleScan()
    var done = false, previews = 0
    var problem: LinkProblem?
    host.start(purpose: .scan) { event in
        switch event {
        case .ready(let invitation):
            let code = try! Invitation(scanning: invitation.qrText, purpose: .scan)
            phone.testLoopback(.scan(scan), invitation: code, port: host.port!) { step in
                switch step {
                case .failure(let error): problem = error; done = true
                case .saved: done = true
                default: break
                }
            }
        case .scan(let pages, let images):
            previews += 1
            require(images.count == 2 && pages == scan && host.port == nil, "invalid paper preview")
            host.finish(action)
        case .failure(let error): problem = error; done = true
        default: fatalError("wrong content for paper import")
        }
    }
    for _ in 0..<400 where !done { try await Task.sleep(for: .milliseconds(25)) }
    phone.cancel()
    host.finish(.failed)
    require(done && previews == 1 && problem == (action == .saved ? nil : .denied), "scan did not complete")
}
#endif
