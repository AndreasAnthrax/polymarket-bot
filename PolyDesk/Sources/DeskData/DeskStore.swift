import Foundation
import Observation
import DeskModel

/// The app's coordinator (PokeSwift store pattern): owns the snapshot, the file watcher, the
/// refresh debounce, and the notifier. Both scenes (window + menu bar) observe one instance.
@MainActor
@Observable
public final class DeskStore {
    public private(set) var snapshot: DeskSnapshot = .empty
    public private(set) var isRefreshing = false
    public private(set) var lastRefresh: Date?
    public let root: URL

    private let loader: SnapshotLoader
    private let notifier: EdgeNotifier
    private var watcher: FileWatcher?
    private var debounceTask: Task<Void, Never>?
    private var timerTask: Task<Void, Never>?
    private var needsAnotherPass = false
    private var started = false

    public init(root: URL = DataRoot.resolve()) {
        self.root = root
        self.loader = SnapshotLoader(root: root)
        self.notifier = EdgeNotifier()
    }

    /// Idempotent — whichever scene appears first kicks everything off.
    public func start() {
        guard !started else { return }
        started = true

        let watcher = FileWatcher(directory: root) { [weak self] in
            self?.scheduleDebouncedRefresh()
        }
        watcher.start()
        self.watcher = watcher

        timerTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(60))
                await self?.performRefresh()
            }
        }

        Task { [weak self] in
            await self?.performRefresh()
            self?.notifier.requestAuthorizationIfNeeded()
        }
    }

    public func stop() {
        watcher?.stop()
        timerTask?.cancel()
        debounceTask?.cancel()
        started = false
    }

    public func refreshNow() async {
        debounceTask?.cancel()
        await performRefresh()
    }

    // MARK: - Display helpers

    public var menuBarTitle: String {
        if snapshot.anyTripwireAlert { return "🚨" }
        // A dead lane is appended, never substituted: the countdown is the reason the item exists,
        // and hiding it to report ops would trade one blind spot for another.
        let down = snapshot.lanesDown > 0 ? "⚠️" : ""
        if let wins = snapshot.edge.value?.winsToCross {
            return (snapshot.edge.value?.isEdge == true ? "🎯✓" : "🎯\(wins)") + down
        }
        return "🎯–" + down
    }

    // MARK: - Internals

    private func scheduleDebouncedRefresh() {
        debounceTask?.cancel()
        debounceTask = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(500))
            guard !Task.isCancelled else { return }
            await self?.performRefresh()
        }
    }

    private func performRefresh() async {
        guard !isRefreshing else {
            needsAnotherPass = true     // a job rewrote several files mid-refresh — coalesce
            return
        }
        isRefreshing = true
        defer { isRefreshing = false }

        repeat {
            needsAnotherPass = false
            let next = await loader.load(previous: snapshot)
            snapshot = next
            lastRefresh = .now
            notifier.evaluate(next)
        } while needsAnotherPass
    }
}
