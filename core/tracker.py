# -*- coding: utf-8 -*-
"""Persistent multi-student tracker with personal posture baseline adaptation."""

from __future__ import annotations

from collections import deque
import numpy as np


def iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / max(aw * ah + bw * bh - inter, 1e-6)


def centroid_similarity(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """Normalized centroid proximity in [0, 1], resilient to temporary head drop/lying."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    acx, acy = ax + aw / 2.0, ay + ah / 2.0
    bcx, bcy = bx + bw / 2.0, by + bh / 2.0
    dist = float(np.hypot(acx - bcx, acy - bcy))
    scale = max(aw, ah, bw, bh, 1.0)
    return max(0.0, 1.0 - dist / (2.2 * scale))


def match_score(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    return 0.65 * iou(a, b) + 0.35 * centroid_similarity(a, b)


class StudentTracker:
    """Tracks one student across frames with adaptive posture baseline and time-based alerts."""

    def __init__(self, fid: int):
        self.fid = fid
        self.cond_since: dict[str, float] = {}
        self.mouth_hist: deque = deque()
        self.mar_hist: deque = deque()
        self.pitch_hist: deque = deque()
        self.wrist_hist: deque = deque()
        self.last_bbox: tuple[float, float, float, float] | None = None
        self.grace_until: dict[str, float] = {}
        self.alerts: set[str] = set()
        self.alert_since: dict[str, float] = {}
        self.alert_last_end: dict[str, float] = {}
        self.mild_since: float | None = None
        self.support_since: float | None = None
        self.last_seen: float = 0.0
        # Personal adaptive baselines
        self.pitch_base: float | None = None
        self.yaw_base: float | None = None
        self.face_y_base: float | None = None

    @staticmethod
    def _prune(dq: deque, ts: float, age: float) -> None:
        while dq and ts - dq[0][0] > age:
            dq.popleft()

    def update(self, det: dict, th: dict, labels: dict, ts: float) -> tuple[dict, list[dict]]:
        self.last_seen = ts
        self.last_bbox = det["bbox"]
        yaw = float(det.get("yaw_r", 0.0))
        pitch = float(det.get("pitch_r", 0.5))

        # ---- Personal posture baseline adaptation ----
        if self.pitch_base is None:
            self.pitch_base = pitch
        else:
            if pitch > self.pitch_base - th["pitch_mild_gap"] * 0.5:
                self.pitch_base = 0.95 * self.pitch_base + 0.05 * pitch
            self.pitch_base = max(0.42, min(0.62, self.pitch_base))

        if self.yaw_base is None:
            self.yaw_base = yaw
        else:
            if abs(yaw - self.yaw_base) < th["yaw_threshold"] * 0.8:
                self.yaw_base = 0.95 * self.yaw_base + 0.05 * yaw
            self.yaw_base = max(-0.15, min(0.15, self.yaw_base))

        # ---- Head down tiering ----
        delta = self.pitch_base - pitch
        deep_down = delta >= th["pitch_deep_gap"] and pitch < th["pitch_deep_abs"]
        mild_down = (not deep_down) and delta >= th["pitch_mild_gap"]
        if mild_down:
            if self.mild_since is None:
                self.mild_since = ts
        else:
            self.mild_since = None

        self.pitch_hist.append((ts, pitch))
        self._prune(self.pitch_hist, ts, 5.0)
        droop = sum(
            1 for _t, p in self.pitch_hist
            if p < self.pitch_base - th["pitch_mild_gap"] * 0.9
        ) / max(len(self.pitch_hist), 1)

        # ---- Lying on desk ----
        face_cy = det.get("face_cy")
        face_h = max(float(det.get("face_h", 1.0)), 1e-6)
        if face_cy is not None:
            if self.face_y_base is None:
                self.face_y_base = face_cy
            else:
                if (face_cy - self.face_y_base) / face_h < th["lie_drop_ratio"] * 0.5:
                    self.face_y_base = 0.95 * self.face_y_base + 0.05 * face_cy
            drop = max(0.0, (face_cy - self.face_y_base) / face_h)
        else:
            drop = 0.0
        lying = bool(det.get("pose_lying", False)) or drop >= th["lie_drop_ratio"]

        # ---- Hand / Phone vs Chin support ----
        hand_near = bool(det.get("hand_near", False))
        touching = float(det.get("hand_overlap", 0.0)) >= th["hand_touch_ratio"]
        wrist = det.get("hand_wrist")
        if wrist is not None:
            self.wrist_hist.append((ts, wrist))
        else:
            self.wrist_hist.clear()
        self._prune(self.wrist_hist, ts, 1.0)
        hand_moving = False
        fbw = max(det["bbox"][2], 1e-6)
        if len(self.wrist_hist) >= 5 and ts - self.wrist_hist[0][0] >= 0.3:
            arr = np.asarray([p for _t, p in self.wrist_hist], dtype=np.float64)
            std = float(arr.std(axis=0).mean())
            hand_moving = std > th["hand_move_std"] * fbw

        phone = hand_near and (not touching) and (delta >= th["pitch_mild_gap"] or hand_moving)
        supporting = hand_near and touching
        if supporting:
            if self.support_since is None:
                self.support_since = ts
        else:
            self.support_since = None

        ear = float(det.get("ear", 0.30))
        mar = float(det.get("mar", 0.10))

        conds = {
            "look_left": yaw < self.yaw_base - th["yaw_threshold"],
            "look_right": yaw > self.yaw_base + th["yaw_threshold"],
            "look_down_deep": deep_down and not lying,
            "eyes_closed": ear < th["ear_threshold"],
            "mouth_open": mar > th["mar_threshold"],
            "hand_face": phone,
            "lying": lying,
            "multi": bool(det.get("multi", False)),
        }
        for name, active in conds.items():
            if active:
                self.cond_since.setdefault(name, ts)
            else:
                self.cond_since.pop(name, None)

        # ---- Sliding window stats ----
        self.mouth_hist.append((ts, conds["mouth_open"]))
        self._prune(self.mouth_hist, ts, 5.0)
        mouth_ratio = 0.0
        if len(self.mouth_hist) >= 5:
            mouth_ratio = sum(1 for _t, v in self.mouth_hist if v) / len(self.mouth_hist)

        self.mar_hist.append((ts, mar))
        self._prune(self.mar_hist, ts, 5.0)
        if th.get("eat_enabled", False):
            chew = False
            if len(self.mar_hist) >= 10 and ts - self.mar_hist[0][0] >= 3.0:
                marrs = [m for _t, m in self.mar_hist]
                mean = sum(marrs) / len(marrs)
                std = (sum((m - mean) ** 2 for m in marrs) / len(marrs)) ** 0.5
                crosses = sum(
                    1 for i in range(1, len(marrs))
                    if (marrs[i - 1] - mean) * (marrs[i] - mean) < 0
                )
                chew = (th["chew_std_min"] <= std <= th["chew_std_max"]
                        and crosses >= th["chew_transitions"])
            if not chew and len(self.pitch_hist) >= 10 and ts - self.pitch_hist[0][0] >= 3.0:
                prs = [p for _t, p in self.pitch_hist]
                pmean = sum(prs) / len(prs)
                pstd = (sum((p - pmean) ** 2 for p in prs) / len(prs)) ** 0.5
                pcrosses = sum(
                    1 for i in range(1, len(prs))
                    if (prs[i - 1] - pmean) * (prs[i] - pmean) < 0
                )
                chew = (th["chew_pitch_min"] <= pstd <= th["chew_pitch_max"]
                        and pcrosses >= th["chew_transitions"])
            eating = bool(det.get("hand_mouth", False)) and chew
            eating_sneaky = eating and delta >= th["pitch_mild_gap"]
            eating_obvious = eating and not eating_sneaky
            if eating:
                self.cond_since.pop("hand_face", None)
            for name, active in (("eat_obvious", eating_obvious), ("eat_sneaky", eating_sneaky)):
                if active:
                    self.cond_since.setdefault(name, ts)
                else:
                    self.cond_since.pop(name, None)

        # ---- Duration thresholds ----
        need = {
            "look_left": th["look_duration"],
            "look_right": th["look_duration"],
            "look_down_deep": th["deep_down_duration"],
            "hand_face": th["hand_face_duration"],
            "lying": th["lie_duration"],
        }
        if th.get("eat_enabled", False):
            need["eat_obvious"] = th["eat_duration"]
            need["eat_sneaky"] = th["eat_duration"]

        cand: set[str] = set()
        for key, dur in need.items():
            s = self.cond_since.get(key)
            if s is not None and ts - s >= dur:
                cand.add(key)

        side = "look_left" in self.cond_since or "look_right" in self.cond_since
        if mouth_ratio >= 0.5 and side:
            cand.add("talk")

        s = self.cond_since.get("eyes_closed")
        if (not lying and s is not None and ts - s >= th["sleep_duration"]
                and (deep_down or droop >= th["droop_ratio"])):
            cand.add("sleep")

        if conds["multi"]:
            cand.add("multi")

        # Grace period (0.4s) to prevent flicker
        for key in cand:
            self.grace_until[key] = ts + 0.4
        active: set[str] = set()
        for key, until in list(self.grace_until.items()):
            if until > ts:
                active.add(key)
            else:
                del self.grace_until[key]

        events: list[dict] = []
        cooldown = th.get("cooldown", 10.0)
        for key in sorted(active - self.alerts):
            self.alerts.add(key)
            if key not in self.alert_since:
                self.alert_since[key] = ts
            if ts - self.alert_last_end.get(key, -1e9) < cooldown:
                continue
            events.append({
                "event": "start",
                "label": labels.get(key, key),
                "key": key,
                "ts": ts,
                "fid": self.fid,
            })
        for key in sorted(self.alerts - active):
            self.alerts.discard(key)
            dur = ts - self.alert_since.get(key, ts)
            self.alert_since.pop(key, None)
            self.alert_last_end[key] = ts
            events.append({
                "event": "end",
                "label": labels.get(key, key),
                "key": key,
                "ts": ts,
                "fid": self.fid,
                "detail": labels.get("_dur", "%.1fs") % dur,
            })

        out = {
            "bbox": det["bbox"],
            "ok": not active,
            "labels": [labels.get(k, k) for k in sorted(active)],
            "fid": self.fid,
        }
        if det.get("skeleton"):
            out["skeleton"] = det["skeleton"]
        if not active:
            if det.get("hand_raise"):
                out["info"] = labels.get("hand_raise", "舉手")
            elif self.support_since is not None and ts - self.support_since >= 0.25:
                out["info"] = labels.get("supporting", "托腮（正常）")
            elif self.mild_since is not None and ts - self.mild_since >= 0.25:
                out["info"] = labels.get("mild", "低頭書寫（正常）")
        return out, events
