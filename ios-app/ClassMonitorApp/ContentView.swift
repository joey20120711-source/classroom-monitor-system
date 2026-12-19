// 课堂监控助手 - 主界面：异常事件列表 + 设置
import SwiftUI

struct ContentView: View {
    @StateObject private var store = EventStore()
    @State private var showSettings = false

    var body: some View {
        NavigationView {
            List {
                if store.events.isEmpty {
                    HStack {
                        Spacer()
                        VStack(spacing: 8) {
                            Image(systemName: "checkmark.shield").font(.largeTitle)
                            Text("暂无异常记录").foregroundColor(.secondary)
                        }
                        Spacer()
                    }
                    .padding(.vertical, 40)
                } else {
                    ForEach(store.events) { e in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(e.label).font(.headline).foregroundColor(.red)
                            Text("\(e.time) · 持续 \(e.duration.isEmpty ? "-" : e.duration)")
                                .font(.subheadline).foregroundColor(.secondary)
                        }
                        .padding(.vertical, 2)
                    }
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("课堂监测助手")
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button { store.fetch() } label: { Image(systemName: "arrow.clockwise") }
                }
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button { showSettings = true } label: { Image(systemName: "gearshape") }
                }
            }
            .sheet(isPresented: $showSettings) {
                SettingsView(store: store)
            }
        }
        .onAppear {
            store.requestPermission()
            store.start()
        }
    }
}

struct SettingsView: View {
    @ObservedObject var store: EventStore
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationView {
            Form {
                Section(header: Text("中转服务器地址"),
                        footer: Text("填写学校内网运行 relay_server.py 的电脑地址，例如 192.168.1.10:5000。\nApp 打开时会每 15 秒自动检查一次新异常。")) {
                    TextField("192.168.1.10:5000", text: $store.serverURL)
                        .keyboardType(.URL)
                        .autocapitalization(.none)
                }
                if let err = store.lastError {
                    Section {
                        Text("连接失败：\(err)").foregroundColor(.red)
                    }
                }
                Section(footer: Text("如需在 App 关闭时也收到提醒，建议直接把 Server酱/钉钉机器人地址填到 Windows 监测程序里，由微信/钉钉推送（无需本 App）。")) {
                    Button("立即刷新") { store.fetch() }
                }
            }
            .navigationTitle("设置")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") { dismiss() }
                }
            }
        }
    }
}
