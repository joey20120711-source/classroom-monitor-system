# -*- coding: utf-8 -*-
"""macOS System Settings inspired two-column settings dialog."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core import APP_VERSION
from core.config import DEFAULT_THRESHOLDS, save_config
from core.i18n import available_languages, tr
from core.paths import DATA_DIR, log_dir_path
from services.updater import check_latest_release, download_and_apply_update
from ui.theme import FONT_FAMILY, THEMES, apply_apple_style, get_palette
from ui.widgets import AppleButton, AppleSegmentedControl, AppleToggle, RoundedCard

AMP_PARAMS = [
    ("yaw_threshold", "轉頭判定幅度", 0.10, 0.50),
    ("pitch_mild_gap", "輕度低頭門檻", 0.05, 0.25),
    ("pitch_deep_gap", "深度低頭門檻", 0.10, 0.40),
    ("pitch_deep_abs", "深度低頭絕對值", 0.20, 0.50),
    ("ear_threshold", "閉眼閾值 (EAR)", 0.10, 0.30),
    ("mar_threshold", "張嘴閾值 (MAR)", 0.30, 0.80),
    ("multi_dist_ratio", "兩人靠攏距離倍數", 1.0, 4.0),
    ("lie_drop_ratio", "趴桌下降倍數", 0.8, 2.5),
]

DUR_PARAMS = [
    ("look_duration", "轉頭持續 (秒)", 1.0, 10.0),
    ("deep_down_duration", "深低頭持續 (秒)", 1.0, 10.0),
    ("sleep_duration", "閉眼睡覺持續 (秒)", 2.0, 15.0),
    ("hand_face_duration", "疑似玩手機 (秒)", 1.0, 10.0),
    ("multi_duration", "兩人靠攏 (秒)", 0.5, 5.0),
    ("lie_duration", "趴桌睡覺 (秒)", 1.0, 10.0),
    ("face_hidden_duration", "埋頭/轉身 (秒)", 1.0, 10.0),
    ("leave_duration", "離座判定 (秒)", 3.0, 30.0),
    ("cooldown", "同類警報冷卻 (秒)", 0.0, 60.0),
]


class SettingsDialog:
    """macOS System Settings styled modal window."""

    def __init__(self, parent, cfg: dict, on_change=None):
        self.cfg = cfg
        self.on_change = on_change
        self.palette = get_palette(cfg.get("theme"))
        self.win = tk.Toplevel(parent)
        self.win.title(tr(cfg, "set_title"))
        self.win.configure(bg=self.palette["bg"])
        self.win.geometry("760x560")
        self.win.minsize(680, 500)
        self.win.transient(parent)
        apply_apple_style(self.win, self.palette)

        self._pages: dict[str, tk.Frame] = {}
        self._nav_btns: dict[str, tk.Label] = {}
        self._build_layout()
        self._show_page("general")

    def _build_layout(self):
        p = self.palette
        body = tk.Frame(self.win, bg=p["bg"])
        body.pack(fill="both", expand=True)

        # Left macOS Sidebar
        sidebar = tk.Frame(body, bg=p["sidebar"], width=180)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        tk.Label(sidebar, text=tr(self.cfg, "set_title"), bg=p["sidebar"], fg=p["text"],
                 font=(FONT_FAMILY, 13, "bold"), anchor="w").pack(fill="x", padx=16, pady=(18, 12))

        nav_items = [
            ("general", "🎨  " + tr(self.cfg, "set_tab_general")),
            ("ai", "🧠  " + tr(self.cfg, "set_tab_ai")),
            ("amp", "📐  " + tr(self.cfg, "set_tab_amp")),
            ("dur", "⏱  " + tr(self.cfg, "set_tab_dur")),
            ("remote", "📡  " + tr(self.cfg, "set_tab_remote")),
        ]
        for key, label in nav_items:
            lbl = tk.Label(sidebar, text=label, bg=p["sidebar"], fg=p["text"],
                           font=(FONT_FAMILY, 9), anchor="w", padx=14, pady=8, cursor="hand2")
            lbl.pack(fill="x", padx=10, pady=2)
            lbl.bind("<Button-1>", lambda _e, k=key: self._show_page(k))
            self._nav_btns[key] = lbl

        # Hairline divider
        tk.Frame(body, bg=p["border"], width=1).pack(side="left", fill="y")

        # Right content container
        self.content = tk.Frame(body, bg=p["bg"])
        self.content.pack(side="left", fill="both", expand=True)

        self._build_general_page()
        self._build_ai_page()
        self._build_slider_page("amp", AMP_PARAMS)
        self._build_slider_page("dur", DUR_PARAMS)
        self._build_remote_page()

        # Footer bar
        footer = tk.Frame(self.win, bg=p["toolbar"], height=52)
        footer.pack(fill="x", side="bottom")
        tk.Frame(self.win, bg=p["border"], height=1).pack(fill="x", side="bottom")
        AppleButton(footer, tr(self.cfg, "set_btn_reset"), self._reset_defaults, p,
                    kind="secondary", height=32, width=100).pack(side="left", padx=16, pady=10)
        AppleButton(footer, tr(self.cfg, "set_btn_close"), self._close, p,
                    kind="primary", height=32, width=96).pack(side="right", padx=16, pady=10)

    def _show_page(self, key: str):
        p = self.palette
        for k, frame in self._pages.items():
            frame.pack_forget()
        self._pages[key].pack(fill="both", expand=True, padx=20, pady=16)
        for k, btn in self._nav_btns.items():
            if k == key:
                btn.configure(bg=p["accent"], fg="#FFFFFF", font=(FONT_FAMILY, 9, "bold"))
            else:
                btn.configure(bg=p["sidebar"], fg=p["text"], font=(FONT_FAMILY, 9))

    def _row(self, parent, label: str, sub: str = ""):
        p = self.palette
        r = tk.Frame(parent, bg=p["card"])
        r.pack(fill="x", pady=6)
        left = tk.Frame(r, bg=p["card"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=label, bg=p["card"], fg=p["text"],
                 font=(FONT_FAMILY, 9, "bold"), anchor="w").pack(anchor="w")
        if sub:
            tk.Label(left, text=sub, bg=p["card"], fg=p["muted"],
                     font=(FONT_FAMILY, 8), anchor="w", wraplength=300, justify="left").pack(anchor="w")
        right = tk.Frame(r, bg=p["card"])
        right.pack(side="right")
        return right

    def _build_general_page(self):
        p = self.palette
        page = tk.Frame(self.content, bg=p["bg"])
        self._pages["general"] = page

        card1 = RoundedCard(page, p, padding=14)
        card1.pack(fill="x", pady=(0, 12))

        langs = available_languages()
        r_lang = self._row(card1.inner, tr(self.cfg, "set_lang"), "從 locales/*.json 自動載入")
        self.lang_var = tk.StringVar(value=self.cfg.get("language", "zh_TW"))
        cb_lang = ttk.Combobox(r_lang, textvariable=self.lang_var, state="readonly",
                               values=list(langs.keys()), width=14)
        cb_lang.pack(side="left", padx=(0, 6))
        cb_lang.bind("<<ComboboxSelected>>", lambda _e: self._apply_appearance())

        r_theme = self._row(card1.inner, tr(self.cfg, "set_theme"), "macOS 淺色銀白 / 深色石墨")
        self.theme_seg = AppleSegmentedControl(
            r_theme,
            [("apple_light", "淺色"), ("apple_dark", "深色")],
            self.cfg.get("theme", "apple_light"),
            lambda v: self._set_theme(v),
            p, height=28, width=150,
        )
        self.theme_seg.pack()

        # Data & Reports card
        card2 = RoundedCard(page, p, padding=14)
        card2.pack(fill="x")
        r_data = self._row(card2.inner, "資料目錄 (data/)", tr(self.cfg, "set_data_hint"))
        AppleButton(r_data, "開啟", lambda: self._open_dir(DATA_DIR), p, height=28, width=70).pack()

        rep = self.cfg.setdefault("reports", {})
        for key, title in (("auto_xlsx", "自動匯出 Excel 報表 (.xlsx)"),
                           ("auto_pdf", "自動匯出 PDF 報表 (.pdf)"),
                           ("auto_docx", "自動匯出 Word 報表 (.docx)")):
            r_rep = self._row(card2.inner, title)
            AppleToggle(r_rep, bool(rep.get(key, True)),
                        lambda v, k=key: self._set_nested("reports", k, v), p).pack()

    def _build_ai_page(self):
        p = self.palette
        page = tk.Frame(self.content, bg=p["bg"])
        self._pages["ai"] = page

        ai = self.cfg.setdefault("ai", {})
        priv = self.cfg.setdefault("privacy", {})

        card1 = RoundedCard(page, p, padding=14)
        card1.pack(fill="x", pady=(0, 12))

        r_eng = self._row(card1.inner, tr(self.cfg, "lbl_engine"),
                          "YOLO11-Pose 支援單次推論全班數十人骨架（需 models/yolo11n-pose.onnx）")
        AppleSegmentedControl(
            r_eng,
            [("mediapipe", "MediaPipe"), ("yolo11_pose", "YOLO11-Pose")],
            ai.get("engine", "mediapipe"),
            lambda v: self._set_nested("ai", "engine", v),
            p, height=28, width=200,
        ).pack()

        r_prec = self._row(card1.inner, tr(self.cfg, "lbl_precision"),
                           "高精 (Full) 適合效能較好的電腦，提升低頭/趴睡判定準確率")
        AppleSegmentedControl(
            r_prec,
            [("lite", "Lite"), ("full", "Full")],
            ai.get("pose_precision", "lite"),
            lambda v: self._set_nested("ai", "pose_precision", v),
            p, height=28, width=150,
        ).pack()

        r_mf = self._row(card1.inner, "最多同時分析人數", "大班教室建議設為 40–60")
        mf_var = tk.IntVar(value=int(self.cfg.get("max_faces", 30)))
        sp = ttk.Spinbox(r_mf, from_=1, to=60, textvariable=mf_var, width=6,
                         command=lambda: self._set_top("max_faces", int(mf_var.get())))
        sp.pack()

        # Privacy Card
        card2 = RoundedCard(page, p, padding=14)
        card2.pack(fill="x")
        r_priv = self._row(card2.inner, tr(self.cfg, "lbl_privacy"),
                           "預覽畫面與異常截圖同時套用，降低校園隱私爭議")
        AppleSegmentedControl(
            r_priv,
            [("off", tr(self.cfg, "privacy_off")),
             ("blur_faces", tr(self.cfg, "privacy_blur")),
             ("skeleton_only", tr(self.cfg, "privacy_skeleton"))],
            priv.get("mode", "off"),
            lambda v: self._set_nested("privacy", "mode", v),
            p, height=28, width=220,
        ).pack()

        r_eat = self._row(card2.inner, "啟用吃東西偵測（實驗性）")
        AppleToggle(r_eat, bool(self.cfg.get("eat_detection", False)),
                    lambda v: self._set_top("eat_detection", v), p).pack()

    def _build_slider_page(self, page_key: str, specs: list):
        p = self.palette
        page = tk.Frame(self.content, bg=p["bg"])
        self._pages[page_key] = page
        card = RoundedCard(page, p, padding=14)
        card.pack(fill="both", expand=True)

        mode = self.cfg.get("mode", "exam")
        for key, title, lo, hi in specs:
            base = dict(DEFAULT_THRESHOLDS)
            base.update(self.cfg.get("thresholds") or {})
            base.update((self.cfg.get("modes") or {}).get(mode, {}))
            val = float(base.get(key, 0.5))

            row = tk.Frame(card.inner, bg=p["card"])
            row.pack(fill="x", pady=5)
            tk.Label(row, text=title, bg=p["card"], fg=p["text"],
                     font=(FONT_FAMILY, 9), width=18, anchor="w").pack(side="left")
            disp = tk.Label(row, text=f"{val:.2f}", bg=p["card"], fg=p["accent"],
                            font=(FONT_FAMILY, 9, "bold"), width=6)
            var = tk.DoubleVar(value=val)

            def _on_slide(v, k=key, d=disp):
                fv = round(float(v), 2)
                d.configure(text=f"{fv:.2f}")
                self.cfg.setdefault("modes", {}).setdefault(mode, {})[k] = fv
                save_config(self.cfg)

            ttk.Scale(row, from_=lo, to=hi, variable=var, command=_on_slide).pack(
                side="left", fill="x", expand=True, padx=10)
            disp.pack(side="right")

    def _build_remote_page(self):
        p = self.palette
        page = tk.Frame(self.content, bg=p["bg"])
        self._pages["remote"] = page

        push = self.cfg.setdefault("push", {})
        upd = self.cfg.setdefault("update", {})

        card1 = RoundedCard(page, p, padding=14)
        card1.pack(fill="x", pady=(0, 12))

        r_key = self._row(card1.inner, tr(self.cfg, "lbl_push"),
                          "填寫 Server醬 Key 或中繼網址 http://IP:5000/api/report")
        key_var = tk.StringVar(value=push.get("key", ""))
        e_key = ttk.Entry(r_key, textvariable=key_var, width=28)
        e_key.pack()
        e_key.bind("<FocusOut>", lambda _e: self._set_nested("push", "key", key_var.get().strip()))

        r_rc = self._row(card1.inner, "允許手機端遠端控制",
                         "透過 WebSocket 支援 iOS App / PWA 遠端暫停與切換模式")
        AppleToggle(r_rc, bool(push.get("enable_remote_control", True)),
                    lambda v: self._set_nested("push", "enable_remote_control", v), p).pack()

        # Auto-Update Card
        card2 = RoundedCard(page, p, padding=14)
        card2.pack(fill="x")
        r_repo = self._row(card2.inner, "GitHub Releases 倉庫",
                           f"目前版本 v{APP_VERSION}（更新時自動保留 data/ 資料夾）")
        repo_var = tk.StringVar(value=upd.get("repo", ""))
        e_repo = ttk.Entry(r_repo, textvariable=repo_var, width=22)
        e_repo.pack(side="left", padx=(0, 8))
        e_repo.bind("<FocusOut>", lambda _e: self._set_nested("update", "repo", repo_var.get().strip()))
        AppleButton(r_repo, tr(self.cfg, "btn_check_update"),
                    lambda: self._check_update(repo_var.get().strip()),
                    p, kind="primary", height=28, width=90).pack(side="left")

        self.update_status = tk.Label(card2.inner, text="", bg=p["card"], fg=p["muted"],
                                      font=(FONT_FAMILY, 8), anchor="w")
        self.update_status.pack(fill="x", pady=(6, 0))

    def _check_update(self, repo: str):
        self._set_nested("update", "repo", repo)
        self.update_status.configure(text="正在比對 GitHub Releases 版本…")

        def _worker():
            info = check_latest_release(repo)
            self.win.after(0, lambda: self._on_update_result(info))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_result(self, info: dict):
        if not info.get("ok"):
            self.update_status.configure(text=f"檢查失敗：{info.get('error')}")
            return
        if info.get("has_update"):
            msg = tr(self.cfg, "log_update_available", info["latest"], info["current"])
            self.update_status.configure(text=msg)
            if info.get("download_url") and messagebox.askyesno(
                tr(self.cfg, "app_title"),
                f"{msg}\n\n是否立即下載並套用更新？（data/ 內所有資料將完整保留）",
            ):
                ok, detail = download_and_apply_update(info["download_url"])
                messagebox.showinfo(tr(self.cfg, "app_title"), detail)
                if ok:
                    self.win.master.destroy()
        else:
            self.update_status.configure(text=tr(self.cfg, "log_update_latest", info["current"]))

    def _set_top(self, key: str, val):
        self.cfg[key] = val
        save_config(self.cfg)
        if self.on_change:
            self.on_change()

    def _set_nested(self, section: str, key: str, val):
        self.cfg.setdefault(section, {})[key] = val
        save_config(self.cfg)
        if self.on_change:
            self.on_change()

    def _set_theme(self, theme_name: str):
        self.cfg["theme"] = theme_name
        save_config(self.cfg)
        if self.on_change:
            self.on_change()

    def _apply_appearance(self):
        self.cfg["language"] = self.lang_var.get()
        save_config(self.cfg)
        if self.on_change:
            self.on_change()

    def _open_dir(self, path: str):
        try:
            import os
            os.makedirs(path, exist_ok=True)
            os.startfile(path)
        except Exception:
            pass

    def _reset_defaults(self):
        mode = self.cfg.get("mode", "exam")
        self.cfg.setdefault("modes", {})[mode] = {}
        save_config(self.cfg)
        messagebox.showinfo(tr(self.cfg, "app_title"), "已恢復目前模式的預設閾值。")

    def _close(self):
        try:
            self.win.destroy()
        except Exception:
            pass
