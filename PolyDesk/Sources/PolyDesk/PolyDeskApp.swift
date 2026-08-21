import SwiftUI
import DeskData
import DeskUI

@main
struct PolyDeskApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @State private var store = DeskStore()

    var body: some Scene {
        WindowGroup(id: "main") {
            RootSplitView()
                .environment(store)
                .task { store.start() }
        }
        .defaultSize(width: 1150, height: 780)

        MenuBarExtra {
            MenuBarPopover()
                .environment(store)
                .task { store.start() }     // idempotent — menu bar may materialize first
        } label: {
            Text(store.menuBarTitle)
        }
        .menuBarExtraStyle(.window)

        Settings {
            SettingsView()
                .environment(store)
        }
    }
}
