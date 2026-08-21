import Foundation

/// Sidebar sections, in display order.
public enum SidebarSection: String, CaseIterable, Identifiable, Sendable {
    case overview, paperBooks, dayTrading, instruments, intel

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .overview: "Overview"
        case .paperBooks: "Paper Books"
        case .dayTrading: "Day Trading"
        case .instruments: "Instruments"
        case .intel: "Intel"
        }
    }
}

/// Every navigable lane in the app. Raw value doubles as the stable route id.
public enum LaneID: String, CaseIterable, Identifiable, Sendable {
    case dashboard, decisionLayer, marketSurface, edgeWatch
    case paperLab, strategyV2, noCarry, explore, arb
    case dayDesk, dayEvidence
    case calibration, brier, trials, evidence
    case analyst, centralBanks, newsflow, tripwires, movers, lessons, reflexFleet, opsHealth

    public var id: String { rawValue }

    public var section: SidebarSection {
        switch self {
        case .dashboard, .decisionLayer, .marketSurface, .edgeWatch: .overview
        case .paperLab, .strategyV2, .noCarry, .explore, .arb: .paperBooks
        case .dayDesk, .dayEvidence: .dayTrading
        case .calibration, .brier, .trials, .evidence: .instruments
        case .analyst, .centralBanks, .newsflow, .tripwires, .movers, .lessons, .reflexFleet, .opsHealth: .intel
        }
    }

    public var title: String {
        switch self {
        case .dashboard: "Dashboard"
        case .decisionLayer: "Decision Layer"
        case .marketSurface: "Market Surface"
        case .edgeWatch: "Edge Watch"
        case .paperLab: "Paper Lab"
        case .strategyV2: "Strategy v2"
        case .noCarry: "NO-carry"
        case .explore: "Explore"
        case .arb: "Arb (frozen)"
        case .dayDesk: "Day Desk"
        case .dayEvidence: "Day Evidence"
        case .calibration: "Calibration"
        case .brier: "Forecasts / Brier"
        case .trials: "Trials"
        case .evidence: "Evidence"
        case .analyst: "Analyst"
        case .centralBanks: "Central Banks"
        case .newsflow: "Newsflow"
        case .tripwires: "Tripwires"
        case .movers: "Movers"
        case .lessons: "Lessons"
        case .reflexFleet: "Reflex Fleet"
        case .opsHealth: "Ops Health"
        }
    }

    public var systemImage: String {
        switch self {
        case .dashboard: "square.grid.2x2"
        case .decisionLayer: "list.clipboard"
        case .marketSurface: "chart.xyaxis.line"
        case .edgeWatch: "target"
        case .paperLab: "chart.bar.doc.horizontal"
        case .strategyV2: "scope"
        case .noCarry: "banknote"
        case .explore: "sparkles"
        case .arb: "snowflake"
        case .dayDesk: "chart.line.uptrend.xyaxis"
        case .dayEvidence: "flask"
        case .calibration: "chart.dots.scatter"
        case .brier: "chart.bar"
        case .trials: "checkmark.seal"
        case .evidence: "scalemass"
        case .analyst: "brain"
        case .centralBanks: "building.columns"
        case .newsflow: "newspaper"
        case .tripwires: "bell.badge"
        case .movers: "waveform.path.ecg"
        case .lessons: "book.closed"
        case .reflexFleet: "antenna.radiowaves.left.and.right"
        case .opsHealth: "heart.text.square"
        }
    }

    /// How often this lane's DATA is expected to change — not how often the UI redraws.
    ///
    /// Added 2026-08-18 because the desk looked broken in the evening when it was merely
    /// on cadence: most lanes refresh once or twice a day, and several are accrual
    /// instruments that only move when a market resolves. Showing the expectation next to
    /// the age turns "stale?" into "on schedule".
    public var cadence: String {
        switch self {
        case .dashboard: "daily 14:15"
        case .decisionLayer: "daily 14:15"
        case .marketSurface: "live · every 15 min"
        case .edgeWatch: "daily 14:00"
        case .paperLab: "daily 08:00"
        case .strategyV2: "daily 11:45"
        case .noCarry: "daily 14:00"
        case .explore: "on resolution"
        case .arb: "frozen — kept as evidence"
        case .dayDesk: "live marks · books trade 16:10"
        case .dayEvidence: "weekly replay (Sun)"
        case .calibration: "accrues — grades on resolution"
        case .brier: "accrues — grades on resolution"
        case .trials: "on each verdict"
        case .evidence: "on each verdict"
        case .analyst: "daily 14:15"
        case .centralBanks: "hourly reflex · docs 12:45"
        case .newsflow: "live · every 30 min"
        case .tripwires: "alert-only"
        case .movers: "live · every 15 min"
        case .lessons: "on each loss or verdict"
        case .reflexFleet: "6 variants · every 30 min"
        case .opsHealth: "continuous"
        }
    }

    /// True when the lane accrues evidence rather than tracking a moving number — for these,
    /// an old timestamp is correct behaviour, not a fault.
    public var isAccrual: Bool {
        switch self {
        case .calibration, .brier, .trials, .evidence, .lessons, .explore, .arb: true
        default: false
        }
    }

    public static func lanes(in section: SidebarSection) -> [LaneID] {
        allCases.filter { $0.section == section }
    }
}
