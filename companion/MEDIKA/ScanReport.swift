// A scan is separate from looking up a test name. These pages can travel to
// the Mac only through a paper invitation, after reviewing them on both sides.
import SwiftUI
import VisionKit

struct DocumentCamera: UIViewControllerRepresentable {
    typealias ResultHandler = @MainActor (Result<ScanPacket?, LinkProblem>) -> Void
    let finish: ResultHandler

    func makeCoordinator() -> Delegate { Delegate(finish) }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let camera = VNDocumentCameraViewController()
        camera.delegate = context.coordinator
        return camera
    }

    func updateUIViewController(_ controller: VNDocumentCameraViewController, context: Context) {}

    final class Delegate: NSObject, VNDocumentCameraViewControllerDelegate {
        private let handler: ResultHandler
        init(_ finish: @escaping ResultHandler) { handler = finish }

        private func finish(_ result: Result<ScanPacket?, LinkProblem>) {
            Task { @MainActor [handler] in handler(result) }
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
            finish(.success(nil))
        }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) {
            finish(.failure(.scanPage))
        }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController,
                                           didFinishWith scan: VNDocumentCameraScan) {
            guard (1...ScanPacket.maxPages).contains(scan.pageCount) else { finish(.failure(.scanSize)); return }
            do {
                let pages = try (0..<scan.pageCount).map { i in
                    try autoreleasepool { try DocumentCamera.render(scan.imageOfPage(at: i)) }
                }
                finish(.success(try ScanPacket(pages: pages)))
            } catch { finish(.failure(error as? LinkProblem ?? .scanPage)) }
        }
    }

    // Render upright pixels into a new, opaque page. Do not forward EXIF,
    // camera identifiers, embedded thumbnails, locations or original bytes.
    nonisolated static func render(_ image: UIImage) throws -> Data {
        let size = image.size
        guard size.width > 0, size.height > 0 else { throw LinkProblem.scanPage }
        let ratio = min(image.scale, CGFloat(ScanPacket.maxSide) / max(size.width, size.height))
        let bounds = CGRect(x: 0, y: 0, width: floor(size.width * ratio), height: floor(size.height * ratio))
        guard min(bounds.width, bounds.height) >= 64 else { throw LinkProblem.scanPage }
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        format.preferredRange = .standard
        return UIGraphicsImageRenderer(size: bounds.size, format: format).jpegData(withCompressionQuality: 0.91) { ctx in
            UIColor.white.setFill()
            ctx.fill(bounds)
            image.draw(in: bounds)
        }
    }
}


struct ScanReview: View {
    @ObservedObject var transfer: SendSession
    @State private var zoom: Page?

    private struct Page: Identifiable {
        let id: Int
        let image: UIImage
    }

    var body: some View {
        if let scan = transfer.pages {
            Editorial("Check each page.")
            Text("Everything in the frame will be shared, including names, IDs and barcodes. Check that the text is sharp and the entire report is for one person.").hint()
            LazyVStack(spacing: 18) {
                ForEach(scan.pages.indices, id: \.self) { index in
                    if let page = UIImage(data: scan.pages[index]) {
                        VStack(alignment: .leading, spacing: 8) {
                            HStack {
                                Text("Page \(index + 1) of \(scan.pages.count)").font(.headline)
                                Spacer()
                                Button(role: .destructive) {
                                    var pages = scan.pages
                                    pages.remove(at: index)
                                    transfer.pages = try? ScanPacket(pages: pages)
                                } label: {
                                    Label("Remove", systemImage: "trash").font(.subheadline)
                                        .frame(minHeight: 44)
                                }.accessibilityIdentifier("removeScan-\(index)")
                            }
                            Button {
                                zoom = Page(id: index, image: page)
                            } label: {
                                Image(uiImage: page).resizable().scaledToFit()
                                    .overlay(alignment: .bottomTrailing) {
                                        Image(systemName: "arrow.up.left.and.arrow.down.right")
                                            .foregroundStyle(Paper.teal)
                                            .padding(11).background(Paper.tint, in: Circle()).padding(8)
                                    }
                            }.accessibilityLabel("Enlarge page \(index + 1)")
                                .accessibilityIdentifier("zoomScan-\(index)")
                        }.paper(14)
                    }
                }
            }
            .sheet(item: $zoom) { page in
                NavigationStack {
                    PageZoom(image: page.image)
                        .navigationTitle("Page \(page.id + 1)").navigationBarTitleDisplayMode(.inline)
                        .toolbar {
                            ToolbarItem(placement: .confirmationAction) {
                                Button("Done") { zoom = nil }.accessibilityIdentifier("closeScanPage")
                            }
                        }
                }
            }
            InlineNote(symbol: "qrcode.viewfinder", title: "Ready on the Mac?",
                       bodyText: "Open Add a record, choose the person and click Receive from iPhone. Select Paper report and show the pairing code.")
        } else {
            Editorial("Bring a paper report into MEDIKA.")
            Text("Scan the page here, then review the results on your Mac. No photo library access needed.").hint()
            VStack(alignment: .leading, spacing: 18) {
                InlineNote(symbol: "doc.viewfinder", title: "One report, up to four pages",
                           bodyText: "Use bright, even light. Include the name, date, units and ranges. Keep other papers out of the frame.")
                Divider()
                InlineNote(symbol: "lock", title: "Review before sending",
                           bodyText: "MEDIKA keeps pages in memory while you’re here. Leaving the app clears them. Nothing is added to Photos.")
                Divider()
                InlineNote(symbol: "macbook", title: "Pair on the same Wi-Fi",
                           bodyText: "Choose Paper report in Receive from iPhone on your Mac. Compare the digits and confirm on both devices.")
            }.paper()
            if !VNDocumentCameraViewController.isSupported {
                Text("This device doesn’t support document scanning. You can still look up a test here or enter a result on your Mac.").hint()
            }
        }
    }
}

struct ScanActions: View {
    @ObservedObject var transfer: SendSession

    private var canScan: Bool {
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.arguments.contains("-MEDIKAPaperTest") { return false }
        #endif
        return VNDocumentCameraViewController.isSupported
    }

    var body: some View {
        if let pages = transfer.pages {
            Button {
                transfer.openCamera()
            } label: {
                Label("Scan Mac code · \(pages.pages.count) \(pages.pages.count == 1 ? "page" : "pages")",
                      systemImage: "qrcode.viewfinder")
            }
            .buttonStyle(Primary())
            .accessibilityIdentifier("pairScan")
            .disabled(!canScan)
            Button("Discard and start over", role: .destructive) { transfer.pages = nil }
                .frame(minHeight: 34).accessibilityIdentifier("discardScan")
        } else {
            Button {
                transfer.openCamera(document: true)
            } label: {
                Label("Scan a report", systemImage: "doc.viewfinder")
            }
            .buttonStyle(Primary()).accessibilityIdentifier("scanDocument")
            .disabled(!canScan)
            #if DEBUG && targetEnvironment(simulator)
            if ProcessInfo.processInfo.arguments.contains("-MEDIKAPaperTest") {
                Button("Review sample pages") {
                    transfer.pages = try? Self.fixture()
                }.accessibilityIdentifier("sampleScan")
            }
            #endif
        }
    }

    #if DEBUG && targetEnvironment(simulator)
    // Exercise the pixel renderer and review controls without asking for
    // camera or network access. Not present in a physical device build.
    private static func fixture() throws -> ScanPacket {
        let pages = try ["Ferritin      38 ng/mL", "Glucose      95 mg/dL"].map { line in
            let size = CGSize(width: 900, height: 1160)
            let image = UIGraphicsImageRenderer(size: size).image { ctx in
                UIColor.white.setFill()
                ctx.fill(CGRect(origin: .zero, size: size))
                for (i, text) in ["Example laboratory", "Sample report · May 6, 2026", line].enumerated() {
                    (text as NSString).draw(at: CGPoint(x: 64, y: 70 + 108 * i),
                                            withAttributes: [.font: UIFont.systemFont(ofSize: 44),
                                                             .foregroundColor: UIColor.black])
                }
            }
            return try DocumentCamera.render(image)
        }
        return try ScanPacket(pages: pages)
    }
    #endif
}

private struct PageZoom: UIViewRepresentable {
    let image: UIImage

    final class Coordinator: NSObject, UIScrollViewDelegate {
        let page = UIImageView()
        func viewForZooming(in scrollView: UIScrollView) -> UIView? { page }
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = UIScrollView()
        let page = context.coordinator.page
        page.image = image
        page.contentMode = .scaleAspectFit
        page.frame = scroll.bounds
        page.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        scroll.delegate = context.coordinator
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 6
        scroll.addSubview(page)
        return scroll
    }

    func updateUIView(_ view: UIScrollView, context: Context) {}
}
