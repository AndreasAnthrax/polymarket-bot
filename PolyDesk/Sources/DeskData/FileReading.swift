import Foundation

public enum FileReadError: Error, CustomStringConvertible {
    case missing(String)
    case tooLarge(String, Int)

    public var description: String {
        switch self {
        case .missing(let name): "missing: \(name)"
        case .tooLarge(let name, let bytes): "refusing oversized file \(name) (\(bytes) bytes)"
        }
    }
}

public protocol FileReading: Sendable {
    func read(_ name: String) throws -> (data: Data, modifiedAt: Date)
}

/// Reads root-relative files with a hard size guard so a parser can never be pointed at
/// scan.log (5.8 MB) by mistake. Retry-on-torn-read lives in the loader, not here.
public struct LocalFileReader: FileReading {
    public let root: URL
    public var maxBytes: Int

    public init(root: URL, maxBytes: Int = 4_000_000) {
        self.root = root
        self.maxBytes = maxBytes
    }

    public func read(_ name: String) throws -> (data: Data, modifiedAt: Date) {
        let url = root.appendingPathComponent(name)
        let fm = FileManager.default
        guard fm.fileExists(atPath: url.path) else { throw FileReadError.missing(name) }
        let attrs = try fm.attributesOfItem(atPath: url.path)
        let size = (attrs[.size] as? Int) ?? 0
        guard size <= maxBytes else { throw FileReadError.tooLarge(name, size) }
        let data = try Data(contentsOf: url)
        let mtime = (attrs[.modificationDate] as? Date) ?? .now
        return (data, mtime)
    }
}
