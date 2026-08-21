import SwiftUI
import DeskData

struct SettingsView: View {
    @Environment(DeskStore.self) private var store
    @AppStorage("notificationsEnabled") private var notificationsEnabled = true

    var body: some View {
        Form {
            Section("Data") {
                LabeledContent("Data root", value: store.root.path)
                Text("Override with the POLYDESK_DATA_ROOT environment variable. The app is strictly read-only — it never writes into the bot directory.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section("Notifications") {
                Toggle("Edge-flip and tripwire notifications", isOn: $notificationsEnabled)
                Text("Fires on: NO-carry read transitions, the Wilson-bound crossing, any tripwire leaving QUIET, and a 🚨 digest bottom line. Notifications require the bundled .app (scripts/build_app.sh).")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
        .frame(width: 480)
        .padding()
    }
}
