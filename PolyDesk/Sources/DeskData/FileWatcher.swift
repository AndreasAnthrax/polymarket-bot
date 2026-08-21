import Foundation

/// Watches the bot directory for entry-level changes (create/rename/delete) via a DispatchSource
/// pinned to the main queue. In-place truncate-rewrites don't always fire dir events — the
/// store's 60s timer fallback covers those. The fd is closed in the cancel handler (never in
/// deinit, which isn't MainActor).
@MainActor
public final class FileWatcher {
    private let directory: URL
    private let onChange: @MainActor () -> Void
    private var source: (any DispatchSourceFileSystemObject)?

    public init(directory: URL, onChange: @escaping @MainActor () -> Void) {
        self.directory = directory
        self.onChange = onChange
    }

    public func start() {
        stop()
        let fd = open(directory.path, O_EVTONLY)
        guard fd >= 0 else { return }
        let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor: fd,
                                                               eventMask: [.write, .link, .extend],
                                                               queue: .main)
        source.setEventHandler {
            MainActor.assumeIsolated { [weak self] in
                self?.onChange()
            }
        }
        source.setCancelHandler {
            close(fd)
        }
        source.resume()
        self.source = source
    }

    public func stop() {
        source?.cancel()
        source = nil
    }
}
