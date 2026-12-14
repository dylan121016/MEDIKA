// This mode carries only pages rendered by the document camera. No filenames,
// dates, PDF actions or external references are accepted from the sender.
import CoreGraphics
import Foundation
import ImageIO

struct ScanPacket: Sendable, Equatable {
    static let maxPages = 4
    static let maxBytes = 12 * 1024 * 1024
    static let maxSide = 2400
    let pages: [Data]

    init(pages: [Data]) throws {
        guard (1...Self.maxPages).contains(pages.count),
              pages.reduce(1, { $0 + 4 + $1.count }) <= Self.maxBytes
        else { throw LinkProblem.scanSize }
        for page in pages { _ = try Self.source(page) }
        self.pages = pages
    }

    private static func source(_ page: Data) throws -> CGImageSource {
        guard page.starts(with: [0xff, 0xd8]), page.suffix(2).elementsEqual([0xff, 0xd9]),
              let source = CGImageSourceCreateWithData(page as CFData, nil),
              CGImageSourceGetType(source) as String? == "public.jpeg",
              CGImageSourceGetCount(source) == 1,
              CGImageSourceGetStatus(source) == .statusComplete,
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let width = properties[kCGImagePropertyPixelWidth] as? Int,
              let height = properties[kCGImagePropertyPixelHeight] as? Int,
              (64...maxSide).contains(width), (64...maxSide).contains(height),
              (properties[kCGImagePropertyOrientation] as? Int ?? 1) == 1
        else { throw LinkProblem.scanPage }
        return source
    }

    // One count byte, then a big-endian length and a JPEG for each page.
    // Only authenticated padding may follow the last page.
    func encoded() -> Data {
        var data = Data([UInt8(pages.count)])
        for page in pages {
            var length = UInt32(page.count).bigEndian
            withUnsafeBytes(of: &length) { data.append(contentsOf: $0) }
            data.append(page)
        }
        return data
    }

    static func decode(_ data: Data) throws -> Self {
        guard data.count <= maxBytes, let count = data.first, (1...maxPages).contains(Int(count))
        else { throw LinkProblem.scanSize }
        var rest = data.dropFirst()
        var pages = [Data]()
        for _ in 0..<count {
            guard rest.count >= 4 else { throw LinkProblem.scanPage }
            let length = rest.prefix(4).reduce(0) { $0 << 8 | Int($1) }
            rest = rest.dropFirst(4)
            guard length > 0, length <= rest.count else { throw LinkProblem.scanPage }
            pages.append(Data(rest.prefix(length)))
            rest = rest.dropFirst(length)
        }
        guard rest.count < 4096, rest.allSatisfy({ $0 == 0x20 }) else { throw LinkProblem.scanPage }
        return try Self(pages: pages)
    }

    #if os(macOS)
    func previews() throws -> [CGImage] {
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                        kCGImageSourceThumbnailMaxPixelSize: 1400]
        return try pages.map {
            guard let image = CGImageSourceCreateThumbnailAtIndex(try Self.source($0), 0, options as CFDictionary)
            else { throw LinkProblem.scanPage }
            return image
        }
    }

    // Only after approval. Build the original in memory, preserving each page's
    // aspect ratio and orientation. The ordinary Mac importer handles OCR/review.
    func pdf() throws -> Data {
        let data = NSMutableData()
        var box = CGRect(x: 0, y: 0, width: 612, height: 792)
        guard let consumer = CGDataConsumer(data: data),
              let pdf = CGContext(consumer: consumer, mediaBox: &box, nil) else { throw LinkProblem.scanPage }
        for page in pages {
            guard let provider = CGDataProvider(data: page as CFData),
                  let image = CGImage(jpegDataProviderSource: provider, decode: nil,
                                      shouldInterpolate: true, intent: .defaultIntent)
            else { throw LinkProblem.scanPage }
            let scale = 842 / CGFloat(max(image.width, image.height))
            var rect = CGRect(x: 0, y: 0, width: CGFloat(image.width) * scale, height: CGFloat(image.height) * scale)
            let pageBox = Data(bytes: &rect, count: MemoryLayout<CGRect>.size)
            pdf.beginPDFPage([kCGPDFContextMediaBox: pageBox] as CFDictionary)
            pdf.draw(image, in: rect)
            pdf.endPDFPage()
        }
        pdf.closePDF()
        guard data.length > 0 else { throw LinkProblem.scanPage }
        return data as Data
    }
    #endif
}
