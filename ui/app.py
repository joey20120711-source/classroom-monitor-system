# -*- coding: utf-8 -*-
"""Main Apple macOS-inspired Classroom Monitor v5.0 desktop application."""

from __future__ import annotations

import datetime
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageTk

from core import APP_VERSION
from core.attendance import AttendanceManager
from core.camera import CameraWorker, compose_grid
from core.config import load_config, save_config
from core.i18n import tr
from core.paths import DATA_DIR, ensure_data_dirs, log_dir_path
from services.push import PushWorker
from services.reports import generate_all_reports
from services.updater import check_latest_release
from ui.settings_dialog import SettingsDialog
from ui.theme import FONT_FAMILY, apply_apple_style, get_palette
from ui.widgets import (
    AppleButton,
    AppleSegmentedControl,
    AppleToggle,
    FocusSparkline,
    RoundedCard,
)


class ClassroomMonitorApp:
    """Apple macOS Sonoma/Sequoia styled desktop interface."""

    def __init__(self, root: tk.Tk):
        ensure_data_dirs()
        self.root = root
        self.cfg = load_config()
        self.palette = get_palette(self.cfg.get("theme"))
        self.att = AttendanceManager(self.cfg)

        self.q: queue.Queue = queue.Queue()
        self.stop_ev = threading.Event()
        self.pause_ev = threading.Event()
        self.workers: list[CameraWorker] = []
        self.frames: dict[int, Image.Image] = {}
        self.event_rows: list[dict] = []
        self.open_rows: dict[str, dict] = {}
        self.alert_count = 0
        self.clock_mode = bool(self.cfg.get("clock_mode", False))
        self._photo_ref = None
        self._alive = True

        self.push_worker = PushWorker(self.cfg, self.q, on_remote_cmd=self._on_remote_cmd)
        self.push_worker.start()

        self._setup_window()
        self._build_ui()
        self._poll()
        self._tick_clock()
        self._startup_update_check()

    def _setup_window(self):
        self.root.title(f"{tr(self.cfg, 'app_title')}  v{APP_VERSION}")
        self.root.geometry("1240x780")
        self.root.minsize(1020, 660)
        self.root.configure(bg=self.palette["bg"])
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        apply_apple_style(self.root, self.palette)

    def _T(self, key: str, *args) -> str:
        return tr(self.cfg, key, *args)

    def _rebuild_ui(self):
        """Rebuild cleanly when theme or language changes."""
        self.palette = get_palette(self.cfg.get("theme"))
        self.root.configure(bg=self.palette["bg"])
        apply_apple_style(self.root, self.palette)
        for child in list(self.root.winfo_children()):
            child.destroy()
        self._build_ui()

    # ---------------- UI Construction ----------------
    def _build_ui(self):
        p = self.palette
        self.root.title(f"{self._T('app_title')}  v{APP_VERSION}")

        # 1. Unified macOS Top Toolbar (56px)
        toolbar = tk.Frame(self.root, bg=p["toolbar"], height=56)
        toolbar.pack(fill="x", side="top")
        toolbar.pack_propagate(False)
        tk.Frame(self.root, bg=p["border"], height=1).pack(fill="x", side="top")

        # Left title + live status badge
        left_tb = tk.Frame(toolbar, bg=p["toolbar"])
        left_tb.pack(side="left", padx=18)
        tk.Label(left_tb, text=self._T("app_title"), bg=p["toolbar"], fg=p["text"],
                 font=(FONT_FAMILY, 12, "bold")).pack(side="left")
        self.status_badge = tk.Label(
            left_tb, text="●  " + self._T("status_ready"),
            bg=p["pill_bg"], fg=p["pill_fg"],
            font=(FONT_FAMILY, 8, "bold"), padx=10, pady=3,
        )
        self.status_badge.pack(side="left", padx=(12, 0))

        # Center Mode Segmented Control
        center_tb = tk.Frame(toolbar, bg=p["toolbar"])
        center_tb.place(relx=0.5, rely=0.5, anchor="center")
        self.mode_seg = AppleSegmentedControl(
            center_tb,
            [("exam", self._T("mode_exam")),
             ("class", self._T("mode_class")),
             ("rollcall", self._T("mode_rollcall"))],
            self.cfg.get("mode", "exam"),
            self._on_mode_change, p, height=32, width=260,
        )
        self.mode_seg.pack()

        # Right quick actions
        right_tb = tk.Frame(toolbar, bg=p["toolbar"])
        right_tb.pack(side="right", padx=16)

        theme_icon = "☀" if self.cfg.get("theme") == "apple_dark" else "☾"
        AppleButton(right_tb, theme_icon, self._toggle_theme, p,
                    kind="secondary", height=30, width=36, font_size=11).pack(side="left", padx=4)
        self.btn_clock = AppleButton(
            right_tb,
            self._T("btn_clock_exit" if self.clock_mode else "btn_clock_mode"),
            self._toggle_clock_mode, p, kind="secondary", height=30, width=88,
        )
        self.btn_clock.pack(side="left", padx=4)
        AppleButton(right_tb, "⚙  " + self._T("btn_settings"), self.open_settings, p,
                    kind="secondary", height=30, width=102).pack(side="left", padx=(4, 0))

        # 2. Main Body
        self.body = tk.Frame(self.root, bg=p["bg"])
        self.body.pack(fill="both", expand=True)

        if self.clock_mode:
            self._build_clock_view(self.body)
            return

        # Left Stage (Video Viewport + Bottom KPI Ribbon)
        stage = tk.Frame(self.body, bg=p["bg"])
        stage.pack(side="left", fill="both", expand=True, padx=(16, 10), pady=14)

        # Video Card
        vid_card = tk.Frame(stage, bg=p["video_bg"], highlightbackground=p["border"],
                            highlightthickness=1, bd=0)
        vid_card.pack(fill="both", expand=True)
        self.video_lbl = tk.Label(
            vid_card,
            text=f"📷\n\n{self._T('app_subtitle')}\n\n點擊右側「{self._T('btn_start')}」開始即時監測",
            bg=p["video_bg"], fg=p["video_fg"], font=(FONT_FAMILY, 11), justify="center",
        )
        self.video_lbl.pack(fill="both", expand=True)

        # Bottom KPI Ribbon (4 Apple metric cards)
        kpi_row = tk.Frame(stage, bg=p["bg"])
        kpi_row.pack(fill="x", pady=(12, 0))

        # KPI 1: Focus Rate + Sparkline
        c_focus = RoundedCard(kpi_row, p, padding=10)
        c_focus.pack(side="left", fill="both", expand=True, padx=(0, 8))
        top_f = tk.Frame(c_focus.inner, bg=p["card"])
        top_f.pack(fill="x")
        tk.Label(top_f, text=self._T("lbl_focus_rate"), bg=p["card"], fg=p["muted"],
                 font=(FONT_FAMILY, 8)).pack(side="left")
        self.kpi_focus = tk.Label(top_f, text="100%", bg=p["card"], fg=p["green"],
                                  font=(FONT_FAMILY, 13, "bold"))
        self.kpi_focus.pack(side="right")
        self.sparkline = FocusSparkline(c_focus.inner, p, width=150, height=30)
        self.sparkline.pack(fill="x", pady=(4, 0))

        # KPI 2: People
        self.kpi_people = self._make_kpi(kpi_row, self._T("lbl_people"), "0", p["text"], pad=(0, 8))
        # KPI 3: Alerts
        self.kpi_alerts = self._make_kpi(kpi_row, self._T("lbl_alerts"), "0", p["red"], pad=(0, 8))
        # KPI 4: FPS & Engine
        eng_lbl = "YOLO11" if (self.cfg.get("ai") or {}).get("engine") == "yolo11_pose" else "MediaPipe"
        self.kpi_fps = self._make_kpi(kpi_row, f"{self._T('lbl_fps')} · {eng_lbl}", "—", p["accent"], pad=(0, 0))

        # Right Inspector Sidebar (330px)
        sidebar = tk.Frame(self.body, bg=p["bg"], width=336)
        sidebar.pack(side="right", fill="y", padx=(0, 16), pady=14)
        sidebar.pack_propagate(False)

        # Action & Source Card
        act_card = RoundedCard(sidebar, p, padding=12)
        act_card.pack(fill="x", pady=(0, 10))

        btn_row = tk.Frame(act_card.inner, bg=p["card"])
        btn_row.pack(fill="x")
        running = bool(self.workers)
        self.btn_start = AppleButton(
            btn_row,
            self._T("btn_stop") if running else self._T("btn_start"),
            self.toggle_monitor, p,
            kind="danger" if running else "primary", height=36, width=148, font_size=10,
        )
        self.btn_start.pack(side="left", fill="x", expand=True)

        self.btn_pause = AppleButton(
            btn_row, self._T("btn_pause"), self.toggle_pause, p,
            kind="secondary", height=36, width=70,
        )
        self.btn_pause.pack(side="left", padx=(6, 0))
        self.btn_pause.set_disabled(not running)

        AppleButton(btn_row, "📁", self._pick_video, p,
                    kind="secondary", height=36, width=42, font_size=11).pack(side="left", padx=(6, 0))

        tk.Label(act_card.inner, text=self._T("lbl_camera"), bg=p["card"], fg=p["muted"],
                 font=(FONT_FAMILY, 8)).pack(anchor="w", pady=(10, 3))
        cams = self.cfg.get("cameras") or [str(self.cfg.get("camera", 0))]
        self.cam_var = tk.StringVar(value=", ".join(str(c) for c in cams))
        ttk.Entry(act_card.inner, textvariable=self.cam_var).pack(fill="x")

        # Quick Controls Card (Sensitivity, Privacy, Toggles)
        ctrl_card = RoundedCard(sidebar, p, padding=12)
        ctrl_card.pack(fill="x", pady=(0, 10))

        sens_hdr = tk.Frame(ctrl_card.inner, bg=p["card"])
        sens_hdr.pack(fill="x")
        self.sens_lbl = tk.Label(sens_hdr, text=self._T("lbl_sensitivity", int(self.cfg.get("sensitivity", 7))),
                                 bg=p["card"], fg=p["text"], font=(FONT_FAMILY, 9, "bold"))
        self.sens_lbl.pack(side="left")
        self.sens_var = tk.IntVar(value=int(self.cfg.get("sensitivity", 7)))
        ttk.Scale(ctrl_card.inner, from_=1, to=10, variable=self.sens_var,
                  command=self._on_sens).pack(fill="x", pady=(4, 8))

        # Privacy quick switcher
        tk.Label(ctrl_card.inner, text=self._T("lbl_privacy"), bg=p["card"], fg=p["muted"],
                 font=(FONT_FAMILY, 8)).pack(anchor="w", pady=(0, 4))
        self.priv_seg = AppleSegmentedControl(
            ctrl_card.inner,
            [("off", self._T("privacy_off")),
             ("blur_faces", self._T("privacy_blur")),
             ("skeleton_only", self._T("privacy_skeleton"))],
            (self.cfg.get("privacy") or {}).get("mode", "off"),
            self._on_privacy_change, p, height=28, width=300,
        )
        self.priv_seg.pack(fill="x", pady=(0, 8))

        # Sound & Snapshot toggles
        t_row1 = tk.Frame(ctrl_card.inner, bg=p["card"])
        t_row1.pack(fill="x", pady=2)
        tk.Label(t_row1, text=self._T("lbl_sound"), bg=p["card"], fg=p["text"],
                 font=(FONT_FAMILY, 9)).pack(side="left")
        AppleToggle(t_row1, bool(self.cfg.get("sound", True)),
                    lambda v: self._save_flag("sound", v), p).pack(side="right")

        t_row2 = tk.Frame(ctrl_card.inner, bg=p["card"])
        t_row2.pack(fill="x", pady=2)
        tk.Label(t_row2, text=self._T("lbl_snapshots"), bg=p["card"], fg=p["text"],
                 font=(FONT_FAMILY, 9)).pack(side="left")
        AppleToggle(t_row2, bool(self.cfg.get("save_snapshots", True)),
                    lambda v: self._save_flag("save_snapshots", v), p).pack(side="right")

        # Optional Roster Card (Rollcall mode)
        self.roster_card = RoundedCard(sidebar, p, padding=10)
        self._build_roster_card(self.roster_card.inner)
        if self.cfg.get("mode") == "rollcall":
            self.roster_card.pack(fill="x", pady=(0, 10))

        # Live Events Card
        ev_card = RoundedCard(sidebar, p, padding=12)
        ev_card.pack(fill="both", expand=True)
        ev_hdr = tk.Frame(ev_card.inner, bg=p["card"])
        ev_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(ev_hdr, text=self._T("lbl_events"), bg=p["card"], fg=p["text"],
                 font=(FONT_FAMILY, 9, "bold")).pack(side="left")

        self.log_box = tk.Text(
            ev_card.inner, bg=p["log_bg"], fg=p["text"], bd=0, highlightthickness=0,
            font=(FONT_FAMILY, 8), wrap="word", state="disabled", height=8,
        )
        self.log_box.pack(fill="both", expand=True)
        self.log_box.tag_configure("warn", foreground=p["red"])
        self.log_box.tag_configure("ok", foreground=p["green"])
        self.log_box.tag_configure("info", foreground=p["muted"])

        foot_row = tk.Frame(ev_card.inner, bg=p["card"])
        foot_row.pack(fill="x", pady=(8, 0))
        AppleButton(foot_row, self._T("btn_export_report"), self.export_reports, p,
                    kind="secondary", height=30, width=140).pack(side="left", fill="x", expand=True)
        AppleButton(foot_row, self._T("btn_open_data"), lambda: self._open_dir(DATA_DIR), p,
                    kind="secondary", height=30, width=120).pack(side="left", padx=(6, 0))

    def _make_kpi(self, parent, title: str, val: str, fg: str, pad=(0, 8)) -> tk.Label:
        p = self.palette
        c = RoundedCard(parent, p, padding=10)
        c.pack(side="left", fill="both", expand=True, padx=pad)
        tk.Label(c.inner, text=title, bg=p["card"], fg=p["muted"],
                 font=(FONT_FAMILY, 8)).pack(anchor="w")
        lbl = tk.Label(c.inner, text=val, bg=p["card"], fg=fg,
                       font=(FONT_FAMILY, 16, "bold"))
        lbl.pack(anchor="w", pady=(4, 0))
        return lbl

    def _build_roster_card(self, parent):
        p = self.palette
        tk.Label(parent, text=self._T("lbl_roster"), bg=p["card"], fg=p["text"],
                 font=(FONT_FAMILY, 9, "bold")).pack(anchor="w", pady=(0, 4))
        self.roster_list = tk.Listbox(parent, height=4, bg=p["log_bg"], fg=p["text"],
                                      bd=0, highlightthickness=0, font=(FONT_FAMILY, 9))
        self.roster_list.pack(fill="x", pady=(0, 6))
        row = tk.Frame(parent, bg=p["card"])
        row.pack(fill="x")
        self.roster_entry = ttk.Entry(row, width=12)
        self.roster_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))
        AppleButton(row, self._T("btn_add"), self._roster_add, p, height=26, width=48).pack(side="left", padx=2)
        AppleButton(row, self._T("btn_enroll"), self._roster_enroll, p, kind="primary", height=26, width=68).pack(side="left", padx=2)
        self._refresh_roster()

    def _build_clock_view(self, parent):
        p = self.palette
        wrap = tk.Frame(parent, bg=p["bg"])
        wrap.place(relx=0.5, rely=0.5, anchor="center")
        self.clock_big = tk.Label(wrap, text="00:00", bg=p["bg"], fg=p["text"],
                                  font=(FONT_FAMILY, 96, "bold"))
        self.clock_big.pack()
        self.clock_sub = tk.Label(wrap, text="", bg=p["bg"], fg=p["muted"],
                                  font=(FONT_FAMILY, 16))
        self.clock_sub.pack(pady=(6, 0))

    # ---------------- Monitoring Controls ----------------
    def toggle_monitor(self):
        if self.workers:
            self.stop_monitor()
        else:
            self.start_monitor()

    def start_monitor(self):
        raw = self.cam_var.get().strip() if hasattr(self, "cam_var") else "0"
        parts = [s.strip() for s in raw.replace("，", ",").replace(";", ",").split(",") if s.strip()]
        sources = [int(s) if s.isdigit() else s for s in (parts or ["0"])]
        self.cfg["cameras"] = [str(s) for s in sources]
        save_config(self.cfg)

        self.stop_ev.clear()
        self.pause_ev.clear()
        self.frames.clear()
        self.event_rows.clear()
        self.open_rows.clear()
        self.alert_count = 0
        self.att.clear_session()
        if hasattr(self, "sparkline"):
            self.sparkline.reset()
        if hasattr(self, "kpi_alerts"):
            self.kpi_alerts.configure(text="0")

        self.workers = []
        for idx, src in enumerate(sources):
            lbl = self._T("cam_label", idx + 1) if len(sources) > 1 else ""
            w = CameraWorker(src, self.cfg, self.q, self.stop_ev, self.pause_ev,
                             att=self.att, cam_index=idx, cam_label=lbl)
            w.start()
            self.workers.append(w)

        if hasattr(self, "btn_start"):
            self.btn_start.set_text(self._T("btn_stop"))
            self.btn_start.set_kind("danger")
            self.btn_pause.set_disabled(False)
        self._set_status(self._T("status_running"), self.palette["green"])

    def stop_monitor(self, silent: bool = False):
        self.stop_ev.set()
        self.pause_ev.clear()
        for w in self.workers:
            w.join(timeout=1.5)
        self.workers = []
        if hasattr(self, "btn_start"):
            self.btn_start.set_text(self._T("btn_start"))
            self.btn_start.set_kind("primary")
            self.btn_pause.set_text(self._T("btn_pause"))
            self.btn_pause.set_disabled(True)
        self._set_status(self._T("status_stopped"), self.palette["muted"])
        if not silent and (self.event_rows or self.att.get_focus_series() or self.att.present):
            self.export_reports(auto=True)

    def toggle_pause(self, force: bool | None = None):
        if not self.workers:
            return
        paused = (not self.pause_ev.is_set()) if force is None else bool(force)
        if paused:
            self.pause_ev.set()
            if hasattr(self, "btn_pause"):
                self.btn_pause.set_text(self._T("btn_resume"))
            self._set_status(self._T("status_paused"), self.palette["orange"])
        else:
            self.pause_ev.clear()
            if hasattr(self, "btn_pause"):
                self.btn_pause.set_text(self._T("btn_pause"))
            self._set_status(self._T("status_running"), self.palette["green"])

    def export_reports(self, auto: bool = False):
        att_rows = self.att.attendance_summary()
        focus = self.att.get_focus_series()
        created = generate_all_reports(self.event_rows, att_rows, focus, self.cfg)
        if self.cfg.get("mode") == "rollcall":
            p_csv = self.att.save_record()
            if p_csv:
                created.append(p_csv)
        for p in created:
            self._log(self._T("log_report_saved", os.path.basename(p)), "ok")
        if created and (not auto or (self.cfg.get("reports") or {}).get("auto_open", True)):
            try:
                os.startfile(created[0])
            except Exception:
                pass

    # ---------------- Queue Polling & Remote Commands ----------------
    def _poll(self):
        if not self._alive:
            return
        latest_frame = False
        while True:
            try:
                msg = self.q.get_nowait()
            except queue.Empty:
                break
            kind = msg[0]
            if kind == "frame":
                _, cam_idx, pil, res = msg
                self.frames[cam_idx] = pil
                latest_frame = True
                self._update_metrics(res)
                self._handle_events(res.get("events", []), res.get("focus_rate", 100.0))
            elif kind == "snap":
                _, _ci, crop_path, full_path, label, _ts, fid = msg
                best = crop_path or full_path
                for row in reversed(self.event_rows):
                    if row["label"] == label and row["crop"] is None:
                        row["crop"] = best
                        break
            elif kind == "status":
                _, cam, text = msg
                self._log(f"[{cam}] {text}" if cam else text, "info")
            elif kind == "error":
                _, cam, text = msg
                self._log(f"[{cam}] {text}" if cam else text, "warn")
            elif kind == "attend":
                _, _cam, name = msg
                self._log(self._T("checked_in", name), "ok")
                self._refresh_roster()
            elif kind == "video_done":
                self._log(self._T("log_video_done"), "ok")
                self.stop_monitor(silent=False)

        if latest_frame and not self.clock_mode and hasattr(self, "video_lbl"):
            self._render_video()
        self.root.after(30, self._poll)

    def _render_video(self):
        if not self.frames:
            return
        pil = next(iter(self.frames.values())) if len(self.frames) == 1 else compose_grid(self.frames, self.cfg)
        vw = max(self.video_lbl.winfo_width(), 320)
        vh = max(self.video_lbl.winfo_height(), 240)
        img = pil.copy()
        img.thumbnail((vw, vh), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img)
        self._photo_ref = photo
        self.video_lbl.configure(image=photo, text="")

    def _update_metrics(self, res: dict):
        if self.clock_mode:
            return
        fr = float(res.get("focus_rate", 100.0))
        if hasattr(self, "kpi_focus"):
            col = self.palette["green"] if fr >= 80 else (self.palette["orange"] if fr >= 60 else self.palette["red"])
            self.kpi_focus.configure(text=f"{fr:.0f}%", fg=col)
            self.sparkline.push(fr)
        if hasattr(self, "kpi_people"):
            self.kpi_people.configure(text=str(res.get("faces", 0)))
        if hasattr(self, "kpi_fps"):
            self.kpi_fps.configure(text=f"{res.get('fps', 0.0):.1f}")

    def _handle_events(self, events: list[dict], focus_rate: float):
        for ev in events:
            t = ev.get("video_time") or datetime.datetime.now().strftime("%H:%M:%S")
            cam = ev.get("cam_label") or ""
            label = ev["label"]
            if ev["event"] == "start":
                self.alert_count += 1
                if hasattr(self, "kpi_alerts"):
                    self.kpi_alerts.configure(text=str(self.alert_count))
                self._set_status(self._T("status_alert"), self.palette["red"])
                row = {"time": t, "cam": cam, "label": label, "dur": self._T("rep_ongoing"), "crop": None}
                self.event_rows.append(row)
                self.open_rows[f"{cam}|{label}|{ev.get('fid', 0)}"] = row
                self._log(f"[{t}] ⚠ {label}", "warn")
                if self.cfg.get("sound", True):
                    self._beep()
                if (self.cfg.get("push") or {}).get("key"):
                    self.push_worker.send(f"{cam} {label}".strip(), meta={"focus_rate": focus_rate})
            else:
                k = f"{cam}|{label}|{ev.get('fid', 0)}"
                if k in self.open_rows:
                    self.open_rows[k]["dur"] = ev.get("detail", "")
                    del self.open_rows[k]
                if not self.open_rows and self.workers and not self.pause_ev.is_set():
                    self._set_status(self._T("status_running"), self.palette["green"])

    def _on_remote_cmd(self, msg: dict):
        """Handle bidirectional WebSocket commands from iOS App or PWA."""
        action = msg.get("action")
        self.root.after(0, lambda: self._apply_remote_cmd(action, msg))

    def _apply_remote_cmd(self, action: str, msg: dict):
        self._log(self._T("log_remote_cmd", action), "info")
        if action == "pause":
            self.toggle_pause(force=True)
        elif action == "resume":
            self.toggle_pause(force=False)
        elif action == "set_mode" and msg.get("mode") in ("exam", "class", "rollcall"):
            self._on_mode_change(msg["mode"])
            if hasattr(self, "mode_seg"):
                self.mode_seg.set_value(msg["mode"], notify=False)

    # ---------------- Helpers ----------------
    def _on_mode_change(self, mode: str):
        self.cfg["mode"] = mode
        save_config(self.cfg)
        if hasattr(self, "roster_card"):
            if mode == "rollcall":
                self.roster_card.pack(fill="x", pady=(0, 10))
                self._refresh_roster()
            else:
                self.roster_card.pack_forget()

    def _on_privacy_change(self, mode: str):
        self.cfg.setdefault("privacy", {})["mode"] = mode
        save_config(self.cfg)

    def _on_sens(self, val):
        s = int(round(float(val)))
        self.cfg["sensitivity"] = s
        if hasattr(self, "sens_lbl"):
            self.sens_lbl.configure(text=self._T("lbl_sensitivity", s))
        save_config(self.cfg)

    def _save_flag(self, key: str, val: bool):
        self.cfg[key] = bool(val)
        save_config(self.cfg)

    def _toggle_theme(self):
        cur = self.cfg.get("theme", "apple_light")
        self.cfg["theme"] = "apple_dark" if cur == "apple_light" else "apple_light"
        save_config(self.cfg)
        self._rebuild_ui()

    def _toggle_clock_mode(self):
        self.clock_mode = not self.clock_mode
        self.cfg["clock_mode"] = self.clock_mode
        save_config(self.cfg)
        self._rebuild_ui()

    def _tick_clock(self):
        if not self._alive:
            return
        if self.clock_mode and hasattr(self, "clock_big"):
            now = datetime.datetime.now()
            self.clock_big.configure(text=now.strftime("%H:%M"))
            self.clock_sub.configure(text=now.strftime("%Y年%m月%d日  %A"))
        self.root.after(1000, self._tick_clock)

    def _set_status(self, text: str, color: str):
        if hasattr(self, "status_badge"):
            self.status_badge.configure(text=f"●  {text}", fg=color)

    def _log(self, text: str, tag: str = "info"):
        if not hasattr(self, "log_box"):
            return
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _beep(self):
        try:
            import winsound
            threading.Thread(target=lambda: winsound.Beep(880, 140), daemon=True).start()
        except Exception:
            pass

    def _pick_video(self):
        path = filedialog.askopenfilename(
            title=self._T("btn_pick_video"),
            filetypes=[("Video", "*.mp4 *.avi *.mov *.mkv"), ("All", "*.*")],
        )
        if path and hasattr(self, "cam_var"):
            self.cam_var.set(path)

    def _refresh_roster(self):
        if not hasattr(self, "roster_list"):
            return
        self.roster_list.delete(0, "end")
        for r in self.att.attendance_summary():
            mark = "✓" if r["time"] != "—" else "·"
            cnt = self.att.sample_count(r["name"])
            self.roster_list.insert("end", f"{mark} {r['name']} ({cnt})")

    def _roster_add(self):
        name = self.roster_entry.get().strip()
        if name and self.att.add_student(name):
            self.roster_entry.delete(0, "end")
            self._refresh_roster()

    def _roster_enroll(self):
        sel = self.roster_list.curselection()
        if not sel:
            return
        name = self.roster_list.get(sel[0])[2:].split(" (")[0].strip()
        self.att.start_enroll(name)
        self._log(f"開始錄入人臉：{name}", "info")

    def open_settings(self):
        SettingsDialog(self.root, self.cfg, on_change=self._rebuild_ui)

    def _open_dir(self, path: str):
        try:
            os.makedirs(path, exist_ok=True)
            os.startfile(path)
        except Exception:
            pass

    def _startup_update_check(self):
        upd = self.cfg.get("update") or {}
        repo = (upd.get("repo") or "").strip()
        if not (upd.get("check_on_startup", True) and repo):
            return

        def _worker():
            info = check_latest_release(repo)
            if info.get("ok") and info.get("has_update"):
                self.q.put(("status", "", tr(self.cfg, "log_update_available",
                                             info["latest"], info["current"])))

        threading.Thread(target=_worker, daemon=True).start()

    def on_close(self):
        self._alive = False
        self.push_worker.stop()
        self.stop_monitor(silent=True)
        self.root.destroy()
