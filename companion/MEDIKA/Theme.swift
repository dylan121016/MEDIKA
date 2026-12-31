import SwiftUI

// Notion-style "默认" palette — paper white + ink, flat and minimal.
// Matches the desktop app's `data-zh-theme="notion"` tokens.
enum Paper {
    static let base = adaptive(0xFFFFFF, 0x191919)
    static let surface = adaptive(0xFFFFFF, 0x252525)
    static let ink = adaptive(0x37352F, 0xD4D4D4)
    static let quiet = adaptive(0x787774, 0x9A9A9A)
    static let teal = adaptive(0x37352F, 0xE8E8E6)
    static let tint = adaptive(0xF1F1EF, 0x2F2F2F)
    static let line = adaptive(0xE9E9E7, 0x303030)
    static let clay = adaptive(0x9A6B28, 0xD5A35A)
    static let peach = adaptive(0xFAF4E8, 0x2E281C)
    static let arrow = adaptive(0x9B9A97, 0x7D7D7D)
    static let onTeal = adaptive(0xFFFFFF, 0x191919)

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

    var body: some View {
        // Notion display type: plain, confident sans — no serif flourish.
        // Localize literal keys (e.g. "Ferritin") via the bundled zh-Hans strings;
        // dynamic values (series titles, report names) simply fall back to themselves.
        Text(LocalizedStringKey(title))
            .font(.system(size: size, weight: .semibold, design: .default))
            .tracking(-size * 0.02)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }
}

struct Wordmark: View {
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 1) {
            Editorial("MEDIKA.", size: 29).foregroundStyle(Paper.ink)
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
                .background(Paper.teal, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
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
            .background(Paper.surface, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Paper.line, lineWidth: 1))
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
