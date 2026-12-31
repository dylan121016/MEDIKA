import AVFoundation
import SwiftUI
import VisionKit

struct LabLibrary: View {
    @State private var query = ""
    @State private var scan = false
    @State private var suggestion: String?
    @State private var note: String?
    @State private var permission: Task<Void, Never>?
    @FocusState private var typing: Bool

    var body: some View {
        let results = LabGlossary.search(query)
        VStack(spacing: 0) {
            input.padding(.horizontal, 20).padding(.vertical, 12)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 14) {
                    if query.isEmpty { intro }
                    if let note {
                        Label(note, systemImage: "info.circle").hint()
                    }
                    if results.isEmpty {
                        InlineNote(symbol: "magnifyingglass", title: "No matches",
                                   bodyText: "Check the spelling or try a shorter name from your report.")
                    } else {
                        Text(results.count == 1 ? "1 test" : "\(results.count) tests")
                            .font(.subheadline.weight(.medium)).foregroundStyle(Paper.quiet)
                        ForEach(results) { entry in row(entry) }
                    }
                }.padding(.horizontal, 20).padding(.vertical, 10)
            }
            .scrollDismissesKeyboard(.immediately)
            .id(query)
        }
        .frame(maxWidth: 620)
        .frame(maxWidth: .infinity)
        .canvas()
        .navigationTitle("Lab library").navigationBarTitleDisplayMode(.inline)
        .onDisappear { permission?.cancel() }
        .fullScreenCover(isPresented: $scan) {
            ScanSheet { outcome in
                scan = false
                switch outcome {
                case .cancel: return
                case .unavailable:
                    note = "Camera unavailable. You can still type a test name."
                case .matched(let name):
                    if let name {
                        suggestion = name
                        query = name
                        note = "Possible match. Check the name against your report before opening it."
                    } else {
                        note = "No clear match. Tap just the printed name or type it above."
                    }
                }
            }
        }
    }

    private var input: some View {
        HStack(spacing: 10) {
            Image(systemName: "magnifyingglass").foregroundStyle(Paper.quiet).accessibilityHidden(true)
            TextField("Test, LOINC code or keyword", text: $query)
                .focused($typing).textInputAutocapitalization(.never).autocorrectionDisabled()
                .submitLabel(.search)
                .onChange(of: query) { _, value in
                    if value != suggestion {
                        note = nil
                        suggestion = nil
                    }
                }
                .accessibilityIdentifier("libraryQuery")
            if !query.isEmpty {
                Button { query = "" } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(Paper.quiet)
                        .frame(minWidth: 36, minHeight: 44)
                }.accessibilityLabel("Clear search")
            }
        }.frame(minHeight: 44).paper(8)
    }

    private var intro: some View {
        VStack(alignment: .leading, spacing: 10) {
            Editorial("What does it measure?", size: 27)
            Text("Browse offline. Try A1c, iron or kidney. The definitions are general and don’t interpret a personal result.").hint()
            if DataScannerViewController.isSupported {
                Button {
                    typing = false
                    note = nil
                    permission?.cancel()
                    permission = Task {
                        let allowed = await AVCaptureDevice.requestAccess(for: .video)
                        guard !Task.isCancelled else { return }
                        if !allowed {
                            note = "Allow camera access in Settings to scan a name. You can still type it above."
                        } else if !DataScannerViewController.isAvailable {
                            note = "Camera unavailable. You can still type a test name."
                        } else {
                            scan = true
                        }
                    }
                } label: {
                    Label("Scan a test name", systemImage: "text.viewfinder")
                        .font(.headline).foregroundStyle(Paper.teal).frame(minHeight: 44)
                }
            }
        }
    }

    private func row(_ entry: LabGlossary.Definition) -> some View {
        NavigationLink {
            LibraryDetail(entry: entry)
        } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 5) {
                    Text(entry.title).font(.headline)
                    Text(LocalizedStringKey(entry.what)).font(.subheadline).foregroundStyle(Paper.quiet).lineLimit(2)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.subheadline.bold()).foregroundStyle(Paper.arrow)
            }.paper(16)
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("guide-\(entry.title)")
    }
}

private struct LibraryDetail: View {
    let entry: LabGlossary.Definition

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Tag(text: "Test definition", symbol: "book.closed")
                Editorial(entry.title)
                Text(LocalizedStringKey(entry.what)).fixedSize(horizontal: false, vertical: true)
                if let guide = entry.guide {
                    OfflineGuide(guide: guide)
                    InlineNote(symbol: "bubble.left", title: "A question to ask", bodyText: guide.question)
                }
                if !entry.codes.isEmpty {
                    Text("LOINC  " + entry.codes.joined(separator: ", ")).hint()
                }
                Text("Confirm the name, units and reference range on your own report. Ask a clinician what your result means for you.").hint()
            }
            .frame(maxWidth: 620, alignment: .leading)
            .padding(20)
        }
        .frame(maxWidth: .infinity)
        .canvas().navigationTitle("Lab library").navigationBarTitleDisplayMode(.inline)
    }
}

/// Only a verified dictionary title leaves the delegate. The camera never
/// writes into the search field directly or feeds a Health reading.
private struct ScanSheet: View {
    enum Outcome { case matched(String?), cancel, unavailable }
    let done: (Outcome) -> Void
    var body: some View {
        NavigationStack {
            VStack(spacing: 12) {
                Text("Tap a highlighted test name. MEDIKA looks it up on your iPhone without saving the image or importing results.")
                    .hint().padding(.horizontal, 20)
                NameScanner(done: done)
                    .accessibilityLabel("Camera looking for a printed test name")
            }
            .canvas().navigationTitle("Scan a test name").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { done(.cancel) } }
            }
        }
    }
}

private struct NameScanner: UIViewControllerRepresentable {
    let done: (ScanSheet.Outcome) -> Void

    @MainActor final class Delegate: NSObject, DataScannerViewControllerDelegate {
        var receive: ((ScanSheet.Outcome) -> Void)?
        init(_ receive: @escaping (ScanSheet.Outcome) -> Void) { self.receive = receive }

        func finish(_ outcome: ScanSheet.Outcome) {
            let callback = receive
            receive = nil
            callback?(outcome)
        }

        func dataScanner(_ dataScanner: DataScannerViewController, didTapOn item: RecognizedItem) {
            if case .text(let text) = item {
                finish(.matched(LabGlossary.scannedTitle(text.transcript)))
            }
        }

        func dataScanner(_ dataScanner: DataScannerViewController,
                         becameUnavailableWithError error: DataScannerViewController.ScanningUnavailable) {
            finish(.unavailable)
        }
    }

    func makeCoordinator() -> Delegate { Delegate(done) }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(
            recognizedDataTypes: [.text(languages: ["en-US"])],
            qualityLevel: .accurate, recognizesMultipleItems: true, isHighlightingEnabled: true)
        let delegate = context.coordinator
        scanner.delegate = delegate
        Task { @MainActor [weak scanner] in
            guard delegate.receive != nil, let scanner else { return }
            do { try scanner.startScanning() } catch { delegate.finish(.unavailable) }
        }
        return scanner
    }

    func updateUIViewController(_ scanner: DataScannerViewController, context: Context) {}
    static func dismantleUIViewController(_ scanner: DataScannerViewController, coordinator: Delegate) {
        coordinator.receive = nil
        scanner.delegate = nil
        scanner.stopScanning()
    }
}
