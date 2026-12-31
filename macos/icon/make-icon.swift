// Draws MEDIKA's app icon with CoreGraphics: a Notion-style tile — warm white paper
// with a hairline ink outline and a bold ink "M." in Inter (Notion's sans-serif UI face).
// Flat, high-contrast, minimal. No cross, no robot.
//   swiftc make-icon.swift -o make-icon && ./make-icon FONT.woff2 OUT_DIR
// Writes OUT_DIR/icon_<size>.png for each size iconutil needs, plus icon-1024.png.

import AppKit
import CoreText

func hex(_ v: UInt32, _ a: CGFloat = 1) -> CGColor {
    CGColor(srgbRed: CGFloat((v >> 16) & 0xFF) / 255, green: CGFloat((v >> 8) & 0xFF) / 255,
            blue: CGFloat(v & 0xFF) / 255, alpha: a)
}

let args = CommandLine.arguments
guard args.count == 3 else { FileHandle.standardError.write(Data("usage: make-icon FONT OUT\n".utf8)); exit(2) }
let fontData = try! Data(contentsOf: URL(fileURLWithPath: args[1]))
let base = (CTFontManagerCreateFontDescriptorsFromData(fontData as CFData) as! [CTFontDescriptor])[0]
let outDir = URL(fileURLWithPath: args[2], isDirectory: true)
try? FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)

func tag(_ s: String) -> Int { s.unicodeScalars.reduce(0) { ($0 << 8) | Int($1.value) } }

func font(_ size: CGFloat) -> CTFont {
    // Inter is a sans-serif with a single weight axis — Notion's UI face.
    let attrs = [kCTFontVariationAttribute as String: [tag("wght"): 680]] as CFDictionary
    return CTFontCreateWithFontDescriptor(CTFontDescriptorCreateCopyWithAttributes(base, attrs), size, nil)
}

func render(_ px: Int, phone: Bool = false) -> Data {
    let s = CGFloat(px) / 1024
    let cs = CGColorSpace(name: CGColorSpace.sRGB)!
    let ctx = CGContext(data: nil, width: px, height: px, bitsPerComponent: 8, bytesPerRow: 0, space: cs,
                        bitmapInfo: (phone ? CGImageAlphaInfo.noneSkipLast : CGImageAlphaInfo.premultipliedLast).rawValue)!
    ctx.scaleBy(x: s, y: s)
    ctx.setAllowsAntialiasing(true)
    ctx.interpolationQuality = .high

    // Tile on Apple's icon grid: 824 pt body, centred, continuous-looking corners.
    let body = phone ? CGRect(x: 0, y: 0, width: 1024, height: 1024) : CGRect(x: 100, y: 100, width: 824, height: 824)
    let path = CGPath(roundedRect: body, cornerWidth: phone ? 0 : 186, cornerHeight: phone ? 0 : 186, transform: nil)

    ctx.saveGState()
    // iOS supplies its own icon mask and shadow; a drop shadow on the full-bleed
    // phone tile leaves a dark seam along the bottom edge. Skip it for phone.
    if !phone {
        ctx.setShadow(offset: CGSize(width: 0, height: -8), blur: 20, color: hex(0x000000, 0.14))
    }
    ctx.addPath(path); ctx.setFillColor(hex(0xFFFFFF)); ctx.fillPath()
    ctx.restoreGState()

    ctx.saveGState()
    ctx.addPath(path); ctx.clip()
    // Near-flat warm white — a hint of depth, no coloured glow.
    let gradient = CGGradient(colorsSpace: cs, colors: [hex(0xFFFFFF), hex(0xFFFFFF), hex(0xFBFBF8)] as CFArray,
                              locations: [0, 0.6, 1])!
    ctx.drawLinearGradient(gradient, start: CGPoint(x: 512, y: 924), end: CGPoint(x: 512, y: 100), options: [])
    // Notion's signature hairline ink outline (desktop only; phone has its own mask).
    if !phone {
        ctx.addPath(CGPath(roundedRect: body.insetBy(dx: 6, dy: 6), cornerWidth: 180, cornerHeight: 180, transform: nil))
        ctx.setStrokeColor(hex(0x191919)); ctx.setLineWidth(8); ctx.strokePath()
    }
    ctx.restoreGState()

    // "M." in Inter (Notion's sans-serif): solid ink M and matching full stop — pure Notion black on paper.
    let f = font(phone ? 685 : 600)
    let text = NSMutableAttributedString(string: "M.", attributes: [
        NSAttributedString.Key(kCTFontAttributeName as String): f,
        NSAttributedString.Key(kCTForegroundColorAttributeName as String): hex(0x191919),
    ])
    text.addAttribute(NSAttributedString.Key(kCTForegroundColorAttributeName as String), value: hex(0x191919),
                      range: NSRange(location: 1, length: 1))
    text.addAttribute(NSAttributedString.Key(kCTKernAttributeName as String), value: 6, range: NSRange(location: 0, length: 1))
    let line = CTLineCreateWithAttributedString(text)
    let bounds = CTLineGetImageBounds(line, ctx)
    let x = 512 - bounds.width / 2 - bounds.minX
    let y = 512 - bounds.height / 2 - bounds.minY - 6
    ctx.textPosition = CGPoint(x: x, y: y)
    CTLineDraw(line, ctx)

    let image = ctx.makeImage()!
    let rep = NSBitmapImageRep(cgImage: image)
    return rep.representation(using: .png, properties: [:])!
}

if ProcessInfo.processInfo.environment["MEDIKA_PHONE_ICON"] == "1" {
    try! render(1024, phone: true).write(to: outDir.appendingPathComponent("MEDIKA.png"))
    exit(0)
}

for px in [16, 32, 64, 128, 256, 512, 1024] {
    try! render(px).write(to: outDir.appendingPathComponent("icon_\(px).png"))
}
print("ok")
