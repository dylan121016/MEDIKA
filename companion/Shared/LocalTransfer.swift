// One Health import, one paper report, or one visit copy. The Mac hosts.
// No HTTP service, no connection to the vault and no hostnames in a QR code.
import CoreGraphics
import Foundation
import Network

enum LocalLink {
    static let serviceType = "_medika-link._tcp"

    static func parameters(listener: Bool = false) -> NWParameters {
        let params = NWParameters.tcp
        params.acceptLocalOnly = listener
        params.prohibitedInterfaceTypes = [.cellular]
        params.includePeerToPeer = false
        params.serviceClass = .responsiveData
        return params
    }

    @MainActor
    static func after(_ seconds: Int, _ action: @escaping @MainActor () -> Void) -> Task<Void, Never> {
        Task {
            do { try await Task.sleep(for: .seconds(seconds)) } catch { return }
            if !Task.isCancelled { action() }
        }
    }

    // NWConnection calls the completion even on EOF. A short read is never
    // accepted as a shorter packet. The caller checks lengths before this call.
    static func read(_ count: Int, from connection: NWConnection,
                     completion: @escaping @MainActor @Sendable (Data?) -> Void) {
        connection.receive(minimumIncompleteLength: count, maximumLength: count) { data, _, _, error in
            let value = error == nil && data?.count == count ? data : nil
            Task { @MainActor in completion(value) }
        }
    }
}

#if os(macOS)
/// Owned by the visible transfer sheet. A fresh object and new pairing keys per attempt.
@MainActor
final class TransferHost {
    enum Event {
        case ready(Invitation)
        case preview(HealthSnapshot)
        case scan(ScanPacket, [CGImage])
        case request(String)
        case opened
        case failure(LinkProblem)
    }

    private enum Incoming: Sendable {
        case readings(HealthSnapshot, ReceiptKey)
        case scan(ScanPacket, [CGImage], ReceiptKey)
        case request(Invitation, ReceiptKey)
    }

    private var destination: Invitation?
    private var delivering: NWConnection?
    private var keys: ReceiveKey?
    private var listener: NWListener?
    private var timeout: Task<Void, Never>?
    private var pending: [ObjectIdentifier: (NWConnection, Task<Void, Never>)] = [:]
    private var accepted: (NWConnection, ReceiptKey)?
    private var notify: ((Event) -> Void)?
    private var started = false

    var port: NWEndpoint.Port? { listener?.port }

    func start(purpose: Invitation.Purpose = .health, _ notify: @escaping (Event) -> Void) {
        guard !started else { notify(.failure(.busy)); return }
        started = true
        self.notify = notify
        guard purpose != .visit else { fail(.pairing); return }
        let keys = ReceiveKey(purpose: purpose)
        self.keys = keys
        do {
            let parameters = LocalLink.parameters(listener: true)
            #if LINK_TESTS
            // The test harness must not advertise or listen beyond this machine.
            parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
            #endif
            let listener = try NWListener(using: parameters)
            self.listener = listener
            #if !LINK_TESTS
            listener.service = NWListener.Service(name: keys.invitation.service, type: LocalLink.serviceType)
            #endif
            listener.stateUpdateHandler = { [weak self] state in
                Task { @MainActor [weak self] in
                    guard let self, self.listener != nil, let invitation = self.keys?.invitation else { return }
                    switch state {
                    case .ready: self.notify?(.ready(invitation))
                    case .failed, .cancelled, .waiting: self.fail(.network)
                    default: break
                    }
                }
            }
            listener.newConnectionHandler = { [weak self] connection in
                Task { @MainActor [weak self] in
                    guard let self else { connection.cancel(); return }
                    self.accept(connection)
                }
            }
            timeout = LocalLink.after(Int(Invitation.lifetime)) { [weak self] in self?.fail(.expired) }
            listener.start(queue: .main)
        } catch { fail(.network) }
    }

    private func accept(_ connection: NWConnection) {
        // Bound simultaneous incomplete frames and the time they may occupy.
        guard let purpose = keys?.invitation.purpose, listener != nil, accepted == nil, pending.count < 3 else { connection.cancel(); return }
        let id = ObjectIdentifier(connection)
        let timer = LocalLink.after(purpose == .scan ? 45 : 15) { [weak self] in self?.drop(id) }
        pending[id] = (connection, timer)
        connection.start(queue: .main)
        LocalLink.read(LinkFrame.headerSize, from: connection) { [weak self] header in
            guard let self, let (connection, _) = self.pending[id] else { return }
            guard let header, let size = try? LinkFrame.length(header, purpose: purpose)
            else { self.drop(id); return }
            LocalLink.read(size, from: connection) { [weak self] body in self?.open(body, id: id) }
        }
    }

    private func open(_ body: Data?, id: ObjectIdentifier) {
        guard let keys, let body, pending[id] != nil else { drop(id); return }
        Task { [weak self] in
            let result = await Task.detached(priority: .userInitiated) { () -> Incoming? in
                switch keys.invitation.purpose {
                case .health:
                    guard let (snapshot, receipt) = try? keys.open(body) else { return nil }
                    return .readings(snapshot, receipt)
                case .scan:
                    guard let (scan, receipt) = try? keys.openScan(body), let images = try? scan.previews()
                    else { return nil }
                    return .scan(scan, images, receipt)
                case .request:
                    guard let (phone, receipt) = try? keys.openRequest(body) else { return nil }
                    return .request(phone, receipt)
                case .visit: return nil
                }
            }.value
            guard let self, let (connection, timer) = self.pending[id] else { return }
            guard let result else { self.drop(id); return }
            self.pending.removeValue(forKey: id)
            timer.cancel()
            // The first valid frame consumes this session, even on a decline.
            self.stopAdvertising()
            self.timeout = LocalLink.after(120) { [weak self] in self?.fail(.timeout) }
            switch result {
            case .readings(let snapshot, let key):
                self.accepted = (connection, key)
                self.notify?(.preview(snapshot))
            case .scan(let scan, let images, let key):
                self.accepted = (connection, key)
                self.notify?(.scan(scan, images))
            case .request(let phone, let key):
                self.accepted = (connection, key)
                self.destination = phone
                self.notify?(.request(phone.checkNumber))
            }
        }
    }

    private func drop(_ id: ObjectIdentifier) {
        guard let (connection, timer) = pending.removeValue(forKey: id) else { return }
        timer.cancel()
        connection.cancel()
    }

    private func stopAdvertising() {
        timeout?.cancel()
        timeout = nil
        listener?.cancel()
        listener = nil
        keys = nil
        for id in Array(pending.keys) { drop(id) }
    }

    // The caller explicitly approves the comparison and fetches a fresh
    // copy from the unlocked profile before allowing any report bytes out.
    func sendVisit(_ copy: VisitCopy) {
        guard let destination, let (connection, reply) = accepted else { return }
        do {
            let (packet, receipt) = try destination.sealVisit(copy)
            self.destination = nil
            accepted = nil
            delivering = connection
            timeout?.cancel()
            timeout = LocalLink.after(20) { [weak self] in self?.fail(.unconfirmed) }
            connection.send(content: reply.sign(.reportFollows) + packet, completion: .idempotent)
            LocalLink.read(ReceiptKey.size, from: connection) { [weak self] data in
                guard let self, let channel = self.delivering else { return }
                guard let data, (try? receipt.verify(data)) == .opened else { self.fail(.unconfirmed); return }
                self.timeout?.cancel()
                self.delivering = nil
                channel.cancel()
                let handler = self.notify
                self.notify = nil
                handler?(.opened)
            }
        } catch { fail(error as? LinkProblem ?? .invalid) }
    }

    func finish(_ receipt: Receipt) {
        stopAdvertising()
        destination = nil
        delivering?.cancel()
        delivering = nil
        notify = nil
        if let (connection, key) = accepted {
            accepted = nil
            connection.send(content: key.sign(receipt), contentContext: .finalMessage, isComplete: true,
                            completion: .contentProcessed { _ in connection.cancel() })
        }
    }

    private func fail(_ issue: LinkProblem) {
        let handler = notify
        finish(.failed)
        handler?(.failure(issue))
    }
}
#endif

/// The iPhone only discovers the exact random service named in its invitation.
/// It never sends a reading to an address or URL supplied by the scanner.
@MainActor
final class TransferClient {
    enum Event {
        case searching, sending, awaitingApproval, saved
        case comparing(String), report(VisitCopy)
        case failure(LinkProblem)
    }

    private var browser: NWBrowser?
    private var connection: NWConnection?
    private var timeout: Task<Void, Never>?
    private var notify: ((Event) -> Void)?
    private var started = false
    private var sent = false
    private var packet: Data?
    private var key: ReceiptKey?
    private var destination: ReceiveKey?

    enum Payload: Sendable {
        case readings(HealthSnapshot)
        case scan(ScanPacket)
        case requestVisit
    }

    func start(_ payload: Payload, invitation: Invitation, notify: @escaping (Event) -> Void) {
        begin(payload, invitation: invitation, endpoint: nil, notify: notify)
    }

    func requestVisit(invitation: Invitation, notify: @escaping (Event) -> Void) {
        begin(.requestVisit, invitation: invitation, endpoint: nil, notify: notify)
    }

    #if LINK_TESTS
    func testLoopback(_ payload: Payload, invitation: Invitation, port: NWEndpoint.Port,
                      notify: @escaping (Event) -> Void) {
        begin(payload, invitation: invitation, endpoint: .hostPort(host: "127.0.0.1", port: port), notify: notify)
    }
    #endif

    private func begin(_ payload: Payload, invitation: Invitation, endpoint: NWEndpoint?,
                       notify: @escaping (Event) -> Void) {
        guard !started else { notify(.failure(.busy)); return }
        started = true
        self.notify = notify
        notify(.searching)
        timeout = LocalLink.after(invitation.purpose == .scan ? 60 : 30) { [weak self] in self?.stop(.failure(.network)) }
        Task { [weak self] in
            do {
                let (result, destination) = try await Task.detached(priority: .userInitiated) { () -> ((Data, ReceiptKey), ReceiveKey?) in
                    switch payload {
                    case .readings(let snapshot): return (try invitation.seal(snapshot), nil)
                    case .scan(let pages): return (try invitation.seal(pages), nil)
                    case .requestVisit:
                        let phone = ReceiveKey(purpose: .visit)
                        return (try invitation.request(phone.invitation), phone)
                    }
                }.value
                guard let self, self.notify != nil else { return }
                self.destination = destination
                (self.packet, self.key) = result
                if let endpoint { self.connect(endpoint) }
                else { self.browse(for: invitation.service) }
            } catch { self?.stop(.failure(error as? LinkProblem ?? .pairing)) }
        }
    }

    private func browse(for name: String) {
        let browser = NWBrowser(for: .bonjour(type: LocalLink.serviceType, domain: "local."),
                                using: LocalLink.parameters())
        self.browser = browser
        browser.stateUpdateHandler = { [weak self] state in
            Task { @MainActor [weak self] in
                guard let self, self.browser != nil else { return }
                switch state {
                case .failed, .cancelled: self.stop(.failure(.network))
                default: break
                }
            }
        }
        browser.browseResultsChangedHandler = { [weak self] results, _ in
            for result in results {
                if case let .service(found, _, _, _) = result.endpoint, found == name {
                    Task { @MainActor [weak self] in
                        guard let self, self.browser != nil else { return }
                        self.connect(result.endpoint)
                    }
                    break
                }
            }
        }
        browser.start(queue: .main)
    }

    private func connect(_ endpoint: NWEndpoint) {
        browser?.cancel()
        browser = nil
        let connection = NWConnection(to: endpoint, using: LocalLink.parameters())
        self.connection = connection
        connection.stateUpdateHandler = { [weak self] state in
            Task { @MainActor [weak self] in
                guard let self, self.connection != nil else { return }
                switch state {
                case .ready: self.writePacket()
                case .failed, .cancelled: self.stop(.failure(self.sent ? .notSaved : .network))
                default: break
                }
            }
        }
        connection.start(queue: .main)
    }

    private func writePacket() {
        guard let connection, let packet, !sent else { return }
        self.packet = nil
        sent = true
        notify?(.sending)
        connection.send(content: packet, completion: .contentProcessed { [weak self] error in
            Task { @MainActor [weak self] in
                guard let self, let connection = self.connection else { return }
                guard error == nil else { self.stop(.failure(.notSaved)); return }
                self.timeout?.cancel()
                self.timeout = LocalLink.after(140) { [weak self] in self?.stop(.failure(.timeout)) }
                if let destination = self.destination {
                    self.notify?(.comparing(destination.invitation.checkNumber))
                } else {
                    self.notify?(.awaitingApproval)
                }
                LocalLink.read(ReceiptKey.size, from: connection) { [weak self] data in
                    guard let self, let key = self.key else { return }
                    guard let data, let receipt = try? key.verify(data) else {
                        self.stop(.failure(.notSaved)); return
                    }
                    switch receipt {
                    case .saved where self.destination == nil: self.stop(.saved)
                    case .reportFollows where self.destination != nil: self.readReport()
                    case .declined: self.stop(.failure(.denied))
                    case .failed: self.stop(.failure(self.destination == nil ? .notSaved : .unconfirmed))
                    default: self.stop(.failure(.pairing))
                    }
                }
            }
        })
    }

    private func readReport() {
        guard let connection else { return }
        timeout?.cancel()
        timeout = LocalLink.after(15) { [weak self] in self?.stop(.failure(.timeout)) }
        LocalLink.read(LinkFrame.headerSize, from: connection) { [weak self] header in
            guard let self, let connection = self.connection else { return }
            guard let header, let size = try? LinkFrame.length(header, purpose: .visit)
            else { self.stop(.failure(.invalid)); return }
            LocalLink.read(size, from: connection) { [weak self] data in
                guard let self, let connection = self.connection, let destination = self.destination else { return }
                guard let data, let (report, receipt) = try? destination.openVisit(data)
                else { self.stop(.failure(.invalid)); return }
                // Only acknowledge after authentication AND data validation.
                // Acknowledgment means opened in memory, never saved.
                self.connection = nil
                connection.send(content: receipt.sign(.opened), contentContext: .finalMessage, isComplete: true,
                                completion: .contentProcessed { _ in connection.cancel() })
                self.stop(.report(report))
            }
        }
    }

    func cancel() { stop(nil) }

    private func stop(_ outcome: Event?) {
        let handler = notify
        notify = nil
        timeout?.cancel()
        timeout = nil
        browser?.cancel()
        browser = nil
        connection?.cancel()
        connection = nil
        packet = nil
        key = nil
        destination = nil
        if let outcome { handler?(outcome) }
    }
}
