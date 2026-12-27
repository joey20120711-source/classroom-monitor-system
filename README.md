# 課堂狀態智慧監測系統 v5.0（Classroom Monitor）

全面重構升級版，採用 **Apple macOS Sonoma / Sequoia** 風格介面與高度模組化架構。

## v5.0 核心升級亮點

1. **模組化架構與 JSON 外部化語系**
   - 將原 2,700+ 行單檔拆分為 `core/`、`services/`、`ui/` 三大職責層。
   - 多國語系獨立至 `locales/zh_TW.json`、`zh_CN.json`、`en.json`，新增語言只需放入 JSON 檔即可自動載入。
2. **AI 偵測引擎升級**
   - 支援 **MediaPipe 姿態精度切換（Lite / Full）** 與 **YOLO11-Pose（ONNX Runtime）** 單次推論全班數十名學生骨架。
   - 修復離線錄影分析時間基準問題（改用影片幀時間戳），追蹤器改為 IoU + 中心距離混合配對（15 秒保留期）。
3. **Apple 風格桌面 UI 與隱私保護模式**
   - 全新 macOS 銀白（淺色）/ 石墨（深色）雙主題、分段控制項、iOS 風格開關、即時專注度曲線圖與雙欄式系統設定視窗。
   - 內建「**關閉 / 人臉模糊 / 僅保留骨架**」隱私保護模式，預覽與異常截圖同步套用。
4. **自動化課堂報表（Excel / PDF / Word）**
   - 課後自動匯出 `.xlsx`（含專注度折線圖、異常時間軸、出缺勤名單）、`.pdf`（向量曲線圖與表格）與 `.docx`（含異常裁剪截圖）。
5. **WebSocket 即時雙向中繼、Apple 風格 PWA 與 iOS App**
   - `ios-app/server/relay_server.py` 升級為 FastAPI + WebSocket，支援手機端即時接收告警與**遠端暫停 / 切換監測模式**。
   - 內建響應式 **PWA 網頁監控端**（開啟 `http://伺服器IP:5000` 即可在 Android / 平板免裝 App 使用）。
6. **資料與程式分離 (`data/`) 與自動化發佈**
   - 所有設定、名單、人臉樣本與報表集中於 `data/`；內建 GitHub Releases 一鍵更新（自動保留 `data/`）與 `.github/workflows/release.yml` 瘦身打包流程。
