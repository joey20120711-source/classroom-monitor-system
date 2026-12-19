# Classroom Monitor iOS App — Build, Sign & Export IPA

> **IPAs can only be compiled on macOS** (Apple restriction). This folder contains the
> complete SwiftUI source; use your own signing tools to produce the IPA.
> If you don't want an app at all, use "Method 1" in the README: the Windows program can
> push alerts straight to the teacher's WeChat/DingTalk — no Apple signing needed.

## Architecture (two options)

- **Option 1 (recommended, simplest):** no app. Fill the Windows program's push field with a
  ServerChan SendKey or a DingTalk/WeCom bot URL; alerts arrive on the teacher's phone directly.
- **Option 2 (this folder):** run a tiny relay server (`server/relay_server.py`); the Windows
  program POSTs anomalies to it, and the iPhone app polls it every 15 seconds and raises a
  local notification for new events.

## Files

```
ios-app/
├── ClassMonitorApp/               Xcode project source
│   ├── ClassroomMonitorApp.swift  App entry
│   ├── ContentView.swift          Main view: event list + refresh
│   ├── EventService.swift         Polls the relay server
│   └── Info.plist                 App configuration
├── server/
│   └── relay_server.py            Event relay (Flask, deploy on school LAN)
└── BuildGuide.md                  This file
```

## Quick start

1. Follow this guide to create an Xcode project on a Mac and drop in the Swift files;
2. Deploy `server/relay_server.py` (any always-on PC on the school LAN:
   `pip install flask`, then `python relay_server.py`);
3. Put the relay URL into the iOS app's settings page;
4. Put the same URL (http://…) into the Windows program's "Report to phone" field.

## 1. Create the project on a Mac

1. Install Xcode (free from the App Store);
2. Xcode → File → New → Project → iOS → App → Next:
   - Product Name: `ClassroomMonitor`
   - Interface: `SwiftUI`, Language: `Swift`
   - Bundle Identifier: `com.school.classmonitor` (or your own)
3. Drag the source files from `ClassMonitorApp/` into the project:
   - `ClassroomMonitorApp.swift` (replaces the generated entry file)
   - `EventService.swift`
   - `ContentView.swift`
4. Add to Info.plist: `NSLocalNetworkUsageDescription` and
   `NSAppTransportSecurity` → `NSAllowsArbitraryLoads = YES`
   (allows the school LAN http relay; see the bundled Info.plist);
5. Plug in an iPhone, pick it as the run destination, press ▶ to test.

## 2. Signing (with your tools)

- **Free Apple ID:** Xcode → Signing & Capabilities → Automatically manage signing,
  sign in with your Apple ID. Valid 7 days; re-sign weekly.
- **School/enterprise account or your signing tool (i4Tools/enterprise cert):**
  choose the Team/certificate in Signing & Capabilities, or re-sign the exported IPA
  with your own tool.

## 3. Export the IPA

1. Set the destination to `Any iOS Device (arm64)`;
2. Product → Archive;
3. Organizer → Distribute App → Release Testing / Ad Hoc / Enterprise (per your cert);
4. Export `ClassroomMonitor.ipa`;
5. Distribute via AirDrop, WeChat, or i4Tools
   (free-signed builds need re-signing every 7 days).

## 4. Wire up the relay server

1. On an always-on PC on the school LAN:
   ```
   pip install flask
   python relay_server.py
   ```
2. In the Windows program's "Report to phone" field enter `http://<that PC's IP>:5000`;
3. In the iPhone app's settings enter the same address (e.g. `192.168.1.10:5000`);
   the app checks every 15 seconds while open and notifies on new events.

## 5. Known limits (honest)

- The app only refreshes while running/backgrounded briefly; a fully killed app cannot
  receive alerts (true background push needs Apple APNs + a server that reaches Apple);
- For guaranteed delivery, prefer the direct push channels (ServerChan/DingTalk/WeCom)
  from the Windows program — they don't depend on this app at all.
