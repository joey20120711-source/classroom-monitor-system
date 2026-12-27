# -*- coding: utf-8 -*-
"""Camera & offline video capture worker with Apple-style HUD rendering and privacy filter."""

from __future__ import annotations

import datetime
import os
import threading
import time
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core.i18n import tr
from core.paths import snapshots_dir_path
from core.privacy import apply_privacy_filter, draw_skeleton_on_frame

_FONT_CACHE: dict[int, ImageFont.FreeTypeFont] = {}


def get_font(size: int):
    size = max(11, int(size))
    if size not in _FONT_CACHE:
        candidates = [
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\msyhbd.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            "/System/Library/Fonts/PingFang.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        ]
        loaded = None
        for p in candidates:
            if os.path.exists(p):
                try:
                    loaded = ImageFont.truetype(p, size)
                    break
                except Exception:
                    continue
        _FONT_CACHE[size] = loaded or ImageFont.load_default()
    return _FONT_CACHE[size]


def safe_name(text: str) -> str:
    for ch in r'\/:*?"<>|':
        text = text.replace(ch, "")
    return text[:24] or "alert"


def _short_path(path: str) -> str:
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(path, buf, 1024) and buf.value:
            return buf.value
    except Exception:
        pass
    return path


def open_video_any(path: str):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        sp = _short_path(path)
        if sp != path:
            cap = cv2.VideoCapture(sp)
    return cap


def _draw_pill_label(draw: ImageDraw.ImageDraw, x: float, y: float, lines: list[str],
                     font, bg_rgba: tuple, fg_rgb: tuple, img_w: int) -> None:
    pad_x, pad_y = 8, 4
    bb = font.getbbox("高")
    line_h = int(bb[3] - bb[1]) + 5
    widths = [draw.textlength(l, font=font) for l in lines]
    tw = int(max(widths)) + pad_x * 2
    th = line_h * len(lines) + pad_y * 2
    ty = int(y) - th - 6
    if ty < 4:
        ty = int(y) + 6
    tx = max(4, min(int(x), img_w - tw - 4))
    draw.rounded_rectangle([tx, ty, tx + tw, ty + th], radius=8, fill=bg_rgba)
    for i, line in enumerate(lines):
        draw.text((tx + pad_x, ty + pad_y + i * line_h), line, font=font, fill=fg_rgb)


def draw_frame(frame_bgr: np.ndarray, res: dict, cfg: dict) -> Image.Image:
    """Apply privacy mode and render clean Apple-style rounded HUD overlays."""
    view_bgr = apply_privacy_filter(frame_bgr, res, cfg)
    # Draw skeletons gently if YOLO11-pose is active and not already in skeleton_only mode
    if (cfg.get("privacy") or {}).get("mode", "off") != "skeleton_only":
        if any(d.get("skeleton") for d in res.get("detections", [])):
            view_bgr = draw_skeleton_on_frame(view_bgr.copy(), res["detections"])

    h, w = view_bgr.shape[:2]
    img = Image.fromarray(cv2.cvtColor(view_bgr, cv2.COLOR_BGR2RGB)).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    lw = max(2, int(w * 0.003))

    for det in res.get("detections", []):
        x, y, bw, bh = det["bbox"]
        if det.get("enrolling"):
            color = (0, 122, 255)      # Apple Blue
            name, cnt, total = det["enrolling"]
            lines = [tr(cfg, "enrolling", name, cnt, total)]
        elif det.get("show_name"):
            color = (52, 199, 89)      # Apple Green
            lines = [tr(cfg, "checked_in", det["show_name"])]
        elif det["ok"]:
            color = (52, 199, 89)
            lines = [det.get("info") or tr(cfg, "normal")]
        else:
            color = (255, 59, 48)      # Apple Red
            lines = det["labels"] or [tr(cfg, "normal")]

        draw.rounded_rectangle([x, y, x + bw, y + bh], radius=10, outline=color + (235,), width=lw)
        font = get_font(max(12, int(bh * 0.085)))
        _draw_pill_label(draw, x, y, lines, font, (20, 22, 28, 200), color, w)

    for g in res.get("global_alerts", []):
        draw.rounded_rectangle([10, 10, w - 10, h - 10], radius=14,
                               outline=(255, 59, 48, 230), width=max(4, int(w * 0.005)))
        font = get_font(max(16, int(h * 0.045)))
        _draw_pill_label(draw, w * 0.35, 22, [g], font, (255, 59, 48, 220), (255, 255, 255), w)

    # Top-left Apple translucent status pill
    mode_txt = {
        "exam": tr(cfg, "mode_exam"),
        "class": tr(cfg, "mode_class"),
        "rollcall": tr(cfg, "mode_rollcall"),
    }.get(cfg.get("mode", "exam"), "")
    eng_tag = "YOLO11" if res.get("engine") == "yolo11_pose" else "MediaPipe"
    info = f"{mode_txt} · {eng_tag} · {datetime.datetime.now().strftime('%H:%M:%S')}"
    font = get_font(max(12, int(h * 0.026)))
    _draw_pill_label(draw, 12, 12, [info], font, (18, 20, 26, 185), (245, 245, 247), w)

    if res.get("crowd_note"):
        _draw_pill_label(draw, 12, int(h * 0.065), [res["crowd_note"]],
                         font, (18, 20, 26, 185), (255, 204, 0), w)

    return Image.alpha_composite(img, overlay).convert("RGB")


def compose_grid(frames: dict[int, Image.Image], cfg: dict) -> Image.Image:
    items = sorted(frames.items())
    n = len(items)
    cols = 2 if n > 1 else 1
    rows = (n + cols - 1) // cols
    cell_w, cell_h = 640, 360
    canvas = Image.new("RGB", (cell_w * cols, cell_h * rows), (18, 18, 20))
    draw = ImageDraw.Draw(canvas)
    font = get_font(15)
    for k, (idx, pil) in enumerate(items):
        r, c = k // cols, k % cols
        try:
            img = pil.resize((cell_w, cell_h), Image.LANCZOS)
        except Exception:
            img = Image.new("RGB", (cell_w, cell_h), (18, 18, 20))
        canvas.paste(img, (c * cell_w, r * cell_h))
        label = tr(cfg, "cam_label", idx + 1)
        x0, y0 = c * cell_w + 10, r * cell_h + 10
        draw.rounded_rectangle([x0, y0, x0 + len(label) * 14 + 18, y0 + 28],
                               radius=8, fill=(20, 22, 28))
        draw.text((x0 + 8, y0 + 5), label, font=font, fill=(245, 245, 247))
    return canvas


def save_snapshots_and_crops(pil: Image.Image, res: dict, cfg: dict, out_q, cam_index: int = 0):
    snap_dir = snapshots_dir_path(cfg)
    crop_dir = os.path.join(snap_dir, "crops")
    try:
        os.makedirs(crop_dir, exist_ok=True)
    except Exception:
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    cam_tag = safe_name(res.get("cam_label") or "")
    for ev in res.get("events", []):
        if ev.get("event") != "start":
            continue
        label = ev["label"]
        fname = f"{cam_tag}_{stamp}_{safe_name(label)}.jpg" if cam_tag else f"{stamp}_{safe_name(label)}.jpg"
        full_path = os.path.join(snap_dir, fname)
        try:
            pil.save(full_path, quality=88)
        except Exception:
            full_path = None
        crop_path = None
        fid = ev.get("fid", 0)
        if fid > 0:
            det = next((d for d in res["detections"] if d["fid"] == fid), None)
            if det is not None:
                x, y, bw, bh = det["bbox"]
                mx, my = bw * 0.3, bh * 0.3
                box = (
                    max(0, int(x - mx)), max(0, int(y - my)),
                    min(pil.width, int(x + bw + mx)), min(pil.height, int(y + bh + my)),
                )
                try:
                    cname = (f"{cam_tag}_{stamp}_crop_{safe_name(label)}.jpg"
                             if cam_tag else f"{stamp}_crop_{safe_name(label)}.jpg")
                    crop_path = os.path.join(crop_dir, cname)
                    pil.crop(box).save(crop_path, quality=88)
                except Exception:
                    crop_path = None
        if out_q is not None:
            out_q.put(("snap", cam_index, crop_path, full_path, label, ev.get("ts"), fid))


class CameraWorker(threading.Thread):
    """Single-camera / RTSP / offline-video worker thread with pause & privacy support."""

    def __init__(self, source, cfg: dict, out_q, stop_ev: threading.Event,
                 pause_ev: threading.Event | None = None, att=None,
                 cam_index: int = 0, cam_label: str = ""):
        super().__init__(daemon=True)
        self.source = source
        self.cfg = cfg
        self.out_q = out_q
        self.stop_ev = stop_ev
        self.pause_ev = pause_ev or threading.Event()
        self.att = att
        self.cam_index = cam_index
        self.cam_label = cam_label

    def _open_cap(self):
        if isinstance(self.source, str) and self.source.lower().startswith("rtsp"):
            os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS",
                                  "rtsp_transport;tcp|buffer_size;2097152")
        cap = cv2.VideoCapture(self.source)
        if cap is not None and cap.isOpened():
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
        return cap

    def run(self) -> None:
        from core.detector import BehaviorEngine
        cap = None
        engine = None
        is_file = isinstance(self.source, str) and os.path.exists(self.source)
        try:
            cap = open_video_any(self.source) if is_file else self._open_cap()
            if not cap.isOpened():
                self.out_q.put(("error", self.cam_label, tr(self.cfg, "err_cam_open", self.source)))
                return
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) if is_file else 0
            video_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0) if is_file else 0.0
            self.out_q.put(("status", self.cam_label,
                            tr(self.cfg, "log_video_start", self.source) if is_file
                            else tr(self.cfg, "log_engine_loading")))

            engine = BehaviorEngine(self.cfg)
            skip = max(1, int(self.cfg.get("video_frame_skip", 1)))
            last = 0.0
            last_progress = 0.0
            fails = 0
            idx = 0

            while not self.stop_ev.is_set():
                if self.pause_ev.is_set():
                    time.sleep(0.15)
                    continue
                ok, frame = cap.read()
                if not ok:
                    if is_file:
                        self.out_q.put(("video_done", self.cam_label, self.cam_index))
                        break
                    fails += 1
                    if fails > 3:
                        fails = 0
                        self.out_q.put(("status", self.cam_label, tr(self.cfg, "log_stream_lost")))
                        try:
                            cap.release()
                        except Exception:
                            pass
                        if self.stop_ev.wait(2):
                            break
                        cap = self._open_cap()
                        if not cap.isOpened():
                            self.out_q.put(("status", self.cam_label, tr(self.cfg, "log_stream_retry")))
                            if self.stop_ev.wait(3):
                                break
                            continue
                        self.out_q.put(("status", self.cam_label, tr(self.cfg, "log_stream_back")))
                    continue
                fails = 0
                idx += 1

                if is_file:
                    if (idx - 1) % skip != 0:
                        continue
                    if time.time() - last_progress >= 5:
                        last_progress = time.time()
                        pct = int(idx * 100 / total_frames) if total_frames else 0
                        self.out_q.put(("status", self.cam_label, tr(self.cfg, "log_video_progress", idx, pct)))
                    video_ts = idx / max(video_fps, 1.0)
                    res = engine.process(frame, ts=video_ts)
                else:
                    now = time.time()
                    if now - last < 1.0 / 30.0:
                        continue
                    last = now
                    res = engine.process(frame)

                res["cam_index"] = self.cam_index
                res["cam_label"] = self.cam_label
                for ev in res["events"]:
                    ev["cam_label"] = self.cam_label
                    if is_file:
                        sec = int(idx / max(video_fps, 1.0))
                        ev["video_time"] = f"{sec // 60:02d}:{sec % 60:02d}"

                if self.cfg.get("mode") == "rollcall":
                    self._rollcall(frame, res)
                elif self.att is not None:
                    self.att.record_focus(res.get("focus_rate", 100.0), res.get("faces", 0))

                pil = draw_frame(frame, res, self.cfg)
                if self.cfg.get("save_snapshots", True):
                    save_snapshots_and_crops(pil, res, self.cfg, self.out_q, self.cam_index)
                self.out_q.put(("frame", self.cam_index, pil, res))
        except Exception as exc:
            self.out_q.put(("error", self.cam_label, tr(self.cfg, "err_runtime", exc)))
        finally:
            if cap is not None:
                cap.release()
            if engine is not None:
                engine.close()

    def _rollcall(self, frame, res: dict) -> None:
        if self.att is None:
            return
        from core.attendance import SAMPLE_COUNT
        dets = res.get("detections", [])
        enrolling = self.att.enroll_name
        best = max(dets, key=lambda d: d["bbox"][2] * d["bbox"][3]) if dets else None
        for det in dets:
            eyes = det.get("eyes")
            if enrolling and det is best:
                got = self.att.capture_sample(frame, det["bbox"], eyes)
                if got:
                    det["enrolling"] = (got[0], got[1], SAMPLE_COUNT)
                    if got[1] >= SAMPLE_COUNT:
                        self.out_q.put(("enroll_done", self.cam_label, got[0], got[1]))
                continue
            name, _conf = self.att.predict(frame, det["bbox"], eyes)
            if name:
                if self.att.mark(name):
                    self.out_q.put(("attend", self.cam_label, name))
                det["show_name"] = name
            else:
                det["ok"] = False
                det["labels"] = [tr(self.cfg, "unknown_person")]
