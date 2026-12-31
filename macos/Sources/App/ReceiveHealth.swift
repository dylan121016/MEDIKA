// This native sheet is the only way to start a listener. Neither its one-use
// keys nor the preview pass through JavaScript. Closing it ends the session.
import AppKit
import CoreImage.CIFilterBuiltins
import SwiftUI

@MainActor
final class ReceiveHealthSheet: ObservableObject {
    enum Stage {
        case checking, intro, starting, saving
        case pair(CGImage, String, Date)
        case review(HealthSnapshot, String)
        case pages(ScanPacket, [CGImage], String)
        case problem(LinkProblem)
    }

    @Published var paper = false
    @Published private(set) var stage = Stage.checking
    @Published private(set) var name = ""
    private let ready: ReadyInfo
    private let memberId: String
    private let shellSecret: String
    private let receiver = TransferHost()
    private weak var sheet: NSWindow?
    private var response = [String: String]()
    private var active = false

    init(memberId: String, ready: ReadyInfo, shellSecret: String) {
        self.memberId = memberId
        self.ready = ready
        self.shellSecret = shellSecret
    }

    func present(on parent: NSWindow, completion: @escaping @MainActor ([String: String]) -> Void) {
        let window = NSWindow(contentViewController: NSHostingController(rootView: ReceiveHealthView(session: self)))
        window.styleMask = [.titled, .fullSizeContentView]
        window.title = "Receive from iPhone"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isReleasedWhenClosed = false
        window.isRestorable = false
        sheet = window
        active = true
        parent.beginSheet(window) { [self] _ in
            receiver.finish(.declined)
            active = false
            stage = .checking
            completion(response)
        }
        Task {
            let destination = await NonceClient.receivingProfile(origin: ready.origin, token: ready.token, memberId: memberId)
            guard active else { return }
            guard let destination else { stage = .problem(.profile); return }
            name = destination
            stage = .intro
        }
    }

    func start() {
        guard active, case .intro = stage else { return }
        stage = .starting
        receiver.start(purpose: paper ? .scan : .health) { [weak self] event in
            guard let self, self.active else { return }
            switch event {
            case .ready(let invitation):
                guard let qr = Self.qrImage(invitation) else {
                    self.receiver.finish(.failed)
                    self.stage = .problem(.pairing)
                    return
                }
                self.stage = .pair(qr, invitation.checkNumber, Date(timeIntervalSince1970: Double(invitation.expires)))
            case .preview(let package):
                guard case .pair(_, let number, _) = self.stage else { self.cancel(); return }
                self.stage = .review(package, number)
            case .scan(let scan, let images):
                guard case .pair(_, let number, _) = self.stage else { self.cancel(); return }
                self.stage = .pages(scan, images, number)
            case .request, .opened: self.cancel()
            case .failure(let problem):
                if case .saving = self.stage { return }
                self.stage = .problem(problem)
            }
        }
    }

    static func qrImage(_ invitation: Invitation) -> CGImage? {
        let code = CIFilter.qrCodeGenerator()
        code.message = Data(invitation.qrText.utf8)
        code.correctionLevel = "M"
        guard let image = code.outputImage else { return nil }
        let output = image.transformed(by: .init(scaleX: 8, y: 8))
        return CIContext().createCGImage(output, from: output.extent)
    }

    enum Package: Sendable {
        case readings(HealthSnapshot)
        case scan(ScanPacket)

        func request(_ ready: ReadyInfo, secret: String, member: String) throws -> URLRequest? {
            switch self {
            case .readings(let snapshot):
                return NonceClient.healthRequest(origin: ready.origin, token: ready.token, shellSecret: secret,
                                                 memberId: member, body: try snapshot.encoded())
            case .scan(let scan):
                return NonceClient.reportRequest(origin: ready.origin, token: ready.token, memberId: member,
                                                 filename: "Scanned report.pdf", file: try scan.pdf())
            }
        }

        func confirmation(status: Int, result: Data, member: String) -> String? {
            let body = try? JSONSerialization.jsonObject(with: result)
            switch self {
            case .readings:
                guard status == 200, let obj = body as? [String: Any],
                      obj["status"] as? String == "done", obj["member_id"] as? String == member else { return nil }
                return obj["message"] as? String
            case .scan:
                guard status == 202, let rows = body as? [[String: Any]], rows.count == 1,
                      let row = rows.first, row["member_id"] as? String == member,
                      let id = row["id"] as? String, !id.isEmpty, row["source"] as? String == "pdf",
                      let state = row["status"] as? String, ["queued", "reading", "needs_review", "done"].contains(state)
                else { return nil }
                return "Report received. Check the import and review every result against the scan."
            }
        }
    }

    func save() {
        guard active else { return }
        let package: Package
        switch stage {
        case .review(let snapshot, _): package = .readings(snapshot)
        case .pages(let scan, _, _): package = .scan(scan)
        default: return
        }
        stage = .saving
        Task {
            let request = await Task.detached(priority: .userInitiated) { [ready, memberId, shellSecret] in
                try? package.request(ready, secret: shellSecret, member: memberId)
            }.value
            guard active else { return }
            guard let name = await NonceClient.receivingProfile(origin: ready.origin, token: ready.token, memberId: memberId),
                  name == self.name else { fail(.profile); return }
            guard active, let request, let (status, result) = await NonceClient.send(request) else {
                fail(.notSaved)
                return
            }
            guard active else { return }
            guard let message = package.confirmation(status: status, result: result, member: memberId) else {
                fail([404, 423].contains(status) ? .profile : .notSaved)
                return
            }
            response = ["message": message]
            close(.saved)
        }
    }

    private func fail(_ problem: LinkProblem) {
        receiver.finish(.failed)
        stage = .problem(problem)
    }

    func cancel() { close(.declined) }

    private func close(_ receipt: Receipt) {
        guard active else { return }
        active = false
        receiver.finish(receipt)
        if let sheet { sheet.sheetParent?.endSheet(sheet) }
    }
}

private struct ReceiveHealthView: View {
    @ObservedObject var session: ReceiveHealthSheet

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Label(session.paper ? "Paper report   /   iPhone" : "Apple Health   /   iPhone", systemImage: "iphone")
                .font(.headline).foregroundStyle(Color(nsColor: Theme.forest))
            Text(session.name.isEmpty ? "Receive from iPhone" : "Add to \(session.name)’s records")
                .font(Font(Theme.fraunces(size: 26, weight: 520)))
                .lineLimit(2).minimumScaleFactor(0.8)
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            Divider()
            HStack {
                Button("Cancel") { session.cancel() }
                    .keyboardShortcut(.cancelAction)
                    .disabled(isSaving)
                Spacer()
                switch session.stage {
                case .intro:
                    Button("Show pairing code") { session.start() }.buttonStyle(.borderedProminent)
                case .review(let package, _):
                    Button("Save \(package.readings.count) \(package.readings.count == 1 ? "reading" : "readings")") {
                        session.save()
                    }.buttonStyle(.borderedProminent)
                case .pages:
                    Button("Import for review") { session.save() }.buttonStyle(.borderedProminent)
                case .problem: EmptyView()
                default: Label("One transfer only", systemImage: "lock").font(.callout).foregroundStyle(.secondary)
                }
            }
            .controlSize(.large)
        }
        .padding(26)
        .frame(width: 562, height: 528)
        .foregroundStyle(Color(nsColor: Theme.ink))
        .tint(Color(nsColor: Theme.forest))
        .background(Color(nsColor: Theme.ivory))
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didHideNotification)) { _ in
            if !isSaving { session.cancel() }
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.sessionDidResignActiveNotification)) { _ in
            if !isSaving { session.cancel() }
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.willSleepNotification)) { _ in
            if !isSaving { session.cancel() }
        }
    }

    private var isSaving: Bool {
        if case .saving = session.stage { return true }
        return false
    }

    @ViewBuilder private var content: some View {
        switch session.stage {
        case .checking, .starting, .saving:
            ProgressView(isSaving ? "Saving to this Mac…" : "Getting ready…").frame(maxWidth: .infinity)
        case .intro:
            VStack(alignment: .leading, spacing: 16) {
                Picker("What to receive", selection: $session.paper) {
                    Text("Apple Health").tag(false)
                    Text("Paper report").tag(true)
                }.pickerStyle(.segmented).labelsHidden().controlSize(.large)
                if session.paper {
                    step("doc.viewfinder", "Scan the paper report", "On the same Wi-Fi, open Scan a report in MEDIKA on iPhone. Review up to four pages for one person.")
                } else {
                    step("iphone", "Choose on iPhone", "Open MEDIKA for iPhone on the same Wi-Fi. Choose which Apple Health readings to share.")
                }
                step("qrcode.viewfinder", "Pair once", "Scan the private code here with MEDIKA. Both devices should show the same six digits.")
                step("lock.shield", "Check before saving", "MEDIKA opens a temporary local connection. You can review or decline every transfer before it goes into this profile.")
            }
        case .pair(let qr, let number, let expiry):
            HStack(spacing: 24) {
                Image(decorative: qr, scale: 1).interpolation(.none).resizable()
                    .frame(width: 202, height: 202).padding(18)
                    .background(.white, in: RoundedRectangle(cornerRadius: 16))
                    .accessibilityLabel("Private QR code for MEDIKA on iPhone")
                VStack(alignment: .leading, spacing: 14) {
                    Text("Scan in MEDIKA on iPhone").font(.title3.weight(.semibold))
                    Text("Keep this code private. Send only if these digits match on both devices.").fixedSize(horizontal: false, vertical: true)
                    Text(number).font(.system(size: 26, weight: .medium, design: .monospaced))
                    Text("Expires in \(expiry, style: .timer)").monospacedDigit().foregroundStyle(.secondary)
                }
            }
        case .review(let snapshot, let number):
            VStack(alignment: .leading, spacing: 10) {
                Text("Check the readings and the code \(number) before saving. Existing daily totals from this iPhone app may be updated.")
                    .fixedSize(horizontal: false, vertical: true)
                if snapshot.readings.contains(where: { $0.revision != nil }) {
                    Text("Some results were amended or corrected. Older versions may still be in MEDIKA. Compare them with the lab’s report.")
                        .font(.callout.weight(.medium)).fixedSize(horizontal: false, vertical: true)
                }
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 12) {
                        ForEach(snapshot.groups, id: \.kind) { group in
                            DisclosureGroup {
                                LazyVStack(alignment: .leading, spacing: 10) {
                                    ForEach(group.rows.indices, id: \.self) { index in
                                        let row = group.rows[index]
                                        VStack(alignment: .leading, spacing: 4) {
                                            HStack(alignment: .firstTextBaseline) {
                                                Text(row.kind == .lab ? row.name : row.dateLabel)
                                                Spacer()
                                                Text(row.displayValue).bold().monospacedDigit()
                                            }
                                            if row.kind == .lab {
                                                Text([row.dateLabel, row.code.map { "LOINC \($0)" }, row.displayedRange.map { "Range \($0)" }, row.flag?.label, row.revision?.label].compactMap { $0 }.joined(separator: " · "))
                                                    .font(.callout).foregroundStyle(.secondary)
                                            }
                                        }
                                    }
                                }.padding(.top, 6)
                            } label: {
                                Label("\(group.kind.title) (\(group.rows.count))", systemImage: group.kind.symbol).font(.headline)
                            }
                            Divider()
                        }
                    }.padding(14)
                }.background(Color(nsColor: Theme.surface), in: RoundedRectangle(cornerRadius: 12))
            }
        case .pages(_, let images, let number):
            VStack(alignment: .leading, spacing: 10) {
                Text("Check the code \(number), name and dates on every page. MEDIKA will save this scan to the selected profile as a PDF. Review the results after import.")
                    .fixedSize(horizontal: false, vertical: true)
                ScrollView {
                    LazyVStack(spacing: 12) {
                        ForEach(images.indices, id: \.self) { i in
                            Text("Page \(i + 1) of \(images.count)").font(.headline)
                            Image(decorative: images[i], scale: 1).resizable().scaledToFit()
                                .accessibilityLabel("Scanned page \(i + 1)")
                        }
                    }.padding(12)
                }.background(Color(nsColor: Theme.surface), in: RoundedRectangle(cornerRadius: 12))
            }
        case .problem(let problem):
            step("exclamationmark.circle", "Couldn’t complete this transfer", problem.localizedDescription)
        }
    }

    private func step(_ symbol: String, _ title: String, _ detail: String) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: symbol).font(.title2).frame(width: 34, height: 34)
                .foregroundStyle(Color(nsColor: Theme.forest))
                .background(Color(nsColor: Theme.surface), in: Circle())
            VStack(alignment: .leading, spacing: 5) {
                Text(title).font(.title3.weight(.semibold))
                Text(detail).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
