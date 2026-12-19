// 课堂监控助手 - 事件数据模型与拉取服务
import Foundation
import UserNotifications

/// 一条异常事件（与 relay_server.py 返回的 JSON 对应）
struct AlertEvent: Identifiable, Codable {
    let id: Int
    let time: String
    let label: String
    let duration: String
}

/// 每 15 秒从中转服务器拉取一次新事件，有新异常时弹本地通知
class EventStore: ObservableObject {
    @Published var events: [AlertEvent] = []
    @Published var serverURL: String {
        didSet { UserDefaults.standard.set(serverURL, forKey: "serverURL") }
    }
    @Published var lastError: String?

    private var timer: Timer?
    private var lastSeenId: Int

    init() {
        serverURL = UserDefaults.standard.string(forKey: "serverURL") ?? ""
        lastSeenId = UserDefaults.standard.integer(forKey: "lastSeenId")
    }

    func start() {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 15, repeats: true) { [weak self] _ in
            self?.fetch()
        }
        fetch()
    }

    func requestPermission() {
        UNUserNotificationCenter.current()
            .requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
    }

    func fetch() {
        var base = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !base.isEmpty else { return }
        if !base.lowercased().hasPrefix("http") { base = "http://" + base }
        guard let url = URL(string: base + "/api/events") else { return }
        URLSession.shared.dataTask(with: url) { [weak self] data, _, error in
            guard let self = self else { return }
            DispatchQueue.main.async {
                if let error = error {
                    self.lastError = error.localizedDescription
                    return
                }
                self.lastError = nil
                guard let data = data,
                      let list = try? JSONDecoder().decode([AlertEvent].self, from: data) else {
                    return
                }
                let fresh = list.filter { $0.id > self.lastSeenId }
                self.events = Array(list.prefix(200))
                if let maxId = list.map({ $0.id }).max(), maxId > self.lastSeenId {
                    self.lastSeenId = maxId
                    UserDefaults.standard.set(maxId, forKey: "lastSeenId")
                    for e in fresh.prefix(3) { self.notify(e) }
                }
            }
        }.resume()
    }

    private func notify(_ e: AlertEvent) {
        let content = UNMutableNotificationContent()
        content.title = "课堂异常提醒"
        content.body = "\(e.time)  \(e.label)"
        content.sound = .default
        let request = UNNotificationRequest(identifier: UUID().uuidString,
                                            content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request)
    }
}
