// The iPhone holds at most one visit copy, only after an explicit save.
// Its content key belongs to this device's passcode-protected Keychain.
import CryptoKit
import Foundation
#if os(iOS)
import Security
import LocalAuthentication
#endif

protocol VisitKeys: Sendable {
    func create(_ data: Data) throws
    func unlock() throws -> Data
    func remove() throws
}

enum VisitStorageError: LocalizedError {
    case existing, unavailable, unlock, expired, damaged, removal

    var errorDescription: String? {
        switch self {
        case .existing: "Remove the saved copy before keeping another."
        case .unavailable: "MEDIKA couldn’t protect this copy. Set a device passcode and try again."
        case .unlock: "MEDIKA couldn’t unlock this copy. Try again, or remove it and get a new copy from your Mac."
        case .expired: "This visit copy expired. Get a fresh report from the Mac."
        case .damaged: "MEDIKA couldn’t verify the saved copy. Remove it and get a new one from your Mac."
        case .removal: "Couldn’t finish removing this copy. Try again with the phone unlocked."
        }
    }
}

#if os(iOS)
private struct DeviceVisitKeys: VisitKeys {
    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "com.medika.visit-copy",
         kSecAttrAccount as String: "content-key-v1",
         kSecAttrSynchronizable as String: false]
    }

    func create(_ data: Data) throws {
        guard let access = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly,
                                                          .userPresence, nil) else { throw VisitStorageError.unavailable }
        var item = query
        item[kSecAttrAccessControl as String] = access
        item[kSecValueData as String] = data
        guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { throw VisitStorageError.unavailable }
    }

    func unlock() throws -> Data {
        let context = LAContext()
        context.localizedReason = "Open the visit copy you saved in MEDIKA."
        var request = query
        request[kSecUseAuthenticationContext as String] = context
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        defer { context.invalidate() }
        guard SecItemCopyMatching(request as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data, data.count == 32 else { throw VisitStorageError.unlock }
        return data
    }

    func remove() throws {
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw VisitStorageError.removal }
    }
}
#endif

actor VisitStorage {
    #if os(iOS)
    static let shared = VisitStorage(folder: URL.applicationSupportDirectory.appending(path: "PrivateVisit", directoryHint: .isDirectory),
                                     keys: DeviceVisitKeys())
    #endif
    enum Status: Equatable, Sendable {
        case empty, saved(until: Date), unavailable
    }
    static let lifetime: TimeInterval = 7 * 24 * 60 * 60
    private let folder: URL
    private let keys: any VisitKeys
    private var file: URL { folder.appendingPathComponent("visit.bin") }

    init(folder: URL, keys: any VisitKeys) {
        self.folder = folder
        self.keys = keys
    }

    // Only the format and expiry are outside the ciphertext. Both are
    // authenticated. Fixed-size padding hides how many readings were saved.
    private struct Envelope: Codable {
        let expiry: Int64
        let sealed: Data
        static func header(_ expiry: Int64) -> Data { Data("medika-visit/1/\(expiry)".utf8) }
        var until: Date { Date(timeIntervalSince1970: Double(expiry)) }
    }

    private func envelope() throws -> Envelope {
        guard let length = try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize, length < 100_000,
              let data = try? Data(contentsOf: file),
              let value = try? JSONDecoder().decode(Envelope.self, from: data),
              value.sealed.count == VisitCopy.maxBytes + 28 else { throw VisitStorageError.damaged }
        return value
    }

    func status(now: Date = Date()) -> Status {
        guard FileManager.default.fileExists(atPath: file.path) else { return .empty }
        do {
            let expiry = try envelope().until
            guard expiry > now else { try remove(); return .empty }
            return .saved(until: expiry)
        } catch { return .unavailable }
    }

    func keep(_ copy: VisitCopy, now: Date = Date()) throws -> Date {
        guard status(now: now) == .empty else { throw VisitStorageError.existing }
        let secret = SymmetricKey(size: .bits256)
        let expiry = Int64(now.addingTimeInterval(Self.lifetime).timeIntervalSince1970)
        var bytes = try copy.encoded()
        bytes.append(Data(repeating: 0x20, count: VisitCopy.maxBytes - bytes.count))
        let box = try AES.GCM.seal(bytes, using: secret, authenticating: Envelope.header(expiry))
        guard let cipher = box.combined else { throw VisitStorageError.unavailable }
        let value = Envelope(expiry: expiry, sealed: cipher)
        var directory = folder
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        var attrs = URLResourceValues()
        attrs.isExcludedFromBackup = true
        try directory.setResourceValues(attrs)
        // A prior interrupted save or uninstall can leave an orphaned key.
        try keys.remove()
        try keys.create(secret.withUnsafeBytes { Data($0) })
        do {
            var destination = file
            let encoded = try JSONEncoder().encode(value)
            #if os(iOS)
            try encoded.write(to: destination, options: [.atomic, .completeFileProtection])
            #else
            // The macOS protocol harness has no iOS file protection class.
            try encoded.write(to: destination, options: .atomic)
            #endif
            try destination.setResourceValues(attrs)
            return value.until
        } catch {
            try? remove()
            throw VisitStorageError.unavailable
        }
    }

    func open(now: @Sendable () -> Date = { Date() }) throws -> (VisitCopy, Date) {
        let stored = try envelope()
        guard stored.until > now() else { try remove(); throw VisitStorageError.expired }
        let secret = try keys.unlock()
        // Unlock can involve waiting for a person at a system prompt.
        guard stored.until > now() else { try remove(); throw VisitStorageError.expired }
        guard let box = try? AES.GCM.SealedBox(combined: stored.sealed),
              let data = try? AES.GCM.open(box, using: SymmetricKey(data: secret),
                                           authenticating: Envelope.header(stored.expiry)),
              let copy = try? VisitCopy.decode(data) else { throw VisitStorageError.damaged }
        return (copy, stored.until)
    }

    func remove() throws {
        try keys.remove()
        if FileManager.default.fileExists(atPath: file.path) {
            do { try FileManager.default.removeItem(at: file) }
            catch { throw VisitStorageError.removal }
        }
    }
}
