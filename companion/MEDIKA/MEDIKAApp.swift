import SwiftUI

@main
struct MEDIKAApp: App {
    @Environment(\.scenePhase) private var phase
    @State private var session = UUID()
    var body: some Scene {
        WindowGroup {
            MEDIKARoot().id(session)
                .tint(Paper.teal)
                .privacySensitive()
                .overlay {
                    if phase != .active {
                        ZStack { Paper.base.ignoresSafeArea(); Wordmark() }
                    }
                }
                .onChange(of: phase) { _, new in
                    // Drop active transfers and plaintext before the next foreground.
                    // A deliberately saved visit copy requires a new unlock.
                    if new == .background { session = UUID() }
                }
        }
    }
}

enum Destination: Hashable {
    case privacy, library, scan, choose, overview, detail(SeriesID), transfer, visit
}

@MainActor
final class ReviewSession: ObservableObject {
    @Published var path: [Destination] = []
    @Published var categories = Set<HealthMeasure>()
    @Published var days = 30
    @Published var loading = false
    @Published var issue: String?
    @Published private(set) var series: [ReviewSeries] = []
    @Published private(set) var notes: [String] = []
    @Published private(set) var sample = false
    private var pending: Task<Void, Never>?

    var count: Int { series.reduce(0) { $0 + $1.rows.count } }

    func load() {
        guard !categories.isEmpty, !loading else { return }
        issue = nil
        loading = true
        let categories = categories, days = days
        pending = Task { [weak self] in
            do {
                let batch = try await HealthReader().read(categories, days: days)
                let series = await Task.detached(priority: .userInitiated) { ReviewSeries.make(batch.rows) }.value
                try Task.checkCancellation()
                guard let self else { return }
                self.loading = false
                guard !series.isEmpty else {
                    self.issue = batch.notes.count == 1 ? batch.notes.first :
                        "No readable results for this period. Check your sharing choices in Health or choose a longer period."
                    return
                }
                self.sample = false
                self.notes = batch.notes
                self.series = series
                self.path = [.overview]
            } catch {
                guard !Task.isCancelled, let self else { return }
                self.loading = false
                self.issue = (error as? HealthReader.Problem) == .unavailable ?
                    "Apple Health isn’t available here. You can still explore a sample." :
                    "Couldn’t open Health. Check access in Settings, then try again."
            }
        }
    }

    func showSample() {
        sample = true
        series = ReviewSeries.make(SampleReadings.make().rows)
        notes = []
        path = [.overview]
    }

    func clear(choose: Bool = false) {
        pending?.cancel()
        pending = nil
        loading = false
        issue = nil
        series = []
        notes = []
        sample = false
        path = choose ? [.choose] : []
    }
}

struct MEDIKARoot: View {
    @StateObject private var session = ReviewSession()
    var body: some View {
        NavigationStack(path: $session.path) {
            Welcome()
                .navigationDestination(for: Destination.self) { route in
                    switch route {
                    case .privacy: PrivacyNotes()
                    case .library: LabLibrary()
                    case .scan: TransferView(paper: true)
                    case .visit: VisitPocket()
                    case .choose: ChooseReadings()
                    case .overview: Overview()
                    case .detail(let id):
                        if let group = session.series.first(where: { $0.id == id }) { Details(series: group) }
                    case .transfer:
                        if !session.sample && !session.series.isEmpty { TransferView() }
                    }
                }
        }
        .environmentObject(session)
        .task { _ = await VisitStorage.shared.status() }
        .onChange(of: session.path) { _, path in if path.isEmpty { session.clear() } }
        .onDisappear { session.clear() }
    }
}
