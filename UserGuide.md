# Classroom Behavior Monitoring System — User Guide

A Windows program that uses a camera to automatically analyze students' class behavior
and detect possible cheating during quizzes/exams. All processing runs **locally and offline**.

- 🟩 Green box = normal (with hints such as "Reading/writing (normal)" or "Resting head on hand (normal)")
- 🟥 Red box = anomaly with the specific behavior written on the box
- 🎓 Roll call (face check-in), anomaly snapshots, Word behavior reports, phone push alerts
- 📹 Local webcams and EZVIZ/Hikvision **RTSP IP cameras** (auto-reconnect), **multi-camera** monitoring
- 👥 Up to 60 people in one view (batched round-robin analysis to avoid lag)
- 🌐 Languages: Simplified Chinese, Traditional Chinese, English

## 1. What it can detect

| Behavior | Meaning |
| --- | --- |
| Looking left / right (sustained) | Possibly peeking at others' papers |
| Deep head-down (chin near chest) | Possibly reading hidden notes |
| Lying on the desk (face drops far below normal) | Possibly sleeping |
| Head buried / turned away (body present, face gone) | Possibly hiding under the desk |
| Eyes closed + head drooping | Possibly sleeping |
| Turning aside + mouth moving repeatedly | Possibly whispering |
| Hand near face (not touching) + looking down or hand moving | Possibly using a phone |
| Eating (hand at mouth + rhythmic chewing) | Eating in class |
| Eating sneakily (head down + hand at mouth + chewing) | Sneaking food |
| Two faces very close together | Possibly whispering / comparing answers |
| Nobody in frame for a while | Possibly left the seat |

**Not treated as anomalies (green hints):** resting head on hand, moderate
head-down while reading/writing, closing eyes while sitting upright.

> The camera cannot read what is written on paper — the system judges by behavioral
> cues (head angle, face position, eye/mouth state, hand position), not content.
> **Results are for reference only; final judgement is up to the teacher.**

## 2. Installation

- **Portable (recommended):** download `ClassMonitor_v1.0.0_windows_portable.zip` from
  the [Releases page](https://github.com/joey20120711-source/classroom-monitor-system/releases),
  unzip, double-click `启动课堂监测.bat` (or run `ClassMonitor.exe`).
- **From source:** install Python 3.10–3.12 (check "Add Python to PATH"), then run `run.bat`
  (auto-installs dependencies).

## 3. Quick start

1. Choose a mode: **Exam (strict)** / **Class** / **Roll call**;
2. Camera field: `0` for the built-in webcam; multiple cameras separated by commas;
   RTSP address for IP cameras (see §7);
3. Click **▶ Start** (first start takes a few seconds to load the engine);
4. Click **■ Stop** to save logs and open the Word behavior report automatically.

## 4. Settings (parameters & folders)

Click **⚙ Settings** on the main window:

- **Thresholds tab:** head-turn angle, mild/deep head-down gaps, eye/mouth thresholds,
  hand-touch/motion, proximity distance, head-droop ratio — each with a slider and a hint;
- **Durations tab:** how long each behavior must persist before an alert, plus cooldown;
- **Storage & performance tab:** sensitivity, processing resolution,
  max simultaneous faces (up to 60), faces per frame (batching),
  **language**, and the **screenshot/log folder** (default `logs`, or any absolute path).
- Changes apply immediately; each mode keeps its own parameter set; "Reset defaults" restores.

## 5. Roll call (face check-in)

1. Switch to **Roll call mode** and add names (or import a txt/csv, one name per line);
2. Click **▶ Start**, select a student, click **Enroll face** — the student looks at the
   camera for a few seconds while 12 samples are captured (blue box shows progress);
3. Afterwards, recognized students show a green box "Name ✓ Checked in" and the roster
   list ticks them; unknown faces show a red "Not enrolled" box;
4. **■ Stop** saves `rollcall_*.csv` in the logs folder.

## 6. Phone push alerts

Fill the "Report to phone" field on the main window (leave empty to disable):

- **ServerChan** (recommended): click the `sct.ftqq.com` button, log in with WeChat,
  copy the SendKey (`SCT...`) into the field;
- **DingTalk / WeCom bot**: paste the bot webhook URL (starts with `https`);
- Self-hosted relay + iPhone app: see `ios-app/`.

## 7. EZVIZ / Hikvision IP cameras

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

## 8. Multiple cameras

Enter several sources separated by commas in the camera field, e.g.:

```
0, rtsp://admin:XXX@192.168.1.64:554/h264/ch01/sub/av_stream, rtsp://admin:YYY@192.168.1.65:554/h264/ch01/sub/av_stream
```

All feeds are analyzed simultaneously and shown in a grid, and every log/report entry
is tagged with its camera number (CAM1, CAM2, …).

## 9. Offline video analysis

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

## 10. Command line

```bat
python main.py                       GUI
python main.py --image photo.jpg     detect a single image
python main.py --video clip.mp4      detect a video, output annotated copy
python main.py --selftest            component self-check
```

## 11. FAQ

| Problem | Solution |
| --- | --- |
| Camera won't open | Try 0/1/2, close other apps using the camera |
| Choppy video | Lower "processing resolution" (e.g. 640) |
| Too many false alarms | Lower sensitivity, or adjust thresholds in Settings |
| Missed events | Raise sensitivity; face the camera, good lighting |
| Red box never turns green | Fixed: boxes recover automatically when the behavior ends |
| Many people = lag | Batching (faces per frame) keeps it smooth; faces smaller than ~50 px cannot be analyzed reliably |
| Push not received | Check SendKey/webhook; school network must reach the internet |

## 12. Important

1. Get school approval and inform students before use;
2. Results are for reference only — confirm with a human teacher;
3. Video/snapshots stay on this PC only — store them responsibly;
4. Comply with local laws and school regulations.

## Tech stack

OpenCV + MediaPipe 0.10.18 (face detection, 468 face landmarks, hands, pose).
All inference runs locally and offline.
