# 课堂状态智能监测系统 · Classroom Behavior Monitor

用摄像头自动识别学生上课状态与考试异常行为的 Windows 程序（离线运行，无需联网）。
A Windows program that uses a camera to automatically detect student classroom behavior and exam anomalies (runs fully offline).

---

## 中文

### 功能一览

- 🟩 绿框 = 正常；🟥 红框 = 异常并写明具体行为；
- 行为识别：左右张望、深度低头、趴桌睡觉、埋头/转身、闭眼+低头、交头接耳、疑似玩手机、两人靠拢、离座；
- 🍞 吃东西识别（**实验功能，默认关闭**，可在 设置 → 存储与性能 手动开启）；
- 🎓 点名（人脸签到）、异常截图裁剪、Word 异常行为报告；
- 📱 手机推送（Server酱 / 钉钉 / 企业微信）；
- 📹 **多机位联合监控**：本地摄像头 + 萤石/海康 RTSP（断线自动重连），同屏网格显示，日志/报告/推送自动标注机位；
- 🌐 **三语界面**：简体中文 / 繁體中文 / English，设置里即时切换；
- 🎨 **五套界面配色**：深色（默认）/ 海洋蓝 / 浅色 / 薰衣草紫 / 墨绿；
- 🎞️ **录像离线分析**：选择录好的视频自动分析，结束后自动生成报告（时间采用视频内时间）；
- 👥 最多 60 人同画面（分批轮流分析，防卡机）。

防误报：个人姿势基线自适应、持续时长判定、同类行为冷却期。
判断的是行为线索而非纸面内容——**检测结果仅供参考，最终判断由老师人工确认**。

### 下载安装

- **免安装版**（Windows 10/11）：下载 [ClassMonitor_v4.3.0_windows_portable.zip](https://github.com/joey20120711-source/classroom-monitor-system/releases/download/v4.3.0/ClassMonitor_v4.3.0_windows_portable.zip)，解压后双击 `启动课堂监测.bat` 即可运行；
- **源码版**：安装 Python 3.10~3.12（勾选 Add to PATH），双击 `run.bat`（自动安装依赖）。

### 目录结构

```
main.py            主程序（图形界面 + 图片/视频检测命令行）
detector.py        行为检测引擎（MediaPipe 人脸 468 关键点 + 手部 + 姿态）
attendance.py      点名模块（名单 + LBPH 人脸识别 + 签到记录）
i18n.py            三语界面字典
config.json        配置（可在图形界面"设置"里直接调参数）
models/            姿态模型文件（安装时自动补齐，离线运行必需）
ios-app/           iPhone 通知 App（SwiftUI 源码 + 中转服务器 + 导出说明）
run.bat            一键安装依赖并启动
detect_file.bat    把照片/录像拖上去直接检测
UserGuide.md       完整使用说明（中英双语）
```

### 命令行用法

```bat
python main.py                    打开图形界面
python main.py --image 照片.jpg    检测单张图片（支持中文路径）
python main.py --video 录像.mp4    检测视频并输出标注结果
python main.py --selftest          组件自检
```

### 重要提示

1. 使用前应获得学校批准并提前告知学生；
2. 检测结果仅供参考，最终判断由老师人工确认；
3. 视频画面和截图仅保存在本机，请妥善保管；
4. 请遵守当地法律法规与学校规定。

---

## English

### Features

- 🟩 Green box = normal; 🟥 red box = anomaly with the specific behavior labeled;
- Detects: looking left/right, deep head-down, lying on desk, face hidden/turned away, eyes closed + head down, whispering, possible phone use, two faces close together, leaving the seat;
- 🍞 Eating detection (**experimental, disabled by default** — enable it in Settings → Storage & performance);
- 🎓 Roll call (face check-in), anomaly snapshots & face crops, Word behavior reports;
- 📱 Phone push alerts (ServerChan / DingTalk / WeCom);
- 📹 **Multi-camera monitoring**: local cameras + EZVIZ/Hikvision RTSP (auto-reconnect), grid view, camera tags in logs/reports/push alerts;
- 🌐 **Trilingual UI**: Simplified Chinese / Traditional Chinese / English — switch instantly in Settings;
- 🎨 **Five UI color themes**: Dark (default) / Ocean blue / Light / Lavender / Forest green;
- 🎞️ **Offline video analysis**: pick a recorded video, it is analyzed automatically and a report is generated when it finishes (with in-video timestamps);
- 👥 Up to 60 people in one frame (batched round-robin analysis).

Anti-false-positive: per-person posture baseline, duration-based decisions, per-behavior cooldown.
It detects behavioral cues, not the content of papers — **results are for reference only; teachers make the final judgment**.

### Download & install

- **Portable build** (Windows 10/11): download [ClassMonitor_v4.3.0_windows_portable.zip](https://github.com/joey20120711-source/classroom-monitor-system/releases/download/v4.3.0/ClassMonitor_v4.3.0_windows_portable.zip), unzip and double-click `启动课堂监测.bat`;
- **From source**: install Python 3.10~3.12 (check "Add to PATH"), then double-click `run.bat` (installs dependencies automatically).

### Repository layout

```
main.py            Main program (GUI + image/video command line)
detector.py        Behavior detection engine (MediaPipe 468 face landmarks + hands + pose)
attendance.py      Roll call module (roster + LBPH face recognition + attendance records)
i18n.py            Trilingual UI dictionary
config.json        Configuration (also adjustable from the GUI Settings window)
models/            Pose model files (filled in at install; required for offline use)
ios-app/           iPhone notification app (SwiftUI source + relay server + export guide)
run.bat            One-click dependency install and launch
detect_file.bat    Drag a photo/video onto it to analyze
UserGuide.md       Full user guide (Chinese + English)
```

### Command line

```bat
python main.py                    Open the GUI
python main.py --image photo.jpg   Analyze a single image (Chinese paths supported)
python main.py --video clip.mp4    Analyze a video and output annotated results
python main.py --selftest          Component self-test
```

### Important

1. Get school approval and inform students before use;
2. Results are for reference only; teachers make the final judgment;
3. Video frames and snapshots are stored locally only — keep them safe;
4. Comply with local laws, regulations and school rules.

## Tech stack

OpenCV + MediaPipe 0.10.18 (face detection, 468 landmarks, hands, pose) — all inference runs locally and offline; no video frames are uploaded.
