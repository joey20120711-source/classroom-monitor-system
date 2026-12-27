# -*- coding: utf-8 -*-
"""Attendance (roll-call) & classroom focus-rate session recorder.

All user data (roster.csv, faces/, attendance CSVs) lives inside `data/`.
"""

from __future__ import annotations

import csv
import datetime
import os
import shutil
import threading
import time

import cv2
import numpy as np

from core.i18n import tr
from core.paths import FACES_DIR, ROSTER_PATH, ensure_data_dirs, log_dir_path

SAMPLE_SIZE = 130
SAMPLE_COUNT = 12


def imread_any(path: str):
    try:
        data = np.fromfile(path, dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    except Exception:
        return None


def imwrite_any(path: str, img) -> bool:
    ext = os.path.splitext(path)[1].lower() or ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".bmp"):
        ext = ".jpg"
        path = os.path.splitext(path)[0] + ".jpg"
    ok, buf = cv2.imencode(ext, img)
    if ok:
        try:
            buf.tofile(path)
            return True
        except Exception:
            return False
    return False


def prepare_face(crop, eyes):
    h, w = crop.shape[:2]
    if h < 20 or w < 20:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    try:
        (lx, ly), (rx, ry) = eyes
        angle = float(np.degrees(np.arctan2(ry - ly, rx - lx)))
        center = ((lx + rx) / 2.0, (ly + ry) / 2.0)
        m = cv2.getRotationMatrix2D(center, angle, 1.0)
        gray = cv2.warpAffine(gray, m, (w, h), borderMode=cv2.BORDER_REPLICATE)
    except Exception:
        pass
    gray = cv2.equalizeHist(gray)
    return cv2.resize(gray, (SAMPLE_SIZE, SAMPLE_SIZE))


class AttendanceManager:
    """Manages student roster, face enrollment/recognition, check-in, and focus timeline."""

    def __init__(self, cfg: dict):
        ensure_data_dirs()
        self.cfg = cfg
        self.lock = threading.Lock()
        self.faces_dir = FACES_DIR
        self.roster_path = ROSTER_PATH
        self.roster: list[str] = self.load_roster()
        self.recognizer = None
        self.label_names: dict[int, str] = {}
        self.present: dict[str, str] = {}
        self.enroll_name: str | None = None
        self.enroll_count = 0
        self.enroll_last = 0.0
        # Session focus curve: list of {"time": "HH:MM:SS", "focus_rate": float, "faces": int}
        self.focus_series: list[dict] = []
        self._last_focus_sample = 0.0
        self.train()

    def load_roster(self) -> list[str]:
        names = []
        if os.path.exists(self.roster_path):
            try:
                with open(self.roster_path, encoding="utf-8-sig") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        if "," in line:
                            line = line.split(",")[-1].strip()
                        if line and line not in names:
                            names.append(line)
            except Exception:
                pass
        return names

    def save_roster(self) -> bool:
        try:
            os.makedirs(os.path.dirname(self.roster_path), exist_ok=True)
            with open(self.roster_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                for n in self.roster:
                    w.writerow([n])
            return True
        except Exception:
            return False

    def add_student(self, name: str) -> bool:
        name = (name or "").strip()
        with self.lock:
            if not name or name in self.roster:
                return False
            self.roster.append(name)
        self.save_roster()
        return True

    def remove_student(self, name: str) -> bool:
        with self.lock:
            if name not in self.roster:
                return False
            self.roster.remove(name)
        self.save_roster()
        shutil.rmtree(os.path.join(self.faces_dir, name), ignore_errors=True)
        self.train()
        return True

    def import_roster_file(self, path: str) -> bool:
        try:
            with open(path, encoding="utf-8-sig") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    if "," in line:
                        line = line.split(",")[-1].strip()
                    if line:
                        self.add_student(line)
            return True
        except Exception:
            return False

    def sample_count(self, name: str) -> int:
        folder = os.path.join(self.faces_dir, name)
        if not os.path.isdir(folder):
            return 0
        return len([f for f in os.listdir(folder) if f.lower().endswith((".jpg", ".jpeg", ".png", ".bmp"))])

    def start_enroll(self, name: str) -> bool:
        if name not in self.roster:
            return False
        with self.lock:
            self.enroll_name = name
            self.enroll_count = 0
            self.enroll_last = 0.0
        return True

    def capture_sample(self, frame, bbox, eyes):
        with self.lock:
            name = self.enroll_name
        if not name:
            return None
        now = time.time()
        with self.lock:
            if now - self.enroll_last < 0.35:
                return (name, self.enroll_count)
            self.enroll_last = now
        x, y, bw, bh = bbox
        mx, my = bw * 0.2, bh * 0.2
        h, w = frame.shape[:2]
        x0, y0 = max(0, int(x - mx)), max(0, int(y - my))
        x1, y1 = min(w, int(x + bw + mx)), min(h, int(y + bh + my))
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0:
            return (name, self.enroll_count)
        eyes_c = ((eyes[0][0] - x0, eyes[0][1] - y0), (eyes[1][0] - x0, eyes[1][1] - y0))
        face = prepare_face(crop, eyes_c)
        if face is None:
            return (name, self.enroll_count)
        folder = os.path.join(self.faces_dir, name)
        os.makedirs(folder, exist_ok=True)
        idx = len(os.listdir(folder)) + 1
        imwrite_any(os.path.join(folder, f"{idx:03d}.jpg"), face)
        with self.lock:
            self.enroll_count += 1
            done = self.enroll_count >= SAMPLE_COUNT
            if done:
                self.enroll_name = None
            cnt = self.enroll_count
        if done:
            self.train()
        return (name, cnt)

    def train(self) -> int:
        images, labels, names = [], [], []
        with self.lock:
            roster = list(self.roster)
        for label, name in enumerate(roster):
            folder = os.path.join(self.faces_dir, name)
            if not os.path.isdir(folder):
                continue
            files = sorted(f for f in os.listdir(folder) if f.lower().endswith((".jpg", ".jpeg", ".png", ".bmp")))
            if not files:
                continue
            for fname in files:
                img = imread_any(os.path.join(folder, fname))
                if img is None:
                    continue
                if img.shape[0] != SAMPLE_SIZE:
                    img = cv2.resize(img, (SAMPLE_SIZE, SAMPLE_SIZE))
                images.append(img)
                labels.append(label)
            names.append(name)
        with self.lock:
            self.label_names = {}
            if images:
                try:
                    rec = cv2.face.LBPHFaceRecognizer_create()
                    rec.train(images, np.asarray(labels, dtype=np.int32))
                    self.recognizer = rec
                    self.label_names = {i: n for i, n in enumerate(names)}
                except Exception:
                    self.recognizer = None
            else:
                self.recognizer = None
        return len(names)

    def predict(self, frame, bbox, eyes):
        with self.lock:
            rec = self.recognizer
            label_names = dict(self.label_names)
        if rec is None:
            return None, None
        x, y, bw, bh = bbox
        mx, my = bw * 0.2, bh * 0.2
        h, w = frame.shape[:2]
        x0, y0 = max(0, int(x - mx)), max(0, int(y - my))
        x1, y1 = min(w, int(x + bw + mx)), min(h, int(y + bh + my))
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0:
            return None, None
        eyes_c = ((eyes[0][0] - x0, eyes[0][1] - y0), (eyes[1][0] - x0, eyes[1][1] - y0))
        face = prepare_face(crop, eyes_c)
        if face is None:
            return None, None
        label, conf = rec.predict(face)
        name = label_names.get(int(label))
        threshold = float(self.cfg.get("rollcall_threshold", 75))
        if conf is None or conf > threshold:
            return None, float(conf) if conf is not None else None
        return name, float(conf)

    def mark(self, name: str) -> bool:
        with self.lock:
            if name in self.present:
                return False
            self.present[name] = datetime.datetime.now().strftime("%H:%M:%S")
        return True

    def clear_session(self) -> None:
        with self.lock:
            self.present = {}
            self.focus_series = []
            self._last_focus_sample = 0.0

    def record_focus(self, focus_rate: float, faces: int, interval: float = 5.0) -> None:
        now = time.time()
        with self.lock:
            if now - self._last_focus_sample < interval:
                return
            self._last_focus_sample = now
            self.focus_series.append({
                "time": datetime.datetime.now().strftime("%H:%M:%S"),
                "focus_rate": round(float(focus_rate), 1),
                "faces": int(faces),
            })

    def get_focus_series(self) -> list[dict]:
        with self.lock:
            return list(self.focus_series)

    def attendance_summary(self) -> list[dict]:
        """Return complete roster with present/absent status & check-in time."""
        with self.lock:
            roster = list(self.roster)
            present = dict(self.present)
        rows = []
        for name in roster:
            if name in present:
                rows.append({"name": name, "status": tr(self.cfg, "csv_present"), "time": present[name]})
            else:
                rows.append({"name": name, "status": tr(self.cfg, "csv_absent"), "time": "—"})
        for name, t in present.items():
            if name not in roster:
                rows.append({"name": name, "status": tr(self.cfg, "csv_present"), "time": t})
        return rows

    def save_record(self, path: str | None = None) -> str | None:
        log_dir = log_dir_path(self.cfg)
        os.makedirs(log_dir, exist_ok=True)
        path = path or os.path.join(
            log_dir, f"attendance_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        )
        summary = self.attendance_summary()
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow([tr(self.cfg, "csv_name"), tr(self.cfg, "csv_status"), tr(self.cfg, "csv_time")])
                for r in summary:
                    w.writerow([r["name"], r["status"], r["time"]])
            return path
        except Exception:
            return None
