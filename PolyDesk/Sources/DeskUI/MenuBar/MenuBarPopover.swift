import SwiftUI
import DeskData
import DeskModel

/// The menu-bar popover: mini gauge, tripwire status, digest bottom line, open-app button.
public struct MenuBarPopover: View {
    @Environment(DeskStore.self) private var store
    @Environment(\.deskTheme) private var theme
    @Environment(\.openWindow) private var openWindow

    public init() {}

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let edge = store.snapshot.edge.value {
                VStack(alignment: .leading, spacing: 6) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(edge.isEdge ? "EDGE — pilot decision time" : "NO-carry edge watch")
                            .font(.headline)
                            .foregroundStyle(edge.isEdge ? theme.positive : .primary)
                        Spacer()
                        if let wins = edge.winsToCross, !edge.isEdge {
                            Text("\(wins) wins to go")
                                .font(.caption.weight(.semibold)).foregroundStyle(theme.accent)
                        }
                    }
                    CountdownGauge(edge: edge, compact: true)
                    Text("\(edge.wins)/\(edge.n) resolved NO · W95↓ \(Fmt.pct(edge.w95lo)) vs \(Fmt.pct(edge.implied)) paid")
                        .font(.caption2).foregroundStyle(.secondary).monospacedDigit()
                }
            } else {
                Text("No edge data yet").font(.callout).foregroundStyle(.secondary)
            }

            Divider()

            ForEach(store.snapshot.tripwires) { wire in
                HStack(spacing: 6) {
                    Circle().fill(wire.alert ? theme.negative : theme.positive)
                        .frame(width: 7, height: 7)
                    Text(wire.name).font(.caption)
                    Spacer()
                    Text(wire.alert ? "ALERT" : "quiet").font(.caption2)
                        .foregroundStyle(wire.alert ? theme.negative : .secondary)
                }
            }

            if let digest = store.snapshot.digest.value, !digest.bottomLine.isEmpty {
                Divider()
                Text(cleanMarkdown(digest.bottomLine))
                    .font(.caption2).foregroundStyle(.secondary).lineLimit(3)
            }

            Divider()

            HStack {
                Button("Open PolyDesk") {
                    openWindow(id: "main")
                    NSApp.activate(ignoringOtherApps: true)
                }
                Spacer()
                Button {
                    Task { await store.refreshNow() }
                } label: {
                    Image(systemName: "arrow.clockwise")
                }
                .help("Refresh now")
                Button {
                    NSApp.terminate(nil)
                } label: {
                    Image(systemName: "power")
                }
                .help("Quit PolyDesk")
            }
            .buttonStyle(.borderless)
        }
        .padding(14)
        .frame(width: 340)
    }
}
