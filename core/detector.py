# -*- coding: utf-8 -*-
"""Unified classroom behavior detection engine (v5.0).

Key upgrades over v4.6:
  1. Switchable AI engine: MediaPipe (Lite / Full pose precision) OR YOLO11-Pose (ONNX Runtime)
     with automatic graceful fallback.
  2. External timestamp support (`ts=`) so offline recorded video analysis uses video-time
     rather than wall-clock time (fixes distorted durations & cooldowns).
  3. Combined IoU + centroid persistence tracker (15s retention) to prevent ID/baseline resets.
  4. Per-frame classroom focus_rate (0..100%) for live sparkline & post-class reports.
"""

from __future__ import annotations

import importlib
import os
import time
import cv2
import numpy as np

from core.config import DEFAULT_THRESHOLDS
from core.i18n import tr, labels_for
from core.paths import MODELS_DIR
from core.tracker import StudentTracker, match_score
from core.yolo_pose import YoloPoseEngine

# MediaPipe landmark indices
NOSE_TIP = 1
CHIN = 152
FOREHEAD = 10
LIP_TOP = 13
LIP_BOTTOM = 14
MOUTH_L = 78
MOUTH_R = 308
LEFT_EYE = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33, 160, 158, 133, 153, 144]
FACE_OVAL = [
    10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288,
    397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
    172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109,
]


def _dist(a, b) -> float:
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


def _ear(pts, idx) -> float:
    a = _dist(pts[idx[1]], pts[idx[5]])
    b = _dist(pts[idx[2]], pts[idx[4]])
    c = _dist(pts[idx[0]], pts[idx[3]])
    return (a + b) / (2.0 * max(c, 1e-6))


def analyze_face(pts) -> dict:
    xs = [pts[i][0] for i in FACE_OVAL]
    ys = [pts[i][1] for i in FACE_OVAL]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    bbox = (x0, y0, x1 - x0, y1 - y0)

    eye_cx = (pts[33][0] + pts[263][0]) / 2.0
    face_w = abs(pts[454][0] - pts[234][0]) + 1e-6
    yaw_r = (pts[NOSE_TIP][0] - eye_cx) / (0.5 * face_w)

    face_h = max(pts[CHIN][1] - pts[FOREHEAD][1], 1e-6)
    pitch_r = (pts[CHIN][1] - pts[NOSE_TIP][1]) / face_h

    ear = (_ear(pts, LEFT_EYE) + _ear(pts, RIGHT_EYE)) / 2.0
    mar = _dist(pts[LIP_TOP], pts[LIP_BOTTOM]) / max(_dist(pts[MOUTH_L], pts[MOUTH_R]), 1e-6)
    eyes = (pts[33], pts[263])
    return {
        "bbox": bbox, "yaw_r": yaw_r, "pitch_r": pitch_r,
        "ear": ear, "mar": mar, "eyes": eyes,
    }


def hand_features(hand_lms_list, bbox, w: int, h: int):
    fx, fy, fbw, fbh = bbox
    fcx, fcy = fx + fbw / 2.0, fy + fbh / 2.0
    best = None
    best_d = float("inf")
    for hl in hand_lms_list:
        xs = [p.x * w for p in hl.landmark]
        ys = [p.y * h for p in hl.landmark]
        hcx, hcy = sum(xs) / len(xs), sum(ys) / len(ys)
        d = (hcx - fcx) ** 2 + (hcy - fcy) ** 2
        if d < best_d:
            best_d = d
            best = (hl, xs, ys)
    if best is None:
        return False, 0.0, None, False
    _hl, xs, ys = best
    x0, x1 = fx - 0.4 * fbw, fx + 1.4 * fbw
    y0, y1 = fy - 0.6 * fbh, fy + 1.5 * fbh
    near = sum(1 for px, py in zip(xs, ys) if x0 <= px <= x1 and y0 <= py <= y1) >= 5
    hx0, hx1, hy0, hy1 = min(xs), max(xs), min(ys), max(ys)
    ix = max(0.0, min(hx1, fx + fbw) - max(hx0, fx))
    iy = max(0.0, min(hy1, fy + fbh) - max(hy0, fy))
    overlap = (ix * iy) / max((hx1 - hx0) * (hy1 - hy0), 1e-6)
    wrist = (xs[0], ys[0])
    mx0, mx1 = fx + 0.10 * fbw, fx + 0.90 * fbw
    my0, my1 = fy + 0.45 * fbh, fy + 1.35 * fbh
    mouth_pts = sum(1 for px, py in zip(xs, ys) if mx0 <= px <= mx1 and my0 <= py <= my1)
    wrist_in = mx0 <= wrist[0] <= mx1 and my0 <= wrist[1] <= my1
    hand_mouth = mouth_pts >= 2 or (wrist_in and mouth_pts >= 1)
    return near, overlap, wrist, hand_mouth


def _faces_close(a, b, ratio: float) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    d = float(np.hypot((ax + aw / 2.0) - (bx + bw / 2.0), (ay + ah / 2.0) - (by + bh / 2.0)))
    return d < ratio * max(aw, bw)


def _box_overlap(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    aa = max((a[2] - a[0]) * (a[3] - a[1]), 1e-6)
    bb = max((b[2] - b[0]) * (b[3] - b[1]), 1e-6)
    return inter / min(aa, bb)


def _select_face_boxes(detections, dw: int, dh: int, max_faces: int):
    kept, skipped = [], 0
    if not detections:
        return kept, skipped
    ordered = sorted(
        detections,
        key=lambda d: -(d.location_data.relative_bounding_box.width
                        * d.location_data.relative_bounding_box.height),
    )
    for det in ordered:
        bb = det.location_data.relative_bounding_box
        box = (bb.xmin * dw, bb.ymin * dh, (bb.xmin + bb.width) * dw, (bb.ymin + bb.height) * dh)
        if box[2] - box[0] < 45 or box[3] - box[1] < 45:
            skipped += 1
            continue
        if any(_box_overlap(box, k) > 0.4 for k in kept):
            skipped += 1
            continue
        if len(kept) >= max_faces:
            skipped += 1
            continue
        kept.append(box)
    return kept, skipped


def pose_models_ready() -> bool:
    """Check both mediapipe internal modules/ and local models/ directory."""
    local_ok = all(
        os.path.exists(os.path.join(MODELS_DIR, f))
        for f in ("pose_detection.tflite", "pose_landmark_lite.tflite")
    )
    if local_ok:
        return True
    try:
        import mediapipe as mp
        base = os.path.dirname(os.path.abspath(mp.__file__))
        need = [
            "modules/pose_landmark/pose_landmark_lite.tflite",
            "modules/pose_detection/pose_detection.tflite",
        ]
        return all(os.path.exists(os.path.join(base, n)) for n in need)
    except Exception:
        return False


class BehaviorEngine:
    """Unified detection engine supporting MediaPipe (Lite/Full) & YOLO11-Pose (ONNX)."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        ai_cfg = cfg.get("ai") or {}
        self.requested_engine = ai_cfg.get("engine", "mediapipe")
        self.pose_precision = ai_cfg.get("pose_precision", "lite")
        self.active_engine = "mediapipe"

        self.yolo: YoloPoseEngine | None = None
        if self.requested_engine == "yolo11_pose":
            yolo = YoloPoseEngine(
                model_path=ai_cfg.get("yolo_model_path", "models/yolo11n-pose.onnx"),
                imgsz=int(ai_cfg.get("yolo_imgsz", 640)),
                conf=float(ai_cfg.get("yolo_conf", 0.35)),
                iou_th=float(ai_cfg.get("yolo_iou", 0.45)),
            )
            if yolo.ready:
                self.yolo = yolo
                self.active_engine = "yolo11_pose"

        # MediaPipe components (always loaded if active_engine == mediapipe, or needed for rollcall)
        self.face_detector = None
        self.face_mesh = None
        self.hands = None
        self.pose = None
        self._init_mediapipe()

        self.trackers: list[StudentTracker] = []
        self.next_fid = 1
        self._face_idx = 0
        self.no_face_since: float | None = None
        self.leave_active = False
        self.leave_since = 0.0
        self.face_hidden_active = False
        self.face_hidden_since = 0.0
        self.last_face_ts: float | None = None
        self.multi_active = False
        self._multi_since: float | None = None
        self._fps = 12.0
        self._last_t: float | None = None

    def _init_mediapipe(self) -> None:
        try:
            mp_fd = importlib.import_module("mediapipe.python.solutions.face_detection")
            mp_fm = importlib.import_module("mediapipe.python.solutions.face_mesh")
            mp_hd = importlib.import_module("mediapipe.python.solutions.hands")
            mp_ps = importlib.import_module("mediapipe.python.solutions.pose")
        except Exception:
            return
        self.face_detector = mp_fd.FaceDetection(model_selection=1, min_detection_confidence=0.35)
        self.face_mesh = mp_fm.FaceMesh(
            max_num_faces=1, refine_landmarks=False,
            min_detection_confidence=0.35, min_tracking_confidence=0.5,
        )
        self.hands = mp_hd.Hands(
            static_image_mode=False, max_num_hands=4, model_complexity=0,
            min_detection_confidence=0.5, min_tracking_confidence=0.5,
        )
        # Model precision switch: lite (0) vs full (1)
        complexity = 1 if self.pose_precision == "full" else 0
        if pose_models_ready():
            try:
                self.pose = mp_ps.Pose(
                    static_image_mode=False, model_complexity=complexity,
                    min_detection_confidence=0.5, min_tracking_confidence=0.5,
                )
            except Exception:
                self.pose = None

    def close(self) -> None:
        for comp in (self.face_detector, self.face_mesh, self.hands, self.pose):
            if comp is not None:
                try:
                    comp.close()
                except Exception:
                    pass

    def _th(self) -> dict:
        base = dict(DEFAULT_THRESHOLDS)
        base.update(self.cfg.get("thresholds") or {})
        base.update((self.cfg.get("modes") or {}).get(self.cfg.get("mode", "exam"), {}))
        s = float(self.cfg.get("sensitivity", 7))
        k = max(0.5, 1.7 - 0.1 * s)
        th = {}
        for key in ("yaw_threshold", "pitch_mild_gap", "pitch_deep_gap", "ear_threshold", "mar_threshold"):
            th[key] = float(base.get(key, 0.25)) * k
        for key in DEFAULT_THRESHOLDS:
            if key not in th:
                th[key] = float(base.get(key, 2.0))
        th["eat_enabled"] = bool(self.cfg.get("eat_detection", False))
        return th

    def _labels(self) -> dict:
        mode = self.cfg.get("mode", "exam")
        if mode == "rollcall":
            return {"_dur": tr(self.cfg, "dur_seconds")}
        l = labels_for(self.cfg, mode)
        l["_dur"] = tr(self.cfg, "dur_seconds")
        return l

    def _detect_mediapipe(self, det_frame, th, rollcall: bool):
        dh, dw = det_frame.shape[:2]
        if self.face_detector is None:
            return [], [], None, False

        rgb = cv2.cvtColor(det_frame, cv2.COLOR_BGR2RGB)
        rgb.flags.writeable = False
        res = self.face_detector.process(rgb)
        boxes, skipped = _select_face_boxes(res.detections, dw, dh, int(self.cfg.get("max_faces", 30)))

        batch_size = int(self.cfg.get("batch_size", 12))
        stagger = (not rollcall) and batch_size > 0 and len(boxes) > batch_size
        crowd_note = None
        if stagger:
            self._face_idx %= len(boxes)
            idxs = list(range(self._face_idx, min(self._face_idx + batch_size, len(boxes))))
            if len(idxs) < batch_size:
                idxs += list(range(0, batch_size - len(idxs)))
            self._face_idx = (self._face_idx + batch_size) % len(boxes)
            crowd_note = tr(self.cfg, "crowd_rotating", len(boxes), batch_size)
        else:
            idxs = list(range(len(boxes)))
        if skipped > 0:
            crowd_note = tr(self.cfg, "crowd_skipped", skipped)

        faces = []
        for idx in idxs:
            box = boxes[idx]
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            size = max(box[2] - box[0], box[3] - box[1]) * 1.9
            x0, y0 = max(0, int(cx - size / 2)), max(0, int(cy - size / 2))
            x1, y1 = min(dw, int(cx + size / 2)), min(dh, int(cy + size / 2))
            if x1 - x0 < 40 or y1 - y0 < 40:
                continue
            crop = det_frame[y0:y1, x0:x1]
            mr = self.face_mesh.process(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
            if not mr.multi_face_landmarks:
                continue
            lms = mr.multi_face_landmarks[0]
            cw, ch = x1 - x0, y1 - y0
            pts = [(x0 + p.x * cw, y0 + p.y * ch) for p in lms.landmark]
            f = analyze_face(pts)
            f["face_cy"] = f["bbox"][1] + f["bbox"][3] / 2.0
            f["face_h"] = f["bbox"][3]
            faces.append(f)

        if not rollcall and faces and self.hands is not None:
            hw = min(int(self.cfg.get("hand_width", 640)), dw)
            hand_frame = cv2.resize(det_frame, (hw, max(1, int(dh * hw / dw)))) if hw < dw else det_frame
            hs = self.hands.process(cv2.cvtColor(hand_frame, cv2.COLOR_BGR2RGB))
            hand_lms = hs.multi_hand_landmarks or []
            for det in faces:
                near, overlap, wrist, hand_mouth = hand_features(hand_lms, det["bbox"], dw, dh)
                det["hand_near"] = near
                det["hand_overlap"] = overlap
                det["hand_wrist"] = wrist
                det["hand_mouth"] = hand_mouth

        body_present = False
        if not boxes and not rollcall and self.pose is not None:
            try:
                pr = self.pose.process(cv2.cvtColor(det_frame, cv2.COLOR_BGR2RGB))
                if pr.pose_landmarks:
                    lm = pr.pose_landmarks.landmark
                    body_present = lm[11].visibility > 0.5 and lm[12].visibility > 0.5
            except Exception:
                body_present = False

        return boxes, faces, crowd_note, body_present

    def process(self, frame_bgr: np.ndarray, ts: float | None = None) -> dict:
        """Process one BGR frame. Pass `ts` (seconds) for offline video analysis."""
        now_ts = float(ts) if ts is not None else time.time()
        if self._last_t is not None:
            dt = max(now_ts - self._last_t, 1e-3)
            self._fps = 0.9 * self._fps + 0.1 * min(1.0 / dt, 60.0)
        self._last_t = now_ts
        fps = self._fps

        h, w = frame_bgr.shape[:2]
        dw = min(int(self.cfg.get("detect_width", 1280)), max(w, 1))
        scale = dw / float(w)
        dh = max(1, int(h * scale))
        det_frame = cv2.resize(frame_bgr, (dw, dh)) if dw != w else frame_bgr

        th = self._th()
        rollcall = self.cfg.get("mode") == "rollcall"

        if self.active_engine == "yolo11_pose" and self.yolo is not None and not rollcall:
            faces = self.yolo.infer(det_frame, max_people=int(self.cfg.get("max_faces", 30)))
            boxes = [f["bbox"] for f in faces]
            crowd_note = None
            body_present = False
        else:
            boxes, faces, crowd_note, body_present = self._detect_mediapipe(det_frame, th, rollcall)

        if rollcall:
            detections = []
            for i, f in enumerate(faces):
                x, y, bw, bh = f["bbox"]
                (ex0, ey0), (ex1, ey1) = f["eyes"]
                detections.append({
                    "bbox": (x / scale, y / scale, bw / scale, bh / scale),
                    "eyes": ((ex0 / scale, ey0 / scale), (ex1 / scale, ey1 / scale)),
                    "ok": True, "labels": [], "fid": i + 1,
                })
            return {
                "detections": detections, "global_alerts": [], "events": [],
                "fps": fps, "faces": len(detections), "focus_rate": 100.0,
                "ts": now_ts, "engine": self.active_engine,
            }

        # Multi-person closeness check
        multi_flags = [False] * len(faces)
        for i in range(len(faces)):
            for j in range(i + 1, len(faces)):
                if _faces_close(faces[i]["bbox"], faces[j]["bbox"], th["multi_dist_ratio"]):
                    multi_flags[i] = True
                    multi_flags[j] = True
        multi_close = any(multi_flags)
        for idx, f in enumerate(faces):
            f["multi"] = multi_flags[idx]

        labels = self._labels()
        detections: list[dict] = []
        events: list[dict] = []
        used_trackers: set[int] = set()

        for det in faces:
            best_score, best_tr = 0.0, None
            for trk in self.trackers:
                if trk.fid in used_trackers or trk.last_bbox is None:
                    continue
                sc = match_score(trk.last_bbox, det["bbox"])
                if sc > best_score:
                    best_score, best_tr = sc, trk
            if best_tr is not None and best_score > 0.35:
                used_trackers.add(best_tr.fid)
                out, evs = best_tr.update(det, th, labels, now_ts)
            else:
                trk = StudentTracker(self.next_fid)
                self.next_fid += 1
                self.trackers.append(trk)
                used_trackers.add(trk.fid)
                out, evs = trk.update(det, th, labels, now_ts)
            detections.append(out)
            events += [e for e in evs if e.get("key") != "multi"]

        # Keep trackers alive for 15s so lying/ducking doesn't reset personal baseline
        self.trackers = [trk for trk in self.trackers if now_ts - trk.last_seen <= 15.0]

        # Time-based global closeness event
        if multi_close:
            if self._multi_since is None:
                self._multi_since = now_ts
            elif not self.multi_active and now_ts - self._multi_since >= th["multi_duration"]:
                self.multi_active = True
                events.append({
                    "event": "start", "label": labels.get("multi", "兩人靠攏"),
                    "key": "multi", "ts": now_ts, "fid": 0,
                })
        else:
            self._multi_since = None
            if self.multi_active:
                self.multi_active = False
                events.append({
                    "event": "end", "label": labels.get("multi", "兩人靠攏"),
                    "key": "multi", "ts": now_ts, "fid": 0, "detail": "",
                })

        # Global no-face checks (head hidden vs left seat)
        global_alerts = []
        if not boxes:
            recently_tracked = self.last_face_ts is not None and now_ts - self.last_face_ts < 30
            if body_present and recently_tracked:
                if self.no_face_since is None:
                    self.no_face_since = now_ts
                elif not self.face_hidden_active and now_ts - self.no_face_since >= th["face_hidden_duration"]:
                    self.face_hidden_active = True
                    self.face_hidden_since = now_ts
                    events.append({
                        "event": "start", "label": tr(self.cfg, "lab_face_hidden"),
                        "key": "face_hidden", "ts": now_ts, "fid": 0,
                    })
                if self.face_hidden_active:
                    global_alerts.append(tr(self.cfg, "lab_face_hidden"))
            else:
                if self.no_face_since is None:
                    self.no_face_since = now_ts
                elif not self.leave_active and now_ts - self.no_face_since >= th["leave_duration"]:
                    self.leave_active = True
                    self.leave_since = now_ts
                    events.append({
                        "event": "start", "label": tr(self.cfg, "lab_leave"),
                        "key": "leave", "ts": now_ts, "fid": 0,
                    })
                if self.leave_active:
                    global_alerts.append(tr(self.cfg, "lab_leave"))
        else:
            self.last_face_ts = now_ts
            self.no_face_since = None
            if self.face_hidden_active:
                self.face_hidden_active = False
                events.append({
                    "event": "end", "label": tr(self.cfg, "lab_face_hidden"),
                    "key": "face_hidden", "ts": now_ts, "fid": 0,
                    "detail": tr(self.cfg, "dur_seconds", now_ts - self.face_hidden_since),
                })
            if self.leave_active:
                self.leave_active = False
                events.append({
                    "event": "end", "label": tr(self.cfg, "lab_leave"),
                    "key": "leave", "ts": now_ts, "fid": 0,
                    "detail": tr(self.cfg, "dur_seconds", now_ts - self.leave_since),
                })

        # Scale detections & skeletons back to original image coordinates
        for d in detections:
            x, y, bw, bh = d["bbox"]
            d["bbox"] = (x / scale, y / scale, bw / scale, bh / scale)
            if d.get("skeleton"):
                d["skeleton"] = [(kx / scale, ky / scale, kc) for kx, ky, kc in d["skeleton"]]

        # Compute classroom focus rate (%)
        if detections:
            focused = sum(1 for d in detections if d["ok"])
            focus_rate = round(100.0 * focused / len(detections), 1)
        elif global_alerts:
            focus_rate = 0.0
        else:
            focus_rate = 100.0

        return {
            "detections": detections,
            "global_alerts": global_alerts,
            "events": events,
            "fps": fps,
            "faces": len(detections),
            "focus_rate": focus_rate,
            "ts": now_ts,
            "crowd_note": crowd_note,
            "engine": self.active_engine,
        }
