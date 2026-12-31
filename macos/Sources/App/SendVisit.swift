import AppKit
import SwiftUI

struct VisitSelection {
    let ready: ReadyInfo
    let member: String
    let request: URLRequest
    let questions: [String]
    let includeName: Bool
    let includeProvider: Bool
    let count: Int

    init?(_ body: [String: Any], ready: ReadyInfo) {
        guard let member = body["member_id"] as? String, let ids = body["record_ids"] as? [String],
              let name = body["include_name"] as? Bool, let provider = body["include_provider"] as? Bool,
              let questions = body["questions"] as? [String], VisitCopy.validQuestions(questions),
              let request = NonceClient.visitRequest(origin: ready.origin, token: ready.token, memberId: member,
                                                     recordIds: ids, includeName: name, includeProvider: provider)
        else { return nil }
        self.ready = ready
        self.member = member
        self.request = request
        self.questions = questions
        includeName = name
        includeProvider = provider
        count = ids.count
    }

    func resolve() async -> (name: String, copy: VisitCopy)? {
        guard let name = await NonceClient.receivingProfile(origin: ready.origin, token: ready.token, memberId: member),
              let (status, bytes) = await NonceClient.send(request), status == 200,
              let report = try? JSONDecoder().decode(VisitCopy.Report.self, from: bytes),
              report.readings.count == count, report.name == (includeName ? name : nil),
              includeProvider || report.readings.allSatisfy({ $0.provider == nil }),
              let copy = try? VisitCopy(report: report, questions: questions).validated()
        else { return nil }
        return (name, copy)
    }
}

@MainActor
final class SendVisitSheet: ObservableObject {
    enum Stage {
        case loading, preview, starting, checking, sending
        case scanning(CGImage)
        case comparing(String)
        case issue(LinkProblem)
    }
    @Published private(set) var stage = Stage.loading
    @Published private(set) var copy: VisitCopy?
    @Published private(set) var name = ""
    private let selection: VisitSelection
    private let host = TransferHost()
    private var active = false
    private weak var window: NSWindow?
    private var message: [String: String] = [:]

    init(selection: VisitSelection) { self.selection = selection }

    func present(on parent: NSWindow, completion: @escaping @MainActor ([String: String]) -> Void) {
        let window = NSWindow(contentViewController: NSHostingController(rootView: SendVisitView(session: self)))
        window.styleMask = [.titled, .fullSizeContentView]
        window.title = "Take to iPhone"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isReleasedWhenClosed = false
        window.isRestorable = false
        self.window = window
        active = true
        parent.beginSheet(window) { [self] _ in
            host.finish(.declined)
            active = false
            copy = nil
            stage = .loading
            completion(message)
        }
        Task {
            let result = await selection.resolve()
            guard active else { return }
            guard let result else { fail(.profile); return }
            name = result.name
            copy = result.copy
            stage = .preview
        }
    }

    func start() {
        guard active, case .preview = stage else { return }
        stage = .starting
        host.start(purpose: .request) { [weak self] event in
            guard let self, self.active else { return }
            switch event {
            case .ready(let invitation):
                guard let image = ReceiveHealthSheet.qrImage(invitation) else { self.fail(.pairing); return }
                self.stage = .scanning(image)
            case .request(let code):
                guard case .scanning = self.stage else { self.fail(.pairing); return }
                self.stage = .comparing(code)
            case .opened:
                self.message = ["message": "Your iPhone received the report."]
                self.cancel()
            case .failure(let error): self.fail(error)
            case .preview, .scan: self.fail(.pairing)
            }
        }
    }

    func approve() {
        guard active, case .comparing = stage, let copy else { return }
        stage = .checking
        Task {
            let result = await selection.resolve()
            guard active, case .checking = stage else { return }
            guard let result, result.name == name, result.copy == copy else { fail(.profile); return }
            stage = .sending
            host.sendVisit(copy)
        }
    }

    private func fail(_ issue: LinkProblem) {
        host.finish(.failed)
        stage = .issue(issue)
        copy = nil
        name = ""
    }

    func cancel() {
        guard active else { return }
        active = false
        host.finish(.declined)
        copy = nil
        if let window { window.sheetParent?.endSheet(window) }
    }
}

private struct SendVisitView: View {
    @ObservedObject var session: SendVisitSheet
    @State private var matched = false
    private let accent = Color(nsColor: Theme.forest)

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            Label("Visit copy   /   iPhone", systemImage: "iphone").font(.headline).foregroundStyle(accent)
            Text("Take to iPhone").font(Font(Theme.fraunces(size: 28, weight: 520)))
            content.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            Divider()
            HStack {
                Button("Cancel") { session.cancel() }.keyboardShortcut(.cancelAction)
                Spacer()
                switch session.stage {
                case .preview:
                    Button("Show private code") { session.start() }.buttonStyle(.borderedProminent)
                case .comparing:
                    Button("Send report") { session.approve() }.disabled(!matched).buttonStyle(.borderedProminent)
                case .issue: EmptyView()
                default: Label("One encrypted copy", systemImage: "lock").foregroundStyle(.secondary)
                }
            }.controlSize(.large)
        }
        .padding(26)
        .frame(width: 538, height: 520)
        .foregroundStyle(Color(nsColor: Theme.ink))
        .tint(accent)
        .background(Color(nsColor: Theme.ivory))
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didHideNotification)) { _ in session.cancel() }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.sessionDidResignActiveNotification)) { _ in
            session.cancel()
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.willSleepNotification)) { _ in session.cancel() }
    }

    @ViewBuilder private var content: some View {
        switch session.stage {
        case .loading, .checking: ProgressView("Checking access to the selected results…")
        case .starting: ProgressView("Creating a private code…")
        case .sending: ProgressView("Waiting for the iPhone to confirm delivery…")
        case .issue(let problem):
            Label(problem == .profile ? "The profile or readings are no longer available as previewed. Check the selection and try again." :
                    problem.localizedDescription, systemImage: "exclamationmark.circle")
        case .preview:
            if let copy = session.copy {
                VStack(alignment: .leading, spacing: 12) {
                    Text("From \(session.name)’s records").font(.headline)
                    Text("Review everything that will go to the phone. Look for names in questions and readings. No other records are included.")
                    ScrollView {
                        VStack(alignment: .leading, spacing: 10) {
                            Text(copy.report.name.map { "Profile name included · " + $0 } ?? "Profile name omitted")
                                .fontWeight(.medium).foregroundStyle(accent)
                            ForEach(Array(copy.report.readings.enumerated()), id: \.offset) { _, entry in
                                Divider()
                                HStack(alignment: .firstTextBaseline) {
                                    Text(entry.title)
                                    Spacer()
                                    Text(entry.displayValue).fontWeight(.semibold)
                                }
                                Text([entry.date ?? "Date unknown", entry.reference.map { "Range " + $0 },
                                      entry.flag?.label, entry.revision?.label, entry.provider, entry.loinc.map { "LOINC " + $0 }]
                                    .compactMap { $0 }.joined(separator: " · "))
                                    .font(.callout).foregroundStyle(.secondary)
                            }
                            if !copy.questions.isEmpty {
                                Divider()
                                Text("Your questions").font(.headline)
                                ForEach(Array(copy.questions.enumerated()), id: \.offset) { _, question in Text(question) }
                            }
                        }.frame(maxWidth: .infinity, alignment: .leading).padding(15)
                    }.background(Color(nsColor: Theme.surface), in: RoundedRectangle(cornerRadius: 12))
                    Text("The phone can keep this copy after your Mac locks. Only send to a device you trust.")
                        .font(.callout).foregroundStyle(.secondary)
                }
            }
        case .scanning(let image):
            VStack(spacing: 10) {
                Text("On the same Wi-Fi network, open MEDIKA on your iPhone and choose “Take to a visit”.")
                    .multilineTextAlignment(.center)
                Image(decorative: image, scale: 1).interpolation(.none).resizable().scaledToFit()
                    .frame(width: 218, height: 218).padding(12)
                    .background(.white, in: RoundedRectangle(cornerRadius: 14))
                    .accessibilityLabel("Private pairing code to scan with MEDIKA on iPhone")
                Text("Keep the code private. It expires in 3 minutes.").font(.callout).foregroundStyle(.secondary)
            }.frame(maxWidth: .infinity)
        case .comparing(let code):
            VStack(alignment: .leading, spacing: 18) {
                Label("Confirm the receiving phone", systemImage: "lock").font(.headline).foregroundStyle(accent)
                Text("Compare all six digits with the phone in front of you. Cancel if they differ or you didn’t request this transfer.")
                Text(code).font(.system(size: 42, weight: .medium, design: .monospaced))
                    .frame(maxWidth: .infinity).padding(.vertical, 20)
                    .background(Color(nsColor: Theme.surface), in: RoundedRectangle(cornerRadius: 14))
                if let copy = session.copy {
                    Text("\(session.name) · \(copy.report.readings.count) readings · \(copy.questions.count) questions")
                        .font(.headline)
                }
                Toggle("I checked the digits on my iPhone and they match", isOn: $matched)
            }
        }
    }
}
