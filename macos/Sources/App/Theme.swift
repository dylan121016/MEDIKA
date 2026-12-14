// Colours and type from design §2 (web/src/styles/tokens.css is the source of truth).

import AppKit
import CoreText

enum Theme {
    static let ivory = dynamic(light: 0xFBFCFA, dark: 0x121D20)
    static let surface = dynamic(light: 0xFFFFFF, dark: 0x1B292D)
    static let ink = dynamic(light: 0x152E31, dark: 0xEEF6F4)
    static let inkSoft = dynamic(light: 0x53686A, dark: 0xAABBBA)
    static let forest = dynamic(light: 0x006B64, dark: 0x81DBCA)
    static let onForest = dynamic(light: 0xFFFFFF, dark: 0x10282A)
    static let line = dynamic(light: 0xD8E3E0, dark: 0x36494D)
    static let clay = dynamic(light: 0xDC8956, dark: 0xFFB986)

    static func hex(_ v: UInt32) -> NSColor {
        NSColor(srgbRed: CGFloat((v >> 16) & 0xFF) / 255, green: CGFloat((v >> 8) & 0xFF) / 255,
                blue: CGFloat(v & 0xFF) / 255, alpha: 1)
    }

    static func dynamic(light: UInt32, dark: UInt32) -> NSColor {
        NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? hex(dark) : hex(light)
        }
    }

    // MARK: Fraunces, bundled (the same file the web interface uses)

    private static func tag(_ s: String) -> Int {
        s.unicodeScalars.reduce(0) { ($0 << 8) | Int($1.value) }
    }

    nonisolated(unsafe) private static var cache: [String: CTFontDescriptor] = [:]

    private static func descriptor(_ file: String) -> CTFontDescriptor? {
        if let d = cache[file] { return d }
        guard let url = Bundle.main.url(forResource: file, withExtension: "woff2", subdirectory: "Fonts"),
              let data = try? Data(contentsOf: url),
              let list = CTFontManagerCreateFontDescriptorsFromData(data as CFData) as? [CTFontDescriptor],
              let first = list.first else { return nil }
        cache[file] = first
        return first
    }

    /// Fraunces at a size and weight, with optical size following the point size (as CSS does).
    /// Other axes keep the font's defaults, as the browser does for the web wordmark.
    static func fraunces(size: CGFloat, weight: CGFloat, italic: Bool = false) -> NSFont {
        guard let base = descriptor(italic ? "Fraunces-Italic" : "Fraunces") else {
            return NSFont(name: "Georgia", size: size) ?? .systemFont(ofSize: size)
        }
        let variation: [Int: CGFloat] = [
            tag("wght"): weight,
            tag("opsz"): min(max(size, 9), 144),
        ]
        let attrs = [kCTFontVariationAttribute as String: variation] as CFDictionary
        let d = CTFontDescriptorCreateCopyWithAttributes(base, attrs)
        return CTFontCreateWithFontDescriptor(d, size, nil) as NSFont
    }
}
