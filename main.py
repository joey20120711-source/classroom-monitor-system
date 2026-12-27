# -*- coding: utf-8 -*-
"""Classroom Monitor v5.0 — Clean modular entry point.

Usage:
  python main.py                    Launch Apple-style desktop GUI
  python main.py --image photo.jpg  Analyze a single image
  python main.py --video clip.mp4   Analyze a recorded video (video-time accurate)
  python main.py --selftest         Run component self-check
"""

from __future__ import annotations

import argparse
import os
import sys

if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from core import APP_VERSION
from core.config import load_config
from core.i18n import available_languages, tr
from core.paths import ensure_data_dirs


def run_image(path: str, out: str | None) -> None:
    import cv2
    import numpy as np
    from core.camera import draw_frame
    from core.detector import BehaviorEngine

    cfg = load_config()
    data = np.fromfile(path, dtype=np.uint8)
    frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if frame is None:
        print(f"Cannot read image: {path}")
        sys.exit(1)
    engine = BehaviorEngine(cfg)
    res = engine.process(frame)
    pil = draw_frame(frame, res, cfg)
    out = out or (os.path.splitext(path)[0] + "_detected.jpg")
    pil.save(out, quality=92)
    engine.close()
    print(f"Saved: {out} (faces={res['faces']}, focus={res['focus_rate']}%)")


def run_video(path: str, out: str | None) -> None:
    import cv2
    import numpy as np
    from core.camera import draw_frame, open_video_any
    from core.detector import BehaviorEngine

    cfg = load_config()
    cap = open_video_any(path)
    if not cap.isOpened():
        print(f"Cannot open video: {path}")
        sys.exit(1)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    out = out or (os.path.splitext(path)[0] + "_detected.mp4")
    writer = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    engine = BehaviorEngine(cfg)
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        idx += 1
        # Video-time accurate timestamp (fixes v4.6 wall-clock bug)
        res = engine.process(frame, ts=idx / max(fps, 1.0))
        pil = draw_frame(frame, res, cfg)
        writer.write(cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR))
    cap.release()
    writer.release()
    engine.close()
    print(f"Saved: {out} ({idx} frames)")


def run_selftest() -> None:
    ensure_data_dirs()
    cfg = load_config()
    langs = available_languages()
    print(f"Classroom Monitor v{APP_VERSION}")
    print(f"Locales loaded ({len(langs)}): {', '.join(langs.keys())}")
    for mod in ("cv2", "mediapipe", "PIL", "docx", "openpyxl", "reportlab", "onnxruntime", "websocket"):
        try:
            __import__(mod)
            print(f"  [OK]   {mod}")
        except Exception:
            print(f"  [OPT]  {mod} (optional / not installed)")
    print("SELFTEST COMPLETE")


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Classroom Monitor v{APP_VERSION}")
    parser.add_argument("--image", help="Detect a single image")
    parser.add_argument("--video", help="Detect a video file")
    parser.add_argument("--out", help="Output path")
    parser.add_argument("--selftest", action="store_true", help="Component self-check")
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

    import tkinter as tk
    from ui.app import ClassroomMonitorApp

    root = tk.Tk()
    try:
        root.tk.call("tk", "scaling", 1.25)
    except Exception:
        pass
    ClassroomMonitorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
