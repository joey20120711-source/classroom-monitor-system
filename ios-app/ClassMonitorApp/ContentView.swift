// Classroom Monitor Companion App v5.0 - Native Apple SwiftUI Interface
import SwiftUI

struct ContentView: View {
    @StateObject private var store = EventStore()
    @State private var showSettings = false

    var body: some View {
        NavigationStack {
            List {
                // Live KPI Section
                Section {
                    HStack(spacing: 16) {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("課堂專注度").font(.caption).foregroundStyle(.secondary)
                            Text("\(Int(store.state.focus_rate))%")
                                .font(.title2.bold())
                                .foregroundStyle(store.state.focus_rate >= 80 ? .green : .orange)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 4) {
                            Text("連線狀態").font(.caption).foregroundStyle(.secondary)
                            Label(store.connected ? "即時 WebSocket" : "未連線",
                                  systemImage: store.connected ? "bolt.horizontal.fill" : "wifi.slash")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(store.connected ? .green : .red)
                        }
                    }
                    .padding(.vertical, 4)
                }

                // Remote Control Section
                Section("遠端控制") {
                    Picker("監測模式", selection: Binding(
                        get: { store.state.mode },
                        set: { store.sendCommand(action: "set_mode", mode: $0) }
                    )) {
                        Text("考試").tag("exam")
                        Text("上課").tag("class")
                        Text("點名").tag("rollcall")
                    }
                    .pickerStyle(.segmented)

                    Button {
                        store.sendCommand(action: store.state.paused ? "resume" : "pause")
                    } label: {
                        Label(store.state.paused ? "繼續監測" : "暫停監測",
                              systemImage: store.state.paused ? "play.fill" : "pause.fill")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(store.state.paused ? .orange : .blue)
                }

                // Real-time Event Timeline
                Section("即時異常時間軸 (\(store.events.count))") {
                    if store.events.isEmpty {
                        Text("目前一切正常").foregroundStyle(.secondary)
                    } else {
                        ForEach(store.events) { ev in
                            HStack(spacing: 12) {
                                Circle().fill(.red).frame(width: 9, height: 9)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(ev.label).font(.subheadline.weight(.semibold))
                                    Text("\(ev.time)  \(ev.duration)")
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("課堂監控助手")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { showSettings = true } label: { Image(systemName: "gearshape") }
                }
            }
            .sheet(isPresented: $showSettings) {
                NavigationStack {
                    Form {
                        Section("中繼伺服器位址") {
                            TextField("http://192.168.1.10:5000", text: $store.serverURL)
                                .keyboardType(.URL)
                                .autocapitalization(.none)
                        }
                    }
                    .navigationTitle("伺服器設定")
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("完成") {
                                showSettings = false
                                store.connect()
                            }
                        }
                    }
                }
            }
            .onAppear {
                store.requestPermission()
                store.connect()
            }
        }
    }
}
