import Foundation
import Security
import UserNotifications

/// Polls the on-site Hostline box and raises local notifications for new alerts.
@MainActor
final class LiveStore: ObservableObject {
    enum Connection: Equatable { case notConfigured, connecting, live, demo, failed(String) }

    @Published private(set) var status: SiteStatus?
    @Published private(set) var connection: Connection = .notConfigured
    @Published private(set) var lastUpdated: Date?

    @Published var serverURL: String {
        didSet { UserDefaults.standard.set(serverURL, forKey: Self.urlKey) }
    }
    @Published var demoMode: Bool {
        didSet { UserDefaults.standard.set(demoMode, forKey: Self.demoKey); restart() }
    }
    var token: String {
        get { Keychain.read(Self.tokenKey) ?? "" }
        set { Keychain.write(Self.tokenKey, newValue); objectWillChange.send() }
    }

    private static let urlKey = "hostline.serverURL"
    private static let demoKey = "hostline.demoMode"
    private static let tokenKey = "hostline.apiToken"
    private var task: Task<Void, Never>?
    private var seenAlertIDs: Set<String> = []
    private var primed = false
    private let decoder = JSONDecoder()

    init() {
        serverURL = UserDefaults.standard.string(forKey: Self.urlKey) ?? ""
        demoMode = UserDefaults.standard.bool(forKey: Self.demoKey)
    }

    var isConfigured: Bool { demoMode || Self.endpoint(serverURL) != nil }

    func start() {
        guard task == nil else { return }
        task = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                try? await Task.sleep(for: .seconds(3))
            }
        }
    }

    func stop() { task?.cancel(); task = nil }

    func restart() {
        stop()
        status = nil
        seenAlertIDs = []
        primed = false
        start()
    }

    func refresh() async {
        if demoMode {
            status = DemoData.status(at: Date())
            connection = .demo
            lastUpdated = Date()
            return
        }
        guard let url = Self.endpoint(serverURL) else {
            connection = .notConfigured
            return
        }
        if status == nil { connection = .connecting }
        var request = URLRequest(url: url, timeoutInterval: 5)
        if !token.isEmpty { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
            switch http.statusCode {
            case 200: break
            case 401: throw StoreError.message("Wrong or missing access token")
            default: throw StoreError.message("Server returned \(http.statusCode)")
            }
            let new = try decoder.decode(SiteStatus.self, from: data)
            notifyNewAlerts(new.alerts)
            status = new
            connection = .live
            lastUpdated = Date()
        } catch let StoreError.message(text) {
            connection = .failed(text)
        } catch is DecodingError {
            connection = .failed("Unexpected response — is this a Hostline box?")
        } catch {
            connection = .failed(error.localizedDescription)
        }
    }

    /// Accepts "192.168.1.20", "192.168.1.20:8080" or a full URL.
    static func endpoint(_ raw: String) -> URL? {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { return nil }
        if !s.contains("://") { s = "http://" + s }
        guard var comps = URLComponents(string: s), let host = comps.host, !host.isEmpty else { return nil }
        if comps.port == nil && comps.scheme == "http" { comps.port = 8080 }
        comps.path = "/api/status"
        comps.query = nil
        return comps.url
    }

    // MARK: notifications

    static func requestNotificationPermission() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
    }

    private func notifyNewAlerts(_ alerts: [AlertItem]) {
        let fresh = alerts.filter { !seenAlertIDs.contains($0.id) }
        seenAlertIDs.formUnion(alerts.map(\.id))
        // The first fetch only learns what already happened; don't replay history.
        guard primed else { primed = true; return }
        for alert in fresh {
            let content = UNMutableNotificationContent()
            content.title = alert.isCritical ? "Hostline — urgent" : "Hostline"
            content.body = alert.message
            content.sound = .default
            let req = UNNotificationRequest(identifier: alert.id, content: content, trigger: nil)
            UNUserNotificationCenter.current().add(req)
        }
    }
}

enum StoreError: Error { case message(String) }

/// Minimal Keychain wrapper for the API token.
enum Keychain {
    private static func query(_ key: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "com.hostline.app",
         kSecAttrAccount as String: key]
    }

    static func read(_ key: String) -> String? {
        var q = query(key)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: AnyObject?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess,
              let data = out as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func write(_ key: String, _ value: String) {
        SecItemDelete(query(key) as CFDictionary)
        guard !value.isEmpty else { return }
        var q = query(key)
        q[kSecValueData as String] = Data(value.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        SecItemAdd(q as CFDictionary, nil)
    }
}
