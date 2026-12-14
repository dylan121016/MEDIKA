import AppKit
import SwiftUI

/// This sheet owns the entire session. The web view receives only the
/// outcome. It cannot list names, choose a file or supply a folder path.
@MainActor
final class FolderSheet: ObservableObject {
    typealias Item = ReportFolder.Item
    @Published private(set) var files = [Item]()
    @Published private(set) var name = ""
    @Published private(set) var error: String?
    @Published private(set) var sending = false
    @Published private(set) var watching = false
    @Published private(set) var selection = Set<Item>()
    private let ready: ReadyInfo
    private let memberId: String
    private let folder: ReportFolder
    private weak var sheet: NSWindow?
    private var task: Task<Void, Never>?
    private var active = false
    private var submitted = 0
    private var sent = Set<Item>()

    var folderName: String { folder.name }

    init(folder: ReportFolder, memberId: String, ready: ReadyInfo) {
        self.folder = folder
        self.memberId = memberId
        self.ready = ready
    }

    func present(on parent: NSWindow, completion: @escaping @MainActor ([String: String]) -> Void) {
        let window = NSWindow(contentViewController: NSHostingController(rootView: FolderView(session: self)))
        window.styleMask = [.titled, .fullSizeContentView]
        window.title = "Report folder"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isReleasedWhenClosed = false
        window.isRestorable = false
        sheet = window
        active = true
        parent.beginSheet(window) { [self] _ in
            active = false
            task?.cancel()
            if submitted > 0 {
                completion(["message": submitted == 1 ? "One file sent for import. Check its progress below." :
                    "\(submitted) files sent for import. Check their progress below."])
            } else {
                completion([:])
            }
        }
        watch()
    }

    private func profileAvailable() async -> Bool {
        let person = await NonceClient.receivingProfile(origin: ready.origin, token: ready.token, memberId: memberId)
        guard active, !Task.isCancelled else { return false }
        guard let person, name.isEmpty || person == name else {
            files = []
            selection = []
            name = ""
            watching = false
            sending = false
            error = "The profile is no longer available. Close this window and choose an unlocked profile."
            return false
        }
        name = person
        return true
    }

    private func watch() {
        task = Task { [self] in
            while active, !Task.isCancelled {
                guard await profileAvailable() else { return }
                do {
                    let list = try await Task.detached(priority: .utility) { [folder] in
                        try folder.entries()
                    }.value
                    guard active, !Task.isCancelled else { return }
                    let visible = list.filter { !sent.contains($0) }
                    if files != visible {
                        files = visible
                        let old = selection.count
                        selection.formIntersection(visible)
                        if selection.count < old {
                            error = "A selected file changed or moved. Check the list again."
                        }
                    }
                    watching = true
                } catch {
                    guard active, !Task.isCancelled else { return }
                    watching = false
                    files = []
                    selection = []
                    self.error = (error as? ReportFolder.Problem)?.message ?? ReportFolder.Problem.unavailable.message
                    return
                }
                do { try await Task.sleep(for: .seconds(5)) } catch { return }
            }
        }
    }

    func toggle(_ item: Item, on: Bool) {
        guard active, !sending, files.contains(item) else { return }
        if on && selection.count < 20 { selection.insert(item) }
        if !on { selection.remove(item) }
    }

    func submit() {
        guard active, watching, !sending, !selection.isEmpty, selection.count <= 20 else { return }
        let chosen = files.filter { selection.contains($0) }
        task?.cancel()
        sending = true
        watching = false
        error = nil
        task = Task { [self] in
            for file in chosen {
                guard await profileAvailable() else { return }
                do {
                    let request = try await Task.detached(priority: .userInitiated) { [folder, memberId, ready] in
                        let data = try folder.read(file)
                        return NonceClient.reportRequest(origin: ready.origin, token: ready.token, memberId: memberId,
                                                         filename: file.name, file: data)
                    }.value
                    guard active, !Task.isCancelled else { return }
                    guard let request, let (status, _) = await NonceClient.send(request), status == 202 else {
                        throw ReportFolder.Problem.unreadable
                    }
                    sent.insert(file)
                    submitted += 1
                    selection.remove(file)
                } catch {
                    guard active, !Task.isCancelled else { return }
                    self.error = (error as? ReportFolder.Problem)?.message ?? ReportFolder.Problem.unreadable.message
                    sending = false
                    watch()
                    return
                }
            }
            cancel()
        }
    }

    func cancel() {
        guard active else { return }
        active = false
        task?.cancel()
        if let sheet { sheet.sheetParent?.endSheet(sheet) }
    }
}

private struct FolderView: View {
    @ObservedObject var session: FolderSheet

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label { Text(verbatim: session.folderName).lineLimit(1).truncationMode(.middle) }
                icon: { Image(systemName: "folder") }
                .font(.headline).foregroundStyle(Color(nsColor: Theme.forest))
            Text("Choose reports to add").font(Font(Theme.fraunces(size: 27, weight: 520)))
            if !session.name.isEmpty {
                Text("For \(session.name) · Only the files you select will be read.")
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let message = session.error {
                Label(message, systemImage: "exclamationmark.circle").foregroundStyle(.secondary)
            }
            Group {
                if session.files.isEmpty {
                    VStack(spacing: 9) {
                        if session.watching {
                            Image(systemName: "tray").font(.largeTitle)
                            Text("Waiting for reports").font(.headline)
                            Text("Save a report in this folder and it will appear here.")
                        } else if session.error == nil { ProgressView("Checking folder…") }
                    }.foregroundStyle(.secondary)
                } else {
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 0) {
                            ForEach(session.files) { file in
                                row(file)
                                Divider()
                            }
                        }.padding(.horizontal, 15)
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color(nsColor: Theme.surface), in: RoundedRectangle(cornerRadius: 13))
            Text("Checks this folder every 5 seconds while this window is open. PDFs, photos, spreadsheets, HL7, text, JSON, XML and ZIP files up to 32 MB. Subfolders and online-only files are skipped.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Label("Originals stay in place", systemImage: "lock").foregroundStyle(.secondary)
                Spacer()
                Button("Close") { session.cancel() }.keyboardShortcut(.cancelAction).disabled(session.sending)
                Button(session.sending ? "Adding…" : session.selection.isEmpty ? "Add selected" :
                        "Add \(session.selection.count) selected") { session.submit() }
                    .buttonStyle(.borderedProminent)
                    .disabled(session.sending || !session.watching || session.selection.isEmpty)
            }.controlSize(.large)
        }
        .padding(26)
        .frame(width: 560, height: 492)
        .foregroundStyle(Color(nsColor: Theme.ink))
        .tint(Color(nsColor: Theme.forest))
        .background(Color(nsColor: Theme.ivory))
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didHideNotification)) { _ in session.cancel() }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.sessionDidResignActiveNotification)) { _ in
            session.cancel()
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.willSleepNotification)) { _ in session.cancel() }
    }

    private func row(_ file: ReportFolder.Item) -> some View {
        let selected = session.selection.contains(file)
        return Toggle(isOn: Binding(get: { selected }, set: { session.toggle(file, on: $0) })) {
            VStack(alignment: .leading, spacing: 4) {
                Text(verbatim: file.name).fontWeight(.medium).lineLimit(2).truncationMode(.middle).help(file.name)
                Text(file.date.formatted(date: .abbreviated, time: .shortened) + " · " +
                     ByteCountFormatter.string(fromByteCount: Int64(file.size), countStyle: .file))
                    .font(.callout).foregroundStyle(.secondary)
            }.padding(.leading, 5)
        }
        .toggleStyle(.checkbox)
        .padding(.vertical, 10)
        .disabled(session.sending || (!selected && session.selection.count >= 20))
    }
}
