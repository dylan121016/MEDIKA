import AVFoundation
import SwiftUI

@MainActor
final class SendSession: ObservableObject {
    enum Stage {
        case selection, camera, compare(Invitation), busy(String), done, failure(String)
    }
    @Published private(set) var stage: Stage = .selection
    @Published var picked = Set<HealthReading>()
    @Published var pages: ScanPacket?
    @Published var showCamera = false
    private var sender: TransferClient?
    private var timeout: Task<Void, Never>?
    private var permission: Task<Void, Never>?

    func openCamera(document: Bool = false) {
        guard document || pages != nil || !picked.isEmpty else { return }
        permission?.cancel()
        permission = Task { [weak self] in
            let allowed = await AVCaptureDevice.requestAccess(for: .video)
            guard let self, !Task.isCancelled else { return }
            if allowed, document { self.showCamera = true }
            else if allowed { self.stage = .camera }
            else { self.stage = .failure("Allow camera access for MEDIKA in Settings to scan a report or pairing code.") }
        }
    }

    func captured(_ result: Result<ScanPacket?, LinkProblem>) {
        guard showCamera else { return }
        showCamera = false
        switch result {
        case .success(let scan):
            if let scan { pages = scan }
        case .failure(let error): stage = .failure(error.localizedDescription)
        }
    }

    func received(_ result: QRScanner.Outcome) {
        guard case .camera = stage else { return }
        switch result {
        case .unavailable:
            stage = .failure("Camera unavailable. Check your camera permissions and try again.")
        case .found(let text):
            do {
                let code = try Invitation(scanning: text, purpose: pages == nil ? .health : .scan)
                stage = .compare(code)
                timeout = LocalLink.after(max(1, Int(code.expires) - Int(Date().timeIntervalSince1970))) { [weak self] in
                    self?.stage = .failure(LinkProblem.expired.localizedDescription)
                }
            } catch {
                let mode = pages == nil ? "Apple Health" : "Paper report"
                stage = .failure("Choose \(mode) in Receive from iPhone on your Mac, then show a new pairing code.")
            }
        }
    }

    func send() {
        guard case .compare(let code) = stage else { return }
        timeout?.cancel()
        let service = TransferClient()
        sender = service
        let payload: TransferClient.Payload = pages.map { .scan($0) } ?? .readings(HealthSnapshot(readings: Array(picked)))
        service.start(payload, invitation: code) { [weak self] event in
            guard let self else { return }
            switch event {
            case .searching: self.stage = .busy("Looking for your Mac…")
            case .sending: self.stage = .busy(self.pages == nil ? "Sending encrypted readings…" : "Sending encrypted pages…")
            case .awaitingApproval: self.stage = .busy(self.pages == nil ? "Review the readings on your Mac." : "Review the pages on your Mac.")
            case .saved:
                self.stage = .done
                self.picked.removeAll()
                self.pages = nil
            case .comparing, .report: self.reset()
            case .failure(let issue): self.stage = .failure(issue.localizedDescription)
            }
        }
    }

    func reset() {
        sender?.cancel()
        sender = nil
        timeout?.cancel()
        permission?.cancel()
        stage = .selection
    }
}

struct TransferView: View {
    @EnvironmentObject private var session: ReviewSession
    @StateObject private var transfer = SendSession()
    var paper = false
    @Environment(\.scenePhase) private var phase

    private var summary: String {
        if let pages = transfer.pages {
            return pages.pages.count == 1 ? "1 page" : "\(pages.pages.count) pages"
        }
        return transfer.picked.count == 1 ? "1 reading" : "\(transfer.picked.count) readings"
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                switch transfer.stage {
                case .selection where paper:
                    ScanReview(transfer: transfer)
                case .selection:
                    Editorial("Send to your Mac")
                    Text("Select a group or open it to pick individual readings. Your Mac gets only what you select, including dates, values, units and any lab details shown here.").hint()
                    ForEach(session.series) { series in
                        ReadingSelector(series: series, picked: $transfer.picked)
                    }
                    Text("On the Mac, open Add a record, choose the person and click Receive from iPhone. Both devices need to be on the same Wi-Fi.").hint()
                case .camera:
                    Editorial("Scan your Mac’s code")
                    Text(paper ? "In Receive from iPhone, choose Paper report and show the pairing code." : "In Receive from iPhone, choose Apple Health and show the pairing code.").hint()
                    QRScanner { [weak transfer] in transfer?.received($0) }
                        .aspectRatio(1, contentMode: .fit)
                        .clipShape(RoundedRectangle(cornerRadius: 22))
                        .accessibilityLabel("Camera looking for a MEDIKA code")
                    Text("You’ll confirm the code before anything is sent.").hint()
                case .compare(let invitation):
                    Editorial("Do the digits match?")
                    Text("Compare this code with the one next to the QR code on your Mac. Only send if both are identical.").hint()
                    Text(invitation.checkNumber)
                        .font(.system(size: 46, weight: .medium, design: .monospaced))
                        .minimumScaleFactor(0.6).lineLimit(1)
                        .frame(maxWidth: .infinity).padding(.vertical, 22).paper()
                    InlineNote(symbol: "lock", title: "\(summary) selected",
                               bodyText: "After you send, review the destination profile and approve or decline on your Mac.")
                case .busy(let status):
                    ProgressView().controlSize(.large).padding(.top, 36)
                    Editorial(status)
                    Text("Keep MEDIKA open on both devices. Only your Mac can confirm the save.").hint()
                case .done:
                    Image(systemName: "checkmark.circle").font(.largeTitle).foregroundStyle(Paper.teal)
                    if paper {
                        Editorial("Report received.")
                        Text("Your Mac confirmed it received the PDF. Open Add a record on your Mac to check the import. Compare each result with the paper before accepting it.").hint()
                    } else {
                        Editorial("Saved on your Mac.")
                        Text("Your Mac confirmed the transfer. You can see new readings in Health or ask MEDIKA about them there. Apple Health on this iPhone hasn’t been changed.").hint()
                    }
                case .failure(let issue):
                    Image(systemName: "exclamationmark.circle").font(.largeTitle).foregroundStyle(Paper.clay)
                    Editorial("Check this transfer")
                    Text(issue).foregroundStyle(Paper.quiet)
                }
            }.frame(maxWidth: 620, alignment: .leading).padding(20)
        }
        .frame(maxWidth: .infinity)
        .canvas()
        .dock {
            switch transfer.stage {
            case .selection where paper:
                ScanActions(transfer: transfer)
            case .selection:
                if transfer.picked.count > HealthSnapshot.maxReadings {
                    Text(LinkProblem.size.localizedDescription).hint()
                }
                Button {
                    transfer.openCamera()
                } label: {
                    Label(transfer.picked.isEmpty ? "Scan Mac code" : "Scan Mac code · \(summary)", systemImage: "qrcode.viewfinder")
                }
                .buttonStyle(Primary()).disabled(transfer.picked.isEmpty || transfer.picked.count > HealthSnapshot.maxReadings)
            case .camera:
                Button("Cancel scan") { transfer.reset() }.buttonStyle(Primary())
            case .compare:
                Button("Digits match · Send \(summary)") { transfer.send() }.buttonStyle(Primary())
                Button("Cancel") { transfer.reset() }.frame(minHeight: 34)
            case .busy:
                Text("Once the transfer arrives, decline on the Mac to discard it.").hint()
            case .done:
                Button("Finish and clear") { session.clear() }.buttonStyle(Primary())
            case .failure:
                Button(paper ? "Back to report" : "Back to selection") { transfer.reset() }.buttonStyle(Primary())
            }
        }
        .navigationTitle(paper ? "Paper report" : "Transfer").navigationBarTitleDisplayMode(.inline)
        .fullScreenCover(isPresented: $transfer.showCamera) {
            DocumentCamera { [weak transfer = transfer] in transfer?.captured($0) }
                .ignoresSafeArea()
        }
        .onDisappear { transfer.reset() }
        .onChange(of: phase) { _, status in
            if status == .background {
                transfer.reset()
                transfer.showCamera = false
                transfer.pages = nil
                transfer.picked.removeAll()
            }
        }
    }
}

private struct ReadingSelector: View {
    let series: ReviewSeries
    @Binding var picked: Set<HealthReading>
    @State private var expanded = false

    var body: some View {
        let count = series.rows.lazy.filter { picked.contains($0) }.count
        let all = count == series.rows.count
        VStack(spacing: 10) {
            HStack(spacing: 12) {
                Button {
                    if all { picked.subtract(series.rows) } else { picked.formUnion(series.rows) }
                } label: {
                    Checkmark(selected: all).frame(width: 38, height: 44)
                }
                .accessibilityLabel("\(all ? "Deselect" : "Select") all \(series.title)")
                Button {
                    expanded.toggle()
                } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 5) {
                            Text(series.title).font(.headline)
                            Text("\(count) of \(series.rows.count) selected").hint()
                        }
                        Spacer()
                        Image(systemName: expanded ? "chevron.up" : "chevron.down").foregroundStyle(Paper.teal)
                    }.contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityHint(expanded ? "Hide readings" : "Show readings")
            }
            if expanded {
                LazyVStack(alignment: .leading, spacing: 10) {
                    ForEach(series.rows.indices, id: \.self) { index in
                        let row = series.rows[index]
                        Divider()
                        Button {
                            if !picked.insert(row).inserted { picked.remove(row) }
                        } label: {
                            HStack(spacing: 12) {
                                Checkmark(selected: picked.contains(row)).frame(width: 38)
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(row.dateAndTime).hint()
                                    Text(row.displayValue).font(.headline)
                                    if let code = row.code { Text("LOINC \(code)").hint() }
                                    if let reference = row.reference { Text(reference).hint() }
                                    if let revision = row.revision { Text(revision.label).hint() }
                                    if let flag = row.flag { Text(flag.label).hint() }
                                }
                                Spacer()
                            }.contentShape(Rectangle())
                        }.buttonStyle(.plain).accessibilityValue(picked.contains(row) ? "Selected" : "Not selected")
                    }
                }
            }
        }.paper(14)
    }
}
