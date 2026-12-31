import SwiftUI

struct Welcome: View {
    @EnvironmentObject private var session: ReviewSession
    @Environment(\.dynamicTypeSize) private var typeSize
    private static let example = ReviewSeries.make(SampleReadings.make().rows).first { $0.title == "Ferritin" }!

    var body: some View {
        GeometryReader { proxy in
            content(compact: proxy.size.height < 620 || proxy.size.width < 375)
        }
        .canvas()
        .dock {
            NavigationLink(value: Destination.choose) {
                HStack {
                    Text("Choose Health data")
                    Image(systemName: "arrow.right")
                }
            }.buttonStyle(Primary()).accessibilityIdentifier("chooseHealth")
            Button("Explore a sample") { session.showSample() }
                .font(.headline).frame(minHeight: 36)
                .accessibilityIdentifier("sample")
        }
        .toolbar(.hidden, for: .navigationBar)
    }

    private func content(compact: Bool) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: compact ? 10 : 18) {
                HStack {
                    Wordmark()
                    Spacer()
                    NavigationLink(value: Destination.privacy) {
                        Tag(text: "Privacy", symbol: "lock")
                    }.accessibilityLabel("How privacy works")
                }.padding(.bottom, compact ? 0 : 4)
                VStack(alignment: .leading, spacing: compact ? 8 : 12) {
                    Editorial("Understand your\nlab results.", size: compact ? 32 : 38)
                    Text(compact ? "Read a report or explore Apple Health." : "Read a paper report, see what’s changed in Apple Health or prepare for a visit.")
                        .foregroundStyle(Paper.quiet)
                        .fixedSize(horizontal: false, vertical: true)
                }
                NavigationLink {
                    ExampleDetail()
                } label: {
                    exampleCard(compact: compact)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Explore an example ferritin result")
                let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 10)) : AnyLayout(HStackLayout(alignment: .top, spacing: 9))
                layout {
                    action(.library, "book.closed", "Look up a test", "library")
                    action(.scan, "doc.viewfinder", "Scan a report", "scan")
                    action(.visit, "list.clipboard", "Take to a visit", "visit")
                }
            }.padding(.horizontal, 22).padding(.top, compact ? 8 : 14).padding(.bottom, 20)
                .frame(maxWidth: 620)
        }
        .frame(maxWidth: .infinity)
        .scrollBounceBehavior(.basedOnSize)
    }

    private func action(_ destination: Destination, _ symbol: String, _ title: String, _ id: String) -> some View {
        let localized = NSLocalizedString(title, comment: "")
        return NavigationLink(value: destination) {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Image(systemName: symbol).font(.title3).frame(height: 24)
                    Spacer()
                    Image(systemName: "arrow.up.right").font(.footnote.bold())
                }
                Text(typeSize.isAccessibilitySize ? localized : localized.replacingOccurrences(of: " a ", with: "\na "))
                    .font(.subheadline.weight(.semibold))
                    .fixedSize(horizontal: false, vertical: true).multilineTextAlignment(.leading)
            }
            .foregroundStyle(Paper.teal).frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 12).padding(.vertical, 10).background(Paper.tint, in: RoundedRectangle(cornerRadius: 17))
            .contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityLabel(title).accessibilityIdentifier(id)
    }

    private func exampleCard(compact: Bool) -> some View {
        let series = Self.example
        return VStack(alignment: .leading, spacing: compact ? 9 : 13) {
            HStack {
                Text("SAMPLE RESULT").font(.caption.weight(.semibold)).tracking(1.2).opacity(0.84)
                Spacer()
                Image(systemName: "arrow.up.right")
            }
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline) {
                    Editorial("Ferritin", size: 26)
                    Spacer()
                    Text(series.latest.displayValue).font(.title3.bold()).fixedSize()
                }
                VStack(alignment: .leading) {
                    Editorial("Ferritin", size: 26)
                    Text(series.latest.displayValue).font(.title3.bold())
                }
            }
            Text("A measure of your iron stores.").font(.subheadline).foregroundStyle(.white.opacity(0.9))
            ReadingChart(series: series, selected: .constant(0), hero: true)
                .frame(height: typeSize.isAccessibilitySize ? 156 : compact ? 76 : 104)
            Label("The diamond marks a low result.", systemImage: "diamond.fill")
                .font(.footnote).foregroundStyle(.white.opacity(0.92))
        }
        .padding(compact ? 14 : 20)
        .foregroundStyle(.white)
        .background(Color(red: 0.216, green: 0.208, blue: 0.184), in: RoundedRectangle(cornerRadius: 10))
    }

    private struct ExampleDetail: View {
        var body: some View { Details(series: Welcome.example, example: true) }
    }
}

struct PrivacyNotes: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                Editorial("Your data, your choice.")
                InlineNote(symbol: "heart", title: "Choose each category", bodyText: "MEDIKA asks for read access only. Change access in Health at any time. Your device’s existing Apple Health sync settings still apply.")
                InlineNote(symbol: "text.viewfinder", title: "Look up a printed test", bodyText: "Use your camera or type a test name. MEDIKA matches names on your device. MEDIKA doesn’t keep lookups or images from this search.")
                InlineNote(symbol: "doc.viewfinder", title: "Scan a paper report", bodyText: "Scans stay in memory until you leave or finish. MEDIKA doesn’t add them to Photos. Sending a scan shares everything visible on the pages, including names and identifiers. Review each page before you send.")
                InlineNote(symbol: "iphone", title: "A temporary review", bodyText: "Apple Health readings and selections stay in memory. Leaving the app clears the review.")
                InlineNote(symbol: "lock", title: "One encrypted transfer", bodyText: "Select readings or scan a report. Pair with a private code, compare the digits and confirm on both devices. Data travels over your local network. Keep the code private.")
                InlineNote(symbol: "macbook", title: "You choose the Mac profile", bodyText: "You approve the readings or pages on the Mac before they are saved. Apple Health transfers include the selected values, dates and lab details, without your Apple account or the raw Health Records file.")
                InlineNote(symbol: "list.clipboard", title: "A copy for your visit", bodyText: "Receive selected results, optional names and questions from the Mac. Keeping a copy is optional. It requires device authentication, is excluded from backup and expires after seven days. MEDIKA removes it on the next launch after expiry.")
                InlineNote(symbol: "book.closed", title: "For understanding your records", bodyText: "MEDIKA’s definitions are bundled in the app. Always check the original report. For medical decisions, ask a clinician. For an emergency, contact local emergency services now.")
            }
            .padding(22).frame(maxWidth: 620, alignment: .leading)
        }
        .frame(maxWidth: .infinity)
        .canvas().navigationTitle("Privacy").navigationBarTitleDisplayMode(.inline)
    }
}

struct ChooseReadings: View {
    @EnvironmentObject private var session: ReviewSession

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Editorial("What do you want to see?")
                Text("Choose categories first. Apple Health will ask for permission to read them. You’ll decide later what to send to your Mac.").hint()
                Picker("Period", selection: $session.days) {
                    Text("Today").tag(1)
                    Text("7 days").tag(7)
                    Text("30 days").tag(30)
                    Text("90 days").tag(90)
                    Text("1 year").tag(365)
                }.pickerStyle(.segmented).disabled(session.loading)
                if let issue = session.issue {
                    Text(issue).foregroundStyle(Paper.clay).font(.subheadline).padding(14)
                        .background(Paper.peach, in: RoundedRectangle(cornerRadius: 14))
                        .accessibilityLabel("Health access. \(issue)")
                }
                VStack(spacing: 0) {
                    ForEach(HealthMeasure.allCases) { kind in
                        if kind != .lab { Divider() }
                        Button {
                            if session.categories.contains(kind) { session.categories.remove(kind) }
                            else { session.categories.insert(kind) }
                            session.issue = nil
                        } label: {
                            HStack(alignment: .center, spacing: 13) {
                                Image(systemName: kind.symbol).frame(width: 24).foregroundStyle(Paper.teal)
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(kind.title).font(.body.weight(.medium))
                                    Text(kind.detail).hint()
                                }
                                Spacer(minLength: 4)
                                Checkmark(selected: session.categories.contains(kind))
                            }.contentShape(Rectangle()).padding(.vertical, 14)
                        }
                        .disabled(session.loading).buttonStyle(.plain)
                        .accessibilityValue(session.categories.contains(kind) ? "Selected" : "Not selected")
                        .accessibilityIdentifier("category-\(kind.rawValue)")
                    }
                }.padding(.horizontal, 16).paper(0)
                Text("Lab results require a connected provider in Health Records. Availability depends on your region and provider.").hint()
            }.padding(20).frame(maxWidth: 620)
        }
        .frame(maxWidth: .infinity)
        .canvas()
        .dock {
            Button {
                session.load()
            } label: {
                if session.loading { ProgressView().tint(Paper.onTeal).accessibilityLabel("Reading from Health") }
                else { Text("Review on iPhone") }
            }.buttonStyle(Primary()).disabled(session.categories.isEmpty || session.loading)
                .accessibilityIdentifier("readHealth")
        }
        .navigationTitle("Apple Health").navigationBarTitleDisplayMode(.inline)
    }
}

struct Checkmark: View {
    let selected: Bool
    var body: some View {
        Image(systemName: selected ? "checkmark.circle.fill" : "circle")
            .font(.title2).foregroundStyle(selected ? Paper.teal : Paper.arrow).accessibilityHidden(true)
    }
}
