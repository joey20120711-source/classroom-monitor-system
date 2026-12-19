# -*- coding: utf-8 -*-
"""点名（人脸签到）模块。

- 名单：roster.csv（每行一个姓名，可带学号逗号分隔）
- 人脸样本：faces/<姓名>/ 目录下的灰度照片
- 识别：OpenCV LBPH（opencv-contrib 内置，无需联网下载模型）
- 点名记录：logs/点名记录_日期_时间.csv

用法：
  1. 在界面上添加/导入学生名单；
  2. 选中学生 → 点"录入人脸"→ 学生正对摄像头，自动抓取若干张样本；
  3. 点"开始监测"（点名模式），学生依次到镜头前，识别成功后自动记录签到时间。
"""

from __future__ import annotations

import csv
import datetime
import os
import sys
import threading
import time

import cv2
import numpy as np

from i18n import tr

# 与 main.py 保持一致的基目录（打包后指向 exe 所在目录）
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SAMPLE_SIZE = 130          # 训练/识别用的人脸样本尺寸
SAMPLE_COUNT = 12          # 录入时抓取的样本张数


def imread_any(path):
    """OpenCV 的 imread 在 Windows 下读不了中文路径，这里用 np.fromfile 绕过。"""
    try:
        data = np.fromfile(path, dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    except Exception:
        return None


def imwrite_any(path, img):
    """与 imread_any 对应的中文路径写入。"""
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
    """人脸区域预处理：按双眼对齐、灰度化、直方图均衡、统一尺寸。"""
    h, w = crop.shape[:2]
    if h < 20 or w < 20:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    try:
        (lx, ly), (rx, ry) = eyes
        d_y, d_x = ry - ly, rx - lx
        angle = float(np.degrees(np.arctan2(d_y, d_x)))
        center = ((lx + rx) / 2.0, (ly + ry) / 2.0)
        m = cv2.getRotationMatrix2D(center, angle, 1.0)
        gray = cv2.warpAffine(gray, m, (w, h), borderMode=cv2.BORDER_REPLICATE)
    except Exception:
        pass
    gray = cv2.equalizeHist(gray)
    return cv2.resize(gray, (SAMPLE_SIZE, SAMPLE_SIZE))


def _log_dir(cfg):
    """日志目录：支持配置为绝对路径（自定义保存位置）。"""
    p = cfg.get("log_dir") or "logs"
    return p if os.path.isabs(p) else os.path.join(BASE_DIR, p)


class Attendance:
    """点名核心：名单管理 + 人脸样本录入 + LBPH 识别 + 签到记录。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.faces_dir = os.path.join(BASE_DIR, "faces")
        self.roster_path = os.path.join(BASE_DIR, "roster.csv")
        os.makedirs(self.faces_dir, exist_ok=True)
        self.roster = self.load_roster()
        self.recognizer = None
        self.label_names = {}     # label_id -> 姓名
        self.present = {}         # 姓名 -> 首次签到时间（HH:MM:SS）
        self.enroll_name = None   # 正在录入的姓名
        self.enroll_count = 0
        self.enroll_last = 0.0
        self.train()

    # ---------------- 名单 ----------------
    def load_roster(self):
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

    def save_roster(self):
        try:
            with open(self.roster_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                for n in self.roster:
                    w.writerow([n])
            return True
        except Exception:
            return False

    def add_student(self, name):
        name = (name or "").strip()
        with self.lock:
            if not name or name in self.roster:
                return False
            self.roster.append(name)
        self.save_roster()
        return True

    def remove_student(self, name):
        with self.lock:
            if name not in self.roster:
                return False
            self.roster.remove(name)
        self.save_roster()
        folder = os.path.join(self.faces_dir, name)
        try:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)
        except Exception:
            pass
        self.train()
        return True

    def import_roster_file(self, path):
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

    def sample_count(self, name):
        folder = os.path.join(self.faces_dir, name)
        if not os.path.isdir(folder):
            return 0
        return len([f for f in os.listdir(folder)
                    if f.lower().endswith((".jpg", ".jpeg", ".png", ".bmp"))])

    # ---------------- 录入样本 ----------------
    def start_enroll(self, name):
        if name not in self.roster:
            return False
        with self.lock:
            self.enroll_name = name
            self.enroll_count = 0
            self.enroll_last = 0.0
        return True

    def capture_sample(self, frame, bbox, eyes):
        """抓取一张样本（由采集线程按节奏调用）。返回 (姓名, 已抓张数) 或 None。"""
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
        # 眼睛坐标换算到裁剪区域
        eyes_c = ((eyes[0][0] - x0, eyes[0][1] - y0), (eyes[1][0] - x0, eyes[1][1] - y0))
        face = prepare_face(crop, eyes_c)
        if face is None:
            return (name, self.enroll_count)
        folder = os.path.join(self.faces_dir, name)
        os.makedirs(folder, exist_ok=True)
        idx = len(os.listdir(folder)) + 1
        imwrite_any(os.path.join(folder, "%03d.jpg" % idx), face)
        with self.lock:
            self.enroll_count += 1
            if self.enroll_count >= SAMPLE_COUNT:
                self.enroll_name = None
                done = True
                cnt = self.enroll_count
            else:
                done = False
                cnt = self.enroll_count
        if done:
            self.train()
        return (name, cnt)

    # ---------------- 训练 ----------------
    def train(self):
        """从 faces/ 目录重建 LBPH 识别器。返回已训练的学生数。"""
        images, labels, names = [], [], []
        with self.lock:
            roster = list(self.roster)
        for label, name in enumerate(roster):
            folder = os.path.join(self.faces_dir, name)
            if not os.path.isdir(folder):
                continue
            files = sorted(f for f in os.listdir(folder)
                           if f.lower().endswith((".jpg", ".jpeg", ".png", ".bmp")))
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

    # ---------------- 识别 ----------------
    def predict(self, frame, bbox, eyes):
        """识别一个人脸，返回 (姓名 或 None, 置信度 或 None)。"""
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

    # ---------------- 签到 ----------------
    def mark(self, name):
        """登记签到，返回是否为新签到。"""
        with self.lock:
            if name in self.present:
                return False
            self.present[name] = datetime.datetime.now().strftime("%H:%M:%S")
        return True

    def clear_present(self):
        with self.lock:
            self.present = {}

    def present_list(self):
        with self.lock:
            return list(self.present.items())

    def save_record(self, path=None):
        """保存点名记录 CSV，返回路径。"""
        log_dir = _log_dir(self.cfg)
        os.makedirs(log_dir, exist_ok=True)
        path = path or os.path.join(
            log_dir, "点名记录_%s.csv" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        with self.lock:
            items = list(self.present.items())
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow([tr(self.cfg, "csv_name"), tr(self.cfg, "csv_time")])
                for name, t in sorted(items, key=lambda kv: kv[1]):
                    w.writerow([name, t])
            return path
        except Exception:
            return None
