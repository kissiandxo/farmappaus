import SwiftUI

@main
struct HostlineApp: App {
    @StateObject private var store = LiveStore()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(store)
                .onChange(of: phase) { _, new in
                    if new == .active { store.start() } else { store.stop() }
                }
                .onAppear {
                    UIApplication.shared.isIdleTimerDisabled = true // host-stand tablet stays on
                    LiveStore.requestNotificationPermission()
                    store.start()
                }
        }
    }
}

struct RootView: View {
    @EnvironmentObject var store: LiveStore
    @State private var showSettings = false

    var body: some View {
        NavigationStack {
            Group {
                if !store.isConfigured {
                    WelcomeView(showSettings: $showSettings)
                } else if let status = store.status {
                    DashboardView(status: status)
                } else {
                    ConnectionView()
                }
            }
            .navigationTitle(store.status?.site ?? "Hostline")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { ConnectionBadge() }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { showSettings = true } label: { Image(systemName: "gearshape") }
                        .accessibilityLabel("Settings")
                }
            }
            .sheet(isPresented: $showSettings) { SettingsView() }
        }
    }
}

// MARK: - Dashboard

struct DashboardView: View {
    let status: SiteStatus
    private let columns = [GridItem(.adaptive(minimum: 150), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                LazyVGrid(columns: columns, spacing: 12) {
                    StatTile(title: "Waiting now", value: "\(status.summary.peopleWaiting)")
                    StatTile(title: "Longest wait", value: formatDuration(status.summary.longestWaitS),
                             tint: waitTint(status.summary.longestWaitS))
                    StatTile(title: "Avg wait (15 min)", value: formatDuration(status.avgWait15m))
                    StatTile(title: "Tables occupied",
                             value: "\(status.summary.tablesOccupied)/\(status.summary.tablesTotal)")
                    StatTile(title: "On the floor", value: "\(status.summary.occupancy)")
                    StatTile(title: "Walk-outs (15 min)", value: "\(status.walkouts15m)",
                             tint: status.walkouts15m >= 3 ? .orange : nil)
                }

                if !status.tableRows.isEmpty {
                    SectionHeader("Tables")
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 120), spacing: 8)], spacing: 8) {
                        ForEach(status.tableRows) { TableTile(row: $0) }
                    }
                }

                SectionHeader("Recent alerts")
                if status.alerts.isEmpty {
                    Text("None").foregroundStyle(.secondary)
                } else {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(status.alerts.reversed()) { AlertRow(alert: $0) }
                    }
                }
            }
            .padding()
        }
        .background(Color(.systemGroupedBackground))
    }

    private func waitTint(_ s: Double) -> Color? {
        s > 600 ? .red : (s > 300 ? .orange : nil)
    }
}

struct StatTile: View {
    let title: String
    let value: String
    var tint: Color? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.subheadline).foregroundStyle(.secondary)
            Text(value)
                .font(.system(size: 38, weight: .semibold, design: .rounded))
                .monospacedDigit()
                .foregroundStyle(tint ?? .primary)
                .minimumScaleFactor(0.6)
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
        .background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 14))
        .accessibilityElement(children: .combine)
    }
}

struct TableTile: View {
    let row: TableRow

    var body: some View {
        HStack(spacing: 0) {
            Rectangle().fill(row.table.occupied ? Color.orange : Color.green).frame(width: 4)
            VStack(alignment: .leading, spacing: 2) {
                Text(row.name).font(.headline)
                Text(row.table.occupied ? "Seated \(formatDuration(row.table.stateForS))" : "Open")
                    .font(.caption).foregroundStyle(.secondary)
                Text("\(row.table.seats) seats").font(.caption2).foregroundStyle(.secondary)
            }
            .padding(10)
            Spacer(minLength: 0)
        }
        .background(Color(.secondarySystemGroupedBackground))
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .accessibilityElement(children: .combine)
    }
}

struct AlertRow: View {
    let alert: AlertItem

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: alert.isCritical ? "exclamationmark.octagon.fill" : "exclamationmark.triangle.fill")
                .foregroundStyle(alert.isCritical ? .red : .orange)
            VStack(alignment: .leading, spacing: 2) {
                Text(alert.message)
                Text(Date(timeIntervalSince1970: alert.ts), style: .time)
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

struct SectionHeader: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View { Text(text).font(.headline).foregroundStyle(.secondary) }
}

// MARK: - Connection states

struct ConnectionBadge: View {
    @EnvironmentObject var store: LiveStore

    private var state: (label: String, color: Color) {
        switch store.connection {
        case .live: return ("Live", .green)
        case .demo: return ("Demo", .blue)
        case .connecting: return ("Connecting", .gray)
        case .failed: return ("Offline", .red)
        case .notConfigured: return ("Not set up", .gray)
        }
    }

    var body: some View {
        Label(state.label, systemImage: "circle.fill")
            .labelStyle(.titleAndIcon)
            .font(.caption)
            .foregroundStyle(state.color)
    }
}

struct ConnectionView: View {
    @EnvironmentObject var store: LiveStore

    var body: some View {
        VStack(spacing: 12) {
            if case .failed(let reason) = store.connection {
                Image(systemName: "wifi.exclamationmark").font(.largeTitle).foregroundStyle(.secondary)
                Text("Can't reach your Hostline box").font(.headline)
                Text(reason).font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
                Button("Try again") { Task { await store.refresh() } }.buttonStyle(.bordered)
            } else {
                ProgressView("Connecting…")
            }
        }
        .padding()
    }
}

struct WelcomeView: View {
    @EnvironmentObject var store: LiveStore
    @Binding var showSettings: Bool

    var body: some View {
        VStack(spacing: 16) {
            Image(systemName: "person.3.sequence.fill").font(.system(size: 52)).foregroundStyle(.tint)
            Text("Live wait times and tables").font(.title2.bold())
            Text("Connect to the Hostline box in your restaurant to see who is waiting, which tables are free, and get alerts before guests walk out.")
                .multilineTextAlignment(.center).foregroundStyle(.secondary)
            Button("Connect to my restaurant") { showSettings = true }.buttonStyle(.borderedProminent)
            Button("Try the demo") { store.demoMode = true }.buttonStyle(.bordered)
        }
        .padding(32)
        .frame(maxWidth: 520)
    }
}

// MARK: - Settings

struct SettingsView: View {
    @EnvironmentObject var store: LiveStore
    @Environment(\.dismiss) private var dismiss
    @State private var url = ""
    @State private var token = ""

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("192.168.1.20 or hostline.local", text: $url)
                        .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("Access token (if set)", text: $token)
                } header: {
                    Text("Hostline box")
                } footer: {
                    Text("Use the address your installer gave you. Your phone must be on the restaurant's network.")
                }
                Section {
                    Toggle("Demo mode", isOn: $store.demoMode)
                } footer: {
                    Text("Shows a sample restaurant, no box needed.")
                }
                Section("About") {
                    LabeledContent("Version",
                                   value: Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "–")
                    Text("Hostline shows counts and wait times only. It never receives video, photos or faces.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        store.serverURL = url
                        store.token = token
                        if !url.isEmpty && store.demoMode { store.demoMode = false } else { store.restart() }
                        dismiss()
                    }
                    .disabled(!url.isEmpty && LiveStore.endpoint(url) == nil)
                }
            }
            .onAppear { url = store.serverURL; token = store.token }
        }
    }
}
