# -*- coding: utf-8 -*-
"""课堂状态智能监测系统 —— 主程序（支持多机位联合监控与简中/繁中/英文界面）。

用法:
  python main.py                             打开图形界面实时监测
  python main.py --image 照片.jpg            检测单张图片并保存结果
  python main.py --video 录像.mp4            检测视频并输出标注后的视频
  python main.py --selftest                  组件自检

画面说明：绿色框=正常，红色框=异常（框上方写明具体行为）。
"""

import argparse
import csv
import datetime
import json
import os
import queue
import re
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
from i18n import tr, LANGUAGES

from zoneinfo import ZoneInfo

APP_VERSION = "4.6.0"

# 主界面时钟的常用时区（一键切换）
TIMEZONE_ORDER = [
    "Asia/Shanghai", "Asia/Tokyo", "Asia/Seoul", "Asia/Singapore", "Asia/Dubai",
    "Europe/London", "Europe/Paris", "Europe/Berlin", "America/New_York",
    "America/Chicago", "America/Los_Angeles", "Australia/Sydney", "UTC",
]
ZONE_NAMES = {
    "zh_CN": {"Asia/Shanghai": "北京", "Asia/Tokyo": "东京", "Asia/Seoul": "首尔",
              "Asia/Singapore": "新加坡", "Asia/Dubai": "迪拜",
              "Europe/London": "伦敦", "Europe/Paris": "巴黎",
              "Europe/Berlin": "柏林", "America/New_York": "纽约",
              "America/Chicago": "芝加哥", "America/Los_Angeles": "洛杉矶",
              "Australia/Sydney": "悉尼", "UTC": "协调世界时"},
    "zh_TW": {"Asia/Shanghai": "北京", "Asia/Tokyo": "東京", "Asia/Seoul": "首爾",
              "Asia/Singapore": "新加坡", "Asia/Dubai": "杜拜",
              "Europe/London": "倫敦", "Europe/Paris": "巴黎",
              "Europe/Berlin": "柏林", "America/New_York": "紐約",
              "America/Chicago": "芝加哥", "America/Los_Angeles": "洛杉磯",
              "Australia/Sydney": "雪梨", "UTC": "世界協調時間"},
    "en": {"Asia/Shanghai": "Beijing", "Asia/Tokyo": "Tokyo", "Asia/Seoul": "Seoul",
           "Asia/Singapore": "Singapore", "Asia/Dubai": "Dubai",
           "Europe/London": "London", "Europe/Paris": "Paris",
           "Europe/Berlin": "Berlin", "America/New_York": "New York",
           "America/Chicago": "Chicago", "America/Los_Angeles": "Los Angeles",
           "Australia/Sydney": "Sydney", "UTC": "UTC"},
}
WEEKDAYS = {
    "zh_CN": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"],
    "zh_TW": ["週一", "週二", "週三", "週四", "週五", "週六", "週日"],
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
}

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
            lines = [tr(cfg, "enrolling", name, cnt, total)]
        elif det.get("show_name"):
            color = (46, 200, 74)
            lines = [tr(cfg, "checked_in", det["show_name"])]
        elif det["ok"]:
            color = (46, 200, 74)
            lines = [det.get("info") or tr(cfg, "normal")]
        else:
            color = (235, 45, 45)
            lines = det["labels"] or [tr(cfg, "normal")]
        draw.rectangle([x, y, x + bw, y + bh], outline=color, width=lw)
        font = get_font(max(12, int(bh * 0.09)))
        _draw_label(draw, x, y, lines, font, color, w)

    for g in res.get("global_alerts", []):
        color = (235, 45, 45)
        draw.rectangle([8, 8, w - 8, h - 8], outline=color, width=max(4, int(w * 0.006)))
        font = get_font(max(16, int(h * 0.05)))
        _draw_label(draw, w // 2, 12, [g], font, color, w)

    # 左上角显示模式与时间
    mode_txt = {"exam": tr(cfg, "mode_exam"), "class": tr(cfg, "mode_class"),
                "rollcall": tr(cfg, "mode_rollcall")}.get(cfg.get("mode", "exam"), "")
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


def compose_grid(frames, cfg):
    """把多个机位的画面拼成网格（多机位联合监控显示）。frames: {idx: pil}"""
    items = sorted(frames.items())
    n = len(items)
    cols = 2 if n > 1 else 1
    rows = (n + cols - 1) // cols
    cell_w, cell_h = 640, 360
    canvas = Image.new("RGB", (cell_w * cols, cell_h * rows), (16, 20, 24))
    draw = ImageDraw.Draw(canvas)
    font = get_font(18)
    for k, (idx, pil) in enumerate(items):
        r, c = k // cols, k % cols
        try:
            img = pil.resize((cell_w, cell_h), Image.LANCZOS)
        except Exception:
            img = Image.new("RGB", (cell_w, cell_h), (16, 20, 24))
        canvas.paste(img, (c * cell_w, r * cell_h))
        label = tr(cfg, "cam_label", idx + 1)
        draw.rectangle([c * cell_w, r * cell_h,
                        c * cell_w + len(label) * 13 + 16, r * cell_h + 30],
                       fill=(0, 0, 0))
        draw.text((c * cell_w + 6, r * cell_h + 6), label, font=font,
                  fill=(255, 255, 255))
    return canvas


# ---------------------------------------------------------------- 界面主题（多套配色，设置里可切换）
THEMES = {
    "dark": {
        "bg": "#0e1320", "panel": "#161d2c", "card": "#1d2740", "field": "#243049",
        "text": "#dde6f5", "muted": "#8a97ad", "accent": "#4f8ef7",
        "green": "#2ecc71", "red": "#ef5350", "amber": "#f6c344", "border": "#2b3850",
        "video_bg": "#070b13", "video_fg": "#6fa8ff",
        "console_bg": "#0a0f18", "console_text": "#c9d4e3",
        "list_bg": "#121a2a", "list_text": "#dde6f5",
        "log_ok": "#56d364", "log_warn": "#ff7b72", "log_info": "#8b949e",
        "ghost": "#22304a", "ghost_active": "#2b3d5e", "link": "#6fa8ff",
        "grad": ("#07142a", "#0a2f52", "#0d6b64"),
        "glows": [("#5eead4", 0.14, 0.15, 0.55), ("#38bdf8", 0.86, 0.12, 0.5),
                  ("#a78bfa", 0.74, 0.88, 0.55)],
        "clock_face": "#eaf6ff", "clock_text": "#17324a",
        "clock_border": "#9fd8d4", "hand_hour": "#16324a",
        "hand_min": "#0ea5a5", "hand_sec": "#f43f5e",
    },
    "ocean": {
        "bg": "#0b1622", "panel": "#10202f", "card": "#15304a", "field": "#1d3f60",
        "text": "#dcecf5", "muted": "#7fa3c0", "accent": "#2fb0e8",
        "green": "#2ecc71", "red": "#ef5350", "amber": "#f6c344", "border": "#24506e",
        "video_bg": "#060e17", "video_fg": "#63c7f2",
        "console_bg": "#081420", "console_text": "#bfe0f5",
        "list_bg": "#0f2334", "list_text": "#dcecf5",
        "log_ok": "#56d364", "log_warn": "#ff8a80", "log_info": "#7fa3c0",
        "ghost": "#1b3550", "ghost_active": "#24506e", "link": "#63c7f2",
        "grad": ("#04101f", "#072a52", "#0a5f78"),
        "glows": [("#2fb0e8", 0.2, 0.16, 0.55), ("#38bdf8", 0.84, 0.12, 0.5),
                  ("#7dd3fc", 0.7, 0.9, 0.5)],
        "clock_face": "#eef7ff", "clock_text": "#15335c",
        "clock_border": "#9ccfe8", "hand_hour": "#142e55",
        "hand_min": "#0284c7", "hand_sec": "#f43f5e",
    },
    "light": {
        "bg": "#eef1f6", "panel": "#ffffff", "card": "#ffffff", "field": "#ffffff",
        "text": "#1b2433", "muted": "#6a7486", "accent": "#2f6fe4",
        "green": "#1a9e4b", "red": "#d93a3a", "amber": "#a06b00", "border": "#d4dbe6",
        "video_bg": "#111827", "video_fg": "#7fb3ff",
        "console_bg": "#ffffff", "console_text": "#2c3a4d",
        "list_bg": "#ffffff", "list_text": "#1b2433",
        "log_ok": "#1a7f37", "log_warn": "#c62828", "log_info": "#6a7486",
        "ghost": "#e3e8f0", "ghost_active": "#d3dae6", "link": "#1f5fd6",
        "grad": ("#e8f0fb", "#dbe9fb", "#cde4f5"),
        "glows": [("#2f6fe4", 0.16, 0.15, 0.6), ("#14b8a6", 0.86, 0.1, 0.5),
                  ("#8b5cf6", 0.74, 0.9, 0.55)],
        "clock_face": "#ffffff", "clock_text": "#1b2433",
        "clock_border": "#b9c8dd", "hand_hour": "#1b2433",
        "hand_min": "#2f6fe4", "hand_sec": "#d93a3a",
    },
    "violet": {
        "bg": "#17121f", "panel": "#1e1729", "card": "#2a1f3d", "field": "#382a52",
        "text": "#eee6fa", "muted": "#a08cc0", "accent": "#a678f0",
        "green": "#2ecc71", "red": "#ef5350", "amber": "#f6c344", "border": "#463368",
        "video_bg": "#0d0914", "video_fg": "#c0a8ff",
        "console_bg": "#120d1c", "console_text": "#e4d8ff",
        "list_bg": "#221834", "list_text": "#eee6fa",
        "log_ok": "#56d364", "log_warn": "#ff8a80", "log_info": "#a08cc0",
        "ghost": "#35264e", "ghost_active": "#463368", "link": "#c0a8ff",
        "grad": ("#140e20", "#241640", "#33204f"),
        "glows": [("#a678f0", 0.18, 0.15, 0.55), ("#f0abfc", 0.84, 0.12, 0.5),
                  ("#7dd3fc", 0.72, 0.9, 0.5)],
        "clock_face": "#f3efff", "clock_text": "#4c1d95",
        "clock_border": "#c3aef0", "hand_hour": "#4c1d95",
        "hand_min": "#7c3aed", "hand_sec": "#f43f5e",
    },
    "forest": {
        "bg": "#101a14", "panel": "#16241b", "card": "#1d3026", "field": "#27402f",
        "text": "#e2f0e6", "muted": "#8fb59c", "accent": "#43b581",
        "green": "#2ecc71", "red": "#ef5350", "amber": "#f6c344", "border": "#2f4a38",
        "video_bg": "#080f0b", "video_fg": "#7fd6a5",
        "console_bg": "#0b1410", "console_text": "#cfe8d8",
        "list_bg": "#142019", "list_text": "#e2f0e6",
        "log_ok": "#56d364", "log_warn": "#ff8a80", "log_info": "#8fb59c",
        "ghost": "#21382a", "ghost_active": "#2f4a38", "link": "#7fd6a5",
        "grad": ("#08130d", "#10301f", "#24502c"),
        "glows": [("#43b581", 0.18, 0.15, 0.55), ("#a3e635", 0.84, 0.12, 0.5),
                  ("#fbbf24", 0.72, 0.9, 0.45)],
        "clock_face": "#effaf1", "clock_text": "#14532d",
        "clock_border": "#9fd0ab", "hand_hour": "#14532d",
        "hand_min": "#16a34a", "hand_sec": "#f43f5e",
    },
}
THEME = THEMES["dark"]
CURRENT_THEME = {"name": "dark", "palette": THEMES["dark"]}


def set_current_theme(name):
    palette = THEMES.get(name, THEMES["dark"])
    CURRENT_THEME["name"] = name
    CURRENT_THEME["palette"] = palette
    return palette


def apply_theme(root, palette=None):
    """应用配色主题（ttk 全局样式）。"""
    c = palette or CURRENT_THEME["palette"]
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure(".", background=c["bg"], foreground=c["text"],
                    font=("Microsoft YaHei UI", 9))
    style.configure("TFrame", background=c["bg"])
    style.configure("Panel.TFrame", background=c["panel"])
    style.configure("Card.TFrame", background=c["card"])
    style.configure("TLabel", background=c["bg"], foreground=c["text"])
    style.configure("Panel.TLabel", background=c["panel"], foreground=c["text"])
    style.configure("Card.TLabel", background=c["card"], foreground=c["text"])
    style.configure("Muted.TLabel", background=c["bg"], foreground=c["muted"])
    style.configure("PanelMuted.TLabel", background=c["panel"], foreground=c["muted"])
    style.configure("CardMuted.TLabel", background=c["card"], foreground=c["muted"])
    style.configure("Title.TLabel", background=c["bg"], foreground=c["accent"],
                    font=("Microsoft YaHei UI", 12, "bold"))
    style.configure("Head.TLabel", background=c["bg"], foreground=c["text"],
                    font=("Microsoft YaHei UI", 10, "bold"))
    style.configure("TLabelframe", background=c["bg"], bordercolor=c["border"],
                    borderwidth=1, relief="solid")
    style.configure("TLabelframe.Label", background=c["bg"], foreground=c["accent"],
                    font=("Microsoft YaHei UI", 10, "bold"))
    style.configure("Card.TLabelframe", background=c["card"], bordercolor=c["border"],
                    borderwidth=1, relief="solid")
    style.configure("Card.TLabelframe.Label", background=c["card"], foreground=c["accent"],
                    font=("Microsoft YaHei UI", 10, "bold"))
    style.configure("TButton", background=c["ghost"], foreground=c["text"],
                    bordercolor=c["border"], padding=(10, 6), relief="flat")
    style.map("TButton",
              background=[("active", c["ghost_active"]), ("disabled", c["card"])],
              foreground=[("disabled", c["muted"])])
    style.configure("Accent.TButton", background=c["accent"], foreground="#ffffff",
                    padding=(10, 6), relief="flat")
    style.map("Accent.TButton", background=[("active", c["accent"])])
    style.configure("TCheckbutton", background=c["bg"], foreground=c["text"])
    style.map("TCheckbutton",
              background=[("active", c["bg"])],
              indicatorcolor=[("selected", c["accent"]), ("!selected", c["field"])])
    style.configure("TRadiobutton", background=c["bg"], foreground=c["text"],
                    padding=4)
    style.map("TRadiobutton",
              background=[("active", c["bg"])],
              indicatorcolor=[("selected", c["accent"]), ("!selected", c["field"])])
    style.configure("TCombobox", fieldbackground=c["field"], background=c["field"],
                    foreground=c["text"], arrowcolor=c["text"], bordercolor=c["border"],
                    padding=4)
    style.map("TCombobox",
              fieldbackground=[("readonly", c["field"])],
              foreground=[("readonly", c["text"])],
              selectbackground=[("readonly", c["field"])],
              selectforeground=[("readonly", c["text"])])
    style.configure("TEntry", fieldbackground=c["field"], foreground=c["text"],
                    bordercolor=c["border"], insertcolor=c["text"], padding=4)
    style.configure("TSpinbox", fieldbackground=c["field"], foreground=c["text"],
                    bordercolor=c["border"], arrowcolor=c["text"], padding=4)
    style.configure("Horizontal.TScale", background=c["bg"], troughcolor=c["field"],
                    bordercolor=c["border"], lightcolor=c["accent"], darkcolor=c["accent"])
    style.configure("Panel.Horizontal.TScale", background=c["panel"],
                    troughcolor=c["field"], bordercolor=c["border"],
                    lightcolor=c["accent"], darkcolor=c["accent"])
    style.configure("Panel.TCheckbutton", background=c["panel"], foreground=c["text"])
    style.map("Panel.TCheckbutton",
              background=[("active", c["panel"])],
              indicatorcolor=[("selected", c["accent"]), ("!selected", c["field"])])
    style.configure("Panel.TRadiobutton", background=c["panel"], foreground=c["text"],
                    padding=4)
    style.map("Panel.TRadiobutton",
              background=[("active", c["panel"])],
              indicatorcolor=[("selected", c["accent"]), ("!selected", c["field"])])
    style.configure("TNotebook", background=c["bg"], bordercolor=c["border"], borderwidth=0)
    style.configure("TNotebook.Tab", background=c["card"], foreground=c["muted"],
                    padding=(14, 7))
    style.map("TNotebook.Tab",
              background=[("selected", c["accent"])],
              foreground=[("selected", "#ffffff")])
    style.configure("TSeparator", background=c["border"])
    return style


def make_button(parent, text, command, kind="ghost", **kw):
    """统一风格的扁平按钮（配色随当前主题，带悬停色）。"""
    c = CURRENT_THEME["palette"]
    colors = {
        "primary": (c["green"], "#ffffff", c["green"]),
        "danger": (c["red"], "#ffffff", c["red"]),
        "accent": (c["accent"], "#ffffff", c["accent"]),
        "ghost": (c["ghost"], c["text"], c["ghost_active"]),
        "link": (c["panel"], c["link"], c["card"]),
    }
    bg, fg, abg = colors.get(kind, colors["ghost"])
    b = tk.Button(parent, text=text, command=command,
                  bg=bg, fg=fg,
                  activebackground=abg, activeforeground=fg,
                  relief="flat", bd=0, cursor="hand2",
                  font=("Microsoft YaHei UI", 9, "bold"),
                  padx=10, pady=6, **kw)
    return b


# ---------------------------------------------------------------- 渐变辉光背景（网站风格）
def _hex_rgb(color):
    color = color.lstrip("#")
    if len(color) == 3:
        color = "".join(ch * 2 for ch in color)
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def _lerp(c1, c2, t):
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))


def _system_light():
    """读取 Windows 系统深浅色设置（AppsUseLightTheme）。"""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        winreg.CloseKey(key)
        return bool(val)
    except Exception:
        return False


def make_bg_image(w, h, palette, light=False):
    """生成渐变+辉光背景图（模拟网站视觉风格）。"""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    grad = palette.get("grad") or (
        (palette.get("bg", "#0e1320"), palette.get("bg", "#0e1320"),
         palette.get("bg", "#0e1320")))
    g = [_hex_rgb(c) for c in grad]
    img = Image.new("RGB", (max(w, 2), max(h, 2)))
    px = img.load()
    for y in range(img.height):
        ty = y / max(img.height - 1, 1)
        top = _lerp(g[0], g[1], ty)
        bot = _lerp(g[1], g[2], ty)
        for x in range(0, img.width, 2):
            tx = x / max(img.width - 1, 1)
            col = _lerp(top, bot, tx)
            px[x, y] = col
            if x + 1 < img.width:
                px[x + 1, y] = col
    if light:
        img = Image.eval(img, lambda v: int(255 - (255 - v) * 0.30))
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(glow)
    for spec in palette.get("glows", []):
        color, fx, fy, fr = spec
        rgb = _hex_rgb(color)
        cx, cy = img.width * fx, img.height * fy
        radius = min(img.width, img.height) * fr
        for i in range(9, 0, -1):
            alpha = int(36 * (1 - i / 10))
            rr = radius * i / 9
            d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr),
                      fill=rgb + (alpha,))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    from PIL import ImageTk
    return ImageTk.PhotoImage(img)


# ---------------------------------------------------------------- 异常截图与裁剪
def save_snapshots_and_crops(pil, res, cfg, out_q, cam_index=0):
    """保存异常瞬间的整幅截图，并把异常人物区域单独裁剪出来保存。"""
    snap_dir = snapshots_dir_path(cfg)
    crop_dir = os.path.join(snap_dir, "crops")
    try:
        os.makedirs(crop_dir, exist_ok=True)
    except Exception:
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    cam_tag = safe_name(res.get("cam_label") or "")
    for ev in res["events"]:
        if ev.get("event") != "start":
            continue
        label = ev["label"]
        name = "%s_%s_%s.jpg" % (cam_tag, stamp, safe_name(label)) if cam_tag else \
            "%s_%s.jpg" % (stamp, safe_name(label))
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
                    crop_path = os.path.join(crop_dir, "%s_%s_crop_%s.jpg" % (
                        cam_tag, stamp, safe_name(label)) if cam_tag else
                        "%s_crop_%s.jpg" % (stamp, safe_name(label)))
                    pil.crop(box).save(crop_path, quality=90)
                except Exception:
                    crop_path = None
        if out_q is not None:
            # 截图消息：裁剪图优先，没有裁剪图时用整幅截图（离座/靠拢等全局异常）
            out_q.put(("snap", cam_index, crop_path, full_path, label,
                       ev.get("ts"), fid))


# ---------------------------------------------------------------- 截图与异常记录的挂接
def attach_snap_to_row(cam_index, label, fid, path, open_rows, pending):
    """把截图路径挂到对应的"进行中"异常记录上；记录还没创建时先放进 pending 队列。"""
    if not path:
        return pending
    key = None
    suffix = "|%s" % fid
    for k, row in open_rows.items():
        if row["label"] == label and row["crop"] is None and \
                row.get("cam_index", 0) == cam_index and \
                (fid == 0 or k.endswith(suffix)):
            key = k
            break
    if key is None:
        for k, row in open_rows.items():
            if row["label"] == label and row["crop"] is None and \
                    row.get("cam_index", 0) == cam_index:
                key = k
                break
    if key is not None:
        open_rows[key]["crop"] = path
    else:
        pending.append((cam_index, label, fid, path))
        if len(pending) > 60:
            del pending[:len(pending) - 60]
    return pending


def flush_pending_snaps(open_rows, pending):
    """异常开始事件处理完后，把之前排队等待的截图挂到新创建的记录上。"""
    still = []
    for cam_index, label, fid, path in pending:
        key = None
        suffix = "|%s" % fid
        for k, row in open_rows.items():
            if row["label"] == label and row["crop"] is None and \
                    row.get("cam_index", 0) == cam_index and \
                    (fid == 0 or k.endswith(suffix)):
                key = k
                break
        if key is None:
            for k, row in open_rows.items():
                if row["label"] == label and row["crop"] is None and \
                        row.get("cam_index", 0) == cam_index:
                    key = k
                    break
        if key is not None:
            open_rows[key]["crop"] = path
        else:
            still.append((cam_index, label, fid, path))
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
    mode = {"exam": tr(cfg, "mode_exam"), "class": tr(cfg, "mode_class"),
            "rollcall": tr(cfg, "mode_rollcall")}.get(cfg.get("mode", "exam"), "")
    data = []
    for r in rows:
        dur = r.get("dur") or ""
        if dur == "进行中" or dur == "in progress":
            dur = tr(cfg, "rep_ongoing")
        data.append((r.get("time", ""), r.get("cam", ""), r.get("label", ""),
                     dur, r.get("crop")))
    try:
        import docx
        from docx.shared import Cm
        doc = docx.Document()
        doc.add_heading(tr(cfg, "rep_title"), 0)
        p = doc.add_paragraph()
        p.add_run(tr(cfg, "rep_mode", mode, len(data))).bold = True
        if data:
            p.add_run(tr(cfg, "rep_range", data[0][0], data[-1][0]))
        from collections import Counter
        cnt = Counter(d[2] for d in data)
        doc.add_heading(tr(cfg, "rep_stat"), level=1)
        for label, n in sorted(cnt.items(), key=lambda kv: -kv[1]):
            doc.add_paragraph("%s：%d" % (label, n), style="List Bullet")
        doc.add_heading(tr(cfg, "rep_detail"), level=1)
        table = doc.add_table(rows=1, cols=5)
        table.style = "Table Grid"
        hdr = table.rows[0].cells
        for i, t in enumerate([tr(cfg, "rep_col_time"), tr(cfg, "cam_label", 0).replace("1", ""),
                               tr(cfg, "rep_col_behavior"), tr(cfg, "rep_col_duration"),
                               tr(cfg, "rep_col_snap")]):
            hdr[i].paragraphs[0].add_run(t).bold = True
        for t, cam, label, dur, crop in data:
            cells = table.add_row().cells
            cells[0].text = t
            cells[1].text = cam
            cells[2].text = label
            cells[3].text = dur
            if crop and os.path.exists(crop):
                try:
                    cells[4].paragraphs[0].add_run().add_picture(crop, width=Cm(4.0))
                except Exception:
                    cells[4].text = tr(cfg, "rep_crop_fallback")
            else:
                cells[4].text = tr(cfg, "rep_no_crop")
        path = os.path.join(log_dir, "behavior_report_%s.docx" % stamp)
        doc.save(path)
        return path
    except Exception:
        # 回退：Markdown 报告
        path = os.path.join(log_dir, "behavior_report_%s.md" % stamp)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("# %s\n\n" % tr(cfg, "rep_title"))
                f.write("- %s\n- %s: %d\n\n" % (
                    tr(cfg, "rep_mode", mode, len(data)),
                    tr(cfg, "rep_col_duration"), len(data)))
                f.write("| %s | %s | %s | %s |\n| --- | --- | --- | --- |\n" % (
                    tr(cfg, "rep_col_time"), tr(cfg, "cam_label", 0).replace("1", ""),
                    tr(cfg, "rep_col_behavior"), tr(cfg, "rep_col_duration")))
                for t, cam, label, dur, _ in data:
                    f.write("| %s | %s | %s | %s |\n" % (t, cam, label, dur))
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
                self.out_q.put(("status", "", tr(self.cfg, "log_push_limit")))
                continue
            if now - self.last_send < 30:
                continue
            self.hour_count += 1
            self.last_send = now
            try:
                self._do_send(text)
                self.out_q.put(("status", "", tr(self.cfg, "log_push_sent")))
            except Exception as exc:
                self.out_q.put(("status", "", tr(self.cfg, "log_push_failed", exc)))

    def _do_send(self, text):
        push = self.cfg.get("push") or {}
        key = (push.get("key") or "").strip()
        if not key:
            raise RuntimeError(tr(self.cfg, "msg_no_record"))
        title = tr(self.cfg, "push_title")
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
    """单机位采集 + 检测线程（不接触 GUI，结果通过队列传出）。"""

    def __init__(self, source, cfg, out_q, stop_ev, att=None,
                 cam_index=0, cam_label=""):
        super().__init__(daemon=True)
        self.source = source
        self.cfg = cfg
        self.out_q = out_q
        self.stop_ev = stop_ev
        self.att = att
        self.cam_index = cam_index
        self.cam_label = cam_label

    def _open_cap(self):
        """打开摄像头/网络视频流。RTSP 走 TCP 传输更稳定，并调小缓冲降低延迟。"""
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
        is_file = isinstance(self.source, str) and os.path.exists(self.source)
        try:
            if is_file:
                cap = _open_video_any(self.source)
            else:
                cap = self._open_cap()
            if not cap.isOpened():
                self.out_q.put(("error", self.cam_label,
                                tr(self.cfg, "err_cam_open", self.source)))
                return
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            total_frames = 0
            video_fps = 0.0
            if is_file:
                total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                video_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
                self.out_q.put(("status", self.cam_label,
                                tr(self.cfg, "log_video_start", self.source)))
            else:
                self.out_q.put(("status", self.cam_label,
                                tr(self.cfg, "log_engine_loading")))
            engine = BehaviorEngine(self.cfg)
            skip = max(1, int(self.cfg.get("video_frame_skip", 1)))
            last = 0.0
            last_progress = 0.0
            fails = 0
            idx = 0
            while not self.stop_ev.is_set():
                ok, frame = cap.read()
                if not ok:
                    if is_file:
                        # 视频播放完毕 → 通知界面，自动生成报告
                        self.out_q.put(("video_done", self.cam_label, self.cam_index))
                        break
                    fails += 1
                    if fails > 3:
                        # 视频流中断（网络摄像头常见），自动重连
                        fails = 0
                        self.out_q.put(("status", self.cam_label,
                                        tr(self.cfg, "log_stream_lost")))
                        try:
                            cap.release()
                        except Exception:
                            pass
                        if self.stop_ev.wait(2):
                            break
                        cap = self._open_cap()
                        if not cap.isOpened():
                            self.out_q.put(("status", self.cam_label,
                                            tr(self.cfg, "log_stream_retry")))
                            if self.stop_ev.wait(3):
                                break
                            continue
                        self.out_q.put(("status", self.cam_label,
                                        tr(self.cfg, "log_stream_back")))
                        continue
                    continue
                fails = 0
                idx += 1
                if is_file:
                    # 录像离线分析：不限制帧率，按帧间隔跳帧，尽快分析完
                    if (idx - 1) % skip != 0:
                        continue
                    if time.time() - last_progress >= 5:
                        last_progress = time.time()
                        pct = int(idx * 100 / total_frames) if total_frames else 0
                        self.out_q.put(("status", self.cam_label,
                                        tr(self.cfg, "log_video_progress", idx, pct)))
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
                        ev["video_time"] = "%02d:%02d" % (sec // 60, sec % 60)
                if self.cfg.get("mode") == "rollcall":
                    self._rollcall(frame, res)
                pil = draw_frame(frame, res, self.cfg)
                if self.cfg.get("save_snapshots", True):
                    save_snapshots_and_crops(pil, res, self.cfg, self.out_q,
                                             self.cam_index)
                self.out_q.put(("frame", self.cam_index, pil, res))
        except Exception as exc:
            self.out_q.put(("error", self.cam_label, tr(self.cfg, "err_runtime", exc)))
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
                        self.out_q.put(("enroll_done", self.cam_label, got[0], got[1]))
                continue
            name, conf = self.att.predict(frame, det["bbox"], eyes)
            if name:
                if self.att.mark(name):
                    self.out_q.put(("attend", self.cam_label, name))
                det["show_name"] = name
            else:
                det["ok"] = False
                det["labels"] = [tr(self.cfg, "unknown_person")]


# ---------------------------------------------------------------- 设置窗口
PARAM_SPECS = [
    # (key, 名称键, 最小值, 最大值, 分辨率, 说明键)
    ("yaw_threshold", "p_yaw_threshold", 0.10, 0.50, 0.01, "t_yaw_threshold"),
    ("pitch_mild_gap", "p_pitch_mild_gap", 0.05, 0.25, 0.01, "t_pitch_mild_gap"),
    ("pitch_deep_gap", "p_pitch_deep_gap", 0.10, 0.40, 0.01, "t_pitch_deep_gap"),
    ("pitch_deep_abs", "p_pitch_deep_abs", 0.20, 0.50, 0.01, "t_pitch_deep_abs"),
    ("ear_threshold", "p_ear_threshold", 0.10, 0.30, 0.01, "t_ear_threshold"),
    ("mar_threshold", "p_mar_threshold", 0.30, 0.80, 0.01, "t_mar_threshold"),
    ("hand_touch_ratio", "p_hand_touch_ratio", 0.05, 0.40, 0.01, "t_hand_touch_ratio"),
    ("hand_move_std", "p_hand_move_std", 0.02, 0.15, 0.01, "t_hand_move_std"),
    ("multi_dist_ratio", "p_multi_dist_ratio", 1.0, 4.0, 0.1, "t_multi_dist_ratio"),
    ("lie_drop_ratio", "p_lie_drop_ratio", 0.8, 2.5, 0.05, "t_lie_drop_ratio"),
    ("droop_ratio", "p_droop_ratio", 0.20, 0.70, 0.05, "t_droop_ratio"),
    ("look_duration", "p_look_duration", 1.0, 10.0, 0.5, "t_look_duration"),
    ("deep_down_duration", "p_deep_down_duration", 1.0, 10.0, 0.5, "t_deep_down_duration"),
    ("sleep_duration", "p_sleep_duration", 2.0, 15.0, 0.5, "t_sleep_duration"),
    ("hand_face_duration", "p_hand_face_duration", 1.0, 10.0, 0.5, "t_hand_face_duration"),
    ("multi_duration", "p_multi_duration", 0.5, 5.0, 0.5, "t_multi_duration"),
    ("lie_duration", "p_lie_duration", 1.0, 10.0, 0.5, "t_lie_duration"),
    ("eat_duration", "p_eat_duration", 1.0, 10.0, 0.5, "t_eat_duration"),
    ("face_hidden_duration", "p_face_hidden_duration", 1.0, 10.0, 0.5, "t_face_hidden_duration"),
    ("leave_duration", "p_leave_duration", 3.0, 30.0, 1.0, "t_leave_duration"),
    ("cooldown", "p_cooldown", 0.0, 60.0, 1.0, "t_cooldown"),
]

DEFAULT_PARAM_VALUES = {
    "yaw_threshold": 0.22, "pitch_mild_gap": 0.10, "pitch_deep_gap": 0.20,
    "pitch_deep_abs": 0.30, "ear_threshold": 0.20, "mar_threshold": 0.50,
    "hand_touch_ratio": 0.15, "hand_move_std": 0.04, "multi_dist_ratio": 2.2,
    "lie_drop_ratio": 1.3, "droop_ratio": 0.35, "look_duration": 2.0,
    "deep_down_duration": 2.5, "sleep_duration": 4.0, "hand_face_duration": 2.0,
    "multi_duration": 1.5, "lie_duration": 2.5, "face_hidden_duration": 3.0,
    "eat_duration": 2.5,
    "leave_duration": 6.0, "cooldown": 10.0,
}


class SettingsDialog:
    """参数调节 + 截图存储设置窗口，改动即时生效。"""

    def __init__(self, parent, cfg, mode_var, on_change=None):
        self.cfg = cfg
        self.mode_var = mode_var
        self.on_change = on_change
        self.vars = {}
        self.disp = {}
        self._regs = []
        self.win = tk.Toplevel(parent)
        self.win.title(tr(cfg, "set_title"))
        self.palette = CURRENT_THEME["palette"]
        apply_theme(self.win, self.palette)
        self.win.configure(bg=self.palette["bg"])
        # 尺寸自适应屏幕（小屏笔记本上按钮也能点到）
        try:
            sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
            w = min(700, sw - 80)
            h = min(600, sh - 130)
            self.win.geometry("%dx%d+%d+%d" % (max(w, 620), max(h, 480),
                                              (sw - w) // 2, max((sh - h) // 2 - 20, 0)))
        except Exception:
            self.win.geometry("680x560")
        self.win.minsize(600, 460)
        self.win.resizable(True, True)
        self.win.transient(parent)
        self.win.protocol("WM_DELETE_WINDOW", self._close)
        self.win.bind("<Escape>", lambda _e: self._close())
        try:
            self.win.grab_set()
        except Exception:
            pass
        self.nb = ttk.Notebook(self.win)
        self.nb.pack(fill="both", expand=True, padx=8, pady=8)
        self._build_params_tab(tr(cfg, "set_tab_amp"), PARAM_SPECS[:11])
        self._build_params_tab(tr(cfg, "set_tab_dur"), PARAM_SPECS[11:])
        self._build_storage_tab(tr(cfg, "set_tab_storage"))
        btns = ttk.Frame(self.win)
        btns.pack(fill="x", padx=8, pady=(0, 4))
        self.btn_reset = make_button(btns, tr(cfg, "set_btn_reset"), self._reset,
                                     kind="ghost")
        self.btn_reset.pack(side="left")
        self.btn_close = make_button(btns, tr(cfg, "set_btn_close"), self._close,
                                     kind="accent")
        self.btn_close.pack(side="right")
        self.tip_label = ttk.Label(self.win, style="Muted.TLabel", wraplength=660,
                                   justify="left", text=tr(cfg, "set_tip"))
        self.tip_label.pack(fill="x", padx=8, pady=(0, 8))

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

    def _build_params_tab(self, title, specs):
        tab = ttk.Frame(self.nb)
        self.nb.add(tab, text=title)
        for key, name_key, lo, hi, _res, tip_key in specs:
            row = ttk.Frame(tab)
            row.pack(fill="x", padx=8, pady=3)
            var = tk.DoubleVar(value=round(self._eff(key), 2))
            self.vars[key] = var
            lbl = ttk.Label(row, text=tr(self.cfg, name_key), width=18)
            lbl.pack(side="left")
            ttk.Scale(row, from_=lo, to=hi, variable=var,
                      command=lambda v, k=key: self._on_slide(k, v)).pack(
                side="left", fill="x", expand=True, padx=6)
            d = ttk.Label(row, text=str(var.get()), width=5)
            d.pack(side="left")
            self.disp[key] = d
            ttk.Label(row, text=tr(self.cfg, tip_key), style="Muted.TLabel",
                      font=("Microsoft YaHei UI", 8)).pack(side="right")

    def _build_storage_tab(self, title):
        tab = ttk.Frame(self.nb)
        self.nb.add(tab, text=title)
        # 语言 + 界面风格
        row0 = ttk.Frame(tab)
        row0.pack(fill="x", padx=8, pady=6)
        ttk.Label(row0, text=tr(self.cfg, "set_lang"), width=14).pack(side="left")
        self.lang_var = tk.StringVar(value=self.cfg.get("language", "zh_CN"))
        ttk.Combobox(row0, textvariable=self.lang_var, state="readonly",
                     values=list(LANGUAGES.keys()),
                     width=16).pack(side="left", padx=6)
        ttk.Label(row0, text=" / ".join("%s=%s" % (k, v) for k, v in LANGUAGES.items()),
                  style="Muted.TLabel").pack(side="left")

        rowT = ttk.Frame(tab)
        rowT.pack(fill="x", padx=8, pady=6)
        ttk.Label(rowT, text=tr(self.cfg, "set_theme"), width=14).pack(side="left")
        self.theme_var = tk.StringVar(value=self.cfg.get("theme", "dark"))
        ttk.Combobox(rowT, textvariable=self.theme_var, state="readonly",
                     values=list(THEMES.keys()),
                     width=16).pack(side="left", padx=6)
        names = " / ".join("%s=%s" % (k, tr(self.cfg, "theme_" + k))
                           for k in THEMES.keys())
        ttk.Label(rowT, text=names, style="Muted.TLabel", wraplength=430,
                  justify="left").pack(side="left", fill="x")
        make_button(tab, tr(self.cfg, "set_btn_apply"), self._apply_all,
                    kind="accent").pack(anchor="e", padx=8, pady=6)
        # 灵敏度
        row = ttk.Frame(tab)
        row.pack(fill="x", padx=8, pady=6)
        ttk.Label(row, text=tr(self.cfg, "set_sens"), width=14).pack(side="left")
        self.sens_var = tk.IntVar(value=int(self.cfg.get("sensitivity", 7)))
        ttk.Scale(row, from_=1, to=10, variable=self.sens_var,
                  command=self._on_sens).pack(side="left", fill="x", expand=True, padx=6)
        self.sens_disp = ttk.Label(row, text=str(self.sens_var.get()), width=3)
        self.sens_disp.pack(side="left")
        ttk.Label(tab, style="Muted.TLabel", text=tr(self.cfg, "set_sens_tip")).pack(
            anchor="w", padx=8)
        # 处理分辨率
        row2 = ttk.Frame(tab)
        row2.pack(fill="x", padx=8, pady=8)
        ttk.Label(row2, text=tr(self.cfg, "set_dw"), width=14).pack(side="left")
        self.dw_var = tk.IntVar(value=int(self.cfg.get("detect_width", 1280)))
        ttk.Spinbox(row2, from_=480, to=1920, increment=160, textvariable=self.dw_var,
                    width=8, command=self._on_dw).pack(side="left", padx=6)
        ttk.Label(tab, style="Muted.TLabel", text=tr(self.cfg, "set_dw_tip")).pack(
            anchor="w", padx=8)
        # 最多同时分析人数
        row2b = ttk.Frame(tab)
        row2b.pack(fill="x", padx=8, pady=8)
        ttk.Label(row2b, text=tr(self.cfg, "set_mf"), width=14).pack(side="left")
        self.mf_var = tk.IntVar(value=int(self.cfg.get("max_faces", 20)))
        ttk.Spinbox(row2b, from_=1, to=60, increment=1, textvariable=self.mf_var,
                    width=8, command=self._on_mf).pack(side="left", padx=6)
        ttk.Label(tab, style="Muted.TLabel", wraplength=600, justify="left",
                  text=tr(self.cfg, "set_mf_tip")).pack(anchor="w", padx=8)
        # 分批分析大小
        row2c = ttk.Frame(tab)
        row2c.pack(fill="x", padx=8, pady=8)
        ttk.Label(row2c, text=tr(self.cfg, "set_bs"), width=14).pack(side="left")
        self.bs_var = tk.IntVar(value=int(self.cfg.get("batch_size", 12)))
        ttk.Spinbox(row2c, from_=1, to=54, increment=1, textvariable=self.bs_var,
                    width=8, command=self._on_bs).pack(side="left", padx=6)
        ttk.Label(tab, style="Muted.TLabel", wraplength=600, justify="left",
                  text=tr(self.cfg, "set_bs_tip")).pack(anchor="w", padx=8)
        # 录像分析帧间隔
        row2d = ttk.Frame(tab)
        row2d.pack(fill="x", padx=8, pady=8)
        ttk.Label(row2d, text=tr(self.cfg, "set_vskip"), width=14).pack(side="left")
        self.vs_var = tk.IntVar(value=int(self.cfg.get("video_frame_skip", 1)))
        ttk.Spinbox(row2d, from_=1, to=10, increment=1, textvariable=self.vs_var,
                    width=8, command=self._on_vs).pack(side="left", padx=6)
        ttk.Label(tab, style="Muted.TLabel", wraplength=600, justify="left",
                  text=tr(self.cfg, "set_vskip_tip")).pack(anchor="w", padx=8)
        # 吃东西识别（实验功能，默认关闭）
        self.eat_var = tk.BooleanVar(value=bool(self.cfg.get("eat_detection", False)))
        chk = ttk.Checkbutton(tab, text=tr(self.cfg, "set_eat"),
                              variable=self.eat_var, command=self._on_eat)
        chk.pack(anchor="w", padx=8, pady=(6, 0))
        ttk.Label(tab, style="Muted.TLabel", wraplength=600, justify="left",
                  text=tr(self.cfg, "set_eat_tip")).pack(anchor="w", padx=8)
        # 沉浸模式（监测时自动隐藏右侧面板）
        self.immersive_var = tk.BooleanVar(
            value=bool(self.cfg.get("immersive_panel", True)))
        chk = ttk.Checkbutton(tab, text=tr(self.cfg, "set_immersive"),
                              variable=self.immersive_var,
                              command=self._on_immersive)
        chk.pack(anchor="w", padx=8, pady=(6, 0))
        ttk.Label(tab, style="Muted.TLabel", wraplength=600, justify="left",
                  text=tr(self.cfg, "set_immersive_tip")).pack(anchor="w", padx=8)
        # 截图文件夹
        row3 = ttk.Frame(tab)
        row3.pack(fill="x", padx=8, pady=10)
        ttk.Label(row3, text=tr(self.cfg, "set_log"), width=14).pack(side="left")
        self.log_var = tk.StringVar(value=self.cfg.get("log_dir") or "logs")
        ttk.Entry(row3, textvariable=self.log_var, width=26).pack(side="left", padx=6)
        make_button(row3, tr(self.cfg, "set_btn_browse"), self._browse_log,
                    kind="ghost").pack(side="left")
        make_button(row3, tr(self.cfg, "set_btn_open_snap"), self._open_snaps,
                    kind="ghost").pack(side="left", padx=(6, 0))
        ttk.Label(tab, style="Muted.TLabel", wraplength=600, justify="left",
                  text=tr(self.cfg, "set_log_tip")).pack(anchor="w", padx=8, pady=(0, 6))

    def _apply_all(self):
        self.cfg["language"] = self.lang_var.get()
        self.cfg["theme"] = self.theme_var.get()
        save_config(self.cfg)
        if self.on_change:
            self.on_change()

    def _close(self):
        try:
            self.win.destroy()
        except Exception:
            pass

    def _on_sens(self, val):
        s = int(round(float(val)))
        self.cfg["sensitivity"] = s
        self.sens_disp.config(text=str(s))
        save_config(self.cfg)
        if self.on_change:
            self.on_change()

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

    def _on_vs(self):
        try:
            self.cfg["video_frame_skip"] = int(self.vs_var.get())
            save_config(self.cfg)
        except Exception:
            pass

    def _on_eat(self):
        self.cfg["eat_detection"] = bool(self.eat_var.get())
        save_config(self.cfg)

    def _on_immersive(self):
        self.cfg["immersive_panel"] = bool(self.immersive_var.get())
        save_config(self.cfg)

    def _browse_log(self):
        path = filedialog.askdirectory(title=tr(self.cfg, "set_log"))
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
            messagebox.showinfo(tr(self.cfg, "app_title"), "Snapshot folder:\n%s" % snap_dir)

    def _reset(self):
        mode = self.mode_var.get()
        self.cfg.setdefault("modes", {})[mode] = {}
        self.cfg["sensitivity"] = 7
        self.cfg["detect_width"] = 1280
        self.cfg["max_faces"] = 20
        self.cfg["batch_size"] = 12
        self.cfg["video_frame_skip"] = 1
        self.cfg["eat_detection"] = False
        self.cfg["immersive_panel"] = True
        self.cfg["display_tz"] = "auto"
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
        self.vs_var.set(1)
        self.eat_var.set(False)
        self.immersive_var.set(True)
        self.log_var.set("logs")
        if self.on_change:
            self.on_change()


# ---------------------------------------------------------------- 图形界面
class App:
    def __init__(self, root):
        self.root = root
        root.geometry("1280x800")
        root.minsize(1024, 640)
        self.cfg = load_config() or {
            "mode": "exam", "camera": 0, "cameras": ["0"],
            "detect_width": 1280, "hand_width": 640,
            "max_faces": 20, "batch_size": 12,
            "sensitivity": 7, "sound": True, "save_snapshots": True,
            "log_dir": "logs", "language": "zh_CN"}
        self._light = _system_light()
        self.palette = set_current_theme(self.cfg.get("theme", "dark"))
        apply_theme(root, self.palette)
        root.configure(bg=self.palette["bg"])
        self.q = queue.Queue()
        self.stop_ev = threading.Event()
        self.workers = []
        self._frames = {}                # cam_index -> pil（最新画面）
        self._res = {}                   # cam_index -> res（最新结果）
        self.csv_file = None
        self.csv_writer = None
        self.csv_path = None
        self._tk_img = None
        self.report_rows = []
        self._open_rows = {}
        self._pending_snaps = []
        self.att = Attendance(self.cfg)
        self.active_mode = None
        self.push_worker = PushWorker(self.cfg, self.q)
        self.push_worker.start()
        self._regs = []                  # (widget, text_key) 注册表（语言切换用）
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Escape>", lambda e: self.on_close())
        self.root.after(30, self._poll)
        self._log(tr(self.cfg, "log_welcome", tr(self.cfg, "app_title")), "info")
        self._log(tr(self.cfg, "log_hint_start"), "info")
        # 时钟 / 沉浸模式 / 首次免费声明
        self._alive = True
        self._last_activity = time.time()
        self.root.bind("<Motion>", self._on_activity)
        self._clock_tick()
        self._check_idle()
        if not self.cfg.get("free_notice_ack"):
            self.root.after(600, self._show_free_notice)

    # ---------------- 翻译助手 ----------------
    def _T(self, key, *args):
        return tr(self.cfg, key, *args)

    def _reg(self, widget, key):
        """注册需要随语言刷新的文字控件。"""
        self._regs.append((widget, key))

    # ---------------- 界面 ----------------
    def _build_ui(self):
        self.root.title("%s v%s" % (self._T("app_title"), APP_VERSION))
        self.status_var = tk.StringVar(value=self._T("status_idle"))
        self._status_state = None
        self._panel_hidden = False
        self.clock_mode = bool(self.cfg.get("clock_mode", False))
        self._bg_photo = None

        # 全屏画布：渐变辉光背景 + 圆角卡片（网站风格）
        self.bg_canvas = tk.Canvas(self.root, highlightthickness=0, bd=0)
        self.bg_canvas.pack(fill="both", expand=True)
        self.bg_canvas.bind("<Configure>", self._on_resize)
        self._bg_img_id = None

        # 视频卡（圆角卡片，画面四角同步磨圆）
        self.video_frame = tk.Frame(self.bg_canvas, bg=self.palette["card"])
        self.video_label = tk.Label(self.video_frame, bg=self.palette["video_bg"],
                                    fg=self.palette["video_fg"],
                                    font=("Microsoft YaHei UI", 13))
        self.video_label.pack(fill="both", expand=True, padx=0, pady=0)
        self.video_label.configure(text=self._T("video_placeholder"))

        # 右侧控制卡（圆角卡片，面板样式沿用 Panel.* 主题，内容可滚动）
        self.right = tk.Frame(self.bg_canvas, bg=self.palette["panel"])
        self.right_canvas = tk.Canvas(self.right, bg=self.palette["panel"],
                                      highlightthickness=0, bd=0)
        self.right_sb = ttk.Scrollbar(self.right, orient="vertical",
                                      command=self.right_canvas.yview)
        self.right_inner = tk.Frame(self.right_canvas, bg=self.palette["panel"])
        self._right_inner_id = self.right_canvas.create_window(
            (0, 0), window=self.right_inner, anchor="nw")
        self.right_canvas.configure(yscrollcommand=self.right_sb.set)
        self.right_canvas.pack(side="left", fill="both", expand=True)

        def _update_scrollbar():
            """紧凑布局下正常窗口无需滚动；仅内容超高时显示滚动条。"""
            try:
                bbox = self.right_canvas.bbox("all")
                need = bool(bbox and bbox[3] > self.right_canvas.winfo_height() + 8)
                managed = self.right_sb.winfo_manager() == "pack"
                if need and not managed:
                    self.right_sb.pack(side="right", fill="y")
                elif not need and managed:
                    self.right_sb.pack_forget()
                    self.right_canvas.yview_moveto(0)
            except Exception:
                pass

        self.right_inner.bind("<Configure>", lambda _e: (
            self.right_canvas.configure(scrollregion=self.right_canvas.bbox("all")),
            _update_scrollbar()))
        self.right_canvas.bind("<Configure>", lambda e: (
            self.right_canvas.itemconfigure(self._right_inner_id, width=e.width),
            _update_scrollbar()))

        def _wheel(e):
            if e.widget.winfo_class() in ("Text", "Listbox"):
                return
            self.right_canvas.yview_scroll(-1 * (e.delta // 120), "units")

        self.right_canvas.bind("<Enter>", lambda _e: self.right_canvas.bind_all(
            "<MouseWheel>", _wheel))
        self.right_canvas.bind("<Leave>", lambda _e: self.right_canvas.unbind_all(
            "<MouseWheel>"))
        self._build_right()

        # 状态条（圆角药丸，颜色随状态变化）
        self.status_lbl = tk.Label(self.bg_canvas, textvariable=self.status_var,
                                   anchor="w", padx=16, pady=7,
                                   bg=self.palette["panel"],
                                   fg=self.palette["muted"],
                                   font=("Microsoft YaHei UI", 9, "bold"))

        # 纯时钟模式卡片（网站布局：星期 → 日期 → 大数字时间 → 小模拟钟 → 时区）
        self.clock_frame = tk.Frame(self.bg_canvas, bg=self.palette["card"])
        col = tk.Frame(self.clock_frame, bg=self.palette["card"])
        col.place(relx=0.5, rely=0.5, anchor="center")
        self._clock_col = col
        self.clock_week_lbl = tk.Label(col, text="",
                                       font=("Microsoft YaHei UI", 15, "bold"),
                                       bg=self.palette["card"],
                                       fg=self.palette["accent"])
        self.clock_week_lbl.pack()
        self.clock_date_lbl = tk.Label(col, text="",
                                       font=("Microsoft YaHei UI", 13),
                                       bg=self.palette["card"],
                                       fg=self.palette["text"])
        self.clock_date_lbl.pack(pady=(2, 6))
        time_row = tk.Frame(col, bg=self.palette["card"])
        time_row.pack()
        self.clock_dig_lbl = tk.Label(time_row, text="--:--",
                                      font=("Consolas", 72, "bold"),
                                      bg=self.palette["card"],
                                      fg=self.palette["accent"])
        self.clock_dig_lbl.pack(side="left")
        self.clock_sec_lbl = tk.Label(time_row, text="--",
                                      font=("Consolas", 30, "bold"),
                                      bg=self.palette["card"],
                                      fg=self.palette["muted"])
        self.clock_sec_lbl.pack(side="left", anchor="s", pady=(0, 12))
        self.clock_canvas = tk.Canvas(col, width=200, height=200,
                                      bg=self.palette["card"],
                                      highlightthickness=0, bd=0)
        self.clock_canvas.pack(pady=(8, 4))
        self.clock_meta_lbl = tk.Label(col, text="",
                                       font=("Microsoft YaHei UI", 11),
                                       bg=self.palette["card"],
                                       fg=self.palette["muted"])
        self.clock_meta_lbl.pack()
        self.btn_clock_exit = make_button(col, self._T("btn_clock_exit"),
                                          self._toggle_clock_mode, kind="ghost")
        self.btn_clock_exit.pack(pady=(12, 0))
        self._reg(self.btn_clock_exit, "btn_clock_exit")

        # 画布卡片注册表（只创建一次，缩放只改坐标，避免 UI 错乱）
        self._cards = {}
        self._build_card_group("video", self.palette["card"],
                               self.palette["border"], glass=True)
        self._build_card_group("right", self.palette["panel"],
                               self.palette["border"], glass=True)
        self._build_card_group("status", self.palette["panel"],
                               self.palette["border"], glass=True)
        self._build_card_group("clock", self.palette["card"],
                               self.palette["border"], glass=True)
        self._layout()

    # ---------------- 布局与背景（网站风格渐变+辉光） ----------------
    def _on_resize(self, _ev=None):
        if getattr(self, "_resize_job", None):
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(220, self._do_resize)

    def _do_resize(self):
        try:
            self._regenerate_bg()
            self._layout()
            if self.clock_mode:
                self._draw_clock_face()
        except Exception:
            pass

    def _regenerate_bg(self):
        c = self.bg_canvas
        w, h = max(c.winfo_width(), 320), max(c.winfo_height(), 240)
        photo = make_bg_image(w, h, self.palette, self._light)
        if self._bg_img_id is None:
            self._bg_img_id = c.create_image(0, 0, anchor="nw", image=photo)
        else:
            c.itemconfigure(self._bg_img_id, image=photo)
        self._bg_photo = photo

    # ---- 真 1/4 圆角卡片（只创建一次，缩放只改坐标）+ 液态玻璃高光 ----
    @staticmethod
    def _corner_boxes(x, y, w, h, r):
        """四角扇形框与起始角：左上90 / 右上0 / 右下270 / 左下180。"""
        return ((x, y, 90), (x + w - 2 * r, y, 0),
                (x + w - 2 * r, y + h - 2 * r, 270),
                (x, y + h - 2 * r, 180))

    def _build_card_group(self, key, fill, outline, glass=True):
        c = self.bg_canvas
        g = {"rects": [], "arcs": [], "sheen": [], "olines": [], "oarcs": [],
             "win": None, "fill": [], "outline": []}
        for _ in range(2):
            i = c.create_rectangle(0, 0, 10, 10, width=0, fill=fill, outline="")
            g["rects"].append(i)
            g["fill"].append(i)
        for _ in range(4):
            i = c.create_arc(0, 0, 10, 10, start=0, extent=90, style="pieslice",
                             width=0, fill=fill, outline="")
            g["arcs"].append(i)
            g["fill"].append(i)
        if glass:
            for _ in range(2):
                i = c.create_rectangle(0, 0, 10, 10, width=0, fill="#ffffff",
                                       outline="", stipple="gray50")
                g["sheen"].append(i)
            for _ in range(2):
                i = c.create_arc(0, 0, 10, 10, start=0, extent=90,
                                 style="pieslice", width=0, fill="#ffffff",
                                 outline="", stipple="gray50")
                g["sheen"].append(i)
        for _ in range(4):
            i = c.create_line(0, 0, 10, 10, fill=outline)
            g["olines"].append(i)
            g["outline"].append(i)
        for _ in range(4):
            i = c.create_arc(0, 0, 10, 10, start=0, extent=90, style="arc",
                             outline=outline)
            g["oarcs"].append(i)
            g["outline"].append(i)
        self._cards[key] = g
        return g

    def _update_card(self, key, frame, x, y, w, h, r):
        g = self._cards.get(key)
        if not g:
            return
        c = self.bg_canvas
        r = max(4, min(r, w / 2, h / 2))
        # 填充：两块矩形 + 四角 1/4 圆
        c.coords(g["rects"][0], x + r, y, x + w - r, y + h)
        c.coords(g["rects"][1], x, y + r, x + w, y + h - r)
        for idx, (sx, sy, start) in enumerate(self._corner_boxes(x, y, w, h, r)):
            c.coords(g["arcs"][idx], sx, sy, sx + 2 * r, sy + 2 * r)
            c.itemconfigure(g["arcs"][idx], start=start)
        # 玻璃高光：顶部横带（左上/右上小圆角）+ 左上光斑
        if g["sheen"]:
            sr = max(3, r - 8)
            c.coords(g["sheen"][0], x + 4 + sr, y + 4, x + w - 4 - sr, y + 4 + r)
            c.coords(g["sheen"][1], x + 4, y + 4 + sr, x + 4 + r * 2.2, y + 4 + r)
            c.coords(g["sheen"][2], x + 4, y + 4, x + 4 + 2 * sr, y + 4 + 2 * sr)
            c.itemconfigure(g["sheen"][2], start=90)
            c.coords(g["sheen"][3], x + w - 4 - 2 * sr, y + 4, x + w - 4, y + 4 + 2 * sr)
            c.itemconfigure(g["sheen"][3], start=0)
        # 描边：4 条直线 + 4 段圆弧
        c.coords(g["olines"][0], x + r, y, x + w - r, y)
        c.coords(g["olines"][1], x + r, y + h, x + w - r, y + h)
        c.coords(g["olines"][2], x, y + r, x, y + h - r)
        c.coords(g["olines"][3], x + w, y + r, x + w, y + h - r)
        for idx, (sx, sy, start) in enumerate(self._corner_boxes(x, y, w, h, r)):
            c.coords(g["oarcs"][idx], sx, sy, sx + 2 * r, sy + 2 * r)
            c.itemconfigure(g["oarcs"][idx], start=start)
        # 内嵌窗口
        inset = r
        ww, wh = max(20, w - 2 * inset), max(20, h - 2 * inset)
        if g["win"] is None:
            g["win"] = c.create_window(x + inset, y + inset, anchor="nw",
                                       window=frame, width=ww, height=wh)
        else:
            c.coords(g["win"], x + inset, y + inset)
            c.itemconfigure(g["win"], width=ww, height=wh)
        c.tag_raise(g["win"])

    def _recolor_card(self, key, fill=None, outline=None):
        g = self._cards.get(key)
        if not g:
            return
        if fill is not None:
            for i in g["fill"]:
                self.bg_canvas.itemconfigure(i, fill=fill)
        if outline is not None:
            for i in g["outline"]:
                self.bg_canvas.itemconfigure(i, fill=outline, outline=outline)

    def _layout(self):
        c = self.bg_canvas
        if not c.winfo_exists() or not self._cards:
            return
        W, H = c.winfo_width(), c.winfo_height()
        if W < 200 or H < 200:
            return   # 最小化/极小窗口时跳过，恢复后自动重排
        m, gap = 16, 16
        sh = 42
        r_card = 30
        pal = self.palette
        hide_right = getattr(self, "_panel_hidden", False)
        rw = 0 if hide_right else min(400, max(320, int(W * 0.30)))
        if rw and W - 2 * m - gap - rw < 220:
            rw = max(0, W - 2 * m - gap - 220)   # 防止视频卡被压没
        main_x, main_y = m, m
        main_w = W - 2 * m - (gap + rw if rw else 0)
        main_h = H - 2 * m

        if self.clock_mode:
            # 纯时钟模式：大数字时钟 + 小模拟钟（网站布局）
            self._update_card("clock", self.clock_frame, main_x, main_y,
                              max(main_w, 220), main_h, r_card)
            # 数字时钟字号随窗口自适应（不会太大）
            fsize = max(40, min(72, int(main_w * 0.10)))
            try:
                self.clock_dig_lbl.configure(font=("Consolas", fsize, "bold"))
                self.clock_sec_lbl.configure(
                    font=("Consolas", max(20, int(fsize * 0.42)), "bold"))
            except Exception:
                pass
            self._draw_clock_face()
        else:
            # 视频卡
            self._update_card("video", self.video_frame, main_x, main_y,
                              max(main_w, 220), max(main_h - gap - sh, 80),
                              r_card)
            # 状态条（全圆角胶囊）
            self._update_card("status", self.status_lbl,
                              m, H - m - sh, W - 2 * m, sh, sh / 2)
        # 右侧控制卡
        if rw:
            self._update_card("right", self.right, W - m - rw, m, rw,
                              max(H - 2 * m - (0 if self.clock_mode else gap + sh), 200),
                              r_card)
        # 可见性
        vis_map = {"clock": self.clock_mode, "video": not self.clock_mode,
                   "status": not self.clock_mode, "right": rw > 0}
        for key, card in self._cards.items():
            vis = vis_map.get(key, True)
            st = "normal" if vis else "hidden"
            for i in card["rects"] + card["arcs"] + card["sheen"] + \
                    card["olines"] + card["oarcs"]:
                c.itemconfigure(i, state=st)
            if card["win"]:
                c.itemconfigure(card["win"], state=st)

    def _draw_clock_face(self):
        cv = self.clock_canvas
        cv.delete("all")
        if not cv.winfo_exists() or not self.clock_mode:
            return
        w = cv.winfo_width()
        h = cv.winfo_height()
        if w < 60 or h < 60:
            # 画布尚未完成布局，稍后重试
            self.root.after(400, self._draw_clock_face)
            return
        size = min(w, h)
        cx, cy = size / 2, size / 2
        r = size / 2 - 14
        pal = self.palette
        cv.create_oval(cx - r - 8, cy - r - 8, cx + r + 8, cy + r + 8,
                       outline="", fill="")
        cv.create_oval(cx - r, cy - r, cx + r, cy + r,
                       fill=pal.get("clock_face", "#eaf6ff"),
                       outline=pal.get("clock_border", pal["border"]), width=2)
        import math
        for i in range(60):
            ang = math.radians(i * 6 - 90)
            major = i % 5 == 0
            r1 = r - (12 if major else 7)
            r2 = r - 2
            col = pal.get("clock_text", pal["text"])
            cv.create_line(cx + r1 * math.cos(ang), cy + r1 * math.sin(ang),
                           cx + r2 * math.cos(ang), cy + r2 * math.sin(ang),
                           fill=col, width=3 if major else 1)
        self._clock_items = (cx, cy, r)
        self._update_clock_hands()

    def _update_clock_hands(self):
        if not self.clock_mode:
            return
        if not getattr(self, "_clock_items", None):
            self._draw_clock_face()
            if not getattr(self, "_clock_items", None):
                return
        cv = self.clock_canvas
        cx, cy, r = self._clock_items
        cv.delete("hand")
        now = getattr(self, "_now_dt", None)
        if now is None:
            return
        import math
        s = now.second + now.microsecond / 1e6
        m = now.minute + s / 60.0
        h = (now.hour % 12) + m / 60.0
        pal = self.palette

        def hand(angle_deg, length, width, color):
            a = math.radians(angle_deg - 90)
            cv.create_line(cx, cy, cx + length * math.cos(a),
                           cy + length * math.sin(a), fill=color, width=width,
                           capstyle="round", tags="hand")

        hand(h * 30, r * 0.52, 7, pal.get("hand_hour", pal["text"]))
        hand(m * 6, r * 0.72, 5, pal.get("hand_min", pal["text"]))
        hand(s * 6, r * 0.82, 2, pal.get("hand_sec", pal["accent"]))
        cv.create_oval(cx - 6, cy - 6, cx + 6, cy + 6,
                       fill=pal.get("hand_hour", pal["text"]),
                       outline="", tags="hand")

    def _build_right(self):
        """构建右侧控制面板（紧凑排版：常规窗口下一屏显示完，无需滚动）。"""
        for w in self.right_inner.winfo_children():
            w.destroy()
        self._regs = []
        right = self.right_inner

        # 时钟（时间 + 时区同行）
        clock_row = ttk.Frame(right, style="Panel.TFrame")
        clock_row.pack(fill="x", pady=(2, 2))
        self.clock_lbl = tk.Label(clock_row, text="--:--:--",
                                  font=("Consolas", 15, "bold"),
                                  bg=self.palette["panel"],
                                  fg=self.palette["accent"], anchor="w")
        self.clock_lbl.pack(side="left")
        self.clock_zone_lbl = tk.Label(clock_row, text="",
                                       font=("Microsoft YaHei UI", 9),
                                       bg=self.palette["panel"],
                                       fg=self.palette["muted"], anchor="w")
        self.clock_zone_lbl.pack(side="left", padx=(8, 0))

        # 语言 + 时区 + 纯时钟模式（同一行）
        rowCtl = ttk.Frame(right, style="Panel.TFrame")
        rowCtl.pack(fill="x", pady=(4, 8))
        self.lang_main_var = tk.StringVar(
            value=LANGUAGES.get(self.cfg.get("language", "zh_CN"), "简体中文"))
        self.lang_main_cmb = ttk.Combobox(rowCtl, textvariable=self.lang_main_var,
                                          state="readonly",
                                          values=list(LANGUAGES.values()), width=8)
        self.lang_main_cmb.pack(side="left")
        self.lang_main_cmb.bind("<<ComboboxSelected>>", self._on_main_lang)
        self.tz_main_var = tk.StringVar(value="")
        self.tz_main_cmb = ttk.Combobox(rowCtl, textvariable=self.tz_main_var,
                                        state="readonly", width=11)
        self.tz_main_cmb.pack(side="left", padx=(6, 0))
        self.tz_main_cmb.bind("<<ComboboxSelected>>", self._on_main_tz)
        self._refresh_main_controls()
        self.clock_mode_btn = make_button(
            rowCtl, self._T("btn_clock_exit" if self.clock_mode else "btn_clock_mode"),
            self._toggle_clock_mode, kind="ghost")
        self.clock_mode_btn.pack(side="left", fill="x", expand=True, padx=(6, 0))

        # 模式（标签 + 单选同行）
        mf = ttk.Frame(right, style="Panel.TFrame")
        mf.pack(anchor="w", pady=(0, 8))
        lbl = ttk.Label(mf, text=self._T("lbl_mode"), style="Head.TLabel")
        lbl.pack(side="left", padx=(0, 8))
        self._reg(lbl, "lbl_mode")
        self.mode_var = tk.StringVar(value=self.cfg.get("mode", "exam"))
        for val, key in (("exam", "mode_exam_strict"), ("class", "mode_class"),
                         ("rollcall", "mode_rollcall")):
            rb = ttk.Radiobutton(mf, text=self._T(key), value=val,
                                 variable=self.mode_var, command=self._on_mode,
                                 style="Panel.TRadiobutton")
            rb.pack(side="left", padx=(0, 6))
            self._reg(rb, key)

        # 摄像头（输入框 + 选录像按钮同行）
        lbl = ttk.Label(right, text=self._T("lbl_camera"), style="Head.TLabel")
        lbl.pack(anchor="w")
        self._reg(lbl, "lbl_camera")
        cam_row = ttk.Frame(right, style="Panel.TFrame")
        cam_row.pack(fill="x", pady=(2, 8))
        self.cam_var = tk.StringVar(value=self._cam_text())
        ttk.Combobox(cam_row, textvariable=self.cam_var, width=24,
                     values=("0", "1", "0, 1", "0, rtsp://")).pack(
            side="left", fill="x", expand=True)
        b = make_button(cam_row, self._T("btn_pick_video"), self._pick_video,
                        kind="ghost")
        b.pack(side="left", padx=(6, 0))
        self._reg(b, "btn_pick_video")

        # 按钮
        btns = ttk.Frame(right, style="Panel.TFrame")
        btns.pack(fill="x", pady=(0, 6))
        self.btn_start = make_button(btns, self._T("btn_start"), self.start,
                                     kind="primary")
        self.btn_start.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._reg(self.btn_start, "btn_start")
        self.btn_stop = make_button(btns, self._T("btn_stop"), self.stop,
                                    kind="danger")
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._reg(self.btn_stop, "btn_stop")
        self.btn_stop.config(state="disabled")
        btn_set = make_button(right, self._T("btn_settings"), self.open_settings,
                              kind="ghost")
        btn_set.pack(fill="x", pady=(0, 8))
        self._reg(btn_set, "btn_settings")

        # 灵敏度（标签 + 滑杆同行）
        sens_row = ttk.Frame(right, style="Panel.TFrame")
        sens_row.pack(fill="x", pady=(0, 8))
        self.sens_label = ttk.Label(sens_row, text=self._T("lbl_sensitivity",
                                                           self.cfg.get("sensitivity", 7)),
                                    style="Head.TLabel")
        self.sens_label.pack(side="left", padx=(0, 10))
        self.sens_var = tk.IntVar(value=int(self.cfg.get("sensitivity", 7)))
        ttk.Scale(sens_row, from_=1, to=10, variable=self.sens_var,
                  command=self._on_sens,
                  style="Panel.Horizontal.TScale").pack(side="left", fill="x",
                                                        expand=True)

        # 选项（同行）
        opts = ttk.Frame(right, style="Panel.TFrame")
        opts.pack(fill="x", pady=(0, 8))
        self.sound_var = tk.BooleanVar(value=bool(self.cfg.get("sound", True)))
        chk = ttk.Checkbutton(opts, text=self._T("chk_sound"),
                              variable=self.sound_var, command=self._on_opts,
                              style="Panel.TCheckbutton")
        chk.pack(side="left", padx=(0, 10))
        self._reg(chk, "chk_sound")
        self.snap_var = tk.BooleanVar(value=bool(self.cfg.get("save_snapshots", True)))
        chk = ttk.Checkbutton(opts, text=self._T("chk_snap"),
                              variable=self.snap_var, command=self._on_opts,
                              style="Panel.TCheckbutton")
        chk.pack(side="left")
        self._reg(chk, "chk_snap")

        # 手机推送（标签 + 输入框同行）
        push_cfg = self.cfg.get("push") or {}
        push_row = ttk.Frame(right, style="Panel.TFrame")
        push_row.pack(fill="x", pady=(0, 8))
        lbl = ttk.Label(push_row, text=self._T("lbl_push"), style="Head.TLabel")
        lbl.pack(side="left", padx=(0, 10))
        self._reg(lbl, "lbl_push")
        self.push_var = tk.StringVar(value=push_cfg.get("key", ""))
        ttk.Entry(push_row, textvariable=self.push_var).pack(
            side="left", fill="x", expand=True)

        # 点名名单（仅点名模式显示）
        self.roster_frame = ttk.LabelFrame(right, style="Card.TLabelframe")
        self._reg(self.roster_frame, "roster_frame")
        self.roster_list = tk.Listbox(self.roster_frame, height=5,
                                      font=("Microsoft YaHei UI", 9),
                                      bg=self.palette["list_bg"],
                                      fg=self.palette["list_text"],
                                      selectbackground=self.palette["accent"],
                                      selectforeground="#ffffff",
                                      highlightthickness=0, bd=0,
                                      activestyle="none")
        self.roster_list.pack(fill="x", padx=6, pady=(6, 0))
        r1 = ttk.Frame(self.roster_frame, style="Card.TFrame")
        r1.pack(fill="x", padx=6, pady=6)
        self.roster_entry = ttk.Entry(r1, width=12)
        self.roster_entry.pack(side="left", fill="x", expand=True)
        b = make_button(r1, self._T("btn_add"), self._roster_add, kind="ghost")
        b.pack(side="left", padx=(4, 0))
        self._reg(b, "btn_add")
        b = make_button(r1, self._T("btn_del"), self._roster_del, kind="ghost")
        b.pack(side="left", padx=(4, 0))
        self._reg(b, "btn_del")
        r2 = ttk.Frame(self.roster_frame, style="Card.TFrame")
        r2.pack(fill="x", padx=6, pady=(0, 6))
        b = make_button(r2, self._T("btn_import"), self._roster_import, kind="ghost")
        b.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._reg(b, "btn_import")
        self.btn_enroll = make_button(r2, self._T("btn_enroll"), self._enroll,
                                      kind="accent")
        self.btn_enroll.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._reg(self.btn_enroll, "btn_enroll")

        # 日志
        self.log_frame = ttk.LabelFrame(right, style="Card.TLabelframe")
        self._reg(self.log_frame, "log_frame")
        self.log_frame.pack(fill="both", expand=True, pady=(0, 8))
        self.log_text = tk.Text(self.log_frame, height=10, state="disabled",
                                wrap="word", font=("Consolas", 9),
                                bg=self.palette["console_bg"],
                                fg=self.palette["console_text"],
                                insertbackground="#ffffff",
                                selectbackground=self.palette["accent"],
                                highlightthickness=0, bd=0, padx=6, pady=4)
        sb = ttk.Scrollbar(self.log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.log_text.tag_configure("warn", foreground=self.palette["log_warn"])
        self.log_text.tag_configure("ok", foreground=self.palette["log_ok"])
        self.log_text.tag_configure("info", foreground=self.palette["log_info"])

        b2 = ttk.Frame(right, style="Panel.TFrame")
        b2.pack(fill="x")
        b = make_button(b2, self._T("btn_export"), self.export_csv, kind="ghost")
        b.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._reg(b, "btn_export")
        b = make_button(b2, self._T("btn_open_log"), self.open_log_dir, kind="ghost")
        b.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._reg(b, "btn_open_log")
        b = make_button(b2, self._T("btn_open_snap"), self.open_snap_dir, kind="ghost")
        b.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._reg(b, "btn_open_snap")

        # 使用说明 + Server酱 获取推送 Key
        b3 = ttk.Frame(right, style="Panel.TFrame")
        b3.pack(fill="x", pady=(6, 0))
        b = make_button(b3, self._T("btn_manual"), self._open_manual, kind="link")
        b.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._reg(b, "btn_manual")
        b = make_button(b3, self._T("btn_push_key"), self._open_push_site, kind="link")
        b.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._reg(b, "btn_push_key")

        if self.cfg.get("mode") == "rollcall":
            self.roster_frame.pack(before=self.log_frame, fill="x", pady=(0, 8))
            self._refresh_roster()

    def _cam_text(self):
        cams = self.cfg.get("cameras") or [self.cfg.get("camera", 0)]
        return ", ".join(str(c) for c in cams)

    def _apply_language(self):
        """语言/主题切换：重新应用配色、背景、布局并重建右侧面板。"""
        self.palette = set_current_theme(self.cfg.get("theme", "dark"))
        apply_theme(self.root, self.palette)
        self.root.configure(bg=self.palette["bg"])
        self._build_right()
        # 刷新画布上的卡片配色
        pal = self.palette
        if hasattr(self, "video_frame"):
            self.video_frame.configure(bg=pal["card"])
            self.video_label.configure(bg=pal["video_bg"], fg=pal["video_fg"])
            if not self.workers:
                self.video_label.configure(text=self._T("video_placeholder"))
        if hasattr(self, "right"):
            self.right.configure(bg=pal["panel"])
            if hasattr(self, "right_canvas"):
                self.right_canvas.configure(bg=pal["panel"])
            if hasattr(self, "right_inner"):
                self.right_inner.configure(bg=pal["panel"])
        if hasattr(self, "clock_frame"):
            self.clock_frame.configure(bg=pal["card"])
            if hasattr(self, "_clock_col"):
                self._clock_col.configure(bg=pal["card"])
            self.clock_canvas.configure(bg=pal["card"])
            self.clock_week_lbl.configure(bg=pal["card"], fg=pal["accent"])
            self.clock_date_lbl.configure(bg=pal["card"], fg=pal["text"])
            self.clock_dig_lbl.configure(bg=pal["card"], fg=pal["accent"])
            self.clock_sec_lbl.configure(bg=pal["card"], fg=pal["muted"])
            self.clock_meta_lbl.configure(bg=pal["card"], fg=pal["muted"])
            if self.clock_mode:
                self._draw_clock_face()
        if hasattr(self, "status_lbl"):
            self.status_lbl.configure(bg=pal["panel"], fg=pal["muted"])
        try:
            self._recolor_card("video", fill=pal["card"], outline=pal["border"])
            self._recolor_card("right", fill=pal["panel"], outline=pal["border"])
            self._recolor_card("status", fill=pal["panel"], outline=pal["border"])
            self._recolor_card("clock", fill=pal["card"], outline=pal["border"])
            self._regenerate_bg()
            self._layout()
        except Exception:
            pass
        self.status_var.set(self._T("status_idle") if not self.workers
                            else self.status_var.get())
        self.root.title("%s v%s" % (self._T("app_title"), APP_VERSION))
        self._refresh_roster() if hasattr(self, "roster_list") else None

    # ---------------- 控制 ----------------
    def _parse_cameras(self, text):
        parts = []
        for p in re.split(r"[,，;；]+", text or ""):
            p = p.strip()
            if not p:
                continue
            try:
                parts.append(int(p))
            except ValueError:
                parts.append(p)
        return parts or [0]

    def start(self):
        if self.workers:
            return
        cams = self._parse_cameras(self.cam_var.get())
        self.cfg["camera"] = cams[0]
        self.cfg["cameras"] = cams
        self.cfg["push"] = {"enabled": bool(self.push_var.get().strip()),
                            "key": self.push_var.get().strip()}
        save_config(self.cfg)
        self.active_mode = self.cfg.get("mode")
        self.report_rows = []
        self._open_rows = {}
        self._pending_snaps = []
        self._frames = {}
        self._res = {}
        self._pending_video = 0
        if self.active_mode == "rollcall":
            self.att.clear_present()
            self._refresh_roster()
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
        self._open_csv()
        self.stop_ev.clear()
        for i, src in enumerate(cams):
            if isinstance(src, str) and os.path.exists(src):
                cam_label = os.path.basename(src)[:20]
                self._pending_video += 1
            else:
                cam_label = self._T("cam_label", i + 1)
            w = CameraWorker(src, self.cfg, self.q, self.stop_ev, self.att,
                             cam_index=i, cam_label=cam_label)
            self.workers.append(w)
            w.start()
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        mode_txt = {"exam": "mode_exam", "class": "mode_class",
                    "rollcall": "mode_rollcall"}.get(self.active_mode, "")
        self._log(self._T("log_started", ", ".join(str(c) for c in cams),
                          self._T(mode_txt)), "info")
        if self.active_mode == "rollcall":
            self._log(self._T("log_rollcall_hint"), "info")

    def stop(self, silent=False):
        self.stop_ev.set()
        self.workers = []
        self._frames = {}
        self._res = {}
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
                self._log(self._T("log_report_saved", path), "info")
                try:
                    os.startfile(path)
                except Exception:
                    pass
        if getattr(self, "active_mode", "") == "rollcall":
            if self.att.present_list():
                path = self.att.save_record()
                if path and not silent:
                    self._log(self._T("log_att_saved", path), "info")
                    try:
                        os.startfile(path)
                    except Exception:
                        pass
            elif not silent:
                self._log(self._T("log_att_empty"), "info")
            self._refresh_roster()
        if not silent:
            self._log(self._T("log_stopped"), "info")
            self.status_var.set(self._T("status_stopped"))
        self._status_state = None
        self._set_panel(True)
        self._set_status_color(self.palette["panel"], self.palette["muted"])
        save_config(self.cfg)

    def on_close(self):
        self._alive = False
        self.stop(silent=True)
        self.root.destroy()

    # ---------------- 界面更新 ----------------
    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "frame":
                    _, cam_index, pil, res = item
                    self._frames[cam_index] = pil
                    self._res[cam_index] = res
                    self._show_frames()
                    self._handle_events(res.get("events", []))
                    self._pending_snaps = flush_pending_snaps(self._open_rows,
                                                              self._pending_snaps)
                    mode_txt = {"exam": "mode_exam", "class": "mode_class",
                                "rollcall": "mode_rollcall"}.get(
                        self.cfg.get("mode", "exam"), "")
                    alert = ""
                    total = 0
                    fps_sum = 0.0
                    for _i, r in self._res.items():
                        total += r.get("faces", 0)
                        fps_sum += r.get("fps", 0.0)
                        for d in r.get("detections", []):
                            if not d["ok"] and not d.get("show_name"):
                                alert = "  ⚠ " + "、".join(d["labels"])
                                break
                        for g in r.get("global_alerts", []):
                            alert = "  ⚠ " + g
                        if alert:
                            break
                    fps_avg = fps_sum / max(len(self._res), 1)
                    if self.cfg.get("mode") == "rollcall":
                        total = len(self.att.present_list())
                        alert = self._T("status_att", total, len(self.att.roster))
                    self.status_var.set(self._T("status_running", total, fps_avg,
                                                self._T(mode_txt), alert))
                    # 状态条颜色：红=有报警，绿=正常监测
                    _state = (True, bool(alert))
                    if _state != self._status_state:
                        self._status_state = _state
                        if alert:
                            self._set_status_color(self.palette["red"], "#ffffff")
                        else:
                            self._set_status_color(self.palette["green"], "#ffffff")
                elif kind == "attend":
                    _, cam_label, name = item
                    prefix = "[%s] " % cam_label if cam_label else ""
                    self._log(prefix + self._T("log_att_ok", name), "ok")
                    self._refresh_roster()
                elif kind == "enroll_done":
                    _, cam_label, name, count = item
                    self._log(self._T("log_enroll_done", name, count), "info")
                    self._refresh_roster()
                elif kind == "snap":
                    _, cam_index, crop_path, full_path, label, _ts, fid = item
                    path = crop_path or full_path
                    self._pending_snaps = attach_snap_to_row(
                        cam_index, label, fid, path, self._open_rows,
                        self._pending_snaps)
                elif kind == "video_done":
                    _, cam_label, _cam_index = item
                    if self._pending_video > 0:
                        self._pending_video -= 1
                    self._log("[%s] %s" % (cam_label, self._T("log_video_done")), "info")
                    if self._pending_video <= 0:
                        # 所有录像分析完成 → 自动停止并生成报告
                        self.root.after(300, lambda: self.stop())
                elif kind == "status":
                    _, cam_label, msg = item
                    prefix = "[%s] " % cam_label if cam_label else ""
                    self._log(prefix + msg, "info")
                elif kind == "error":
                    _, cam_label, msg = item
                    self._log(self._T("log_cam_error", cam_label, msg), "warn")
        except queue.Empty:
            pass
        self.root.after(30, self._poll)

    def _show_frames(self):
        from PIL import ImageTk, ImageDraw
        if not self._frames:
            return
        lw = self.video_label.winfo_width()
        lh = self.video_label.winfo_height()
        if lw <= 20 or lh <= 20:
            return
        pil = compose_grid(self._frames, self.cfg)
        scale = min(lw / pil.width, lh / pil.height)
        if scale < 0.999:
            pil = pil.resize((max(1, int(pil.width * scale)),
                              max(1, int(pil.height * scale))), Image.LANCZOS)
        # 画面四角磨成 1/4 圆：角外区域用蒙版裁掉，露出卡片底色
        pil = pil.convert("RGB")
        card_c = self.palette["card"]
        w, h = pil.size
        rr = min(30, w // 4, h // 4)
        mask = Image.new("L", (w, h), 255)
        md = ImageDraw.Draw(mask)
        for x0, y0, start in ((0, 0, 180), (w - 2 * rr, 0, 270),
                              (w - 2 * rr, h - 2 * rr, 0), (0, h - 2 * rr, 90)):
            md.rectangle((x0, y0, x0 + 2 * rr - 1, y0 + 2 * rr - 1), fill=0)
            md.pieslice((x0, y0, x0 + 2 * rr, y0 + 2 * rr), start, start + 90,
                        fill=255, width=0)
        bg = Image.new("RGB", (w, h), card_c)
        bg.paste(pil, (0, 0), mask)
        pil = bg
        self._tk_img = ImageTk.PhotoImage(pil)
        self.video_label.configure(image=self._tk_img, text="")

    def _handle_events(self, events):
        for ev in events:
            vt = ev.get("video_time")
            t = vt if vt else datetime.datetime.fromtimestamp(ev["ts"]).strftime("%H:%M:%S")
            cam_label = ev.get("cam_label") or ""
            prefix = "[%s] " % cam_label if cam_label else ""
            key = "%s|%s|%s" % (ev.get("cam_index", 0), ev.get("key"),
                                ev.get("fid", 0))
            if ev["event"] == "start":
                self._log(prefix + self._T("log_found", t, ev["label"]), "warn")
                self._csv_write(t, cam_label, self._T("ev_start"), ev["label"], "")
                row = {"time": t, "cam": cam_label, "label": ev["label"],
                       "dur": "进行中", "crop": None, "key": key,
                       "cam_index": ev.get("cam_index", 0)}
                self.report_rows.append(row)
                self._open_rows[key] = row
                self.push_worker.send(self._T(
                    "push_found", ev["label"], t,
                    {"exam": self._T("mode_exam"), "class": self._T("mode_class"),
                     "rollcall": self._T("mode_rollcall")}.get(
                        self.cfg.get("mode", "exam"), "")))
                if self.cfg.get("sound", True):
                    self._beep()
            else:
                self._log(prefix + self._T("log_recovered", t, ev["label"],
                                           ev.get("detail", "")), "ok")
                self._csv_write(t, cam_label, self._T("ev_end"), ev["label"],
                                ev.get("detail", ""))
                row = self._open_rows.pop(key, None)
                if row is not None:
                    row["dur"] = ev.get("detail", "")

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
            name = datetime.datetime.now().strftime("record_%Y%m%d_%H%M%S.csv")
            self.csv_path = os.path.join(log_dir, name)
            self.csv_file = open(self.csv_path, "a", encoding="utf-8-sig", newline="")
            self.csv_writer = csv.writer(self.csv_file)
            self.csv_writer.writerow([self._T("rep_col_time"), self._T("cam_label", 0).replace("1", ""),
                                      "Event", self._T("rep_col_behavior"),
                                      self._T("rep_col_duration")])
            self._log(self._T("log_csv_saved", self.csv_path), "info")
        except Exception as exc:
            self._log(self._T("log_csv_error", exc), "warn")
            self.csv_file = None

    def _csv_write(self, t, cam, ev, label, detail):
        if self.csv_writer is not None:
            try:
                self.csv_writer.writerow([t, cam, ev, label, detail])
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
            self._log(self._T("log_csv_saved", self.csv_path), "info")
            self.open_log_dir()
        else:
            messagebox.showinfo(self._T("app_title"), self._T("msg_no_record"))

    def open_log_dir(self):
        log_dir = log_dir_path(self.cfg)
        os.makedirs(log_dir, exist_ok=True)
        try:
            os.startfile(log_dir)
        except Exception:
            messagebox.showinfo(self._T("app_title"), "Log folder:\n%s" % log_dir)

    def open_snap_dir(self):
        snap_dir = snapshots_dir_path(self.cfg)
        try:
            os.makedirs(snap_dir, exist_ok=True)
            os.startfile(snap_dir)
        except Exception:
            messagebox.showinfo(self._T("app_title"), "Snapshot folder:\n%s" % snap_dir)

    def _open_push_site(self):
        try:
            os.startfile("https://sct.ftqq.com/")
            self._log(self._T("log_push_site"), "info")
        except Exception:
            messagebox.showinfo(self._T("app_title"), "https://sct.ftqq.com/")

    def _pick_video(self):
        path = filedialog.askopenfilename(
            title=self._T("btn_pick_video"),
            filetypes=[("Video", "*.mp4 *.avi *.mov *.mkv *.wmv *.flv"),
                       ("All files", "*.*")])
        if path:
            self.cam_var.set(path)
            self._log(self._T("log_video_start", path), "info")

    # ---------------- 语言 / 时区 / 时钟 ----------------
    def _refresh_main_controls(self):
        """按当前语言刷新时区下拉的显示名（保留所选时区）。"""
        if not hasattr(self, "tz_main_cmb"):
            return
        lang = self.cfg.get("language", "zh_CN")
        names = ZONE_NAMES.get(lang, ZONE_NAMES["zh_CN"])
        auto_txt = tr(self.cfg, "tz_auto")
        self._tz_display_map = dict(names)
        self._tz_display_map["auto"] = auto_txt
        self.tz_main_cmb.configure(values=[auto_txt] + [names[z] for z in TIMEZONE_ORDER])
        cur = self.cfg.get("display_tz", "auto")
        self.tz_main_var.set(self._tz_display_map.get(cur, cur))
        if hasattr(self, "lang_main_var"):
            self.lang_main_var.set(LANGUAGES.get(lang, LANGUAGES["zh_CN"]))

    def _on_main_lang(self, _ev=None):
        code = "zh_CN"
        for k, v in LANGUAGES.items():
            if v == self.lang_main_var.get():
                code = k
        if code != self.cfg.get("language"):
            self.cfg["language"] = code
            save_config(self.cfg)
            self._apply_language()

    def _on_main_tz(self, _ev=None):
        sel = self.tz_main_var.get()
        tz = "auto"
        for k, v in getattr(self, "_tz_display_map", {}).items():
            if v == sel:
                tz = k
        self.cfg["display_tz"] = tz
        save_config(self.cfg)
        self._clock_tick()

    def _clock_tick(self):
        if not getattr(self, "_alive", False):
            return
        try:
            tz = self.cfg.get("display_tz", "auto")
            if tz in (None, "auto", ""):
                now = datetime.datetime.now()
                offs = time.strftime("%z")
            else:
                now = datetime.datetime.now(ZoneInfo(tz))
                offs = now.strftime("%z")
            off_txt = "UTC%s" % offs if offs else ""
            lang = self.cfg.get("language", "zh_CN")
            names = ZONE_NAMES.get(lang, ZONE_NAMES["zh_CN"])
            weekdays = WEEKDAYS.get(lang, WEEKDAYS["zh_CN"])
            if tz in (None, "auto", ""):
                zone_txt = "%s (%s)" % (tr(self.cfg, "tz_auto"), off_txt)
            else:
                zone_txt = "%s (%s)" % (names.get(tz, tz), off_txt)
            self.clock_lbl.configure(text=now.strftime("%H:%M:%S"))
            self.clock_zone_lbl.configure(
                text="%s %s · %s" % (now.strftime("%m-%d"),
                                     weekdays[now.weekday()], zone_txt))
            # 纯时钟模式：更新大数字时钟（网站同款排版）
            self._now_dt = now
            if self.clock_mode and hasattr(self, "clock_dig_lbl"):
                lang = self.cfg.get("language", "zh_CN")
                if lang == "en":
                    wd = WEEKDAYS["en"][now.weekday()]
                    date_txt = now.strftime("%Y-%m-%d")
                else:
                    wd = "星期" + "一二三四五六日"[now.weekday()]
                    date_txt = now.strftime("%Y年%m月%d日")
                dev_txt = datetime.datetime.now().strftime("%H:%M:%S")
                self.clock_week_lbl.configure(text=wd)
                self.clock_dig_lbl.configure(text=now.strftime("%H:%M"))
                self.clock_sec_lbl.configure(text=now.strftime("%S"))
                self.clock_date_lbl.configure(text=date_txt)
                self.clock_meta_lbl.configure(
                    text="%s  ·  %s %s" % (zone_txt, tr(self.cfg, "device_time"), dev_txt))
                self._update_clock_hands()
        except Exception:
            pass
        self.root.after(1000, self._clock_tick)

    def _toggle_clock_mode(self):
        self.clock_mode = not self.clock_mode
        self.cfg["clock_mode"] = self.clock_mode
        save_config(self.cfg)
        try:
            self._layout()
            if self.clock_mode:
                self._draw_clock_face()
        except Exception:
            pass
        self._clock_tick()
        self._log(self._T("log_clock_mode_on" if self.clock_mode
                          else "log_clock_mode_off"), "info")
        if hasattr(self, "clock_mode_btn"):
            self.clock_mode_btn.config(text=self._T("btn_clock_exit" if self.clock_mode
                                                    else "btn_clock_mode"))

    # ---------------- 首次进入免费声明 ----------------
    def _show_free_notice(self):
        if self.cfg.get("free_notice_ack"):
            return
        win = tk.Toplevel(self.root)
        win.title(tr(self.cfg, "free_notice_title"))
        win.configure(bg=self.palette["bg"])
        win.geometry("480x330")
        win.resizable(False, False)
        win.transient(self.root)
        frm = ttk.Frame(win, padding=26)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="🎁", font=("Segoe UI Emoji", 34)).pack(pady=(4, 4))
        ttk.Label(frm, text=tr(self.cfg, "free_notice_title"),
                  font=("Microsoft YaHei UI", 15, "bold"),
                  foreground=self.palette["accent"]).pack(pady=(0, 12))
        ttk.Label(frm, text=tr(self.cfg, "free_notice_body"), wraplength=400,
                  justify="center", font=("Microsoft YaHei UI", 11)).pack()
        make_button(frm, tr(self.cfg, "free_notice_btn"), self._ack_free_notice,
                    kind="primary").pack(pady=18)
        win.protocol("WM_DELETE_WINDOW", self._ack_free_notice)
        self._notice_win = win
        try:
            win.grab_set()
        except Exception:
            pass

    def _ack_free_notice(self):
        self.cfg["free_notice_ack"] = True
        save_config(self.cfg)
        try:
            self._notice_win.destroy()
        except Exception:
            pass

    # ---------------- 沉浸模式：右侧面板/状态栏自动隐藏 ----------------
    def _set_status_color(self, color, fg):
        try:
            if hasattr(self, "status_lbl"):
                self.status_lbl.configure(bg=color, fg=fg)
            card = self._cards.get("status")
            if card:
                for i in card.get("fill", []):
                    self.bg_canvas.itemconfigure(i, fill=color)
        except Exception:
            pass

    def _on_activity(self, _ev=None):
        self._last_activity = time.time()
        if getattr(self, "_panel_hidden", False):
            self._set_panel(True)

    def _check_idle(self):
        if not getattr(self, "_alive", False):
            return
        if not self.workers:
            self._set_panel(True)
        elif self.cfg.get("immersive_panel", True) and \
                time.time() - getattr(self, "_last_activity", 0) > 5 and \
                not getattr(self, "_panel_hidden", False):
            self._set_panel(False)
        self.root.after(1000, self._check_idle)

    def _set_panel(self, show):
        hidden = getattr(self, "_panel_hidden", False)
        if show == (not hidden):
            return
        self._panel_hidden = not show
        try:
            self._layout()
        except Exception:
            pass

    def _open_manual(self):
        path = os.path.join(BASE_DIR, "使用说明.md")
        if not os.path.exists(path):
            path = os.path.join(BASE_DIR, "UserGuide.md")
        if not os.path.exists(path):
            messagebox.showinfo(self._T("app_title"),
                                self._T("msg_manual_missing", path))
            return
        try:
            os.startfile(path)
            self._log(self._T("log_manual_opened"), "info")
        except Exception:
            messagebox.showinfo(self._T("app_title"),
                                self._T("msg_manual_open_fail", path))

    # ---------------- 参数回调 ----------------
    def _on_mode(self):
        self.cfg["mode"] = self.mode_var.get()
        save_config(self.cfg)
        mode_txt = {"exam": "mode_exam_strict", "class": "mode_class",
                    "rollcall": "mode_rollcall"}.get(self.cfg["mode"], "")
        if self.cfg["mode"] == "rollcall":
            self.roster_frame.pack(before=self.log_frame, fill="x", pady=(0, 6))
            self._refresh_roster()
            self._log(self._T("log_mode_rollcall", self._T(mode_txt)), "info")
        else:
            self.roster_frame.pack_forget()
            self._log(self._T("log_mode_switched", self._T(mode_txt)), "info")

    def _on_sens(self, _val=None):
        self.cfg["sensitivity"] = int(round(float(self.sens_var.get())))
        self.sens_label.config(text=self._T("lbl_sensitivity",
                                            self.cfg["sensitivity"]))

    def _on_opts(self):
        self.cfg["sound"] = bool(self.sound_var.get())
        self.cfg["save_snapshots"] = bool(self.snap_var.get())
        save_config(self.cfg)

    # ---------------- 设置窗口 ----------------
    def open_settings(self):
        w = getattr(self, "_settings_dialog", None)
        if w is not None:
            try:
                if w.win.winfo_exists():
                    w.win.lift()
                    w.win.focus_force()
                    return w
            except Exception:
                pass
        w = SettingsDialog(self.root, self.cfg, self.mode_var,
                           on_change=self._sync_from_settings)
        self._settings_dialog = w
        return w

    def _sync_from_settings(self):
        self._apply_language()
        s = int(self.cfg.get("sensitivity", 7))
        if hasattr(self, "sens_var"):
            self.sens_var.set(s)
        if hasattr(self, "sens_label"):
            self.sens_label.config(text=self._T("lbl_sensitivity", s))

    # ---------------- 点名（人脸签到） ----------------
    def _refresh_roster(self):
        if not hasattr(self, "roster_list"):
            return
        self.roster_list.delete(0, "end")
        present = dict(self.att.present_list())
        for name in self.att.roster:
            cnt = self.att.sample_count(name)
            mark = "✓" if name in present else ("·" if cnt > 0 else " ")
            self.roster_list.insert("end", "%s %s（%d）" % (mark, name, cnt))

    def _roster_add(self):
        name = self.roster_entry.get().strip()
        if not name:
            return
        if self.att.add_student(name):
            self._log(self._T("log_roster_added", name), "info")
            self.roster_entry.delete(0, "end")
            self._refresh_roster()
        else:
            messagebox.showinfo(self._T("app_title"), self._T("msg_name_invalid"))

    def _roster_del(self):
        sel = self.roster_list.curselection()
        if not sel:
            messagebox.showinfo(self._T("app_title"), self._T("msg_roster_select"))
            return
        text = self.roster_list.get(sel[0])
        name = text[2:].split("（")[0].strip()
        if messagebox.askyesno(self._T("app_title"),
                               self._T("msg_roster_confirm", name)):
            self.att.remove_student(name)
            self._refresh_roster()
            self._log(self._T("log_roster_deleted", name), "info")

    def _roster_import(self):
        path = filedialog.askopenfilename(
            title=self._T("btn_import"),
            filetypes=[("CSV/TXT", "*.csv *.txt"), ("All", "*.*")])
        if not path:
            return
        if self.att.import_roster_file(path):
            self._refresh_roster()
            self._log(self._T("log_roster_imported", path), "info")
        else:
            messagebox.showerror(self._T("app_title"), self._T("msg_import_fail"))

    def _enroll(self):
        sel = self.roster_list.curselection()
        if not sel:
            messagebox.showinfo(self._T("app_title"), self._T("msg_enroll_select"))
            return
        name = self.roster_list.get(sel[0])[2:].split("（")[0].strip()
        if not self.workers:
            messagebox.showinfo(self._T("app_title"), self._T("msg_enroll_need_cam"))
            return
        if self.cfg.get("mode") != "rollcall":
            messagebox.showinfo(self._T("app_title"), self._T("msg_enroll_need_mode"))
            return
        self.att.start_enroll(name)
        self._log(self._T("log_enroll_start", name), "info")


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
        print("Cannot read image: %s (use --video for videos)" % path)
        sys.exit(1)
    engine = BehaviorEngine(cfg)
    res = engine.process(frame)
    pil = draw_frame(frame, res, cfg)
    out = out or (os.path.splitext(path)[0] + "_detected.jpg")
    pil.save(out, quality=92)
    print("Saved: %s" % out)
    print("People detected: %d" % res["faces"])
    for d in res["detections"]:
        print("  #%d: %s" % (d["fid"], tr(cfg, "normal") if d["ok"] else "、".join(d["labels"])))
    engine.close()


def run_video(path, out):
    from detector import BehaviorEngine
    cfg = load_config()
    cap = _open_video_any(path)
    if not cap.isOpened():
        print("Cannot open video: %s" % path)
        sys.exit(1)
    fps = cap.get(cv2.CAP_PROP_FPS) or 15.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    out = out or (os.path.splitext(path)[0] + "_detected.mp4")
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
                log.append("[%s] ⚠ %s" % (t, ev["label"]))
            else:
                log.append("[%s] ✔ %s（%s）" % (t, ev["label"], ev.get("detail", "")))
        idx += 1
        if idx % 60 == 0:
            print("Processed %d frames (%.1f s)…" % (idx, idx / fps))
    cap.release()
    writer.release()
    engine.close()
    print("Saved: %s" % out)
    for line in log:
        print(line)
    if not log:
        print("(no anomalies detected)")


# ---------------------------------------------------------------- 自检
def run_selftest():
    ok = True
    print("Classroom Behavior Monitor v%s" % APP_VERSION)
    try:
        print("cv2:", cv2.__version__)
        rec = cv2.face.LBPHFaceRecognizer_create()
        print("cv2.face.LBPHFaceRecognizer: OK")
    except Exception as e:
        print("cv2.face: FAIL ->", e)
        ok = False
    try:
        att = Attendance(load_config())
        print("Attendance: OK (roster %d)" % len(att.roster))
    except Exception as e:
        print("Attendance: FAIL ->", e)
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
        cfg = load_config()
        eng = BehaviorEngine(cfg)
        res = eng.process(np.zeros((360, 640, 3), dtype=np.uint8))
        eng.close()
        print("Engine (load+infer): OK, faces=%d" % res["faces"])
        print("Pose model:", "OK" if _pose_model_ready() else "missing (degraded)")
    except Exception as e:
        print("Engine: FAIL ->", e)
        ok = False
    try:
        from i18n import LANGUAGES, tr
        for lang in LANGUAGES:
            tr({"language": lang}, "app_title")
        print("i18n: OK (%s)" % ", ".join(LANGUAGES.keys()))
    except Exception as e:
        print("i18n: FAIL ->", e)
        ok = False
    print("SELFTEST %s" % ("PASS" if ok else "FAIL"))
    sys.exit(0 if ok else 1)


def main():
    parser = argparse.ArgumentParser(description="Classroom Behavior Monitor")
    parser.add_argument("--image", help="detect a single image")
    parser.add_argument("--video", help="detect a video file")
    parser.add_argument("--out", help="output path")
    parser.add_argument("--selftest", action="store_true", help="component self-check")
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
