import CoreText
import SwiftUI

enum Paper {
    static let base = adaptive(0xF7F9F6, 0x101E1D)
    static let surface = adaptive(0xFFFFFF, 0x192B29)
    static let ink = adaptive(0x142F31, 0xECF5F1)
    static let quiet = adaptive(0x506765, 0xB3C9C5)
    static let teal = adaptive(0x006A62, 0x80DFCA)
    static let tint = adaptive(0xDFF2EB, 0x1E433F)
    static let line = adaptive(0xDCE6E1, 0x34504C)
    static let clay = adaptive(0x99501E, 0xFDC094)
    static let peach = adaptive(0xF8E8D6, 0x513C2C)
    static let arrow = adaptive(0x6B8581, 0xAAC4BF)
    static let onTeal = adaptive(0xFFFFFF, 0x0E302E)

    private static func adaptive(_ light: UInt32, _ dark: UInt32) -> Color {
        Color(uiColor: UIColor { traits in
            let rgb = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: CGFloat((rgb >> 16) & 255) / 255, green: CGFloat((rgb >> 8) & 255) / 255,
                           blue: CGFloat(rgb & 255) / 255, alpha: 1)
        })
    }
}

struct Editorial: View {
    let title: String
    @ScaledMetric private var size: CGFloat

    init(_ title: String, size: CGFloat = 31) {
        self.title = title
        self._size = ScaledMetric(wrappedValue: size, relativeTo: .title)
    }

    private static let face: CTFontDescriptor? = {
        guard let url = Bundle.main.url(forResource: "Fraunces", withExtension: "woff2"),
              let data = try? Data(contentsOf: url),
              let descriptors = CTFontManagerCreateFontDescriptorsFromData(data as CFData) as? [CTFontDescriptor] else { return nil }
        guard let base = descriptors.first else { return nil }
        // The face defaults to its hairline weight. Match the Mac wordmark.
        let axis = { (name: String) in name.unicodeScalars.reduce(0) { ($0 << 8) | Int($1.value) } }
        let variation: [Int: CGFloat] = [axis("wght"): 510, axis("opsz"): 40, axis("SOFT"): 50]
        let settings = [kCTFontVariationAttribute as String: variation]
        return CTFontDescriptorCreateCopyWithAttributes(base, settings as CFDictionary)
    }()

    var body: some View {
        // Localize literal keys (e.g. "Ferritin") via the bundled zh-Hans strings;
        // dynamic values (series titles, report names) simply fall back to themselves.
        Text(LocalizedStringKey(title))
            .font(Self.face.map { Font(CTFontCreateWithFontDescriptor($0, size, nil)) }
                  ?? .system(size: size, weight: .medium, design: .serif))
            .tracking(-size * 0.027)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }
}

struct Wordmark: View {
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 1) {
            Editorial("MEDIKA", size: 29).foregroundStyle(Paper.teal)
            Circle().fill(Color(red: 0.88, green: 0.53, blue: 0.32)).frame(width: 6, height: 6)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("MEDIKA")
    }
}

struct Primary: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        ButtonFace(configuration: configuration)
    }
    private struct ButtonFace: View {
        let configuration: Configuration
        @Environment(\.isEnabled) private var enabled
        var body: some View {
            configuration.label
                .font(.headline)
                .frame(maxWidth: .infinity, minHeight: 25)
                .padding(.vertical, 15).padding(.horizontal, 16)
                .foregroundStyle(Paper.onTeal)
                .background(Paper.teal, in: RoundedRectangle(cornerRadius: 17, style: .continuous))
                .contentShape(Rectangle())
                .opacity(enabled ? configuration.isPressed ? 0.78 : 1 : 0.46)
        }
    }
}

struct Surface: ViewModifier {
    var pad: CGFloat = 18
    func body(content: Content) -> some View {
        content.padding(pad)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Paper.surface, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous).strokeBorder(Paper.line, lineWidth: 1))
    }
}

extension View {
    func paper(_ padding: CGFloat = 18) -> some View { modifier(Surface(pad: padding)) }
    func hint() -> some View { font(.subheadline).foregroundStyle(Paper.quiet).fixedSize(horizontal: false, vertical: true) }
    func canvas() -> some View { foregroundStyle(Paper.ink).background(Paper.base.ignoresSafeArea()) }
    func dock<Actions: View>(@ViewBuilder actions: () -> Actions) -> some View {
        safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 12, content: actions)
                .padding(.horizontal, 20).padding(.vertical, 12)
                .frame(maxWidth: 640)
                .background(Paper.base)
        }
    }
}

struct Tag: View {
    let text: String
    var symbol: String?
    var flagged = false
    var body: some View {
        HStack(spacing: 5) {
            if let symbol { Image(systemName: symbol) }
            Text(LocalizedStringKey(text))
        }
        .font(.caption.weight(.semibold))
        .padding(.horizontal, 10).padding(.vertical, 6)
        .foregroundStyle(flagged ? Paper.clay : Paper.teal)
        .background(flagged ? Paper.peach : Paper.tint, in: Capsule())
    }
}

struct InlineNote: View {
    let symbol: String
    let title: String
    let bodyText: String
    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol).foregroundStyle(Paper.teal).frame(width: 22, height: 22)
            VStack(alignment: .leading, spacing: 4) {
                Text(LocalizedStringKey(title)).font(.headline)
                Text(LocalizedStringKey(bodyText)).hint()
            }
        }
    }
}
