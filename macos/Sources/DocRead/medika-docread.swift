// medika-docread: read one page image with Apple Vision's RecognizeDocumentsRequest (macOS 26+)
// and print its structure as JSON: tables as cells with row/column positions, paragraphs, lists.
//
//   medika-docread PAGE.png            one page in, one JSON object out
//   medika-docread --serve             one image path per stdin line, one JSON line per path
//                                     (keeps Vision's models loaded: a cold first page can take 10-40 s)
//
// Exit codes: 0 ok; 2 bad arguments or unreadable file; 3 needs macOS 26 or later (the caller falls
// back to VNRecognizeTextRequest); 4 Vision failed on this page. In --serve mode a failed page is
// reported in its JSON line ({"ok": false, ...}) and the process keeps going.
//
// Output (version 1):
//   {"ok", "version", "path", "seconds", "error"?,
//    "tables": [{"bbox", "rows", "columns", "cells": [{"row", "col", "row_span", "col_span", "text", "bbox"}]}],
//    "paragraphs": [{"text", "bbox"}], "lists": [{"bbox", "items": [{"text", "bbox"}]}]}
// Boxes are [x, y, width, height], normalised 0..1, origin at the TOP-left of the image.
// A cell's text may contain "\n" where the cell holds more than one line.
import Foundation
import Vision

struct Cell: Codable { let row, col, row_span, col_span: Int; let text: String; let bbox: [Double] }
struct Table: Codable { let bbox: [Double]; let rows, columns: Int; let cells: [Cell] }
struct Block: Codable { let text: String; let bbox: [Double] }
struct ListBlock: Codable { let bbox: [Double]; let items: [Block] }
struct Page: Codable {
    var ok = true, version = 1
    let path: String
    var seconds = 0.0
    var error: String? = nil
    var tables: [Table] = [], paragraphs: [Block] = [], lists: [ListBlock] = []
}

func box(_ path: CGPath) -> [Double] {
    let r = path.boundingBox  // normalised, origin bottom-left
    return [r.origin.x, 1 - r.origin.y - r.size.height, r.size.width, r.size.height].map {
        (Double($0) * 10000).rounded() / 10000
    }
}

@available(macOS 26.0, *)
func read(_ path: String) async -> Page {
    let t0 = Date()
    var page = Page(path: path)
    guard FileManager.default.isReadableFile(atPath: path) else {
        page.ok = false; page.error = "unreadable file"; return page
    }
    do {
        for observation in try await RecognizeDocumentsRequest().perform(on: URL(fileURLWithPath: path)) {
            let doc = observation.document
            for table in doc.tables {
                let cells = table.rows.flatMap { $0 }.map {
                    Cell(row: $0.rowRange.lowerBound, col: $0.columnRange.lowerBound,
                         row_span: $0.rowRange.count, col_span: $0.columnRange.count,
                         text: $0.content.text.transcript, bbox: box($0.content.boundingRegion.normalizedPath))
                }
                page.tables.append(Table(bbox: box(table.boundingRegion.normalizedPath), rows: table.rows.count,
                                         columns: table.columns.count, cells: cells))
            }
            page.paragraphs += doc.paragraphs.map { Block(text: $0.transcript, bbox: box($0.boundingRegion.normalizedPath)) }
            page.lists += doc.lists.map { list in
                ListBlock(bbox: box(list.boundingRegion.normalizedPath),
                          items: list.items.map { Block(text: $0.content.text.transcript,
                                                        bbox: box($0.content.boundingRegion.normalizedPath)) })
            }
        }
    } catch {
        page.ok = false; page.error = "\(error)"
    }
    page.seconds = (Date().timeIntervalSince(t0) * 1000).rounded() / 1000
    return page
}

func emit(_ page: Page) {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    var data = (try? encoder.encode(page)) ?? Data("{\"ok\":false}".utf8)
    data.append(0x0A)
    FileHandle.standardOutput.write(data)
}

@main struct MEDIKADocRead {
    static func main() async {
        let args = Array(CommandLine.arguments.dropFirst())
        guard #available(macOS 26.0, *) else {
            FileHandle.standardError.write(Data("medika-docread needs macOS 26 or later\n".utf8))
            exit(3)
        }
        if args == ["--serve"] {
            while let line = readLine() {
                let path = line.trimmingCharacters(in: .whitespaces)
                if !path.isEmpty { emit(await read(path)) }
            }
            exit(0)
        }
        guard args.count == 1 else {
            FileHandle.standardError.write(Data("usage: medika-docread PAGE.png | --serve\n".utf8))
            exit(2)
        }
        let page = await read(args[0])
        emit(page)
        exit(page.ok ? 0 : (page.error == "unreadable file" ? 2 : 4))
    }
}
