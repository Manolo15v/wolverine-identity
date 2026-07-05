import SwiftUI

struct ContentView: View {
    @StateObject private var manager = ExtensionManager()

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("openwolverine driver")
                .font(.title2).bold()
            Text("Razer Wolverine V3 Tournament Edition → HID gamepad")
                .foregroundStyle(.secondary)

            HStack(spacing: 12) {
                Button("Activate driver") { manager.activate() }
                Button("Deactivate driver") { manager.deactivate() }
            }

            GroupBox("Status") {
                Text(manager.status)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .textSelection(.enabled)
            }

            Text("Verify with: systemextensionsctl list")
                .font(.footnote.monospaced())
                .foregroundStyle(.secondary)
        }
        .padding(24)
        .frame(minWidth: 480)
        .onAppear { manager.activate() }  // auto-activate on launch (dev iteration)
    }
}
