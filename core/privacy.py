# -*- coding: utf-8 -*-
"""Privacy protection filter for live preview and saved snapshots.

Modes:
  - "off":           Original camera frame
  - "blur_faces":    Gaussian blur over every detected face/head region
  - "skeleton_only": Dark privacy canvas showing only skeletons & status frames
"""

from __future__ import annotations

import cv2
import numpy as np

# COCO 17-keypoint skeleton edges (used by YOLO11-pose & mapped MediaPipe pose)
COCO_SKELETON_EDGES = [
    (0, 1), (0, 2), (1, 3), (2, 4),          # Head
    (5, 6), (5, 7), (7, 9), (6, 8), (8, 10), # Arms
    (5, 11), (6, 12), (11, 12),              # Torso
    (11, 13), (13, 15), (12, 14), (14, 16),  # Legs
]


def draw_skeleton_on_frame(frame_bgr: np.ndarray, detections: list[dict]) -> np.ndarray:
    """Draw sleek Apple-style skeleton lines on a BGR frame."""
    for det in detections:
        kpts = det.get("skeleton")
        if not kpts:
            continue
        ok = det.get("ok", True)
        line_col = (130, 220, 90) if ok else (90, 95, 255)   # BGR: Apple green / Apple red
        dot_col = (245, 248, 255)
        for i, j in COCO_SKELETON_EDGES:
            if i < len(kpts) and j < len(kpts):
                x1, y1, c1 = kpts[i]
                x2, y2, c2 = kpts[j]
                if c1 > 0.35 and c2 > 0.35:
                    cv2.line(frame_bgr, (int(x1), int(y1)), (int(x2), int(y2)),
                             line_col, 2, cv2.LINE_AA)
        for x, y, c in kpts:
            if c > 0.35:
                cv2.circle(frame_bgr, (int(x), int(y)), 3, dot_col, -1, cv2.LINE_AA)
    return frame_bgr


def apply_privacy_filter(frame_bgr: np.ndarray, res: dict, cfg: dict) -> np.ndarray:
    """Apply configured privacy filter to a BGR frame (returns a new array if modified)."""
    privacy = cfg.get("privacy") or {}
    mode = privacy.get("mode", "off")
    if mode == "off":
        return frame_bgr

    h, w = frame_bgr.shape[:2]
    dets = res.get("detections") or []

    if mode == "blur_faces":
        out = frame_bgr.copy()
        ksize = int(privacy.get("blur_strength", 35))
        if ksize % 2 == 0:
            ksize += 1
        ksize = max(15, min(99, ksize))
        for det in dets:
            x, y, bw, bh = det["bbox"]
            pad_x, pad_y = bw * 0.15, bh * 0.15
            x0 = max(0, int(x - pad_x))
            y0 = max(0, int(y - pad_y))
            x1 = min(w, int(x + bw + pad_x))
            y1 = min(h, int(y + bh + pad_y))
            if x1 - x0 >= 8 and y1 - y0 >= 8:
                roi = out[y0:y1, x0:x1]
                out[y0:y1, x0:x1] = cv2.GaussianBlur(roi, (ksize, ksize), 0)
        return out

    if mode == "skeleton_only":
        # Sleek dark graphite canvas with subtle architectural grid
        canvas = np.full((h, w, 3), (24, 22, 20), dtype=np.uint8)
        step = max(40, w // 20)
        grid_col = (38, 36, 34)
        for gx in range(0, w, step):
            cv2.line(canvas, (gx, 0), (gx, h), grid_col, 1)
        for gy in range(0, h, step):
            cv2.line(canvas, (0, gy), (w, gy), grid_col, 1)
        draw_skeleton_on_frame(canvas, dets)
        # For MediaPipe face-only detections without full body skeleton, draw an anonymized head silhouette
        for det in dets:
            if not det.get("skeleton"):
                x, y, bw, bh = det["bbox"]
                cx, cy = int(x + bw / 2), int(y + bh / 2)
                rx, ry = max(8, int(bw * 0.42)), max(10, int(bh * 0.48))
                col = (120, 210, 90) if det.get("ok", True) else (85, 85, 250)
                cv2.ellipse(canvas, (cx, cy), (rx, ry), 0, 0, 360, col, 2, cv2.LINE_AA)
                # Subtle shoulder arc
                cv2.ellipse(canvas, (cx, int(y + bh * 1.45)),
                            (int(bw * 0.85), int(bh * 0.5)), 0, 195, 345,
                            col, 2, cv2.LINE_AA)
        return canvas

    return frame_bgr
