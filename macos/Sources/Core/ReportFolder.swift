// A short-lived view of a user-selected directory. No bookmark, recursive
// search, watcher after dismissal, file moves or writes to the source.
import Darwin
import Foundation

struct ReportFolder: Sendable {
    enum Problem: Error {
        case unavailable, tooMany, changed, unreadable

        var message: String {
            switch self {
            case .unavailable: "Choose a folder on this Mac. Network volumes and links aren’t supported."
            case .tooMany: "Choose a smaller folder with up to 500 items."
            case .changed: "The file changed or moved. Check the refreshed list before adding it."
            case .unreadable: "MEDIKA couldn’t read this file. Try adding it directly."
            }
        }
    }

    struct Item: Identifiable, Hashable, Sendable {
        var id: Self { self }
        let name: String
        let size: Int
        let date: Date
        fileprivate let device: dev_t
        fileprivate let inode: ino_t
        fileprivate let version: Int
        fileprivate let modified: Int

        fileprivate init?(_ name: String, info: stat, device: dev_t) {
            guard ReportFolder.supported(name), info.st_dev == device,
                  info.st_mode & S_IFMT == S_IFREG, info.st_nlink == 1,
                  info.st_flags & (UInt32(SF_DATALESS) | UInt32(UF_HIDDEN)) == 0,
                  info.st_size > 0, info.st_size <= ReportFolder.maxBytes else { return nil }
            self.name = name
            size = Int(info.st_size)
            date = Date(timeIntervalSince1970: Double(info.st_mtimespec.tv_sec))
            self.device = device
            inode = info.st_ino
            version = info.st_ctimespec.tv_sec &* 1_000_000_000 &+ info.st_ctimespec.tv_nsec
            modified = info.st_mtimespec.tv_nsec
        }
    }

    static let maxBytes = 32 * 1024 * 1024
    private static let extensions: Set<String> = [
        "pdf", "csv", "tsv", "json", "ndjson", "xml", "hl7", "hl7v2", "er7", "oru",
        "jpg", "jpeg", "png", "heic", "tif", "tiff", "txt", "zip",
    ]
    private let folder: URL
    private let device: dev_t
    private let inode: ino_t
    var name: String { folder.lastPathComponent }

    static func supported(_ name: String) -> Bool {
        guard !name.hasPrefix("."), name.utf8.count <= 255,
              !name.contains(where: { "/\\\":".contains($0) }),
              !name.unicodeScalars.contains(where: {
                  CharacterSet.controlCharacters.contains($0) ||
                  CharacterSet.newlines.contains($0) || $0.properties.isBidiControl
              }) else { return false }
        return extensions.contains((name as NSString).pathExtension.lowercased())
    }

    init(_ folder: URL) throws {
        guard folder.isFileURL, folder.path != "/" else { throw Problem.unavailable }
        self.folder = folder
        let fd = try Self.openFolder(folder)
        defer { close(fd) }
        var root = stat(), fs = statfs()
        guard fstat(fd, &root) == 0, fstatfs(fd, &fs) == 0,
              fs.f_flags & UInt32(MNT_LOCAL) != 0 else { throw Problem.unavailable }
        device = root.st_dev
        inode = root.st_ino
    }

    private static func openFolder(_ folder: URL) throws -> Int32 {
        let fd = open(folder.path, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW)
        guard fd >= 0 else { throw Problem.unavailable }
        return fd
    }

    private func checkedFolder() throws -> Int32 {
        let fd = try Self.openFolder(folder)
        var root = stat()
        guard fstat(fd, &root) == 0, root.st_dev == device, root.st_ino == inode else {
            close(fd)
            throw Problem.unavailable
        }
        return fd
    }

    /// Only directory entries and stat metadata. Never open an unselected report.
    func entries() throws -> [Item] {
        let fd = try checkedFolder()
        guard let directory = fdopendir(fd) else {
            close(fd)
            throw Problem.unavailable
        }
        defer { closedir(directory) }
        var count = 0
        var listed = [Item]()
        while true {
            errno = 0
            guard let pointer = readdir(directory) else {
                if errno != 0 { throw Problem.unavailable }
                break
            }
            let length = Int(pointer.pointee.d_namlen)
            guard let name = withUnsafeBytes(of: pointer.pointee.d_name, {
                String(bytes: $0.prefix(length), encoding: .utf8)
            }), name != ".", name != ".." else { continue }
            count += 1
            guard count <= 500 else { throw Problem.tooMany }
            var info = stat()
            if Self.supported(name), fstatat(fd, name, &info, AT_SYMLINK_NOFOLLOW) == 0,
               let item = Item(name, info: info, device: device) {
                listed.append(item)
            }
        }
        return listed.sorted {
            $0.date == $1.date ? $0.name.localizedStandardCompare($1.name) == .orderedAscending : $0.date > $1.date
        }
    }

    /// Pin the file by descriptor. Refuse replacements, links and partially
    /// written files even if the name didn't change between scans.
    func read(_ item: Item) throws -> Data {
        let dir = try checkedFolder()
        defer { close(dir) }
        var info = stat()
        guard fstatat(dir, item.name, &info, AT_SYMLINK_NOFOLLOW) == 0,
              Item(item.name, info: info, device: device) == item else { throw Problem.changed }
        let fd = openat(dir, item.name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK)
        guard fd >= 0 else { throw Problem.changed }
        let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        defer { try? file.close() }
        guard fstat(fd, &info) == 0, Item(item.name, info: info, device: device) == item else {
            throw Problem.changed
        }
        guard let bytes = try file.read(upToCount: item.size + 1) else { throw Problem.unreadable }
        guard bytes.count == item.size, fstat(fd, &info) == 0,
              Item(item.name, info: info, device: device) == item else { throw Problem.changed }
        return bytes
    }
}
