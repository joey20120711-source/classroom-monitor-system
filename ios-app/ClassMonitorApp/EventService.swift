// Classroom Monitor Companion App v5.0 - Real-Time WebSocket & Remote Control
import Foundation
import UserNotifications

struct AlertEvent: Identifiable, Codable {
    let id: Int
    let time: String
    let label: String
    let duration: String
    let focus_rate: Double?
}

struct MonitorState: Codable {
    var mode: String = "exam"
    var paused: Bool = false
    var focus_rate: Double = 100.0
    var desktop_connected: Bool = false
}

private struct WSMessage: Codable {
    let type: String
    let state: MonitorState?
    let event: AlertEvent?
    let events: [AlertEvent]?
}

/// Real-time bidirectional WebSocket client (replaces 15s HTTP polling).
class EventStore: ObservableObject {
    @Published var events: [AlertEvent] = []
    @Published var state = MonitorState()
    @Published var connected: Bool = false
    @Published var lastError: String?
    @Published var serverURL: String {
        didSet { UserDefaults.standard.set(serverURL, forKey: "serverURL") }
    }

    private var socketTask: URLSessionWebSocketTask?
    private let session = URLSession(configuration: .default)

    init() {
        serverURL = UserDefaults.standard.string(forKey: "serverURL") ?? "http://192.168.1.10:5000"
    }

    func requestPermission() {
        UNUserNotificationCenter.current()
            .requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
    }

    func connect() {
        disconnect()
        var base = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !base.isEmpty else { return }
        if base.hasPrefix("https://") {
            base = base.replacingOccurrences(of: "https://", with: "wss://")
        } else if base.hasPrefix("http://") {
            base = base.replacingOccurrences(of: "http://", with: "ws://")
        } else if !base.hasPrefix("ws") {
            base = "ws://" + base
        }
        guard let url = URL(string: base + "/ws/clients") else { return }
        let task = session.webSocketTask(with: url)
        self.socketTask = task
        task.resume()
        DispatchQueue.main.async {
            self.connected = true
            self.lastError = nil
        }
        listen(task)
    }

    func disconnect() {
        socketTask?.cancel(with: .goingAway, reason: nil)
        socketTask = nil
        DispatchQueue.main.async { self.connected = false }
    }

    func sendCommand(action: String, mode: String? = nil) {
        var payload: [String: Any] = ["type": "command", "action": action]
        if let mode = mode { payload["mode"] = mode }
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let text = String(data: data, encoding: .utf8) else { return }
        socketTask?.send(.string(text)) { [weak self] err in
            if let err = err {
                DispatchQueue.main.async { self?.lastError = err.localizedDescription }
            }
        }
    }

    private func listen(_ task: URLSessionWebSocketTask) {
        task.receive { [weak self] result in
            guard let self = self else { return }
            switch result {
            case .failure(let err):
                DispatchQueue.main.async {
                    self.connected = false
                    self.lastError = err.localizedDescription
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                    self.connect()
                }
            case .success(let message):
                if case .string(let text) = message,
                   let data = text.data(using: .utf8),
                   let msg = try? JSONDecoder().decode(WSMessage.self, from: data) {
                    DispatchQueue.main.async {
                        if let st = msg.state { self.state = st }
                        if msg.type == "init", let list = msg.events {
                            self.events = list
                        } else if msg.type == "event", let ev = msg.event {
                            self.events.insert(ev, at: 0)
                            self.notify(ev)
                        }
                    }
                }
                self.listen(task)
            }
        }
    }

    private func notify(_ e: AlertEvent) {
        let content = UNMutableNotificationContent()
        content.title = "課堂異常提醒"
        content.body = "\(e.time)  \(e.label)"
        content.sound = .default
        let req = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(req)
    }
}
