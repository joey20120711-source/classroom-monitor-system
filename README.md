# 課堂狀態智慧監測系統 v5.0（Classroom Monitor）

<p align="center">
  <strong>全本地離線 AI 視覺監測 · Apple macOS 風格介面 · YOLO11-Pose 多人骨架 · WebSocket 手機遠端遙控</strong>
</p>

<p align="center">
  <a href="https://github.com/joey20120711-source/classroom-monitor-system/releases/download/v5.0.0/ClassroomMonitor_v5_Promo.mp4">
    <img src="assets/promo_preview.gif" alt="課堂狀態智慧監測系統 v5.0 產品宣傳片預覽（點擊觀看完整 56 秒高畫質有聲影片）" width="760" />
  </a>
</p>

<p align="center">
  <a href="https://github.com/joey20120711-source/classroom-monitor-system/releases/download/v5.0.0/ClassroomMonitor_v5_Promo.mp4"><strong>🎬 觀看／下載完整 56 秒高畫質有聲宣傳片 (MP4)</strong></a>
  &nbsp;&nbsp;｜&nbsp;&nbsp;
  <a href="https://github.com/joey20120711-source/classroom-monitor-system/releases/download/v5.0.0/ClassMonitor-Windows-v5.0.0.zip"><strong>⬇ 下載 Windows 免安裝版 v5.0.0 (167 MB)</strong></a>
</p>

---

## v5.0 核心升級亮點

1. **程式碼模組化與外部化 JSON 語系**
   - 將原本 2,700+ 行單檔重構拆分為 `core/`、`services/`、`ui/` 三大職責層，維護與擴充一目了然。
   - 多國語系獨立至 `locales/zh_TW.json`、`zh_CN.json`、`en.json`，新增語言只需放入 JSON 檔即可自動載入。
2. **AI 偵測引擎升級（MediaPipe Lite/Full + YOLO11-Pose ONNX）**
   - 支援 **MediaPipe 姿態精度切換（Lite / Full）** 與 **YOLO11-Pose（ONNX Runtime）** 單次前向推論全班數十名學生 17 關鍵點骨架。
   - 修復離線錄影分析時間基準問題（改用影片幀時間戳），追蹤器改為 IoU + 中心距離混合配對（15 秒抗遮擋保留期）。
3. **Apple macOS 風格桌面 UI 與校園隱私保護模式**
   - 全新 macOS 銀白（淺色）／石墨（深色）雙主題、圓角卡片、分段膠囊控制項、iOS 風格開關、即時專注度曲線圖（Sparkline）與雙欄式系統設定視窗。
   - 內建「**關閉／人臉高斯模糊／僅保留骨架**」隱私保護模式，即時預覽與異常截圖同步脫敏，消除校園隱私顧慮。
4. **課後自動化三大報表（Excel / PDF / Word）**
   - 課程結束後自動匯出 `.xlsx`（含原生專注度折線圖、異常時間軸、紅綠著色出缺勤名單）、`.pdf`（高解析向量曲線圖與表格）與 `.docx`（附帶異常裁剪截圖）。
5. **WebSocket 即時雙向中繼、Apple 風格 PWA 與 iOS App**
   - `ios-app/server/relay_server.py` 升級為 **FastAPI + WebSocket** 雙向即時中繼，支援手機端即時接收告警與**遠端暫停／切換監測模式**。
   - 內建響應式 **PWA 網頁監控端**（開啟 `http://伺服器IP:5000` 即可在 Android／iPad 免裝 App 使用），iOS SwiftUI App 亦同步升級為原生 WebSocket。
6. **資料與程式分離 (`data/`) 與自動化發佈**
   - 所有設定、點名名單、人臉樣本與報表統一存放於獨立的 `data/` 目錄；內建 GitHub Releases 一鍵更新（升級時自動保留 `data/`）與 `.github/workflows/release.yml` 自動瘦身打包流程。

---

## 快速開始

### 方式一：Windows 免安裝版（推薦）
1. 前往 [Releases v5.0.0](https://github.com/joey20120711-source/classroom-monitor-system/releases/tag/v5.0.0) 下載 `ClassMonitor-Windows-v5.0.0.zip`。
2. 解壓縮後雙擊 `啟動課堂監測.bat` 或 `ClassMonitor.exe` 即可執行，無需安裝 Python。

### 方式二：從原始碼執行
```bash
pip install -r requirements.txt
python main.py
```

### 啟動手機端 WebSocket 中繼與 PWA 網頁介面
```bash
cd ios-app/server
pip install -r requirements.txt
python relay_server.py
```
瀏覽器打開 `http://<電腦區網IP>:5000` 即可使用 Apple 風格 PWA 遠端監控端。

### 宣傳片程式原始碼
本專案首頁宣傳片完全由程式碼驅動生成，原始碼位於 `promo-video/`（包含 `scene.html` HTML5 3D 動畫引擎與 `render.py` 平行無頭渲染腳本）。
