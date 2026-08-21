import Foundation

/// The one immutable aggregate the loader emits per refresh. Everything the UI shows lives here.
public struct DeskSnapshot: Sendable {
    public var edge: Loaded<EdgeStatus>
    public var digest: Loaded<Digest>
    public var scoreboardText: Loaded<ScoreboardText>
    public var scoreboardHistory: Loaded<[ScoreboardSnapshot]>
    public var decisions: Loaded<[StrategyDecision]>
    public var explore: Loaded<[ExploreTrade]>
    public var noCarry: Loaded<[NoCarryPosition]>
    public var calibration: Loaded<[CalibrationRow]>
    public var brier: Loaded<[BrierRow]>
    public var trials: Loaded<TrialsReport>
    public var analyst: Loaded<AnalystNote>
    public var winQuality: Loaded<WinQuality>
    public var strategyBrief: Loaded<StrategyBriefSummary>
    public var paperLab: Loaded<PaperLabSnapshot>
    public var dayTrading: Loaded<DayTradingSnapshot>
    public var dayBacktest: Loaded<DayBacktestSnapshot>
    public var radarBridge: Loaded<RadarBridgeSnapshot>
    public var reflexTrendPulse: Loaded<ReflexTrendPulseSnapshot>
    public var decisionLayer: Loaded<DecisionLayer>
    public var pmxtReadonly: Loaded<PMXTReadOnlySnapshot>
    public var worldIntel: Loaded<WorldIntelSnapshot>
    public var tripwires: [Tripwire]
    public var miniBriefs: [MiniBrief]
    public var lessons: Loaded<String>
    public var arbBlacklistCount: Int?
    public var ops: [JobHealth]
    public var centralBanks: Loaded<CentralBankState>
    public var cronJobs: Loaded<[CronJobHealth]>
    public var resolutionCalendar: Loaded<ResolutionCalendar>
    public var reflexHealth: Loaded<ReflexHealth>
    /// mtimes of files the gateway crons are supposed to refresh (see CronArtifact).
    public var artifactTimes: [String: Date]
    public var loadedAt: Date

    public init(edge: Loaded<EdgeStatus> = .empty,
                digest: Loaded<Digest> = .empty,
                scoreboardText: Loaded<ScoreboardText> = .empty,
                scoreboardHistory: Loaded<[ScoreboardSnapshot]> = .empty,
                decisions: Loaded<[StrategyDecision]> = .empty,
                explore: Loaded<[ExploreTrade]> = .empty,
                noCarry: Loaded<[NoCarryPosition]> = .empty,
                calibration: Loaded<[CalibrationRow]> = .empty,
                brier: Loaded<[BrierRow]> = .empty,
                trials: Loaded<TrialsReport> = .empty,
                analyst: Loaded<AnalystNote> = .empty,
                winQuality: Loaded<WinQuality> = .empty,
                strategyBrief: Loaded<StrategyBriefSummary> = .empty,
                paperLab: Loaded<PaperLabSnapshot> = .empty,
                dayTrading: Loaded<DayTradingSnapshot> = .empty,
                dayBacktest: Loaded<DayBacktestSnapshot> = .empty,
                radarBridge: Loaded<RadarBridgeSnapshot> = .empty,
                reflexTrendPulse: Loaded<ReflexTrendPulseSnapshot> = .empty,
                decisionLayer: Loaded<DecisionLayer> = .empty,
                pmxtReadonly: Loaded<PMXTReadOnlySnapshot> = .empty,
                worldIntel: Loaded<WorldIntelSnapshot> = .empty,
                tripwires: [Tripwire] = [],
                miniBriefs: [MiniBrief] = [],
                lessons: Loaded<String> = .empty,
                arbBlacklistCount: Int? = nil,
                ops: [JobHealth] = [],
                centralBanks: Loaded<CentralBankState> = .empty,
                cronJobs: Loaded<[CronJobHealth]> = .empty,
                resolutionCalendar: Loaded<ResolutionCalendar> = .empty,
                reflexHealth: Loaded<ReflexHealth> = .empty,
                artifactTimes: [String: Date] = [:],
                loadedAt: Date = .distantPast) {
        self.edge = edge
        self.digest = digest
        self.scoreboardText = scoreboardText
        self.scoreboardHistory = scoreboardHistory
        self.decisions = decisions
        self.explore = explore
        self.noCarry = noCarry
        self.calibration = calibration
        self.brier = brier
        self.trials = trials
        self.analyst = analyst
        self.winQuality = winQuality
        self.strategyBrief = strategyBrief
        self.paperLab = paperLab
        self.dayTrading = dayTrading
        self.dayBacktest = dayBacktest
        self.radarBridge = radarBridge
        self.reflexTrendPulse = reflexTrendPulse
        self.decisionLayer = decisionLayer
        self.pmxtReadonly = pmxtReadonly
        self.worldIntel = worldIntel
        self.tripwires = tripwires
        self.miniBriefs = miniBriefs
        self.lessons = lessons
        self.arbBlacklistCount = arbBlacklistCount
        self.ops = ops
        self.centralBanks = centralBanks
        self.cronJobs = cronJobs
        self.resolutionCalendar = resolutionCalendar
        self.reflexHealth = reflexHealth
        self.artifactTimes = artifactTimes
        self.loadedAt = loadedAt
    }

    public static let empty = DeskSnapshot()

    public var anyTripwireAlert: Bool {
        tripwires.contains(where: \.alert) || (edge.value?.alert ?? false)
    }

    /// launchd lanes past their slot with no run today.
    public var overdueJobs: [JobHealth] {
        ops.filter { if case .overdue = $0.status { return true }; return false }
    }

    /// Gateway jobs that are enabled and whose last run errored.
    public var failingCronJobs: [CronJobHealth] {
        cronJobs.value?.liveFailures ?? []
    }

    /// Lanes that did not produce today across BOTH schedulers.
    ///
    /// This is the number that was missing in August: the gateway fleet died and the only symptom
    /// was the digest printing "⏳ stale", which looks like a quiet lane rather than a dead one.
    /// A silent scheduler is the most expensive failure this desk has, so it gets promoted to the
    /// dashboard and the menu bar instead of waiting to be discovered.
    public var lanesDown: Int { overdueJobs.count + failingCronJobs.count + silentCronFailures.count }

    /// Gateway crons cross-checked against the artifact each is supposed to write.
    public var cronCorrelation: [CronArtifact.Result] {
        CronArtifact.correlate(jobs: cronJobs.value ?? [], artifactTimes: artifactTimes)
    }

    /// Crons reporting `ok` whose artifact predates the run that claimed success. These are
    /// invisible to `failingCronJobs` by construction — the cron is green.
    public var silentCronFailures: [CronArtifact.Result] { cronCorrelation.silentFailures }

    /// Freshness of the file backing a lane, so the UI can show age beside expected cadence.
    /// `nil` for lanes with no single backing file (tripwires, ops) — those are computed.
    public func freshness(for lane: LaneID) -> Freshness? {
        switch lane {
        case .dashboard: digest.freshness()
        case .decisionLayer: decisionLayer.freshness()
        case .marketSurface: pmxtReadonly.freshness()
        case .edgeWatch: edge.freshness()
        case .paperLab: paperLab.freshness()
        case .strategyV2: strategyBrief.freshness()
        case .noCarry: noCarry.freshness()
        case .explore: explore.freshness()
        case .dayDesk: dayTrading.freshness()
        case .dayEvidence: dayBacktest.freshness()
        case .calibration: calibration.freshness()
        case .brier: brier.freshness()
        case .trials, .evidence: trials.freshness()
        case .analyst: analyst.freshness()
        case .centralBanks: centralBanks.freshness()
        case .lessons: lessons.freshness()
        case .newsflow: radarBridge.freshness()
        case .reflexFleet: reflexHealth.freshness()
        case .arb, .movers, .tripwires, .opsHealth: nil
        }
    }
}
