import Foundation

/// Latest value of one central-bank reflex watch (snapshots/cb_*.json).
public struct CBSnapshot: Codable, Equatable, Sendable, Identifiable {
    public var id: String { name }
    public var name: String
    public var value: String
    public var updated: String

    public init(name: String, value: String, updated: String) {
        self.name = name
        self.value = value
        self.updated = updated
    }

    /// Price guardians (Fed "no change" legs + the `_mkt` powers markets) store a probability.
    public var isGuardian: Bool { name.contains("nochange") || name.hasSuffix("_mkt") }

    public var probability: Double? {
        guard isGuardian else { return nil }
        return Double(value)
    }

    public var displayName: String {
        switch name {
        case "cb_fed_speeches": "Fed speeches"
        case "cb_fed_testimony": "Fed testimony"
        case "cb_boe_news": "Bank of England"
        case "cb_boj_whatsnew": "Bank of Japan"
        case "cb_fed_july_nochange": "Fed July — no change"
        case "cb_fed_sept_nochange": "Fed September — no change"
        case "macro_ecb_press": "ECB press"
        case "pw_iran_gnews": "Iran — monetary/sanctions"
        case "pw_russia_gnews": "Russia — CBR/ruble"
        case "pw_mexico_gnews": "Mexico — Banxico/peso"
        case "pw_china_gnews": "China — PBOC/yuan"
        case "pw_uae_gnews": "UAE — CBUAE/dirham"
        case "pw_opec_gnews": "OPEC — output/quotas"
        case "pw_iran_invade_mkt": "US invades Iran <2027"
        case "pw_russia_peace_mkt": "Russia-Ukraine peace <2027"
        case "pw_china_taiwan_mkt": "China-Taiwan clash <2027"
        case "pw_oil_wti_mkt": "WTI $90 (rolls monthly)"
        default: name
        }
    }
}

/// One reflex review artifact (a detected change): parsed from the PILOT markdown card.
public struct CBArtifact: Equatable, Sendable, Identifiable {
    public var id: String { fileName }
    public var fileName: String
    public var watch: String
    public var detected: String
    public var title: String
    public var oldValue: String
    public var newValue: String
    public var link: String?

    public init(fileName: String, watch: String, detected: String, title: String,
                oldValue: String, newValue: String, link: String?) {
        self.fileName = fileName
        self.watch = watch
        self.detected = detected
        self.title = title
        self.oldValue = oldValue
        self.newValue = newValue
        self.link = link
    }
}

/// Everything the Central Banks screen shows.
public struct CentralBankState: Equatable, Sendable {
    public var snapshots: [CBSnapshot]
    public var artifacts: [CBArtifact]

    public init(snapshots: [CBSnapshot], artifacts: [CBArtifact]) {
        self.snapshots = snapshots
        self.artifacts = artifacts
    }

    public var guardians: [CBSnapshot] { snapshots.filter(\.isGuardian) }
    public var feeds: [CBSnapshot] { snapshots.filter { !$0.isGuardian } }
}
