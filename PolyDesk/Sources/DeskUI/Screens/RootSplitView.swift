import SwiftUI
import DeskData
import DeskModel

/// The main window: sidebar of lanes + detail screen. State-driven (PokeSwift routing spirit).
public struct RootSplitView: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme
    @State private var selection: LaneID? = .dashboard

    public init() {}

    public var body: some View {
        NavigationSplitView {
            SidebarView(selection: $selection)
                .navigationSplitViewColumnWidth(min: 190, ideal: 210)
        } detail: {
            VStack(spacing: 0) {
                cadenceStrip
                detailView
            }
            .frame(minWidth: 640, minHeight: 480)
        }
        .toolbar {
            ToolbarItem(placement: .status) {
                if store.isRefreshing {
                    ProgressView().controlSize(.small)
                } else if let last = store.lastRefresh {
                    Text("updated \(last.formatted(date: .omitted, time: .shortened))")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            ToolbarItem {
                Button {
                    Task { await store.refreshNow() }
                } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                }
                .keyboardShortcut("r")
                .help("Re-read all desk files (⌘R)")
            }
        }
        .navigationTitle(selection?.title ?? "PolyDesk")
    }

    /// One strip, every tab: how old this lane's data is, next to how old it is SUPPOSED to
    /// be. Without it a 7-hour-old calibration ledger looks broken when it is simply on
    /// cadence — and an accrual instrument looks broken when it is working perfectly.
    @ViewBuilder
    private var cadenceStrip: some View {
        let lane = selection ?? .dashboard
        HStack(spacing: 8) {
            Image(systemName: lane.isAccrual ? "hourglass" : "clock")
                .font(.caption2)
            Text(lane.cadence).font(.caption2)
            if let f = store.snapshot.freshness(for: lane) {
                Text("·").font(.caption2)
                Text(ageText(f)).font(.caption2).foregroundStyle(ageColor(f))
            }
            if lane.isAccrual {
                Text("· accrual instrument — moves on resolution, not on the clock")
                    .font(.caption2)
            }
            Spacer()
        }
        .foregroundStyle(.secondary)
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
        .background(.quaternary.opacity(0.25))
        .overlay(alignment: .bottom) { Divider() }
    }

    private func ageText(_ f: Freshness) -> String {
        switch f {
        case .fresh: "updated today"
        case .stale(let d): "\(d)d old"
        case .missing: "no data yet"
        case .parseError: "parse issue"
        }
    }

    private func ageColor(_ f: Freshness) -> Color {
        switch f {
        case .fresh: .secondary
        case .stale: theme.warn
        case .missing: .secondary
        case .parseError: theme.negative
        }
    }

    @ViewBuilder
    private var detailView: some View {
        switch selection ?? .dashboard {
        case .dashboard: DashboardScreen()
        case .decisionLayer: DecisionLayerScreen()
        case .marketSurface: MarketSurfaceScreen()
        case .edgeWatch: EdgeWatchScreen()
        case .paperLab: PaperLabScreen()
        case .strategyV2: StrategyV2Screen()
        case .noCarry: NoCarryScreen()
        case .explore: ExploreScreen()
        case .arb: ArbMemorialScreen()
        case .dayDesk: DayDeskScreen()
        case .dayEvidence: DayEvidenceScreen()
        case .calibration: CalibrationScreen()
        case .brier: BrierScreen()
        case .trials: TrialsScreen()
        case .evidence: EvidenceScreen()
        case .analyst: AnalystScreen()
        case .centralBanks: CentralBanksScreen()
        case .newsflow: NewsflowScreen()
        case .tripwires: TripwiresScreen()
        case .movers: MoversScreen()
        case .lessons: LessonsScreen()
        case .reflexFleet: ReflexFleetScreen()
        case .opsHealth: OpsHealthScreen()
        }
    }
}

struct SidebarView: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme
    @Binding var selection: LaneID?

    var body: some View {
        List(selection: $selection) {
            ForEach(SidebarSection.allCases, id: \.self) { section in
                Section(section.title) {
                    ForEach(LaneID.lanes(in: section)) { lane in
                        Label {
                            HStack {
                                Text(lane.title)
                                Spacer()
                                statusDot(for: lane)
                            }
                        } icon: {
                            Image(systemName: lane.systemImage)
                        }
                        .tag(lane)
                    }
                }
            }
        }
        .listStyle(.sidebar)
    }

    @ViewBuilder
    private func statusDot(for lane: LaneID) -> some View {
        switch lane {
        case .decisionLayer:
            if let count = store.snapshot.decisionLayer.value?.candidates.count {
                Text("\(count)").font(.caption2.weight(.bold)).foregroundStyle(theme.accent)
            }
        case .marketSurface:
            if let tails = store.snapshot.pmxtReadonly.value?.liquidTailRiskMarkets.count {
                Text("\(tails)").font(.caption2.weight(.bold)).foregroundStyle(theme.warn)
            }
        case .paperLab:
            if let active = store.snapshot.paperLab.value?.activeBooks.count, active > 0 {
                Text("\(active)").font(.caption2.weight(.bold)).foregroundStyle(theme.accent)
            }
        case .dayDesk:
            if let open = store.snapshot.dayTrading.value?.totalOpenPositions, open > 0 {
                Text("\(open)").font(.caption2.weight(.bold)).foregroundStyle(theme.accent)
            } else if store.snapshot.dayTrading.value?.gate?.allow == true {
                Circle().fill(theme.positive).frame(width: 7, height: 7)
            }
        case .edgeWatch:
            if store.snapshot.edge.value?.isEdge == true {
                Circle().fill(theme.positive).frame(width: 7, height: 7)
            } else if let wins = store.snapshot.edge.value?.winsToCross {
                Text("\(wins)").font(.caption2.weight(.bold)).foregroundStyle(theme.accent)
            }
        case .tripwires:
            if store.snapshot.anyTripwireAlert {
                Circle().fill(theme.negative).frame(width: 7, height: 7)
            }
        case .opsHealth:
            if store.snapshot.ops.contains(where: { if case .overdue = $0.status { true } else { false } }) {
                Circle().fill(theme.warn).frame(width: 7, height: 7)
            }
        default:
            EmptyView()
        }
    }
}
