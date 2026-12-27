# -*- coding: utf-8 -*-
"""Unified path management separating application binaries from user data/.

Updating the portable build only requires replacing program files while
keeping the `data/` directory intact (config, roster, faces, logs, reports).
"""

from __future__ import annotations

import os
import shutil
import sys


def get_app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_bundle_dir() -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return get_app_dir()


APP_DIR = get_app_dir()
BUNDLE_DIR = get_bundle_dir()
DATA_DIR = os.path.join(APP_DIR, "data")
MODELS_DIR = os.path.join(APP_DIR, "models") if os.path.isdir(os.path.join(APP_DIR, "models")) else os.path.join(BUNDLE_DIR, "models")
LOCALES_DIR = os.path.join(APP_DIR, "locales") if os.path.isdir(os.path.join(APP_DIR, "locales")) else os.path.join(BUNDLE_DIR, "locales")

CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
ROSTER_PATH = os.path.join(DATA_DIR, "roster.csv")
FACES_DIR = os.path.join(DATA_DIR, "faces")
DEFAULT_LOGS_DIR = os.path.join(DATA_DIR, "logs")


def ensure_data_dirs() -> None:
    """Create separated data directories and migrate legacy v4 files if present."""
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(FACES_DIR, exist_ok=True)
    os.makedirs(DEFAULT_LOGS_DIR, exist_ok=True)
    _migrate_legacy_files()


def _migrate_legacy_files() -> None:
    """Safely copy legacy root-level config/roster/faces into data/ on first v5 run."""
    legacy_cfg = os.path.join(APP_DIR, "config.json")
    if os.path.exists(legacy_cfg) and not os.path.exists(CONFIG_PATH):
        try:
            shutil.copy2(legacy_cfg, CONFIG_PATH)
        except Exception:
            pass

    legacy_roster = os.path.join(APP_DIR, "roster.csv")
    if os.path.exists(legacy_roster) and not os.path.exists(ROSTER_PATH):
        try:
            shutil.copy2(legacy_roster, ROSTER_PATH)
        except Exception:
            pass

    legacy_faces = os.path.join(APP_DIR, "faces")
    if os.path.isdir(legacy_faces) and not os.listdir(FACES_DIR):
        try:
            for item in os.listdir(legacy_faces):
                src = os.path.join(legacy_faces, item)
                dst = os.path.join(FACES_DIR, item)
                if os.path.isdir(src):
                    shutil.copytree(src, dst, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, dst)
        except Exception:
            pass


def log_dir_path(cfg: dict) -> str:
    """Resolve logs directory (relative paths live inside data/)."""
    p = (cfg.get("log_dir") or "logs").strip()
    if os.path.isabs(p):
        return p
    return os.path.join(DATA_DIR, p)


def snapshots_dir_path(cfg: dict) -> str:
    return os.path.join(log_dir_path(cfg), "snapshots")


def reports_dir_path(cfg: dict) -> str:
    return os.path.join(log_dir_path(cfg), "reports")


def model_file_path(rel_or_abs: str) -> str:
    if os.path.isabs(rel_or_abs):
        return rel_or_abs
    return os.path.join(APP_DIR, rel_or_abs)
