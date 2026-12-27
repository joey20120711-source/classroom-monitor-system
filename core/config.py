# -*- coding: utf-8 -*-
"""Configuration schema, defaults, deep-merge, and persistence (stored in data/config.json)."""

from __future__ import annotations

import copy
import json
import os
from typing import Any

from core.paths import CONFIG_PATH, ensure_data_dirs

DEFAULT_THRESHOLDS: dict[str, float] = {
    "yaw_threshold": 0.22,
    "pitch_mild_gap": 0.10,
    "pitch_deep_gap": 0.20,
    "pitch_deep_abs": 0.30,
    "ear_threshold": 0.20,
    "mar_threshold": 0.50,
    "look_duration": 2.0,
    "deep_down_duration": 2.5,
    "sleep_duration": 4.0,
    "droop_ratio": 0.35,
    "hand_touch_ratio": 0.15,
    "hand_move_std": 0.04,
    "hand_face_duration": 2.0,
    "multi_dist_ratio": 2.2,
    "multi_duration": 1.5,
    "lie_drop_ratio": 1.3,
    "lie_duration": 2.5,
    "eat_duration": 2.5,
    "chew_transitions": 3,
    "chew_std_min": 0.05,
    "chew_std_max": 0.15,
    "chew_pitch_min": 0.008,
    "chew_pitch_max": 0.05,
    "face_hidden_duration": 3.0,
    "leave_duration": 6.0,
    "cooldown": 10.0,
}

DEFAULT_CONFIG: dict[str, Any] = {
    "mode": "exam",
    "camera": 0,
    "cameras": ["0"],
    "language": "zh_TW",
    "theme": "apple_light",
    "display_tz": "auto",
    "immersive_panel": False,
    "clock_mode": False,
    "eat_detection": False,
    "detect_width": 1280,
    "hand_width": 640,
    "max_faces": 30,
    "batch_size": 12,
    "video_frame_skip": 1,
    "sensitivity": 7,
    "rollcall_threshold": 75,
    "sound": True,
    "save_snapshots": True,
    "log_dir": "logs",
    "ai": {
        "engine": "mediapipe",          # "mediapipe" | "yolo11_pose"
        "pose_precision": "lite",       # "lite" (0) | "full" (1)
        "yolo_model_path": "models/yolo11n-pose.onnx",
        "yolo_conf": 0.35,
        "yolo_iou": 0.45,
        "yolo_imgsz": 640,
    },
    "privacy": {
        "mode": "off",                  # "off" | "blur_faces" | "skeleton_only"
        "apply_to_snapshots": True,
        "blur_strength": 35,
    },
    "reports": {
        "auto_docx": True,
        "auto_xlsx": True,
        "auto_pdf": True,
        "auto_open": True,
    },
    "push": {
        "enabled": False,
        "key": "",
        "token": "",
        "enable_remote_control": True,
    },
    "update": {
        "repo": "joey20120711-source/classroom-monitor-system",
        "check_on_startup": True,
    },
    "thresholds": copy.deepcopy(DEFAULT_THRESHOLDS),
    "modes": {
        "exam": {},
        "class": {
            "yaw_threshold": 0.28,
            "pitch_mild_gap": 0.12,
            "pitch_deep_gap": 0.22,
            "look_duration": 3.0,
            "deep_down_duration": 3.0,
            "sleep_duration": 5.0,
        },
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


def load_config(path: str | None = None) -> dict[str, Any]:
    ensure_data_dirs()
    cfg_path = path or CONFIG_PATH
    if not os.path.exists(cfg_path):
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        save_config(cfg, cfg_path)
        return cfg
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raw = {}
        # Clean legacy test log_dir if migrated from a test build
        if raw.get("log_dir") in ("_test\\logs", "_test/logs"):
            raw["log_dir"] = "logs"
        # Map legacy theme names cleanly
        if raw.get("theme") in ("dark", "ocean", "violet", "forest"):
            raw["theme"] = "apple_dark"
        elif raw.get("theme") == "light":
            raw["theme"] = "apple_light"
        return _deep_merge(DEFAULT_CONFIG, raw)
    except Exception:
        return copy.deepcopy(DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any], path: str | None = None) -> bool:
    ensure_data_dirs()
    cfg_path = path or CONFIG_PATH
    try:
        os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False
