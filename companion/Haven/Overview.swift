import SwiftUI

struct Overview: View {
    @EnvironmentObject private var session: ReviewSession
    @State private var labs = true
    @State private var search = ""

    private var labSeries: [ReviewSeries] { session.series.filter { $0.kind == .lab } }
    private var other: [ReviewSeries] { session.series.filter { $0.kind != .lab } }
    private var visible: [ReviewSeries] {
        let values = labs ? labSeries : other
        let term = search.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !term.isEmpty else { return values }
        return values.filter {
            $0.title.localizedCaseInsensitiveContains(term) ||
                ($0.latest.code?.contains(term) ?? false) ||
                (LabGlossary.meaning(for: $0.latest)?.localizedCaseInsensitiveContains(term) ?? false)
        }
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 8) {
                    Editorial("Health review")
                    Text(session.sample ? "Fictional results. Explore freely without sharing any data." :
                            "\(session.count) readings from Apple Health. Today’s totals can still change.").hint()
                }
                if !labSeries.isEmpty && !other.isEmpty {
                    Picker("Type of reading", selection: $labs) {
                        Text("Labs (\(labSeries.count))").tag(true)
                        Text("Measurements (\(other.count))").tag(false)
                    }.pickerStyle(.segmented).onChange(of: labs) { _, _ in search = "" }
                }
                if (labs ? labSeries.count : other.count) > 6 {
                    HStack {
                        Image(systemName: "magnifyingglass").foregroundStyle(Paper.quiet)
                        TextField(labs ? "Test, code or meaning" : "Find a measurement", text: $search)
                            .textInputAutocapitalization(.never).autocorrectionDisabled()
                        if !search.isEmpty {
                            Button { search = "" } label: { Image(systemName: "xmark.circle.fill") }
                                .accessibilityLabel("Clear search")
                        }
                    }.padding(.horizontal, 15).padding(.vertical, 12)
                        .background(Paper.surface, in: RoundedRectangle(cornerRadius: 14))
                }
                if labs {
                    let count = labSeries.filter { $0.latest.isMarked }.count
                    if count > 0 {
                        Label(count == 1 ? "1 latest result flagged by the lab" : "\(count) latest results flagged by the lab",
                              systemImage: "flag")
                            .font(.subheadline.weight(.semibold)).foregroundStyle(Paper.clay)
                    }
                }
                if visible.isEmpty && !search.isEmpty { Text("No matching readings.").hint() }
                ForEach(visible) { group in
                    NavigationLink(value: Destination.detail(group.id)) {
                        SeriesRow(series: group)
                    }.buttonStyle(.plain).accessibilityIdentifier("result-\(group.title)")
                }
                if !session.notes.isEmpty {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Some data wasn’t available").font(.headline)
                        ForEach(session.notes, id: \.self) { note in Text(note).hint() }
                    }.paper()
                }
                Text(labs ? "Flags come from Health Records. A result without a flag may still need attention. Check your original report and talk to your clinician about your results." :
                        "Only days with readings appear. Daily totals and averages are based on the data Health makes available.").hint()
            }
            .padding(20).frame(maxWidth: 640)
        }
        .scrollDismissesKeyboard(.interactively)
        .frame(maxWidth: .infinity)
        .canvas()
        .dock {
            if session.sample {
                Button("Use my Health data") { session.clear(choose: true) }
                    .buttonStyle(Primary()).accessibilityIdentifier("useHealth")
            } else {
                NavigationLink(value: Destination.transfer) {
                    Label("Choose what to send", systemImage: "macbook.and.iphone")
                }.buttonStyle(Primary())
            }
        }
        .navigationTitle(session.sample ? "Sample" : "Apple Health").navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if !session.sample {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Change") { session.clear(choose: true) }
                }
            }
        }
        .onAppear {
            if labSeries.isEmpty { labs = false }
            if other.isEmpty { labs = true }
        }
    }
}

private struct SeriesRow: View {
    let series: ReviewSeries
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let row = series.latest
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .center) {
                Text(series.title).font(.headline)
                Spacer()
                Image(systemName: "chevron.right").font(.caption.bold()).foregroundStyle(Paper.arrow)
            }
            HStack {
                VStack(alignment: .leading, spacing: 6) {
                    Text(row.displayValue).font(.title2.weight(.semibold)).monospacedDigit()
                    Text(row.dateLabel).hint()
                    if let revision = row.revision { Text(revision.label).hint() }
                }
                Spacer(minLength: 8)
                if series.points.count >= 2 && !typeSize.isAccessibilitySize {
                    ReadingChart(series: series, selected: .constant(0), compact: true)
                        .frame(width: 96, height: 48).allowsHitTesting(false)
                }
            }
            if let flag = row.flag {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) {
                        Tag(text: flag.label, flagged: row.isMarked).fixedSize()
                        if let reference = row.reference { Text(reference).hint().fixedSize() }
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        Tag(text: flag.label, flagged: row.isMarked)
                        if let reference = row.reference { Text(reference).hint() }
                    }
                }
            } else if let reference = row.reference {
                Text(reference).hint()
            } else if row.kind != .lab {
                Text(row.kind.detail).hint()
            }
        }.paper().contentShape(Rectangle())
    }
}

struct Details: View {
    let series: ReviewSeries
    var example = false
    @State private var focus = 0
    @EnvironmentObject private var session: ReviewSession
    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        let item = series.rows[focus]
        let definition = LabGlossary.entry(for: item)
        ScrollViewReader { scroll in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 18) {
                    VStack(alignment: .leading, spacing: 7) {
                        Editorial(series.title)
                        if let meaning = definition?.what {
                            Text(LocalizedStringKey(meaning)).foregroundStyle(Paper.quiet).fixedSize(horizontal: false, vertical: true)
                        } else if item.kind != .lab { Text(item.kind.detail).hint() }
                        if let code = item.code { Text("LOINC \(code)").font(.caption).foregroundStyle(Paper.quiet) }
                    }
                    VStack(alignment: .leading, spacing: 12) {
                        Text(item.dateAndTime).hint()
                        Text(item.displayValue).font(.largeTitle.weight(.semibold)).monospacedDigit()
                            .minimumScaleFactor(0.78).accessibilityIdentifier("readingValue")
                        if let flag = item.flag {
                            Tag(text: flag.label, symbol: item.isMarked ? "flag" : nil, flagged: item.isMarked)
                        }
                        if let revision = item.revision {
                            Text("\(revision.label). Check for an earlier version on the same date.").hint()
                        }
                        if let range = item.reference { Text(range).hint() }
                        if series.points.count >= 2 {
                            ReadingChart(series: series, selected: $focus)
                                .frame(height: textSize.isAccessibilitySize ? 248 : 162)
                                .padding(.vertical, 4)
                            if let change = series.difference(at: focus) {
                                Text(change).font(.callout.weight(.medium)).fixedSize(horizontal: false, vertical: true)
                            }
                            if item.kind == .bloodPressure {
                                Text("Green shows the top number. Gray shows the bottom number.").hint()
                            }
                            if series.points.count < series.rows.count {
                                Text("Only exact numbers with dates appear on the chart.").hint()
                            }
                            if series.kind == .lab && series.rows.contains(where: \.isMarked) {
                                Label("Diamonds mark flagged results.", systemImage: "diamond.fill")
                                    .font(.caption.weight(.medium)).foregroundStyle(Paper.clay)
                            }
                            Text("Touch the chart or choose a date below.").hint()
                        }
                    }.paper().id("chart")
                    if let guide = definition?.guide {
                        OfflineGuide(guide: guide)
                    }
                    if item.kind == .lab {
                        Text("Check the original report. Different labs may use different methods and reference ranges. A change alone doesn’t explain its cause.").hint()
                    } else if item.kind == .sleep {
                        Text("Time asleep counts overlapping sleep stages once. Each night runs from the previous noon to noon on the date shown, in your current time zone.").hint()
                    }
                    VStack(alignment: .leading, spacing: 7) {
                        Label("For your next visit", systemImage: "bubble.left").font(.subheadline.weight(.semibold))
                        Text(definition?.guide?.question ?? series.visitQuestion(at: focus)).fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(17).foregroundStyle(Paper.teal)
                    .background(Paper.tint, in: RoundedRectangle(cornerRadius: 18))
                    Text("History").font(.title3.weight(.semibold)).accessibilityAddTraits(.isHeader)
                    ForEach(series.rows.indices, id: \.self) { index in
                        let row = series.rows[index]
                        Button {
                            focus = index
                            scroll.scrollTo("chart", anchor: .top)
                        } label: {
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    Text(row.dateAndTime).hint()
                                    Spacer()
                                    if focus == index { Image(systemName: "checkmark").foregroundStyle(Paper.teal) }
                                }
                                if let revision = row.revision { Text(revision.label).hint() }
                                Text(row.displayValue).font(.headline).monospacedDigit()
                                if let range = row.reference { Text(range).hint() }
                                if let flag = row.flag {
                                    Text(flag.label).font(.subheadline.weight(.semibold))
                                        .foregroundStyle(row.isMarked ? Paper.clay : Paper.teal)
                                }
                            }.paper(14)
                        }.buttonStyle(.plain)
                            .accessibilityAddTraits(focus == index ? .isSelected : [])
                    }
                }.padding(20).frame(maxWidth: 620)
            }
        }
        .frame(maxWidth: .infinity)
        .canvas()
        .navigationTitle(example || session.sample ? "Sample result" : item.kind == .lab ? "Lab result" : "Measurement")
        .navigationBarTitleDisplayMode(.inline)
    }
}

struct OfflineGuide: View {
    let guide: LabGlossary.Guide

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Label {
                Text(LocalizedStringKey(guide.title))
            } icon: {
                Image(systemName: "book.closed")
            }
                .font(.headline).accessibilityAddTraits(.isHeader)
            Text(LocalizedStringKey(guide.insight)).fixedSize(horizontal: false, vertical: true)
            DisclosureGroup {
                VStack(alignment: .leading, spacing: 10) {
                    Text(LocalizedStringKey(guide.detail)).fixedSize(horizontal: false, vertical: true)
                    Text("MEDIKA’s summary of a MedlinePlus guide from the National Library of Medicine, checked \(guide.checked).").hint()
                    // A plain source address. Even a tap keeps this review offline.
                    Text(verbatim: guide.url).font(.caption).foregroundStyle(Paper.quiet)
                        .fixedSize(horizontal: false, vertical: true)
                }.padding(.top, 4)
            } label: {
                Text("Background and source").font(.subheadline.weight(.semibold))
                    .foregroundStyle(Paper.teal)
            }
        }
        .paper(16)
    }
}
