// One-shot pairing. The invitation exists only in memory and on the Mac's screen.
// CryptoKit implements RFC 9180 HPKE in PSK mode. Each invitation has its own
// recipient key pair AND an independent 256-bit secret delivered by the QR.
import CryptoKit
import Foundation

struct Invitation: Sendable {
    static let lifetime: TimeInterval = 180
    // A separate HPKE context and frame limit per purpose. No mode negotiation.
    enum Purpose: String, Sendable {
        case health = "haven-health-v1"
        case request = "haven-request-v1"
        case visit = "haven-visit-v1"
        case scan = "haven-scan-v1"

        var maxBody: Int {
            switch self {
            case .health: HealthSnapshot.maxBytes + 48
            case .request: LinkFrame.requestSize
            case .visit: LinkFrame.maxVisitSize
            case .scan: ScanPacket.maxBytes + 48
            }
        }
    }
    let purpose: Purpose
    let publicKey: Curve25519.KeyAgreement.PublicKey
    let secret: SymmetricKey
    let expires: Int64

    fileprivate init(key: Curve25519.KeyAgreement.PublicKey, now: Date, purpose: Purpose) {
        self.purpose = purpose
        publicKey = key
        secret = SymmetricKey(size: .bits256)
        expires = Int64(now.addingTimeInterval(Self.lifetime).timeIntervalSince1970)
    }

    init(scanning code: String, now: Date = Date(), purpose: Purpose = .health) throws {
        self.purpose = purpose
        guard code.utf8.count <= 160 else { throw LinkProblem.pairing }
        let fields = code.components(separatedBy: ".")
        guard fields.count == 4, fields[0] == purpose.rawValue,
              let expiry = Int64(fields[1]), String(expiry) == fields[1],
              let pub = Data(base64Encoded: fields[2]), pub.count == 32,
              let key = Data(base64Encoded: fields[3]), key.count == 32,
              let pk = try? Curve25519.KeyAgreement.PublicKey(rawRepresentation: pub)
        else { throw LinkProblem.pairing }
        publicKey = pk
        secret = SymmetricKey(data: key)
        expires = expiry
        try checkTime(now)
        guard code == qrText else { throw LinkProblem.pairing }
    }

    func checkTime(_ now: Date = Date()) throws {
        let remaining = Double(expires) - now.timeIntervalSince1970
        guard remaining > 0, remaining <= Self.lifetime + 60 else { throw LinkProblem.expired }
    }

    var qrText: String {
        let key = secret.withUnsafeBytes { Data($0).base64EncodedString() }
        return [purpose.rawValue, String(expires), publicKey.rawRepresentation.base64EncodedString(), key].joined(separator: ".")
    }

    // No device names, profile details or credentials in Bonjour.
    var service: String {
        "Haven-" + SHA256.hash(data: publicKey.rawRepresentation).prefix(12).map { String(format: "%02x", $0) }.joined()
    }

    // Compare on both screens before sending. This short number is never a key.
    var checkNumber: String {
        let value = HMAC<SHA256>.authenticationCode(for: info, using: secret)
            .prefix(4).reduce(UInt64(0)) { ($0 << 8) | UInt64($1) }
        let digits = String(format: "%06d", Int(value % 1_000_000))
        return String(digits.prefix(3)) + " " + String(digits.suffix(3))
    }

    fileprivate var info: Data { Data("\(purpose.rawValue)/\(service)/\(expires)".utf8) }
    fileprivate var pskID: Data { Data(service.utf8) }
    fileprivate static let suite: HPKE.Ciphersuite = .Curve25519_SHA256_ChachaPoly

    func seal(_ snapshot: HealthSnapshot, now: Date = Date()) throws -> (Data, ReceiptKey) {
        guard purpose == .health else { throw LinkProblem.pairing }
        return try encrypt(snapshot.encoded(), now: now)
    }

    func seal(_ scan: ScanPacket, now: Date = Date()) throws -> (Data, ReceiptKey) {
        guard purpose == .scan else { throw LinkProblem.pairing }
        return try encrypt(scan.encoded(), now: now)
    }

    // The Mac sees this one-use return address only after opening the
    // encrypted request. Compare the *phone's* code, not the public offer.
    func request(_ destination: Invitation, now: Date = Date()) throws -> (Data, ReceiptKey) {
        guard purpose == .request, destination.purpose == .visit else { throw LinkProblem.pairing }
        try destination.checkTime(now)
        return try encrypt(Data(destination.qrText.utf8), now: now)
    }

    func sealVisit(_ visit: VisitCopy, now: Date = Date()) throws -> (Data, ReceiptKey) {
        guard purpose == .visit else { throw LinkProblem.pairing }
        return try encrypt(visit.encoded(), now: now)
    }

    private func encrypt(_ plaintext: Data, now: Date) throws -> (Data, ReceiptKey) {
        try checkTime(now)
        var sender = try HPKE.Sender(recipientKey: publicKey, ciphersuite: Self.suite,
                                     info: info, presharedKey: secret, presharedKeyIdentifier: pskID)
        var padded = plaintext
        // Padding is part of the authenticated plaintext. Round to blocks
        // so a network observer cannot learn the exact size of a small selection.
        padded.append(Data(repeating: 0x20, count: (4096 - padded.count % 4096) % 4096))
        let body = try sender.encapsulatedKey + sender.seal(padded, authenticating: info)
        let key = try sender.exportSecret(context: ReceiptKey.context, outputByteCount: 32)
        return (try LinkFrame.pack(body, purpose: purpose), ReceiptKey(key: key))
    }
}

struct ReceiveKey: Sendable {
    private let key: Curve25519.KeyAgreement.PrivateKey
    let invitation: Invitation

    init(now: Date = Date(), purpose: Invitation.Purpose = .health) {
        let key = Curve25519.KeyAgreement.PrivateKey()
        self.key = key
        invitation = Invitation(key: key.publicKey, now: now, purpose: purpose)
    }

    func open(_ body: Data, now: Date = Date()) throws -> (HealthSnapshot, ReceiptKey) {
        guard invitation.purpose == .health else { throw LinkProblem.pairing }
        let (decoded, receipt) = try decrypt(body, now: now)
        guard let snapshot = try? JSONDecoder().decode(HealthSnapshot.self, from: decoded) else {
            throw LinkProblem.invalid
        }
        return (try snapshot.validated(), receipt)
    }

    func openScan(_ body: Data, now: Date = Date()) throws -> (ScanPacket, ReceiptKey) {
        guard invitation.purpose == .scan else { throw LinkProblem.pairing }
        let (data, receipt) = try decrypt(body, now: now)
        return (try ScanPacket.decode(data), receipt)
    }

    func openRequest(_ body: Data, now: Date = Date()) throws -> (Invitation, ReceiptKey) {
        guard invitation.purpose == .request, body.count == LinkFrame.requestSize else { throw LinkProblem.pairing }
        let (data, receipt) = try decrypt(body, now: now)
        guard let first = data.firstIndex(of: 0x20), data[first...].allSatisfy({ $0 == 0x20 }),
              let text = String(data: data[..<first], encoding: .utf8) else { throw LinkProblem.invalid }
        return (try Invitation(scanning: text, now: now, purpose: .visit), receipt)
    }

    func openVisit(_ body: Data, now: Date = Date()) throws -> (VisitCopy, ReceiptKey) {
        guard invitation.purpose == .visit, body.count <= LinkFrame.maxVisitSize else { throw LinkProblem.pairing }
        let (data, receipt) = try decrypt(body, now: now)
        return (try VisitCopy.decode(data), receipt)
    }

    private func decrypt(_ body: Data, now: Date) throws -> (Data, ReceiptKey) {
        try invitation.checkTime(now)
        guard LinkFrame.validLength(body.count, purpose: invitation.purpose) else { throw LinkProblem.size }
        let decoded: Data
        let responseKey: SymmetricKey
        do {
            var recipient = try HPKE.Recipient(
                privateKey: key, ciphersuite: Invitation.suite, info: invitation.info,
                encapsulatedKey: Data(body.prefix(32)), presharedKey: invitation.secret,
                presharedKeyIdentifier: invitation.pskID)
            decoded = try recipient.open(body.dropFirst(32), authenticating: invitation.info)
            responseKey = try recipient.exportSecret(context: ReceiptKey.context, outputByteCount: 32)
        } catch { throw LinkProblem.pairing }
        return (decoded, ReceiptKey(key: responseKey))
    }
}

enum LinkFrame {
    static let headerSize = 4
    static let requestSize = 4096 + 48
    static let maxVisitSize = VisitCopy.maxBytes + 48
    static func validLength(_ n: Int, purpose: Invitation.Purpose = .health) -> Bool {
        // 32 bytes encapsulated key, at least one padded block, 16 bytes authentication tag.
        n >= 4096 + 48 && n <= purpose.maxBody && (n - 48) % 4096 == 0
    }

    static func pack(_ body: Data, purpose: Invitation.Purpose = .health) throws -> Data {
        guard validLength(body.count, purpose: purpose) else { throw LinkProblem.size }
        var length = UInt32(body.count).bigEndian
        return withUnsafeBytes(of: &length) { Data($0) } + body
    }

    static func length(_ header: Data, purpose: Invitation.Purpose = .health) throws -> Int {
        guard header.count == headerSize else { throw LinkProblem.size }
        let n = header.reduce(0) { ($0 << 8) | Int($1) }
        guard validLength(n, purpose: purpose) else { throw LinkProblem.size }
        return n
    }
}

enum Receipt: UInt8, Sendable { case saved = 1, declined = 2, failed = 3, reportFollows = 4, opened = 5 }

struct ReceiptKey: Sendable {
    fileprivate static let context = Data("Haven/receipt/v1".utf8)
    static let size = 33
    fileprivate let key: SymmetricKey

    func sign(_ result: Receipt) -> Data {
        let value = Data([result.rawValue])
        return value + Data(HMAC<SHA256>.authenticationCode(for: value, using: key))
    }

    func verify(_ data: Data) throws -> Receipt {
        guard data.count == Self.size, let first = data.first, let status = Receipt(rawValue: first),
              HMAC<SHA256>.isValidAuthenticationCode(data.dropFirst(), authenticating: Data([first]), using: key)
        else { throw LinkProblem.pairing }
        return status
    }
}
