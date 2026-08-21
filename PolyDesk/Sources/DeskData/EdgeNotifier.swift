import Foundation
import UserNotifications
import DeskModel

/// Posts macOS notifications on state TRANSITIONS (files rewrite in place daily, so transitions
/// are detected against UserDefaults-persisted last-notified keys, surviving relaunch).
/// Hard bundle guard: UNUserNotificationCenter crashes in unbundled `swift run` binaries.
@MainActor
public final class EdgeNotifier {
    private let defaults: UserDefaults
    private var available: Bool { Bundle.main.bundleIdentifier != nil }
    public private(set) var authorizationRequested = false

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    public func requestAuthorizationIfNeeded() {
        guard available, !authorizationRequested else { return }
        authorizationRequested = true
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    /// Pure transition logic — exposed for tests. Returns the notifications that should fire.
    public func pendingNotifications(for snapshot: DeskSnapshot) -> [(key: String, stamp: String, title: String, body: String)] {
        var out: [(String, String, String, String)] = []

        if let edge = snapshot.edge.value {
            let readStamp = edge.read
            if stored("notified.edge.read") != readStamp, stored("notified.edge.read") != nil {
                out.append(("notified.edge.read", readStamp,
                            "NO-carry read changed",
                            "\(stored("notified.edge.read") ?? "?") → \(edge.read) — \(edge.wins)/\(edge.n), W95↓ \(pct(edge.w95lo)) vs \(pct(edge.implied)) paid"))
            } else if stored("notified.edge.read") == nil {
                // First observation: record silently, don't notify on install.
                out.append(("notified.edge.read", readStamp, "", ""))
            }
            if edge.w95lo >= edge.implied, stored("notified.edge.crossed") == nil {
                out.append(("notified.edge.crossed", edge.dateString,
                            "🚨 NO-CARRY EDGE FLIP",
                            "Wilson lower bound \(pct(edge.w95lo)) cleared the implied price \(pct(edge.implied)). Pilot decision time — see #poly-tripwires."))
            }
        }

        for wire in snapshot.tripwires where wire.alert {
            let key = "notified.tripwire.\(wire.id)"
            let stamp = String(wire.line.prefix(80))
            if stored(key) != stamp {
                out.append((key, stamp, "Tripwire: \(wire.name)", String(wire.line.prefix(160))))
            }
        }

        if let digest = snapshot.digest.value, digest.hasAlarm {
            let key = "notified.digest.alarm"
            if stored(key) != digest.dateString {
                out.append((key, digest.dateString, "Digest alarm", digest.bottomLine))
            }
        }
        return out
    }

    public func evaluate(_ snapshot: DeskSnapshot) {
        for item in pendingNotifications(for: snapshot) {
            defaults.set(item.stamp, forKey: item.key)
            guard available, !item.title.isEmpty else { continue }
            let content = UNMutableNotificationContent()
            content.title = item.title
            content.body = item.body
            content.sound = .default
            let request = UNNotificationRequest(identifier: item.key, content: content, trigger: nil)
            UNUserNotificationCenter.current().add(request)
        }
    }

    private func stored(_ key: String) -> String? { defaults.string(forKey: key) }

    private func pct(_ value: Double) -> String {
        String(format: "%.1f%%", value * 100)
    }
}
