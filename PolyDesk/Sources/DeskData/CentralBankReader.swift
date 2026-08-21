import Foundation
import DeskModel

/// Reads the macro reflex variant's central-bank data: latest-value snapshots
/// (snapshots/cb_*.json) and PILOT review artifacts (artifacts/cb_*.md + macro_ecb_*).
/// Separate root from the bot dir — override with POLYDESK_REFLEX_ROOT.
public struct CentralBankReader: Sendable {
    public let root: URL

    public init(root: URL? = nil,
                environment: [String: String] = ProcessInfo.processInfo.environment) {
        if let root {
            self.root = root
        } else if let override = environment["POLYDESK_REFLEX_ROOT"], !override.isEmpty {
            self.root = URL(fileURLWithPath: (override as NSString).expandingTildeInPath, isDirectory: true)
        } else {
            self.root = FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent(".openclaw/reflexes/macro/pilot", isDirectory: true)
        }
    }

    private func isCentralBank(_ fileName: String) -> Bool {
        fileName.hasPrefix("cb_") || fileName.hasPrefix("pw_") || fileName.hasPrefix("macro_ecb")
    }

    public func read(maxArtifacts: Int = 20) -> CentralBankState? {
        let fm = FileManager.default
        let snapshotsDir = root.appendingPathComponent("snapshots")
        let artifactsDir = root.appendingPathComponent("artifacts")
        guard fm.fileExists(atPath: snapshotsDir.path) else { return nil }

        var snapshots: [CBSnapshot] = []
        for name in (try? fm.contentsOfDirectory(atPath: snapshotsDir.path)) ?? []
        where isCentralBank(name) && name.hasSuffix(".json") {
            if let data = try? Data(contentsOf: snapshotsDir.appendingPathComponent(name)),
               let snap = try? JSONDecoder().decode(CBSnapshot.self, from: data) {
                snapshots.append(snap)
            }
        }
        snapshots.sort { $0.name < $1.name }

        var artifacts: [CBArtifact] = []
        // File names embed the timestamp (…_YYYYMMDD_HHMMSS.md) — newest first by name.
        let artifactNames = ((try? fm.contentsOfDirectory(atPath: artifactsDir.path)) ?? [])
            .filter { isCentralBank($0) && $0.hasSuffix(".md") }
            .sorted(by: >)
            .prefix(maxArtifacts)
        for name in artifactNames {
            guard let text = try? String(contentsOf: artifactsDir.appendingPathComponent(name),
                                         encoding: .utf8),
                  let artifact = Self.parseArtifact(fileName: name, text: text) else { continue }
            artifacts.append(artifact)
        }

        return CentralBankState(snapshots: snapshots, artifacts: artifacts)
    }

    /// Parses a PILOT review card:
    ///   `- **watch:** name`, `- **detected:** ts`, `- **title:** …`, `- **link:** …`
    ///   + fenced `## Old value` / `## New value` blocks.
    static func parseArtifact(fileName: String, text: String) -> CBArtifact? {
        func field(_ key: String) -> String? {
            let pattern = "- \\*\\*" + key + ":\\*\\* ([^\\n]+)"
            guard let range = text.range(of: pattern, options: .regularExpression) else { return nil }
            let line = String(text[range])
            return line.components(separatedBy: ":** ").last?.trimmingCharacters(in: .whitespaces)
        }

        func fenced(after heading: String) -> String {
            guard let headingRange = text.range(of: heading) else { return "" }
            let tail = text[headingRange.upperBound...]
            guard let open = tail.range(of: "```") else { return "" }
            let afterOpen = tail[open.upperBound...]
            guard let close = afterOpen.range(of: "```") else { return "" }
            return String(afterOpen[..<close.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
        }

        guard let watch = field("watch") else { return nil }
        return CBArtifact(fileName: fileName,
                          watch: watch,
                          detected: field("detected") ?? "",
                          title: field("title") ?? watch,
                          oldValue: fenced(after: "## Old value"),
                          newValue: fenced(after: "## New value"),
                          link: field("link") ?? field("locator"))
    }
}
