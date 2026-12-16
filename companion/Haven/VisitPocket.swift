import AVFoundation
import SwiftUI

@MainActor
final class PocketSession: ObservableObject {
    enum Stage {
        case home, camera, connecting, compare(String), opened(VisitCopy)
    }
    @Published private(set) var stage = Stage.home
    @Published private(set) var stored: VisitStorage.Status?
    @Published private(set) var sample = false
    @Published private(set) var busy = false
    @Published private(set) var issue: String?
    private var task: Task<Void, Never>?
    private var client: TransferClient?

    func reset() {
        task?.cancel()
        task = nil
        client?.cancel()
        client = nil
        stage = .home
        issue = nil
        sample = false
        busy = false
    }

    func refresh() async {
        let status = await VisitStorage.shared.status()
        guard !Task.isCancelled else { return }
        stored = status
    }

    func scan() {
        guard !busy, stored == .empty else { return }
        issue = nil
        busy = true
        task = Task { [weak self] in
            let allowed = await AVCaptureDevice.requestAccess(for: .video)
            guard let self, !Task.isCancelled else { return }
            self.busy = false
            if allowed { self.stage = .camera }
            else { self.issue = "Allow camera access for MEDIKA in Settings to scan your Mac’s code." }
        }
    }

    func receive(_ result: QRScanner.Outcome) {
        guard case .camera = stage else { return }
        guard case .found(let text) = result else {
            reset()
            issue = "Camera unavailable. Check access in Settings and try again."
            return
        }
        guard let invitation = try? Invitation(scanning: text, purpose: .request) else {
            reset()
            issue = "Scan a current code from Take to iPhone in the Mac report preview."
            return
        }
        let service = TransferClient()
        client = service
        stage = .connecting
        service.requestVisit(invitation: invitation) { [weak self] event in
            guard let self else { return }
            switch event {
            case .comparing(let digits): self.stage = .compare(digits)
            case .report(let report):
                self.client = nil
                self.stage = .opened(report)
            case .failure(let issue):
                self.reset()
                self.issue = (issue == .notSaved ? LinkProblem.unconfirmed : issue).localizedDescription
            case .searching, .sending: break
            case .awaitingApproval, .saved: self.reset()
            }
        }
    }

    func unlock() {
        guard case .saved = stored, !busy else { return }
        issue = nil
        busy = true
        task = Task { [weak self] in
            do {
                let (report, until) = try await VisitStorage.shared.open()
                guard let self, !Task.isCancelled else { return }
                self.busy = false
                self.stored = .saved(until: until)
                self.stage = .opened(report)
            } catch { await self?.failed(error) }
        }
    }

    func keep() {
        guard !sample, stored == .empty, case .opened(let copy) = stage, !busy else { return }
        issue = nil
        busy = true
        task = Task { [weak self] in
            do {
                let until = try await VisitStorage.shared.keep(copy)
                guard let self, !Task.isCancelled else { return }
                self.busy = false
                self.stored = .saved(until: until)
            } catch { await self?.failed(error) }
        }
    }

    func remove() {
        guard !busy else { return }
        reset()
        busy = true
        task = Task { [weak self] in
            do {
                try await VisitStorage.shared.remove()
                guard let self, !Task.isCancelled else { return }
                self.busy = false
                self.stored = .empty
            } catch { await self?.failed(error) }
        }
    }

    private func failed(_ error: Error) async {
        guard !Task.isCancelled else { return }
        issue = ((error as? VisitStorageError) ?? .unavailable).localizedDescription
        busy = false
        await refresh()
    }

    func example() {
        guard !busy else { return }
        reset()
        sample = true
        stage = .opened(VisitCopy(report: .init(name: nil, readings: [
            .init(title: "Ferritin", date: "2026-08-06", value: "38", unit: "ng/mL",
                  reference: "15–150", flag: .normal, provider: nil, loinc: "2276-4"),
            .init(title: "Ferritin", date: "2026-01-17", value: "24", unit: "ng/mL",
                  reference: "15–150", flag: .normal, provider: nil, loinc: "2276-4")
        ]), questions: [NSLocalizedString("What can we learn from the change in ferritin?", comment: ""),
                         NSLocalizedString("Which other results should we look at together?", comment: ""),
                         NSLocalizedString("When should I check again?", comment: "")]))
    }
}

struct VisitPocket: View {
    @StateObject private var session = PocketSession()
    @State private var confirmRemoval = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                content
                if let issue = session.issue {
                    InlineNote(symbol: "exclamationmark.circle", title: "Check this", bodyText: issue)
                }
            }.padding(22).frame(maxWidth: 620, alignment: .leading)
        }
        .frame(maxWidth: .infinity)
        .canvas().navigationTitle("Visit copy").navigationBarTitleDisplayMode(.inline)
        .dock { actions }
        .confirmationDialog("Remove the visit copy from this iPhone?", isPresented: $confirmRemoval, titleVisibility: .visible) {
            Button("Remove copy", role: .destructive) { session.remove() }
            Button("Cancel", role: .cancel) { }
        } message: {
            Text("The original readings and questions on your Mac stay unchanged.")
        }
        .task { await session.refresh() }
        .task(id: expiry) {
            guard let expiry else { return }
            do { try await Task.sleep(for: .seconds(min(VisitStorage.lifetime, max(0, expiry.timeIntervalSinceNow)))) }
            catch { return }
            guard !Task.isCancelled else { return }
            session.reset()
            await session.refresh()
        }
        .onDisappear { session.reset() }
    }

    private var expiry: Date? {
        if case .saved(let date) = session.stored { return date }
        return nil
    }

    @ViewBuilder private var content: some View {
        switch session.stage {
        case .home:
            Editorial("Take to a visit")
            switch session.stored {
            case .none: ProgressView()
            case .saved(let until):
                InlineNote(symbol: "lock.fill", title: "One protected report", bodyText:
                    "Use Face ID, Touch ID or your device passcode to open it. It expires \(until.formatted(date: .abbreviated, time: .shortened)).")
                Text("Your Mac’s records may have changed since you saved this copy. Remove it here to receive a new one.").hint()
                deletionNote
            case .unavailable:
                Text("MEDIKA couldn’t read the saved copy. Unlock your device or remove the copy to start over.").hint()
            case .empty:
                Text("Bring results and questions from your Mac. Read them here offline.").foregroundStyle(Paper.quiet)
                VStack(alignment: .leading, spacing: 17) {
                    step("1", "Select readings", "On your Mac, select results in Health and choose Prepare a report.")
                    Divider()
                    step("2", "Add questions", "Choose Visit questions, then Take to iPhone to see a private code.")
                    Divider()
                    step("3", "Pair once", "Use the same Wi-Fi. Scan the code and compare the digits before sending.")
                }.paper()
                Label("The copy is temporary unless you save it.", systemImage: "lock").hint()
            }
        case .camera:
            Editorial("Scan the private code")
            Text("Use the code shown in Take to iPhone on your Mac. Keep it private.").hint()
            QRScanner { [weak session] in session?.receive($0) }
                .aspectRatio(1, contentMode: .fit).clipShape(RoundedRectangle(cornerRadius: 22))
                .accessibilityLabel("Camera looking for a MEDIKA visit code")
        case .connecting:
            ProgressView().controlSize(.large)
            Editorial("Looking for your Mac…")
            Text("Keep both devices on the same Wi-Fi and leave MEDIKA open.").hint()
        case .compare(let code):
            Editorial("Compare the digits")
            Text("Check that this matches your Mac, then choose Send report on the Mac. Cancel if any digits differ.")
            Text(code).font(.system(size: 46, weight: .medium, design: .monospaced))
                .minimumScaleFactor(0.6).lineLimit(1).frame(maxWidth: .infinity).padding(.vertical, 22).paper()
            Label("Waiting for your approval", systemImage: "lock").hint()
        case .opened(let copy):
            if session.sample {
                Tag(text: "Fictional example", symbol: "sparkles")
            } else if let expiry {
                Tag(text: "Protected until \(expiry.formatted(date: .abbreviated, time: .shortened))", symbol: "lock")
            } else {
                Tag(text: "Clears when you leave", symbol: "clock")
            }
            VisitPage(copy: copy)
            if !session.sample {
                if expiry == nil {
                    Text("To keep one encrypted copy here for seven days, set a device passcode. Anyone who can unlock this device can also open the copy.").hint()
                }
                deletionNote
            }
        }
    }

    private var deletionNote: some View {
        Text("MEDIKA removes an expired copy the next time it opens. This copy stays separate from Apple Health and your Mac’s vault.").hint()
    }

    @ViewBuilder private var actions: some View {
        if session.busy {
            ProgressView()
        } else {
            switch session.stage {
            case .home:
                switch session.stored {
                case .none: EmptyView()
                case .saved:
                    Button("Unlock report") { session.unlock() }.buttonStyle(Primary())
                    remove
                case .unavailable: remove
                case .empty:
                    Button("Scan Mac code") { session.scan() }.buttonStyle(Primary())
                        .accessibilityIdentifier("scanVisit")
                    Button("Explore a sample visit") { session.example() }
                        .font(.headline).frame(minHeight: 44).accessibilityIdentifier("sampleVisit")
                }
            case .opened:
                if !session.sample && session.stored == .empty {
                    Button("Keep for 7 days") { session.keep() }.buttonStyle(Primary())
                    Button("Close without saving") { session.reset() }.font(.headline)
                } else {
                    Button(session.sample ? "Close sample" : "Lock report") { session.reset() }
                        .buttonStyle(Primary()).accessibilityIdentifier("closeVisit")
                    if !session.sample { remove }
                }
            default:
                Button("Cancel") { session.reset() }.font(.headline).frame(minHeight: 44)
            }
        }
    }

    private var remove: some View {
        Button("Remove copy", role: .destructive) { confirmRemoval = true }.font(.headline).frame(minHeight: 44)
    }

    private func step(_ number: String, _ title: String, _ detail: String) -> some View {
        HStack(alignment: .top, spacing: 13) {
            Text(number).font(.headline).foregroundStyle(Paper.teal).frame(width: 31, height: 31)
                .background(Paper.tint, in: Circle()).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.headline)
                Text(detail).hint()
            }
        }
    }
}

// Only the checked indexes live in the view. They never edit the Mac report.
private struct VisitPage: View {
    let copy: VisitCopy
    @State private var discussed: Set<Int> = []

    var body: some View {
        Editorial(copy.report.name ?? "My visit")
        if !copy.questions.isEmpty {
            VStack(alignment: .leading, spacing: 13) {
                HStack {
                    Text("Questions").font(.title3.weight(.semibold))
                    Spacer()
                    Text("\(discussed.count) of \(copy.questions.count)").font(.subheadline.monospacedDigit())
                        .foregroundStyle(Paper.teal)
                }
                ForEach(Array(copy.questions.enumerated()), id: \.offset) { index, question in
                    if index > 0 { Divider() }
                    Button {
                        if discussed.contains(index) { discussed.remove(index) }
                        else { discussed.insert(index) }
                    } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 12) {
                            Image(systemName: discussed.contains(index) ? "checkmark.circle.fill" : "circle")
                                .foregroundStyle(Paper.teal).font(.title3)
                            Text(question).foregroundStyle(Paper.ink).multilineTextAlignment(.leading)
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 0)
                        }.frame(minHeight: 44).contentShape(Rectangle())
                    }.buttonStyle(.plain)
                        .accessibilityLabel(question)
                        .accessibilityValue(discussed.contains(index) ? "Discussed" : "To discuss")
                        .accessibilityIdentifier("visit-question-\(index)")
                }
                Text("Checkmarks reset when you close this page.").hint()
            }.paper()
        }
        VStack(alignment: .leading, spacing: 14) {
            Text("Selected results").font(.title3.weight(.semibold))
            ForEach(Array(copy.report.readings.enumerated()), id: \.offset) { i, entry in
                if i > 0 { Divider() }
                VStack(alignment: .leading, spacing: 7) {
                    Text(LocalizedStringKey(entry.title)).font(.headline)
                    Text(entry.date.flatMap(HealthReading.calendarDate)?.formatted(date: .long, time: .omitted) ?? "Date unknown").hint()
                    ViewThatFits(in: .horizontal) {
                        HStack { value(entry); Spacer(); flag(entry) }
                        VStack(alignment: .leading, spacing: 7) { value(entry); flag(entry) }
                    }
                    if let revision = entry.revision { Text(revision.label).hint() }
                    if let range = entry.reference { Text(range).hint() }
                    if let provider = entry.provider { Text(provider).hint() }
                    if let loinc = entry.loinc { Text("LOINC \(loinc)").hint() }
                }.accessibilityElement(children: .combine)
            }
        }.paper()
        Text("A personal copy in the original units. MEDIKA may calculate flags. Check the original report and ask your clinician before making care decisions.").hint()
    }

    private func value(_ entry: VisitCopy.Entry) -> some View {
        Text(entry.displayValue).font(.title3.weight(.semibold).monospacedDigit())
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func flag(_ entry: VisitCopy.Entry) -> some View {
        if let flag = entry.flag { Tag(text: flag.label, symbol: flag == .normal ? nil : "diamond.fill", flagged: flag != .normal) }
    }
}
