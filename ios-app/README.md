# 课堂监测助手 iOS App（SwiftUI）

把 Windows 监测端的异常提醒显示在老师 iPhone 上的 iOS 应用源码。
**IPA 只能在 macOS + Xcode 上编译导出**（苹果限制），本目录提供完整工程源码，
用你自己的签名工具即可打出 IPA 安装到手机。

## 架构（两种方式任选）

- **方式一（推荐，最简单）**：不装 App。Windows 监测程序里填写 Server酱 SendKey 或
  钉钉/企业微信机器人地址，异常发生时直接推送到老师微信/钉钉，iPhone 上即装即有，
  无需苹果签名。
- **方式二（本目录）**：自建一个很小的"事件中转服务"（`server/relay_server.py`），
  Windows 端把异常 POST 给它，iPhone App 每 15 秒拉取一次，有新异常时弹本地通知。

## 文件说明

```
ios-app/
├── 课堂监控助手/                  ← Xcode 工程源码
│   ├── ClassroomMonitorApp.swift  App 入口
│   ├── ContentView.swift          主界面：异常事件列表 + 刷新
│   ├── EventService.swift         从 relay 服务器拉取事件
│   └── Info.plist                 应用配置
├── server/
│   └── relay_server.py            事件中转服务（Flask，可部署到学校内网服务器）
└── 构建说明.md                    Xcode 编译 + 签名 + 导出 IPA 步骤
```

## 快速开始

1. 先看 `构建说明.md`，在 Mac 上创建 Xcode 工程并把 `课堂监控助手/` 里的源码拖进去；
2. 部署 `server/relay_server.py`（学校内网任意一台电脑/服务器，装 Python 和 Flask：
   `pip install flask`）；
3. 把 relay 服务器地址填到 App 设置页；
4. 在 Windows 监测程序的"异常上报手机"输入框填 relay 地址（http 开头），
   或者直接改 `config.json` 里 `push.key`。
