# -*- coding: utf-8 -*-
"""课堂状态智能监测系统 —— 主程序。

用法:
  python main.py                             打开图形界面实时监测
  python main.py --image 照片.jpg            检测单张图片并保存结果
  python main.py --video 录像.mp4            检测视频并输出标注后的视频

画面说明：绿色框=正常，红色框=异常（框上方写明具体行为）。
"""

import argparse
import csv
import datetime
import json
import os
import queue
import sys
import threading
import time
import urllib.parse
import urllib.request

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from attendance import Attendance

APP_NAME = "课堂状态智能监测系统"
if getattr(sys, "frozen", False):
    # 打包成 exe 时，配置和日志放在 exe 旁边
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE_DIR, "config.json")

# 无控制台窗口运行时（打包成 exe 后）stderr 可能为 None，避免日志崩溃
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")


# ---------------------------------------------------------------- 配置
def load_config():
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def log_dir_path(cfg):
    """日志/截图保存目录：支持配置为绝对路径（自定义截图文件夹）。"""
    p = cfg.get("log_dir") or "logs"
    if os.path.isabs(p):
        return p
    return os.path.join(BASE_DIR, p)


def snapshots_dir_path(cfg):
    return os.path.join(log_dir_path(cfg), "snapshots")


# ---------------------------------------------------------------- 中文字体与绘图
_FONT_CACHE = {}


def get_font(size):
    size = max(11, int(size))
    if size not in _FONT_CACHE:
        _FONT_CACHE[size] = _load_font(size)
    return _FONT_CACHE[size]


def _load_font(size):
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ]
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _draw_label(draw, x, y, lines, font, color, img_w):
    """在指定位置上方绘制黑底文字标签（放不下时画到框内）。"""
    pad = 4
    bb = font.getbbox("高")
    line_h = int(bb[3] - bb[1]) + 6
    widths = [draw.textlength(l, font=font) for l in lines]
    tw = int(max(widths)) + pad * 2
    th = line_h * len(lines) + pad * 2
    ty = int(y) - th - 3
    if ty < 0:
        ty = int(y) + 5
    tx = max(2, min(int(x), img_w - tw - 2))
    draw.rectangle([tx, ty, tx + tw, ty + th], fill=(0, 0, 0))
    for i, line in enumerate(lines):
        draw.text((tx + pad, ty + pad + i * line_h), line, font=font, fill=color)


def draw_frame(frame_bgr, res, cfg):
    """把检测结果画到画面上：绿框=正常，红框=异常并写明行为。返回 PIL 图。"""
    h, w = frame_bgr.shape[:2]
    img = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(img)
    lw = max(3, int(w * 0.004))

    for det in res["detections"]:
        x, y, bw, bh = det["bbox"]
        if det.get("enrolling"):
            color = (66, 133, 244)
            name, cnt, total = det["enrolling"]
            lines = ["录入中：%s  %d/%d" % (name, cnt, total)]
        elif det.get("show_name"):
            color = (46, 200, 74)
            lines = ["%s ✓ 已签到" % det["show_name"]]
        elif det["ok"]:
            color = (46, 200, 74)
            lines = [det.get("info") or "正常"]
        else:
            color = (235, 45, 45)
            lines = det["labels"] or ["异常"]
        draw.rectangle([x, y, x + bw, y + bh], outline=color, width=lw)
        font = get_font(max(12, int(bh * 0.09)))
        _draw_label(draw, x, y, lines, font, color, w)

    for g in res.get("global_alerts", []):
        color = (235, 45, 45)
        draw.rectangle([8, 8, w - 8, h - 8], outline=color, width=max(4, int(w * 0.006)))
        font = get_font(max(16, int(h * 0.05)))
        _draw_label(draw, w // 2, 12, [g], font, color, w)

    # 左上角显示模式与时间
    mode_txt = {"exam": "考试模式", "class": "上课模式",
                "rollcall": "点名模式"}.get(cfg.get("mode", "exam"), "考试模式")
    info = "%s  %s" % (mode_txt, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    font = get_font(max(12, int(h * 0.03)))
    _draw_label(draw, 0, 0, [info], font, (255, 255, 255), w)
    # 人数过多提示
    if res.get("crowd_note"):
        _draw_label(draw, 0, int(h * 0.055), [res["crowd_note"]],
                    font, (255, 200, 60), w)
    return img


def safe_name(text):
    for ch in r'\/:*?"<>|':
        text = text.replace(ch, "")
    return text[:24] or "异常"


# ---------------------------------------------------------------- 异常截图与裁剪
def save_snapshots_and_crops(pil, res, cfg, out_q):
    """保存异常瞬间的整幅截图，并把异常人物区域单独裁剪出来保存。"""
    snap_dir = snapshots_dir_path(cfg)
    crop_dir = os.path.join(snap_dir, "crops")
    try:
        os.makedirs(crop_dir, exist_ok=True)
    except Exception:
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    for ev in res["events"]:
        if ev.get("event") != "start":
            continue
        name = "%s_%s.jpg" % (stamp, safe_name(ev["label"]))
        full_path = os.path.join(snap_dir, name)
        try:
            pil.save(full_path, quality=90)
        except Exception:
            full_path = None
        crop_path = None
        fid = ev.get("fid", 0)
        if fid > 0:
            det = next((d for d in res["detections"] if d["fid"] == fid), None)
            if det is not None:
                x, y, bw, bh = det["bbox"]
                mx, my = bw * 0.3, bh * 0.3
                box = (max(0, int(x - mx)), max(0, int(y - my)),
                       min(pil.width, int(x + bw + mx)), min(pil.height, int(y + bh + my)))
                try:
                    crop_path = os.path.join(crop_dir, "%s_crop_%s.jpg" % (stamp, safe_name(ev["label"])))
                    pil.crop(box).save(crop_path, quality=90)
                except Exception:
                    crop_path = None
        if out_q is not None:
            # 截图消息：裁剪图优先，没有裁剪图时用整幅截图（离座/靠拢等全局异常）
            out_q.put(("snap", crop_path, full_path, ev["label"], ev.get("ts"), fid))


# ---------------------------------------------------------------- 截图与异常记录的挂接
def attach_snap_to_row(label, fid, path, open_rows, pending):
    """把截图路径挂到对应的"进行中"异常记录上；记录还没创建时先放进 pending 队列。"""
    if not path:
        return pending
    key = None
    for k, row in open_rows.items():
        if row["label"] == label and row["crop"] is None and \
                (fid == 0 or k.endswith("|%s" % fid)):
            key = k
            break
    if key is None:
        for k, row in open_rows.items():
            if row["label"] == label and row["crop"] is None:
                key = k
                break
    if key is not None:
        open_rows[key]["crop"] = path
    else:
        pending.append((label, fid, path))
        if len(pending) > 30:
            del pending[:len(pending) - 30]
    return pending


def flush_pending_snaps(open_rows, pending):
    """异常开始事件处理完后，把之前排队等待的截图挂到新创建的记录上。"""
    still = []
    for label, fid, path in pending:
        key = None
        for k, row in open_rows.items():
            if row["label"] == label and row["crop"] is None and \
                    (fid == 0 or k.endswith("|%s" % fid)):
                key = k
                break
        if key is None:
            for k, row in open_rows.items():
                if row["label"] == label and row["crop"] is None:
                    key = k
                    break
        if key is not None:
            open_rows[key]["crop"] = path
        else:
            still.append((label, fid, path))
    return still


# ---------------------------------------------------------------- 异常行为报告（Word）
def generate_report_docx(rows, cfg):
    """根据异常记录生成 Word 报告，返回文件路径；失败时回退生成 Markdown。"""
    log_dir = log_dir_path(cfg)
    try:
        os.makedirs(log_dir, exist_ok=True)
    except Exception:
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    mode = "考试模式（严格）" if cfg.get("mode", "exam") == "exam" else "上课模式"
    data = []
    for r in rows:
        dur = r.get("dur") or ""
        if dur == "进行中":
            dur = "监测结束时仍在持续"
        data.append((r.get("time", ""), r.get("label", ""), dur, r.get("crop")))
    try:
        import docx
        from docx.shared import Cm, Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        doc = docx.Document()
        doc.add_heading("异常行为监测报告", 0)
        p = doc.add_paragraph()
        p.add_run("监测模式：%s    记录条数：%d" % (mode, len(data))).bold = True
        if data:
            p.add_run("\n时间范围：%s ~ %s" % (data[0][0], data[-1][0]))
        from collections import Counter
        cnt = Counter(d[1] for d in data)
        doc.add_heading("一、行为统计", level=1)
        for label, n in sorted(cnt.items(), key=lambda kv: -kv[1]):
            doc.add_paragraph("%s：%d 次" % (label, n), style="List Bullet")
        doc.add_heading("二、异常明细", level=1)
        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        hdr = table.rows[0].cells
        for i, t in enumerate(["时间", "异常行为", "持续时长", "画面截图"]):
            hdr[i].paragraphs[0].add_run(t).bold = True
        for t, label, dur, crop in data:
            cells = table.add_row().cells
            cells[0].text = t
            cells[1].text = label
            cells[2].text = dur
            if crop and os.path.exists(crop):
                try:
                    cells[3].paragraphs[0].add_run().add_picture(crop, width=Cm(4.5))
                except Exception:
                    cells[3].text = "（截图见 logs\\snapshots）"
            else:
                cells[3].text = "（无截图）"
        path = os.path.join(log_dir, "异常行为报告_%s.docx" % stamp)
        doc.save(path)
        return path
    except Exception:
        # 回退：Markdown 报告
        path = os.path.join(log_dir, "异常行为报告_%s.md" % stamp)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("# 异常行为监测报告\n\n")
                f.write("- 监测模式：%s\n- 记录条数：%d\n\n" % (mode, len(data)))
                f.write("| 时间 | 异常行为 | 持续时长 |\n| --- | --- | --- |\n")
                for t, label, dur, _ in data:
                    f.write("| %s | %s | %s |\n" % (t, label, dur))
                f.write("\n> 截图见 logs/snapshots 文件夹\n")
        except Exception:
            return None
        return path


# ---------------------------------------------------------------- 手机推送线程
class PushWorker(threading.Thread):
    """把异常提醒推送到老师手机：支持 Server酱、钉钉机器人、企业微信机器人。"""

    def __init__(self, cfg, out_q):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.out_q = out_q
        self.q = queue.Queue()
        self.last_send = 0.0
        self.hour_start = time.time()
        self.hour_count = 0

    def send(self, text):
        self.q.put(text)

    def run(self):
        while True:
            try:
                text = self.q.get(timeout=1)
            except queue.Empty:
                continue
            now = time.time()
            if now - self.hour_start > 3600:
                self.hour_start = now
                self.hour_count = 0
            if self.hour_count >= 30:
                self.out_q.put(("status", "手机推送已达每小时上限（30 条），暂停推送。"))
                continue
            if now - self.last_send < 30:
                continue
            self.hour_count += 1
            self.last_send = now
            try:
                self._do_send(text)
                self.out_q.put(("status", "已向老师手机推送异常提醒。"))
            except Exception as exc:
                self.out_q.put(("status", "手机推送失败：%s" % exc))

    def _do_send(self, text):
        push = self.cfg.get("push") or {}
        key = (push.get("key") or "").strip()
        if not key:
            raise RuntimeError("未配置推送 Key（界面上填写 Server酱 Key 或机器人地址）")
        title = "课堂监测提醒"
        if key.lower().startswith("http"):
            # 钉钉 / 企业微信 群机器人 webhook / 本项目中转服务器
            data = json.dumps({"msgtype": "text",
                               "text": {"content": "[%s] %s" % (title, text)}}).encode("utf-8")
            req = urllib.request.Request(key, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                if r.status != 200:
                    raise RuntimeError("HTTP %s" % r.status)
                body = r.read().decode("utf-8", "ignore").replace(" ", "")
                if '"errcode":0' not in body and '"ok":true' not in body:
                    raise RuntimeError(body[:100])
        else:
            # Server酱（推送到微信）
            url = "https://sctapi.ftqq.com/%s.send" % urllib.parse.quote(key)
            data = urllib.parse.urlencode({"title": title, "desp": text}).encode("utf-8")
            req = urllib.request.Request(url, data=data)
            with urllib.request.urlopen(req, timeout=10) as r:
                body = r.read().decode("utf-8", "ignore")
                if '"code":0' not in body.replace(" ", ""):
                    raise RuntimeError(body[:100])


# ---------------------------------------------------------------- 摄像头采集线程
class CameraWorker(threading.Thread):
    """摄像头采集 + 检测线程（不接触 GUI，结果通过队列传出）。"""

    def __init__(self, source, cfg, out_q, stop_ev, att=None):
        super().__init__(daemon=True)
        self.source = source
        self.cfg = cfg
        self.out_q = out_q
        self.stop_ev = stop_ev
        self.att = att

    def _open_cap(self):
        """打开摄像头/网络视频流。

        RTSP（萤石/海康等网络摄像头）走 TCP 传输更稳定、抗丢包，
        并调小内部缓冲降低画面延迟。
        """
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

    def run(self):
        from detector import BehaviorEngine
        cap = None
        engine = None
        try:
            cap = self._open_cap()
            if not cap.isOpened():
                self.out_q.put(("error", "无法打开摄像头：%s（可修改“摄像头”输入框里的编号再试）" % self.source))
                return
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            self.out_q.put(("status", "检测引擎加载完成，正在分析画面…"))
            engine = BehaviorEngine(self.cfg)
            last = 0.0
            fails = 0
            while not self.stop_ev.is_set():
                ok, frame = cap.read()
                if not ok:
                    fails += 1
                    if fails > 3:
                        # 视频流中断（网络摄像头常见），自动重连
                        fails = 0
                        self.out_q.put(("status", "视频流中断，正在重连…"))
                        try:
                            cap.release()
                        except Exception:
                            pass
                        if self.stop_ev.wait(2):
                            break
                        cap = self._open_cap()
                        if not cap.isOpened():
                            self.out_q.put(("status", "重连失败，3 秒后再试…"))
                            if self.stop_ev.wait(3):
                                break
                            continue
                        self.out_q.put(("status", "已重新连接摄像头。"))
                        continue
                    continue
                fails = 0
                now = time.time()
                if now - last < 1.0 / 30.0:
                    continue
                last = now
                res = engine.process(frame)
                if self.cfg.get("mode") == "rollcall":
                    self._rollcall(frame, res)
                pil = draw_frame(frame, res, self.cfg)
                if self.cfg.get("save_snapshots", True):
                    save_snapshots_and_crops(pil, res, self.cfg, self.out_q)
                self.out_q.put(("frame", pil, res))
        except Exception as exc:
            self.out_q.put(("error", "运行出错：%s" % exc))
        finally:
            if cap is not None:
                cap.release()
            if engine is not None:
                engine.close()

    def _rollcall(self, frame, res):
        """点名模式：录入人脸样本 / 识别签到。"""
        if self.att is None:
            return
        from attendance import SAMPLE_COUNT
        dets = res.get("detections", [])
        enrolling = self.att.enroll_name
        best = None
        if dets:
            best = max(dets, key=lambda d: d["bbox"][2] * d["bbox"][3])
        for det in dets:
            eyes = det.get("eyes")
            if enrolling and det is best:
                got = self.att.capture_sample(frame, det["bbox"], eyes)
                if got:
                    det["enrolling"] = (got[0], got[1], SAMPLE_COUNT)
                    if got[1] >= SAMPLE_COUNT:
                        self.out_q.put(("enroll_done", got[0], got[1]))
                continue
            name, conf = self.att.predict(frame, det["bbox"], eyes)
            if name:
                if self.att.mark(name):
                    self.out_q.put(("attend", name))
                det["show_name"] = name
            else:
                det["ok"] = False
                det["labels"] = ["未登记(需先录入人脸)"]


# ---------------------------------------------------------------- 设置窗口
PARAM_SPECS = [
    # (key, 名称, 最小值, 最大值, 分辨率, 说明)
    ("yaw_threshold", "转头判定幅度", 0.10, 0.50, 0.01, "头转多少算张望，越小越敏感"),
    ("pitch_mild_gap", "轻度低头幅度", 0.05, 0.25, 0.01, "看卷子/书写（绿色提示，不报警）"),
    ("pitch_deep_gap", "深度低头幅度", 0.10, 0.40, 0.01, "疑似看桌下（红框报警）"),
    ("pitch_deep_abs", "深度低头绝对下限", 0.20, 0.50, 0.01, "低到什么程度才认定，越小越严格"),
    ("ear_threshold", "闭眼判定阈值", 0.10, 0.30, 0.01, "眼睛闭合程度，越小越难触发"),
    ("mar_threshold", "张嘴判定阈值", 0.30, 0.80, 0.01, "嘴巴张多大算说话"),
    ("hand_touch_ratio", "手贴脸判定", 0.05, 0.40, 0.01, "手与脸重叠多少算托腮/撑头（不报警）"),
    ("hand_move_std", "手部移动判定", 0.02, 0.15, 0.01, "手腕移动多少算在动（玩手机依据）"),
    ("multi_dist_ratio", "两人靠拢距离", 1.0, 4.0, 0.1, "两张脸中心距离小于几倍脸宽算靠拢"),
    ("lie_drop_ratio", "趴桌判定(脸下降)", 0.8, 2.5, 0.05, "脸比平时低几倍脸高算趴桌睡觉"),
    ("droop_ratio", "头下垂占比", 0.20, 0.70, 0.05, "近5秒低头时间占比，判断打瞌睡"),
    ("look_duration", "转头持续时长(秒)", 1.0, 10.0, 0.5, "持续多久才报警"),
    ("deep_down_duration", "深低头持续时长(秒)", 1.0, 10.0, 0.5, "持续多久才报警"),
    ("sleep_duration", "闭眼持续时长(秒)", 2.0, 15.0, 0.5, "闭眼+低头持续多久算睡觉"),
    ("hand_face_duration", "玩手机持续时长(秒)", 1.0, 10.0, 0.5, "持续多久才报警"),
    ("multi_duration", "靠拢持续时长(秒)", 0.5, 5.0, 0.5, "持续多久才报警"),
    ("lie_duration", "趴桌持续时长(秒)", 1.0, 10.0, 0.5, "持续多久算睡觉"),
    ("face_hidden_duration", "埋头判定时长(秒)", 1.0, 10.0, 0.5, "人还在但脸不见多久报警"),
    ("leave_duration", "离座判定时长(秒)", 3.0, 30.0, 1.0, "画面无人多久算离座"),
    ("cooldown", "同类行为冷却(秒)", 0.0, 60.0, 1.0, "同行为结束后多久不重复提醒"),
]

DEFAULT_PARAM_VALUES = {
    "yaw_threshold": 0.22, "pitch_mild_gap": 0.10, "pitch_deep_gap": 0.20,
    "pitch_deep_abs": 0.30, "ear_threshold": 0.20, "mar_threshold": 0.50,
    "hand_touch_ratio": 0.15, "hand_move_std": 0.04, "multi_dist_ratio": 2.2,
    "lie_drop_ratio": 1.3, "droop_ratio": 0.35, "look_duration": 2.0,
    "deep_down_duration": 2.5, "sleep_duration": 4.0, "hand_face_duration": 2.0,
    "multi_duration": 1.5, "lie_duration": 2.5, "face_hidden_duration": 3.0,
    "leave_duration": 6.0, "cooldown": 10.0,
}


class SettingsDialog:
    """参数调节 + 截图存储设置窗口，改动即时生效。"""

    def __init__(self, parent, cfg, mode_var, on_sens_change=None):
        self.cfg = cfg
        self.mode_var = mode_var
        self.on_sens_change = on_sens_change
        self.vars = {}
        self.disp = {}
        self.win = tk.Toplevel(parent)
        self.win.title("设置 - 检测参数与截图存储")
        self.win.geometry("660x600")
        self.win.transient(parent)
        try:
            self.win.grab_set()
        except Exception:
            pass
        nb = ttk.Notebook(self.win)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self._build_params_tab(nb, "判定幅度", PARAM_SPECS[:10])
        self._build_params_tab(nb, "持续时长", PARAM_SPECS[10:])
        self._build_storage_tab(nb)
        btns = ttk.Frame(self.win)
        btns.pack(fill="x", padx=8, pady=(0, 4))
        tk.Button(btns, text="恢复默认参数", command=self._reset).pack(side="left")
        tk.Button(btns, text="关闭", command=self.win.destroy).pack(side="right")
        ttk.Label(self.win, foreground="#888888", wraplength=620, justify="left",
                  text="提示：参数改动即时生效（监测中也可以调）；“灵敏度”会整体缩放判定幅度类参数；"
                       "每个模式（考试/上课）保存自己的一套参数。").pack(fill="x", padx=8, pady=(0, 8))

    # ---------- 参数读取/写入 ----------
    def _eff(self, key):
        base = dict(DEFAULT_PARAM_VALUES)
        base.update(self.cfg.get("thresholds") or {})
        base.update(self.cfg.get("modes", {}).get(self.mode_var.get(), {}))
        return float(base.get(key, 0.5))

    def _set_val(self, key, val):
        mode = self.mode_var.get()
        self.cfg.setdefault("modes", {}).setdefault(mode, {})[key] = val
        save_config(self.cfg)

    def _on_slide(self, key, val):
        v = float(val)
        text = ("%.2f" % v) if abs(v) < 5 else ("%.1f" % v)
        try:
            self.disp[key].config(text=text)
        except Exception:
            pass
        self._set_val(key, v)

    def _build_params_tab(self, nb, title, specs):
        tab = ttk.Frame(nb)
        nb.add(tab, text=title)
        for key, label, lo, hi, _res, tip in specs:
            row = ttk.Frame(tab)
            row.pack(fill="x", padx=8, pady=3)
            var = tk.DoubleVar(value=round(self._eff(key), 2))
            self.vars[key] = var
            ttk.Label(row, text=label, width=17).pack(side="left")
            ttk.Scale(row, from_=lo, to=hi, variable=var,
                      command=lambda v, k=key: self._on_slide(k, v)).pack(
                side="left", fill="x", expand=True, padx=6)
            d = ttk.Label(row, text=str(var.get()), width=5)
            d.pack(side="left")
            self.disp[key] = d
            if tip:
                ttk.Label(row, text=tip, foreground="#999999",
                          font=("Microsoft YaHei", 8)).pack(side="right")

    def _build_storage_tab(self, nb):
        tab = ttk.Frame(nb)
        nb.add(tab, text="存储与性能")
        # 灵敏度
        row = ttk.Frame(tab)
        row.pack(fill="x", padx=8, pady=6)
        ttk.Label(row, text="检测灵敏度", width=12).pack(side="left")
        self.sens_var = tk.IntVar(value=int(self.cfg.get("sensitivity", 7)))
        ttk.Scale(row, from_=1, to=10, variable=self.sens_var,
                  command=self._on_sens).pack(side="left", fill="x", expand=True, padx=6)
        self.sens_disp = ttk.Label(row, text=str(self.sens_var.get()), width=3)
        self.sens_disp.pack(side="left")
        ttk.Label(tab, foreground="#888888",
                  text="← 宽松（少报警）        严格（多报警）→ 只影响判定幅度，不影响持续时长").pack(
            anchor="w", padx=8)
        # 处理分辨率
        row2 = ttk.Frame(tab)
        row2.pack(fill="x", padx=8, pady=8)
        ttk.Label(row2, text="处理分辨率宽度", width=12).pack(side="left")
        self.dw_var = tk.IntVar(value=int(self.cfg.get("detect_width", 1280)))
        ttk.Spinbox(row2, from_=480, to=1920, increment=160, textvariable=self.dw_var,
                    width=8, command=self._on_dw).pack(side="left", padx=6)
        ttk.Label(tab, foreground="#888888",
                  text="电脑慢/画面卡就调小（如 640）；多人画面建议 1280。").pack(anchor="w", padx=8)
        # 最多同时分析人数
        row2b = ttk.Frame(tab)
        row2b.pack(fill="x", padx=8, pady=8)
        ttk.Label(row2b, text="最多同时分析人数", width=12).pack(side="left")
        self.mf_var = tk.IntVar(value=int(self.cfg.get("max_faces", 20)))
        ttk.Spinbox(row2b, from_=1, to=60, increment=1, textvariable=self.mf_var,
                    width=8, command=self._on_mf).pack(side="left", padx=6)
        ttk.Label(tab, foreground="#888888", wraplength=600, justify="left",
                  text="画面里人脸超过这个数时，只保留离镜头最近的人（支持到 60，如全班 54 人填 54）。").pack(
            anchor="w", padx=8)
        # 分批分析大小
        row2c = ttk.Frame(tab)
        row2c.pack(fill="x", padx=8, pady=8)
        ttk.Label(row2c, text="每帧分析人数(分批)", width=12).pack(side="left")
        self.bs_var = tk.IntVar(value=int(self.cfg.get("batch_size", 12)))
        ttk.Spinbox(row2c, from_=1, to=54, increment=1, textvariable=self.bs_var,
                    width=8, command=self._on_bs).pack(side="left", padx=6)
        ttk.Label(tab, foreground="#888888", wraplength=600, justify="left",
                  text="人多时每帧只分析一批、轮流覆盖所有人（防卡机）。"
                       "电脑快可调大，卡就调小（如 6）。判定按真实时间计算，轮流不影响准确性。").pack(
            anchor="w", padx=8)
        # 截图文件夹
        row3 = ttk.Frame(tab)
        row3.pack(fill="x", padx=8, pady=10)
        ttk.Label(row3, text="截图/日志文件夹", width=12).pack(side="left")
        self.log_var = tk.StringVar(value=self.cfg.get("log_dir") or "logs")
        ttk.Entry(row3, textvariable=self.log_var, width=26).pack(side="left", padx=6)
        ttk.Button(row3, text="浏览…", command=self._browse_log).pack(side="left")
        ttk.Button(row3, text="打开截图文件夹", command=self._open_snaps).pack(side="left", padx=(6, 0))
        ttk.Label(tab, foreground="#888888", wraplength=600, justify="left",
                  text="填“logs”表示保存在程序旁的 logs 文件夹；填完整路径（如 D:\\课堂截图）则保存到指定位置。"
                       "异常整幅截图在其中的 snapshots 子文件夹，个人裁剪图在 snapshots\\crops。").pack(
            anchor="w", padx=8, pady=(0, 6))

    def _on_sens(self, val):
        s = int(round(float(val)))
        self.cfg["sensitivity"] = s
        self.sens_disp.config(text=str(s))
        save_config(self.cfg)
        if self.on_sens_change:
            self.on_sens_change()

    def _on_dw(self):
        try:
            self.cfg["detect_width"] = int(self.dw_var.get())
            save_config(self.cfg)
        except Exception:
            pass

    def _on_mf(self):
        try:
            self.cfg["max_faces"] = int(self.mf_var.get())
            save_config(self.cfg)
        except Exception:
            pass

    def _on_bs(self):
        try:
            self.cfg["batch_size"] = int(self.bs_var.get())
            save_config(self.cfg)
        except Exception:
            pass

    def _browse_log(self):
        path = filedialog.askdirectory(title="选择截图/日志保存文件夹")
        if path:
            self.log_var.set(path)
            self.cfg["log_dir"] = path
            save_config(self.cfg)

    def _open_snaps(self):
        snap_dir = snapshots_dir_path(self.cfg)
        try:
            os.makedirs(snap_dir, exist_ok=True)
            os.startfile(snap_dir)
        except Exception:
            messagebox.showinfo(APP_NAME, "截图文件夹：\n%s" % snap_dir)

    def _reset(self):
        mode = self.mode_var.get()
        self.cfg.setdefault("modes", {})[mode] = {}
        self.cfg["sensitivity"] = 7
        self.cfg["detect_width"] = 1280
        self.cfg["max_faces"] = 20
        self.cfg["batch_size"] = 12
        self.cfg["log_dir"] = "logs"
        save_config(self.cfg)
        for key, var in self.vars.items():
            var.set(round(self._eff(key), 2))
            self.disp[key].config(text=str(var.get()))
        self.sens_var.set(7)
        self.sens_disp.config(text="7")
        self.dw_var.set(1280)
        self.mf_var.set(20)
        self.bs_var.set(12)
        self.log_var.set("logs")
        if self.on_sens_change:
            self.on_sens_change()


# ---------------------------------------------------------------- 图形界面
class App:
    def __init__(self, root):
        self.root = root
        root.title(APP_NAME)
        root.geometry("1280x800")
        root.minsize(1024, 640)
        self.cfg = load_config() or {
            "mode": "exam", "camera": 0, "detect_width": 1280, "hand_width": 640,
            "sensitivity": 7, "sound": True, "save_snapshots": True, "log_dir": "logs"}
        self.q = queue.Queue()
        self.stop_ev = threading.Event()
        self.worker = None
        self.csv_file = None
        self.csv_writer = None
        self.csv_path = None
        self._tk_img = None
        self.report_rows = []            # 异常明细（用于生成报告）
        self._open_rows = {}             # key -> 进行中的异常记录
        self._pending_snaps = []         # 等待挂接的截图（记录尚未创建时暂存）
        self.att = Attendance(self.cfg)  # 点名（人脸签到）
        self.active_mode = None
        self.push_worker = PushWorker(self.cfg, self.q)
        self.push_worker.start()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Escape>", lambda e: self.on_close())
        self.root.after(30, self._poll)
        self._log("欢迎使用%s。" % APP_NAME, "info")
        self._log("绿框=正常，红框=异常。请设置摄像头后点击“开始监测”。", "info")

    # ---------------- 界面 ----------------
    def _build_ui(self):
        main = ttk.Frame(self.root, padding=8)
        main.pack(fill="both", expand=True)

        self.status_var = tk.StringVar(value="状态：未开始")
        ttk.Label(main, textvariable=self.status_var, relief="sunken",
                  anchor="w", padding=4).pack(side="bottom", fill="x")

        left = ttk.LabelFrame(main, text="监控画面（绿框=正常，红框=异常）")
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.video_label = tk.Label(left, bg="#101418",
                                    text="摄像头未启动\n\n设置右侧参数后点击“开始监测”",
                                    fg="#8ab4f8", font=("Microsoft YaHei", 14))
        self.video_label.pack(fill="both", expand=True, padx=4, pady=4)

        right = ttk.Frame(main, width=340)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)

        # 模式
        ttk.Label(right, text="监测模式",
                  font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", pady=(0, 2))
        self.mode_var = tk.StringVar(value=self.cfg.get("mode", "exam"))
        mf = ttk.Frame(right)
        mf.pack(anchor="w", pady=(0, 8))
        ttk.Radiobutton(mf, text="考试模式（严格）", value="exam",
                        variable=self.mode_var, command=self._on_mode).pack(side="left")
        ttk.Radiobutton(mf, text="上课模式", value="class",
                        variable=self.mode_var, command=self._on_mode).pack(side="left", padx=(8, 0))
        ttk.Radiobutton(mf, text="点名模式", value="rollcall",
                        variable=self.mode_var, command=self._on_mode).pack(side="left", padx=(8, 0))

        # 摄像头
        ttk.Label(right, text="摄像头（编号或网络地址）",
                  font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", pady=(0, 2))
        self.cam_var = tk.StringVar(value=str(self.cfg.get("camera", 0)))
        ttk.Combobox(right, textvariable=self.cam_var, width=30,
                     values=("0", "1", "2", "3")).pack(fill="x")
        ttk.Label(right, text="电脑摄像头填 0；萤石/海康网络摄像机填 rtsp:// 地址（见使用说明）",
                  foreground="#888888", wraplength=310, justify="left").pack(anchor="w", pady=(2, 8))

        # 按钮
        btns = ttk.Frame(right)
        btns.pack(fill="x", pady=(0, 8))
        self.btn_start = tk.Button(btns, text="▶ 开始监测", bg="#2e7d32", fg="white",
                                   font=("Microsoft YaHei", 10, "bold"),
                                   activebackground="#1b5e20", command=self.start)
        self.btn_start.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self.btn_stop = tk.Button(btns, text="■ 停止", bg="#b71c1c", fg="white",
                                  font=("Microsoft YaHei", 10, "bold"), state="disabled",
                                  activebackground="#7f0000", command=self.stop)
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(3, 0))

        # 设置按钮
        tk.Button(right, text="⚙ 设置（参数与截图文件夹）",
                  command=self.open_settings).pack(fill="x", pady=(0, 8))

        # 灵敏度
        self.sens_label = ttk.Label(right, text="检测灵敏度：%d" % self.cfg.get("sensitivity", 7),
                                    font=("Microsoft YaHei", 10, "bold"))
        self.sens_label.pack(anchor="w")
        self.sens_var = tk.IntVar(value=int(self.cfg.get("sensitivity", 7)))
        ttk.Scale(right, from_=1, to=10, variable=self.sens_var,
                  command=self._on_sens).pack(fill="x", pady=(2, 0))
        ttk.Label(right, text="← 宽松（少报警）        严格（多报警）→",
                  foreground="#888888").pack(anchor="w", pady=(0, 8))

        # 选项
        self.sound_var = tk.BooleanVar(value=bool(self.cfg.get("sound", True)))
        ttk.Checkbutton(right, text="发现异常时发出声音提醒",
                        variable=self.sound_var, command=self._on_opts).pack(anchor="w")
        self.snap_var = tk.BooleanVar(value=bool(self.cfg.get("save_snapshots", True)))
        ttk.Checkbutton(right, text="自动保存异常截图+单独裁剪",
                        variable=self.snap_var, command=self._on_opts).pack(anchor="w", pady=(0, 4))

        # 手机推送
        push_cfg = self.cfg.get("push") or {}
        ttk.Label(right, text="异常上报手机（留空则不推送）",
                  font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", pady=(0, 2))
        self.push_var = tk.StringVar(value=push_cfg.get("key", ""))
        ttk.Entry(right, textvariable=self.push_var, width=30).pack(fill="x")
        ttk.Label(right, text="填 Server酱 SendKey，或钉钉/企业微信机器人地址(https开头)",
                  foreground="#888888", wraplength=310, justify="left").pack(anchor="w", pady=(2, 8))

        # 点名名单（仅点名模式显示）
        self.roster_frame = ttk.LabelFrame(right, text="点名名单（roster.csv + faces 文件夹）")
        self.roster_list = tk.Listbox(self.roster_frame, height=7,
                                      font=("Microsoft YaHei", 9))
        self.roster_list.pack(fill="x", padx=4, pady=(4, 0))
        r1 = ttk.Frame(self.roster_frame)
        r1.pack(fill="x", padx=4, pady=2)
        self.roster_entry = ttk.Entry(r1, width=14)
        self.roster_entry.pack(side="left", fill="x", expand=True)
        tk.Button(r1, text="添加", command=self._roster_add).pack(side="left", padx=(2, 0))
        tk.Button(r1, text="删除", command=self._roster_del).pack(side="left", padx=(2, 0))
        r2 = ttk.Frame(self.roster_frame)
        r2.pack(fill="x", padx=4, pady=(0, 4))
        tk.Button(r2, text="导入名单", command=self._roster_import).pack(
            side="left", fill="x", expand=True, padx=(0, 2))
        self.btn_enroll = tk.Button(r2, text="录入人脸", bg="#1565c0", fg="white",
                                    command=self._enroll)
        self.btn_enroll.pack(side="left", fill="x", expand=True, padx=(2, 0))

        # 日志
        self.log_frame = ttk.LabelFrame(right, text="监测日志")
        self.log_frame.pack(fill="both", expand=True, pady=(0, 6))
        self.log_text = tk.Text(self.log_frame, height=14, state="disabled", wrap="word",
                                font=("Consolas", 9))
        sb = ttk.Scrollbar(self.log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.log_text.tag_configure("warn", foreground="#c62828")
        self.log_text.tag_configure("ok", foreground="#2e7d32")
        self.log_text.tag_configure("info", foreground="#555555")

        b2 = ttk.Frame(right)
        b2.pack(fill="x")
        tk.Button(b2, text="导出记录 CSV", command=self.export_csv).pack(
            side="left", fill="x", expand=True, padx=(0, 3))
        tk.Button(b2, text="打开日志", command=self.open_log_dir).pack(
            side="left", fill="x", expand=True, padx=(0, 3))
        tk.Button(b2, text="打开截图", command=self.open_snap_dir).pack(
            side="left", fill="x", expand=True, padx=(3, 0))

        # 使用说明 + Server酱 获取推送 Key（点开直达官网登录）
        b3 = ttk.Frame(right)
        b3.pack(fill="x", pady=(4, 0))
        tk.Button(b3, text="📖 使用说明", command=self._open_manual,
                  fg="#1565c0").pack(side="left", fill="x", expand=True, padx=(0, 3))
        tk.Button(b3, text="🔑 获取推送 Key：sct.ftqq.com",
                  command=self._open_push_site, fg="#1565c0").pack(
            side="left", fill="x", expand=True, padx=(3, 0))

        if self.cfg.get("mode") == "rollcall":
            self.roster_frame.pack(before=self.log_frame, fill="x", pady=(0, 6))
            self._refresh_roster()

    # ---------------- 控制 ----------------
    def start(self):
        if self.worker is not None and self.worker.is_alive():
            return
        src = self.cam_var.get().strip() or "0"
        try:
            src = int(src)
        except ValueError:
            pass
        self.cfg["camera"] = src
        self.cfg["push"] = {"enabled": bool(self.push_var.get().strip()),
                            "key": self.push_var.get().strip()}
        save_config(self.cfg)
        self.active_mode = self.cfg.get("mode")
        self.report_rows = []
        self._open_rows = {}
        self._pending_snaps = []
        if self.active_mode == "rollcall":
            self.att.clear_present()
            self._refresh_roster()
        while True:                      # 清掉上一次残留的画面
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
        self._open_csv()
        self.stop_ev.clear()
        self.worker = CameraWorker(src, self.cfg, self.q, self.stop_ev, self.att)
        self.worker.start()
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        mode_txt = {"exam": "考试模式", "class": "上课模式", "rollcall": "点名模式"}.get(
            self.active_mode, self.active_mode)
        self._log("开始监测：摄像头 %s，模式：%s（引擎加载中…）" % (src, mode_txt), "info")
        if self.active_mode == "rollcall":
            self._log("点名模式：识别成功后自动记录签到时间。", "info")

    def stop(self, silent=False):
        self.stop_ev.set()
        self.worker = None
        self.btn_start.config(state="normal")
        self.btn_stop.config(state="disabled")
        if self.csv_file is not None:
            try:
                self.csv_file.flush()
                self.csv_file.close()
            except Exception:
                pass
            self.csv_file = None
            self.csv_writer = None
        if self.report_rows:
            path = generate_report_docx(self.report_rows, self.cfg)
            self.report_rows = []
            if path and not silent:
                self._log("已生成异常行为报告：%s" % path, "info")
                try:
                    os.startfile(path)
                except Exception:
                    pass
        if getattr(self, "active_mode", "") == "rollcall":
            if self.att.present_list():
                path = self.att.save_record()
                if path and not silent:
                    self._log("点名记录已保存：%s" % path, "info")
                    try:
                        os.startfile(path)
                    except Exception:
                        pass
            elif not silent:
                self._log("本次点名没有签到的学生。", "info")
            self._refresh_roster()
        if not silent:
            self._log("监测已停止。", "info")
            self.status_var.set("状态：已停止")
        save_config(self.cfg)

    def on_close(self):
        self.stop(silent=True)
        self.root.destroy()

    # ---------------- 界面更新 ----------------
    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "frame":
                    _, pil, res = item
                    self._show_frame(pil)
                    self._handle_events(res.get("events", []))
                    self._pending_snaps = flush_pending_snaps(self._open_rows, self._pending_snaps)
                    mode_txt = {"exam": "考试模式", "class": "上课模式",
                                "rollcall": "点名模式"}.get(self.cfg.get("mode", "exam"), "考试模式")
                    alert = ""
                    for d in res.get("detections", []):
                        if not d["ok"] and not d.get("show_name"):
                            alert = "  ⚠ " + "、".join(d["labels"])
                            break
                    for g in res.get("global_alerts", []):
                        alert = "  ⚠ " + g
                    if self.cfg.get("mode") == "rollcall":
                        total = len(self.att.roster)
                        present = len(self.att.present_list())
                        alert = "  已签到 %d/%d" % (present, total)
                    self.status_var.set(
                        "状态：监测中  |  人数：%d  |  速度：%.1f 帧/秒  |  %s%s" % (
                            res.get("faces", 0), res.get("fps", 0.0), mode_txt, alert))
                elif kind == "attend":
                    _, name = item
                    self._log("✔ 签到：%s" % name, "ok")
                    self._refresh_roster()
                elif kind == "enroll_done":
                    _, name, count = item
                    self._log("已录入 %s 的人脸（%d 张），识别模型已更新。" % (name, count), "info")
                    self._refresh_roster()
                elif kind == "snap":
                    _, crop_path, full_path, label, _ts, fid = item
                    path = crop_path or full_path
                    self._pending_snaps = attach_snap_to_row(
                        label, fid, path, self._open_rows, self._pending_snaps)
                elif kind == "status":
                    self._log(item[1], "info")
                elif kind == "error":
                    self._log("【错误】" + item[1], "warn")
                    self.stop(silent=True)
                    messagebox.showerror(APP_NAME, item[1])
        except queue.Empty:
            pass
        self.root.after(30, self._poll)

    def _show_frame(self, pil):
        from PIL import ImageTk
        lw = self.video_label.winfo_width()
        lh = self.video_label.winfo_height()
        if lw <= 20 or lh <= 20:
            return
        scale = min(lw / pil.width, lh / pil.height)
        if scale < 0.999:
            pil = pil.resize((max(1, int(pil.width * scale)),
                              max(1, int(pil.height * scale))), Image.LANCZOS)
        self._tk_img = ImageTk.PhotoImage(pil)
        self.video_label.configure(image=self._tk_img, text="")

    def _handle_events(self, events):
        for ev in events:
            t = datetime.datetime.fromtimestamp(ev["ts"]).strftime("%H:%M:%S")
            key = "%s|%s" % (ev.get("key"), ev.get("fid", 0))
            if ev["event"] == "start":
                self._log("%s  ⚠ 发现异常：%s" % (t, ev["label"]), "warn")
                self._csv_write(t, "开始", ev["label"], "")
                row = {"time": t, "label": ev["label"], "dur": "进行中",
                       "crop": None, "key": key}
                self.report_rows.append(row)
                self._open_rows[key] = row
                self.push_worker.send("发现异常：%s（%s，%s）" % (
                    ev["label"], t,
                    "考试模式" if self.cfg.get("mode", "exam") == "exam" else "上课模式"))
                if self.cfg.get("sound", True):
                    self._beep()
            else:
                self._log("%s  ✔ 恢复正常：%s（%s）" % (t, ev["label"], ev.get("detail", "")), "ok")
                self._csv_write(t, "结束", ev["label"], ev.get("detail", ""))
                row = self._open_rows.pop(key, None)
                if row is not None:
                    row["dur"] = ev.get("detail", "").replace("持续 ", "")

    def _beep(self):
        try:
            import winsound
            winsound.Beep(1000, 200)
            winsound.Beep(700, 250)
        except Exception:
            pass

    def _log(self, text, tag="info"):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        if int(self.log_text.index("end-1c").split(".")[0]) > 500:
            self.log_text.delete("1.0", "100.0")

    # ---------------- 记录文件 ----------------
    def _open_csv(self):
        log_dir = log_dir_path(self.cfg)
        try:
            os.makedirs(log_dir, exist_ok=True)
            name = datetime.datetime.now().strftime("记录_%Y%m%d_%H%M%S.csv")
            self.csv_path = os.path.join(log_dir, name)
            self.csv_file = open(self.csv_path, "a", encoding="utf-8-sig", newline="")
            self.csv_writer = csv.writer(self.csv_file)
            self.csv_writer.writerow(["时间", "事件", "行为", "说明"])
            self._log("本次记录将保存到：%s" % self.csv_path, "info")
        except Exception as exc:
            self._log("无法创建日志文件：%s" % exc, "warn")
            self.csv_file = None

    def _csv_write(self, t, ev, label, detail):
        if self.csv_writer is not None:
            try:
                self.csv_writer.writerow([t, ev, label, detail])
                self.csv_file.flush()
            except Exception:
                pass

    def export_csv(self):
        if self.csv_file is not None:
            try:
                self.csv_file.flush()
            except Exception:
                pass
        if getattr(self, "csv_path", None):
            self._log("已保存记录：%s" % self.csv_path, "info")
            self.open_log_dir()
        else:
            messagebox.showinfo(APP_NAME, "还没有记录。请先开始监测。")

    def open_log_dir(self):
        log_dir = log_dir_path(self.cfg)
        os.makedirs(log_dir, exist_ok=True)
        try:
            os.startfile(log_dir)
        except Exception:
            messagebox.showinfo(APP_NAME, "日志文件夹：\n%s" % log_dir)

    def open_snap_dir(self):
        snap_dir = snapshots_dir_path(self.cfg)
        try:
            os.makedirs(snap_dir, exist_ok=True)
            os.startfile(snap_dir)
        except Exception:
            messagebox.showinfo(APP_NAME, "截图文件夹：\n%s" % snap_dir)

    def _open_push_site(self):
        try:
            os.startfile("https://sct.ftqq.com/")
            self._log("已打开 https://sct.ftqq.com/ ：微信扫码登录后，把 SendKey 填到上方"
                      "“异常上报手机”输入框即可。", "info")
        except Exception:
            messagebox.showinfo(APP_NAME, "请用浏览器打开：https://sct.ftqq.com/")

    def _open_manual(self):
        path = os.path.join(BASE_DIR, "使用说明.md")
        if not os.path.exists(path):
            messagebox.showinfo(APP_NAME, "未找到使用说明文件：\n%s" % path)
            return
        try:
            os.startfile(path)
            self._log("已打开使用说明。", "info")
        except Exception:
            messagebox.showinfo(APP_NAME, "使用说明文件位置：\n%s" % path)

    # ---------------- 参数回调 ----------------
    def _on_mode(self):
        self.cfg["mode"] = self.mode_var.get()
        save_config(self.cfg)
        mode_txt = {"exam": "考试模式（严格）", "class": "上课模式",
                    "rollcall": "点名模式"}.get(self.cfg["mode"], self.cfg["mode"])
        if self.cfg["mode"] == "rollcall":
            self.roster_frame.pack(before=self.log_frame, fill="x", pady=(0, 6))
            self._refresh_roster()
            self._log("已切换为：%s。先添加名单、录入人脸，再点“开始监测”。" % mode_txt, "info")
        else:
            self.roster_frame.pack_forget()
            self._log("已切换为：%s" % mode_txt, "info")

    def _on_sens(self, _val=None):
        self.cfg["sensitivity"] = int(round(float(self.sens_var.get())))
        self.sens_label.config(text="检测灵敏度：%d" % self.cfg["sensitivity"])

    def _on_opts(self):
        self.cfg["sound"] = bool(self.sound_var.get())
        self.cfg["save_snapshots"] = bool(self.snap_var.get())
        save_config(self.cfg)

    # ---------------- 设置窗口 ----------------
    def open_settings(self):
        SettingsDialog(self.root, self.cfg, self.mode_var,
                       on_sens_change=self._sync_sens)

    def _sync_sens(self):
        s = int(self.cfg.get("sensitivity", 7))
        self.sens_var.set(s)
        self.sens_label.config(text="检测灵敏度：%d" % s)

    # ---------------- 点名（人脸签到） ----------------
    def _refresh_roster(self):
        if not hasattr(self, "roster_list"):
            return
        self.roster_list.delete(0, "end")
        present = dict(self.att.present_list())
        for name in self.att.roster:
            cnt = self.att.sample_count(name)
            mark = "✓" if name in present else ("·" if cnt > 0 else " ")
            self.roster_list.insert("end", "%s %s（样本%d）" % (mark, name, cnt))

    def _roster_add(self):
        name = self.roster_entry.get().strip()
        if not name:
            return
        if self.att.add_student(name):
            self._log("已添加学生：%s" % name, "info")
            self.roster_entry.delete(0, "end")
            self._refresh_roster()
        else:
            messagebox.showinfo(APP_NAME, "名字为空或已在名单中。")

    def _roster_del(self):
        sel = self.roster_list.curselection()
        if not sel:
            messagebox.showinfo(APP_NAME, "请先在名单里选中要删除的学生。")
            return
        text = self.roster_list.get(sel[0])
        name = text[2:].split("（")[0].strip()
        if messagebox.askyesno(APP_NAME, "确定删除 %s？其人脸样本也会一并删除。" % name):
            self.att.remove_student(name)
            self._refresh_roster()
            self._log("已删除学生：%s" % name, "info")

    def _roster_import(self):
        path = filedialog.askopenfilename(
            title="选择名单文件", filetypes=[("名单文件", "*.csv *.txt"), ("所有文件", "*.*")])
        if not path:
            return
        if self.att.import_roster_file(path):
            self._refresh_roster()
            self._log("已导入名单：%s" % path, "info")
        else:
            messagebox.showerror(APP_NAME, "导入失败，请检查文件格式（每行一个姓名）。")

    def _enroll(self):
        sel = self.roster_list.curselection()
        if not sel:
            messagebox.showinfo(APP_NAME, "请先在名单里选中要录入人脸的学生。")
            return
        name = self.roster_list.get(sel[0])[2:].split("（")[0].strip()
        if self.worker is None or not self.worker.is_alive():
            messagebox.showinfo(APP_NAME, "请先点击“开始监测”（摄像头需打开），再点“录入人脸”。")
            return
        if self.cfg.get("mode") != "rollcall":
            messagebox.showinfo(APP_NAME, "请在“点名模式”下录入人脸。")
            return
        self.att.start_enroll(name)
        self._log("开始录入 %s 的人脸：请该学生正对摄像头，自动抓取样本…" % name, "info")


# ---------------------------------------------------------------- 命令行：检测单张图片
def _imread_any(path):
    """OpenCV 的 imread 在 Windows 下读不了中文路径，这里用 np.fromfile 绕过。"""
    try:
        data = np.fromfile(path, dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _short_path(path):
    """尝试取得 Windows 8.3 短路径（供 VideoCapture 读取中文路径文件）。"""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        ok = ctypes.windll.kernel32.GetShortPathNameW(path, buf, 1024)
        if ok and buf.value:
            return buf.value
    except Exception:
        pass
    return path


def _open_video_any(path):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        sp = _short_path(path)
        if sp != path:
            cap = cv2.VideoCapture(sp)
    return cap


def run_image(path, out):
    from detector import BehaviorEngine
    cfg = load_config()
    frame = _imread_any(path)
    if frame is None:
        print("无法读取图片：%s（如果是视频请使用 --video 参数）" % path)
        sys.exit(1)
    engine = BehaviorEngine(cfg)
    res = engine.process(frame)
    pil = draw_frame(frame, res, cfg)
    out = out or (os.path.splitext(path)[0] + "_检测结果.jpg")
    pil.save(out, quality=92)
    print("已保存检测结果：%s" % out)
    print("检测到 %d 个人：" % res["faces"])
    for d in res["detections"]:
        print("  %d 号：%s" % (d["fid"], "正常" if d["ok"] else "、".join(d["labels"])))
    for g in res["global_alerts"]:
        print("  全局警告：%s" % g)
    engine.close()


# ---------------------------------------------------------------- 命令行：检测视频
def run_video(path, out):
    from detector import BehaviorEngine
    cfg = load_config()
    cap = _open_video_any(path)
    if not cap.isOpened():
        print("无法打开视频：%s" % path)
        sys.exit(1)
    fps = cap.get(cv2.CAP_PROP_FPS) or 15.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    out = out or (os.path.splitext(path)[0] + "_检测结果.mp4")
    writer = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    engine = BehaviorEngine(cfg)
    idx = 0
    log = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        res = engine.process(frame)
        pil = draw_frame(frame, res, cfg)
        writer.write(cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR))
        sec = idx / fps
        for ev in res["events"]:
            t = "%02d:%02d" % (int(sec // 60), int(sec % 60))
            if ev["event"] == "start":
                log.append("[%s] ⚠ 发现异常：%s" % (t, ev["label"]))
            else:
                log.append("[%s] ✔ 恢复正常：%s（%s）" % (t, ev["label"], ev.get("detail", "")))
        idx += 1
        if idx % 60 == 0:
            print("已处理 %d 帧（%.1f 秒）…" % (idx, idx / fps))
    cap.release()
    writer.release()
    engine.close()
    print("已完成，结果保存在：%s" % out)
    for line in log:
        print(line)
    if not log:
        print("（全程未发现异常）")


# ---------------------------------------------------------------- 自检（供打包后验证）
def run_selftest():
    """检查关键组件是否可用（打包 exe 后可用 --selftest 验证）。"""
    ok = True
    try:
        print("cv2:", cv2.__version__)
        rec = cv2.face.LBPHFaceRecognizer_create()
        print("cv2.face.LBPHFaceRecognizer: OK")
    except Exception as e:
        print("cv2.face: FAIL ->", e)
        ok = False
    try:
        att = Attendance(load_config())
        print("点名模块 Attendance: OK（名单 %d 人）" % len(att.roster))
    except Exception as e:
        print("点名模块 Attendance: FAIL ->", e)
        ok = False
    try:
        import docx
        print("python-docx: OK")
    except Exception as e:
        print("python-docx: FAIL ->", e)
        ok = False
    try:
        import mediapipe as mp
        print("mediapipe:", mp.__version__)
    except Exception as e:
        print("mediapipe: FAIL ->", e)
        ok = False
    try:
        from detector import BehaviorEngine, _pose_model_ready
        eng = BehaviorEngine(load_config())
        res = eng.process(np.zeros((360, 640, 3), dtype=np.uint8))
        eng.close()
        print("检测引擎 BehaviorEngine（模型加载+推理）: OK，faces=%d" % res["faces"])
        print("姿态模型（埋头/转身判定用）:", "OK" if _pose_model_ready() else "缺失(自动降级，不影响其他功能)")
    except Exception as e:
        print("检测引擎 BehaviorEngine: FAIL ->", e)
        ok = False
    print("SELFTEST %s" % ("PASS" if ok else "FAIL"))
    sys.exit(0 if ok else 1)


def main():
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--image", help="检测单张图片")
    parser.add_argument("--video", help="检测视频文件")
    parser.add_argument("--out", help="结果输出路径")
    parser.add_argument("--selftest", action="store_true", help="组件自检")
    args = parser.parse_args()
    if args.selftest:
        run_selftest()
        return
    if args.image:
        run_image(args.image, args.out)
        return
    if args.video:
        run_video(args.video, args.out)
        return
    root = tk.Tk()
    try:
        root.tk.call("tk", "scaling", 1.25)
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
