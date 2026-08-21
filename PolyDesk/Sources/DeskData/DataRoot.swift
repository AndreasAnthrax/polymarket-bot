import Foundation

/// Resolves where the bot's files live. Priority mirrors PokeSwift's ContentLocator:
/// env override → default checkout path. POLYDESK_DATA_ROOT lets tests/scratch copies retarget
/// the whole app without touching code.
public enum DataRoot {
    public static func resolve(environment: [String: String] = ProcessInfo.processInfo.environment) -> URL {
        if let override = environment["POLYDESK_DATA_ROOT"], !override.isEmpty {
            return URL(fileURLWithPath: (override as NSString).expandingTildeInPath, isDirectory: true)
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("code/polymarket-bot", isDirectory: true)
    }
}
