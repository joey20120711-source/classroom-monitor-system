# 课堂状态智能监测系统 使用指南 · Classroom Behavior Monitoring System — User Guide

---

## 中文

用摄像头自动分析学生上课状态、识别考试异常行为的 Windows 程序，全程**本地离线运行**。

- 🟩 绿框 = 正常（含"低头看卷子/书写(正常)""手撑头/托腮(正常)"等提示）
- 🟥 红框 = 异常并写明具体行为
- 🎓 点名（人脸签到）、异常截图裁剪、Word 异常行为报告、手机推送
- 📹 本地摄像头 + 萤石/海康 **RTSP 网络摄像头**（断线自动重连）、**多机位**联合监控
- 👥 同一画面最多 60 人（分批轮流分析，防卡机）
- 🌐 界面语言：简体中文、繁體中文、English
- 🎨 五套界面配色（设置里切换）

### 1. 能识别哪些行为

| 检测到的行为 | 含义 |
| --- | --- |
| 向左/向右张望（持续） | 疑似偷看他人试卷 |
| 深度低头（下巴贴胸） | 疑似看桌下/腿上小抄 |
| 趴桌（脸位置明显下降） | 疑似睡觉 |
| 埋头/转身（人还在但脸不见） | 疑似埋头看桌下 |
| 闭眼 + 低头/头往下垂 | 疑似睡觉 |
| 转头 + 嘴巴频繁张合 | 疑似交头接耳 |
| 手在脸下方/前方不贴脸 + 低头或手动 | 疑似玩手机 |
| ~~吃东西（手到嘴边 + 咀嚼）~~ | ~~上课吃东西~~——**实验功能，默认关闭**（可在设置开启） |
| 两人靠拢（脸凑得特别近） | 疑似交头接耳/对答案 |
| 画面内长时间无人 | 疑似离座 |

**不算异常（绿色提示）**：手撑头/托腮、低头看卷子/书写、坐直时闭眼。

> 摄像头看不清纸上写什么——系统按行为线索（头角度、脸位置、眼/嘴状态、手位置）判断，
> 不涉及内容。**检测结果仅供参考，最终判断由老师人工确认。**

### 2. 安装

- **免安装版（推荐）**：到 [Releases 页面](https://github.com/joey20120711-source/classroom-monitor-system/releases)
  下载 `ClassMonitor_v4.2.0_windows_portable.zip`，解压后双击 `启动课堂监测.bat`
  （或直接运行 `ClassMonitor.exe`）；
- **源码版**：安装 Python 3.10~3.12（勾选 Add to PATH），双击 `run.bat`（自动装依赖）。

### 3. 快速开始

1. 选模式：**考试（严格）** / **上课** / **点名**；
2. 摄像头框：填 `0` 用自带摄像头；多机位用逗号分隔；网络摄像头填 RTSP 地址（见第 7 节）；
3. 点 **▶ 开始监测**（首次启动需几秒加载引擎）；
4. 点 **■ 停止** 保存记录并自动打开 Word 行为报告。

### 4. 设置（参数与文件夹）

主界面点 **⚙ 设置**：

- **判定幅度**：转头角度、低/深低头差距、眼/嘴阈值、手贴脸/手移动、靠拢距离、点头幅度——每项都有滑杆和说明；
- **持续时长**：各行为持续多久才报警 + 冷却期；
- **存储与性能**：灵敏度、处理分辨率、最多同时分析人数（最高 60）、每帧分析人数（分批）、
  **语言**、**界面风格（五套配色）**、吃东西识别开关（默认关）、录像分析帧间隔、**截图/日志文件夹**。
- 修改即时生效；每个模式独立保存参数；"恢复默认"一键还原。

### 5. 点名（人脸签到）

1. 切到**点名模式**，添加姓名（或导入 txt/csv，一行一个名字）；
2. 点 **▶ 开始**，选中学生，点 **录入人脸**——学生对着摄像头几秒钟，采集 12 个样本（蓝框显示进度）；
3. 之后认出的学生显示绿框"姓名 ✓ 已签到"，名单打勾；陌生脸显示红框"未登记"；
4. **■ 停止**后日志文件夹生成 `rollcall_*.csv`。

### 6. 手机推送

主界面"上报到手机"框（留空则不推送）：

- **Server酱（推荐）**：点 `sct.ftqq.com` 按钮，微信登录后复制 SendKey（`SCT...`）填进去；
- **钉钉/企业微信机器人**：粘贴机器人 webhook 地址（`https` 开头）；
- 自建中转 + iPhone App：见 `ios-app/`。

### 7. 萤石/海康网络摄像头

1. 萤石工作室（电脑）：设备管理 → 高级设置 → 开启**局域网预览（RTSP）**
   （部分型号：网络 → 集成协议 → 开启 RTSP）；
2. 记下设备 **IP** 和**验证码**（机身标签 6 位大写字母）；
3. 摄像头框填入（替换成你的实际值）：

```
rtsp://admin:ABCDEF@192.168.1.64:554/h264/ch01/main/av_stream
```

全班场景建议用 `sub` 子码流（带宽小）：`.../h264/ch01/sub/av_stream`。
海康：`rtsp://admin:密码@IP:554/Streaming/Channels/101`。
摄像头和电脑须在同一局域网；断流自动重连。

### 8. 多机位联合监控

摄像头框里用逗号分隔多个输入，例如：

```
0, rtsp://admin:XXX@192.168.1.64:554/h264/ch01/sub/av_stream, rtsp://admin:YYY@192.168.1.65:554/h264/ch01/sub/av_stream
```

所有机位同时检测、网格同屏显示，日志/报告/推送自动标注机位号（机位1/机位2…）。

### 9. 录像离线分析（非实时）

1. 摄像头框旁点 **📁 选择录像文件**，选一个视频（mp4/avi/mov/mkv；多个文件可逗号分隔，也可与摄像头混用）；
2. 选模式，点 **▶ 开始监测**；
3. 逐帧分析，画面实时显示标注，日志每 5 秒报进度"已分析 N 帧（xx%）"；
4. 视频放完**自动结束**，和实时监控一样自动生成：Word 行为报告（**时间用视频内时间**）、
   异常截图 + 个人裁剪图（logs\snapshots）、行为记录 CSV（logs\record_*.csv）；
5. 想更快可在设置里调大"录像分析帧间隔"（如 2 = 隔帧分析，快一倍，但可能漏掉极短暂动作）。

### 10. 命令行

```bat
python main.py                      打开图形界面
python main.py --image 照片.jpg      检测单张图片（支持中文路径）
python main.py --video 录像.mp4      检测视频并输出标注结果
python main.py --selftest            组件自检
```

### 11. 常见问题

| 问题 | 解决 |
| --- | --- |
| 摄像头打不开 | 试 0/1/2，关闭其他占用摄像头的程序 |
| 画面卡顿 | 把"处理分辨率"调小（如 640） |
| 误报太多 | 降低灵敏度，或在设置里调对应阈值 |
| 漏报 | 提高灵敏度；让人脸正对摄像头、光线充足 |
| 红框不变绿 | 行为结束后会自动恢复绿框 |
| 人多卡顿 | 靠分批分析保持流畅；脸小于约 50 像素无法可靠分析 |
| 收不到推送 | 检查 SendKey/webhook；学校网络需能访问外网 |

### 12. 重要提示

1. 使用前应获得学校批准并提前告知学生；
2. 检测结果仅供参考，最终判断由老师人工确认；
3. 视频画面和截图仅保存在本机，请妥善保管；
4. 请遵守当地法律法规与学校规定。

---

## English

A Windows program that uses a camera to automatically analyze students' class behavior
and detect possible cheating during quizzes/exams. All processing runs **locally and offline**.

- 🟩 Green box = normal (with hints such as "Reading/writing (normal)" or "Resting head on hand (normal)")
- 🟥 Red box = anomaly with the specific behavior written on the box
- 🎓 Roll call (face check-in), anomaly snapshots, Word behavior reports, phone push alerts
- 📹 Local webcams and EZVIZ/Hikvision **RTSP IP cameras** (auto-reconnect), **multi-camera** monitoring
- 👥 Up to 60 people in one view (batched round-robin analysis to avoid lag)
- 🌐 Languages: Simplified Chinese, Traditional Chinese, English
- 🎨 Five UI color themes (switchable in Settings)

### 1. What it can detect

| Behavior | Meaning |
| --- | --- |
| Looking left / right (sustained) | Possibly peeking at others' papers |
| Deep head-down (chin near chest) | Possibly reading hidden notes |
| Lying on the desk (face drops far below normal) | Possibly sleeping |
| Head buried / turned away (body present, face gone) | Possibly hiding under the desk |
| Eyes closed + head drooping | Possibly sleeping |
| Turning aside + mouth moving repeatedly | Possibly whispering |
| Hand near face (not touching) + looking down or hand moving | Possibly using a phone |
| ~~Eating (hand at mouth + chewing)~~ | ~~Eating in class~~ — **experimental, DISABLED by default** (can be enabled in Settings) |
| Two faces very close together | Possibly whispering / comparing answers |
| Nobody in frame for a while | Possibly left the seat |

**Not treated as anomalies (green hints):** resting head on hand, moderate
head-down while reading/writing, closing eyes while sitting upright.

> The camera cannot read what is written on paper — the system judges by behavioral
> cues (head angle, face position, eye/mouth state, hand position), not content.
> **Results are for reference only; final judgement is up to the teacher.**

### 2. Installation

- **Portable (recommended):** download `ClassMonitor_v4.2.0_windows_portable.zip` from
  the [Releases page](https://github.com/joey20120711-source/classroom-monitor-system/releases),
  unzip, double-click `启动课堂监测.bat` (or run `ClassMonitor.exe`).
- **From source:** install Python 3.10–3.12 (check "Add Python to PATH"), then run `run.bat`
  (auto-installs dependencies).

### 3. Quick start

1. Choose a mode: **Exam (strict)** / **Class** / **Roll call**;
2. Camera field: `0` for the built-in webcam; multiple cameras separated by commas;
   RTSP address for IP cameras (see §7);
3. Click **▶ Start** (first start takes a few seconds to load the engine);
4. Click **■ Stop** to save logs and open the Word behavior report automatically.

### 4. Settings (parameters & folders)

Click **⚙ Settings** on the main window:

- **Thresholds tab:** head-turn angle, mild/deep head-down gaps, eye/mouth thresholds,
  hand-touch/motion, proximity distance, head-droop ratio — each with a slider and a hint;
- **Durations tab:** how long each behavior must persist before an alert, plus cooldown;
- **Storage & performance tab:** sensitivity, processing resolution,
  max simultaneous faces (up to 60), faces per frame (batching),
  **language**, **UI theme** (five color schemes), the eating-detection switch (off by default),
  video frame step, and the **screenshot/log folder** (default `logs`, or any absolute path).
- Changes apply immediately; each mode keeps its own parameter set; "Reset defaults" restores.

### 5. Roll call (face check-in)

1. Switch to **Roll call mode** and add names (or import a txt/csv, one name per line);
2. Click **▶ Start**, select a student, click **Enroll face** — the student looks at the
   camera for a few seconds while 12 samples are captured (blue box shows progress);
3. Afterwards, recognized students show a green box "Name ✓ Checked in" and the roster
   list ticks them; unknown faces show a red "Not enrolled" box;
4. **■ Stop** saves `rollcall_*.csv` in the logs folder.

### 6. Phone push alerts

Fill the "Report to phone" field on the main window (leave empty to disable):

- **ServerChan** (recommended): click the `sct.ftqq.com` button, log in with WeChat,
  copy the SendKey (`SCT...`) into the field;
- **DingTalk / WeCom bot**: paste the bot webhook URL (starts with `https`);
- Self-hosted relay + iPhone app: see `ios-app/`.

### 7. EZVIZ / Hikvision IP cameras

1. In **EZVIZ Studio (PC)**: Device management → Advanced → enable **LAN live view (RTSP)**
   (some models: Network → Integration Protocol → enable RTSP);
2. Note the device **IP** and the **verification code** (6 capital letters on the label);
3. Enter in the camera field (replace with your values):

```
rtsp://admin:ABCDEF@192.168.1.64:554/h264/ch01/main/av_stream
```

Use `sub` instead of `main` for the low-bandwidth substream (recommended for a whole class).
Hikvision: `rtsp://admin:password@IP:554/Streaming/Channels/101`.
The camera and this PC must be on the same LAN. Streams auto-reconnect on drop.

### 8. Multiple cameras

Enter several sources separated by commas in the camera field, e.g.:

```
0, rtsp://admin:XXX@192.168.1.64:554/h264/ch01/sub/av_stream, rtsp://admin:YYY@192.168.1.65:554/h264/ch01/sub/av_stream
```

All feeds are analyzed simultaneously and shown in a grid, and every log/report entry
is tagged with its camera number (CAM1, CAM2, …).

### 9. Offline video analysis

Don't want to watch live? Analyze a recorded video instead:

1. Click **📁 Analyze a video file** next to the camera field and pick a video
   (mp4/avi/mov/mkv; multiple files can be comma-separated or mixed with cameras);
2. Choose a mode (Exam/Class), click **▶ Start**;
3. The video is analyzed frame by frame; the view shows annotated progress and the
   log reports "Analyzed N frames (xx%)" every 5 seconds;
4. When the video ends the session **finishes automatically** and generates the same
   outputs as live monitoring: Word behavior report (with **video timestamps**),
   snapshots + face crops (logs\snapshots), and the CSV record (logs\record_*.csv);
5. Speed depends on the PC; raise "Video frame step" in Settings to go faster
   (e.g. 2 = analyze every other frame, twice as fast but very brief behaviors may be missed).

### 10. Command line

```bat
python main.py                       GUI
python main.py --image photo.jpg     detect a single image
python main.py --video clip.mp4      detect a video, output annotated copy
python main.py --selftest            component self-check
```

### 11. FAQ

| Problem | Solution |
| --- | --- |
| Camera won't open | Try 0/1/2, close other apps using the camera |
| Choppy video | Lower "processing resolution" (e.g. 640) |
| Too many false alarms | Lower sensitivity, or adjust thresholds in Settings |
| Missed events | Raise sensitivity; face the camera, good lighting |
| Red box never turns green | Boxes recover automatically when the behavior ends |
| Many people = lag | Batching (faces per frame) keeps it smooth; faces smaller than ~50 px cannot be analyzed reliably |
| Push not received | Check SendKey/webhook; school network must reach the internet |

### 12. Important

1. Get school approval and inform students before use;
2. Results are for reference only — confirm with a human teacher;
3. Video/snapshots stay on this PC only — store them responsibly;
4. Comply with local laws and school regulations.

### Tech stack

OpenCV + MediaPipe 0.10.18 (face detection, 468 face landmarks, hands, pose).
All inference runs locally and offline.
