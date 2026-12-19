# Classroom Monitor iOS App (SwiftUI source)

iPhone companion app that shows anomaly alerts from the Windows monitoring program.

## Architecture (two options)

- **Option 1 (recommended, simplest):** no app at all. Fill the Windows program's push
  field with a ServerChan SendKey or a DingTalk/WeCom bot URL and alerts arrive directly
  in the teacher's WeChat/DingTalk - no Apple signing required.
- **Option 2 (this folder):** run the small relay service (`server/relay_server.py`);
  the Windows program POSTs anomalies to it and the iPhone app polls it every 15 seconds,
  raising a local notification for new events.

## Files

```
ios-app/
├── ClassMonitorApp/               Xcode project source (SwiftUI)
│   ├── ClassroomMonitorApp.swift  App entry
│   ├── ContentView.swift          Main view: event list + refresh
│   ├── EventService.swift         Polls the relay server
│   └── Info.plist                 App configuration
├── server/
│   └── relay_server.py            Event relay (Flask, deploy on the school LAN)
└── BuildGuide.md                  Build/sign/export-IPA steps
```

## Quick start

1. Read `BuildGuide.md` to create an Xcode project on a Mac and drop in the Swift files;
2. Deploy `server/relay_server.py` (any always-on PC on the school LAN:
   `pip install flask`, then `python relay_server.py`);
3. Put the relay address into the app's settings page;
4. Put the same address (http://...) into the Windows program's "Report to phone" field.
