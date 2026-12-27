# -*- coding: utf-8 -*-
"""YOLO11-Pose ONNX Runtime multi-person inference engine.

Single forward pass detects dozens of students' bounding boxes + 17 COCO
keypoints simultaneously on CPU (or DirectML GPU if available).
"""

from __future__ import annotations

import os
import cv2
import numpy as np

from core.paths import model_file_path


def _letterbox(img: np.ndarray, new_size: int = 640) -> tuple[np.ndarray, float, tuple[int, int]]:
    h, w = img.shape[:2]
    r = min(new_size / h, new_size / w)
    nw, nh = int(round(w * r)), int(round(h * r))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    dw, dh = (new_size - nw) // 2, (new_size - nh) // 2
    canvas = np.full((new_size, new_size, 3), 114, dtype=np.uint8)
    canvas[dh:dh + nh, dw:dw + nw] = resized
    return canvas, r, (dw, dh)


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_th: float) -> list[int]:
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        ov = inter / np.maximum(areas[i] + areas[order[1:]] - inter, 1e-6)
        order = order[np.where(ov <= iou_th)[0] + 1]
    return keep


class YoloPoseEngine:
    """ONNX Runtime wrapper for YOLO11-pose (yolo11n-pose.onnx / yolo11s-pose.onnx)."""

    def __init__(self, model_path: str, imgsz: int = 640, conf: float = 0.35, iou_th: float = 0.45):
        self.model_path = model_file_path(model_path)
        self.imgsz = int(imgsz)
        self.conf = float(conf)
        self.iou_th = float(iou_th)
        self.session = None
        self.input_name = None
        self.error = None
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.model_path):
            self.error = f"Model not found: {self.model_path}"
            return
        try:
            import onnxruntime as ort
            providers = [p for p in ("DmlExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider")
                         if p in ort.get_available_providers()]
            self.session = ort.InferenceSession(self.model_path, providers=providers or ["CPUExecutionProvider"])
            self.input_name = self.session.get_inputs()[0].name
        except Exception as exc:
            self.error = str(exc)
            self.session = None

    @property
    def ready(self) -> bool:
        return self.session is not None

    def infer(self, frame_bgr: np.ndarray, max_people: int = 60) -> list[dict]:
        """Run single-shot multi-person pose inference. Returns tracker-ready face/body dicts."""
        if not self.ready:
            return []
        h, w = frame_bgr.shape[:2]
        lb, ratio, (pad_w, pad_h) = _letterbox(frame_bgr, self.imgsz)
        blob = cv2.cvtColor(lb, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        blob = np.transpose(blob, (2, 0, 1))[None, ...]  # (1, 3, H, W)

        outputs = self.session.run(None, {self.input_name: blob})
        pred = outputs[0]
        if pred.ndim == 3:
            pred = pred[0]
        # YOLO11-pose output shape is (56, N) -> transpose to (N, 56)
        if pred.shape[0] == 56 and pred.shape[1] != 56:
            pred = pred.T

        scores = pred[:, 4]
        mask = scores >= self.conf
        pred = pred[mask]
        scores = scores[mask]
        if len(pred) == 0:
            return []

        cx, cy, bw, bh = pred[:, 0], pred[:, 1], pred[:, 2], pred[:, 3]
        x1 = (cx - bw / 2 - pad_w) / ratio
        y1 = (cy - bh / 2 - pad_h) / ratio
        x2 = (cx + bw / 2 - pad_w) / ratio
        y2 = (cy + bh / 2 - pad_h) / ratio
        boxes = np.stack([x1, y1, x2, y2], axis=1)

        keep = _nms(boxes, scores, self.iou_th)[:max_people]
        results = []
        for idx in keep:
            row = pred[idx]
            bx1, by1, bx2, by2 = boxes[idx]
            raw_kpts = row[5:56].reshape(17, 3)
            kpts = []
            for kx, ky, kc in raw_kpts:
                rx = float(np.clip((kx - pad_w) / ratio, 0, w))
                ry = float(np.clip((ky - pad_h) / ratio, 0, h))
                kpts.append((rx, ry, float(kc)))

            det = self._analyze_skeleton(kpts, (bx1, by1, bx2, by2))
            if det is not None:
                results.append(det)
        return results

    @staticmethod
    def _analyze_skeleton(kpts: list[tuple[float, float, float]], body_box) -> dict | None:
        """Convert 17 COCO keypoints into head bbox, yaw/pitch, lying, hand_raise, hand_near."""
        nose, l_eye, r_eye, l_ear, r_ear = kpts[0], kpts[1], kpts[2], kpts[3], kpts[4]
        l_sh, r_sh = kpts[5], kpts[6]
        l_wr, r_wr = kpts[9], kpts[10]

        head_pts = [p for p in (nose, l_eye, r_eye, l_ear, r_ear) if p[2] > 0.30]
        if not head_pts:
            return None

        xs = [p[0] for p in head_pts]
        ys = [p[1] for p in head_pts]
        sh_w = float(np.hypot(l_sh[0] - r_sh[0], l_sh[1] - r_sh[1])) if (l_sh[2] > 0.3 and r_sh[2] > 0.3) else 0.0
        est_hw = max(max(xs) - min(xs), sh_w * 0.45, 36.0)
        est_hh = est_hw * 1.15
        hcx = sum(xs) / len(xs)
        hcy = sum(ys) / len(ys)
        head_bbox = (hcx - est_hw / 2, hcy - est_hh / 2, est_hw, est_hh)

        # Yaw estimate from nose vs eye midpoint
        yaw_r = 0.0
        if nose[2] > 0.35 and l_eye[2] > 0.35 and r_eye[2] > 0.35:
            eye_cx = (l_eye[0] + r_eye[0]) / 2.0
            yaw_r = (nose[0] - eye_cx) / max(0.5 * est_hw, 1.0)

        # Pitch & lying estimate from nose relative to shoulder line
        pitch_r = 0.50
        pose_lying = False
        if nose[2] > 0.35 and l_sh[2] > 0.3 and r_sh[2] > 0.3:
            sh_y = (l_sh[1] + r_sh[1]) / 2.0
            neck_gap = (sh_y - nose[1]) / max(est_hh, 1.0)
            # Upright sitting typically has neck_gap ~ 0.6..1.1; deep head-down/lying <= 0.25
            pitch_r = float(np.clip(0.15 + 0.45 * neck_gap, 0.15, 0.65))
            pose_lying = neck_gap < 0.18

        # Hand raise (wrist clearly above nose/eyes) & hand near face/desk
        hand_raise = False
        hand_near = False
        hand_wrist = None
        for wr in (l_wr, r_wr):
            if wr[2] <= 0.35:
                continue
            if wr[1] < hcy - est_hh * 0.45:
                hand_raise = True
            dist = float(np.hypot(wr[0] - hcx, wr[1] - hcy))
            if dist < est_hw * 1.6 and not hand_raise:
                hand_near = True
                hand_wrist = (wr[0], wr[1])

        eyes = ((l_eye[0], l_eye[1]), (r_eye[0], r_eye[1]))
        return {
            "bbox": head_bbox,
            "yaw_r": yaw_r,
            "pitch_r": pitch_r,
            "ear": 0.30,
            "mar": 0.10,
            "eyes": eyes,
            "face_cy": hcy,
            "face_h": est_hh,
            "pose_lying": pose_lying,
            "hand_raise": hand_raise,
            "hand_near": hand_near,
            "hand_overlap": 0.0,
            "hand_wrist": hand_wrist,
            "hand_mouth": False,
            "skeleton": kpts,
        }
