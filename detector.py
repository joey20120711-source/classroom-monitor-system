# -*- coding: utf-8 -*-
"""学生课堂状态 / 考试异常行为检测引擎。

流水线：
  1. 全范围人脸检测（mediapipe face_detection，对宽画面/多人场景更稳健）
  2. 把每个人脸区域裁剪出来，单独做 FaceMesh 468 关键点分析
     （人多时分批轮流分析，防止卡机）
  3. 全图 Hands 手部关键点，判断手是否靠近面部（疑似玩手机）
  4. 无人脸时用 Pose 判断"人还在但脸不见了"（埋头/转身）还是真的离座
  5. 行为状态累计与报警判定

多人支持：
  - max_faces 限制同时跟踪的人数上限（默认 20，设置里最高 60）；
  - batch_size 分批轮流分析：每帧只分析一批人脸（默认 12），轮流覆盖全部人，
    保证人多时不卡机；
  - 所有"持续多久"的判定按真实时间计算（而不是帧数），
    因此轮流分析、电脑慢都不会影响判定准确性。

低头分级（关键设计）：
  单摄像头看不到纸上的字，无法从内容区分卷子/小抄，所以按行为线索分级：
  - 轻度低头（看卷子/书写）→ 绿色提示，不报警；
  - 深度低头（下巴贴胸口）→ 红框"疑似看桌下小抄"；
  - 脸位置明显低于平时（躺到桌面）→ 红框"趴桌(疑似睡觉)"；
  - 人还在（肩膀可见）但脸完全不见 → "埋头/转身(疑似看桌下)"。

检测全部在本地完成，视频画面不会上传到网络。
"""

from __future__ import annotations

import time
import importlib
import os
from collections import deque

import cv2
import numpy as np

from i18n import tr, labels_for

# mediapipe 0.10.18 起旧版 solutions 移到 mediapipe.python 子包下，用 importlib 导入
mp_face_detection = importlib.import_module("mediapipe.python.solutions.face_detection")
mp_face_mesh = importlib.import_module("mediapipe.python.solutions.face_mesh")
mp_hands = importlib.import_module("mediapipe.python.solutions.hands")
mp_pose = importlib.import_module("mediapipe.python.solutions.pose")


def _pose_model_ready():
    """检查姿态模型文件是否齐全（wheel 不自带 lite 模型，缺了会自动降级）。"""
    try:
        import mediapipe as mp
        base = os.path.dirname(os.path.abspath(mp.__file__))
        need = ["modules/pose_landmark/pose_landmark_lite.tflite",
                "modules/pose_detection/pose_detection.tflite"]
        return all(os.path.exists(os.path.join(base, n)) for n in need)
    except Exception:
        return False


# ---------------- MediaPipe 人脸关键点索引 ----------------
NOSE_TIP = 1
CHIN = 152
FOREHEAD = 10
LIP_TOP = 13
LIP_BOTTOM = 14
MOUTH_L = 78
MOUTH_R = 308
LEFT_EYE = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33, 160, 158, 133, 153, 144]
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288,
             397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
             172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]

# ---------------- 提示文字（多语言，由 i18n 提供；此处保留简中默认值供测试引用） ----------------
LABELS_EXAM = labels_for({"language": "zh_CN"}, "exam")
LABELS_CLASS = labels_for({"language": "zh_CN"}, "class")

DEFAULT_THRESHOLDS = {
    "yaw_threshold": 0.22,          # 头左右转动的判定阈值（相对本人基线）
    "pitch_mild_gap": 0.10,         # 轻度低头：低于本人正常姿势多少（正常看卷子/书）
    "pitch_deep_gap": 0.20,         # 深度低头：低于本人正常姿势多少（疑似看桌下）
    "pitch_deep_abs": 0.30,         # 深度低头的绝对下限（下巴贴近胸口）
    "ear_threshold": 0.20,          # 眼睛开合度阈值（越小表示眼睛闭得越紧）
    "mar_threshold": 0.50,          # 嘴巴张开程度阈值
    "look_duration": 2.0,           # 转头持续多久算异常（秒）
    "deep_down_duration": 2.5,      # 深度低头持续多久算异常（秒）
    "sleep_duration": 4.0,          # 闭眼持续多久算睡觉（秒，还需同时低头）
    "droop_ratio": 0.35,            # 近 5 秒内低头时间占比多少算"头往下垂"
    "hand_touch_ratio": 0.15,       # 手与脸重叠多少算"贴着脸"（托腮/撑头）
    "hand_move_std": 0.04,          # 手腕移动幅度（相对脸宽）多少算"手在动"
    "hand_face_duration": 2.0,      # 疑似玩手机持续多久算异常（秒）
    "multi_dist_ratio": 2.2,        # 两张脸中心距离小于这个倍数(脸宽)算"靠拢"
    "multi_duration": 1.5,          # 靠拢持续多久算交头接耳（秒）
    "lie_drop_ratio": 1.3,          # 脸位置比平时低几倍脸高算"趴桌"
    "lie_duration": 2.5,            # 趴桌持续多久算睡觉（秒）
    "eat_duration": 2.5,            # 吃东西持续多久算异常（秒）
    "chew_transitions": 3,          # 近 5 秒波动穿过中线的次数多少算"在嚼"
    "chew_std_min": 0.05,           # 嘴巴张合幅度的波动下限（张嘴咀嚼时）
    "chew_std_max": 0.15,           # 嘴巴张合幅度的波动上限（超过算说话/打哈欠）
    "chew_pitch_min": 0.008,        # 下巴颤动幅度的波动下限（闭嘴咀嚼时）
    "chew_pitch_max": 0.05,         # 下巴颤动幅度的波动上限（超过算点头/说话）
    "face_hidden_duration": 3.0,    # 人还在但脸不见持续多久算埋头/转身（秒）
    "leave_duration": 6.0,          # 画面内完全无人持续多久算离座（秒）
    "cooldown": 10.0,               # 同类行为结束后多久内不重复发提醒（秒）
}


def _dist(a, b):
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


def _ear(pts, idx):
    """眼睛纵横比（Eye Aspect Ratio），闭眼时趋近 0。"""
    a = _dist(pts[idx[1]], pts[idx[5]])
    b = _dist(pts[idx[2]], pts[idx[4]])
    c = _dist(pts[idx[0]], pts[idx[3]])
    return (a + b) / (2.0 * max(c, 1e-6))


def analyze_face(pts, w, h):
    """从一个人脸的 468 个关键点（图像像素坐标）计算指标，返回 dict。"""
    xs = [pts[i][0] for i in FACE_OVAL]
    ys = [pts[i][1] for i in FACE_OVAL]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    bbox = (x0, y0, x1 - x0, y1 - y0)

    # 头左右转动：鼻尖相对两眼中心的水平偏移，>0 表示头转向画面右侧
    eye_cx = (pts[33][0] + pts[263][0]) / 2.0
    face_w = abs(pts[454][0] - pts[234][0]) + 1e-6
    yaw_r = (pts[NOSE_TIP][0] - eye_cx) / (0.5 * face_w)

    # 头俯仰：下巴到鼻尖的垂直距离占脸高的比例，低头时明显变小
    face_h = max(pts[CHIN][1] - pts[FOREHEAD][1], 1e-6)
    pitch_r = (pts[CHIN][1] - pts[NOSE_TIP][1]) / face_h

    ear = (_ear(pts, LEFT_EYE) + _ear(pts, RIGHT_EYE)) / 2.0
    mar = _dist(pts[LIP_TOP], pts[LIP_BOTTOM]) / max(_dist(pts[MOUTH_L], pts[MOUTH_R]), 1e-6)
    eyes = (pts[33], pts[263])   # 两眼外侧眼角，供人脸对齐/点名识别用
    return {"bbox": bbox, "yaw_r": yaw_r, "pitch_r": pitch_r,
            "ear": ear, "mar": mar, "eyes": eyes}


def hand_features(hand_lms_list, bbox, w, h):
    """分析离人脸最近的一只手，返回 (near, overlap, wrist, hand_mouth)。

    - near: 手是否靠近人脸（在脸周围区域）
    - overlap: 手部框与人脸框的重叠比例（手面积占比，越大越像"贴着下巴/脸颊"）
    - wrist: 手腕位置（像素坐标），用于判断手是否在动
    - hand_mouth: 手是否伸到嘴巴附近（吃东西/擦嘴的关键信号）
    """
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
    hl, xs, ys = best
    x0, x1 = fx - 0.4 * fbw, fx + 1.4 * fbw
    y0, y1 = fy - 0.6 * fbh, fy + 1.5 * fbh
    cnt = sum(1 for px, py in zip(xs, ys) if x0 <= px <= x1 and y0 <= py <= y1)
    near = cnt >= 5
    hx0, hx1, hy0, hy1 = min(xs), max(xs), min(ys), max(ys)
    ix = max(0.0, min(hx1, fx + fbw) - max(hx0, fx))
    iy = max(0.0, min(hy1, fy + fbh) - max(hy0, fy))
    inter = ix * iy
    harea = max((hx1 - hx0) * (hy1 - hy0), 1e-6)
    overlap = inter / harea
    wrist = (xs[0], ys[0])
    # 嘴巴区域（脸下半部分）：手伸到这里算"手到嘴边"。
    # 放宽范围 + 手腕也在区域内也算（握拳拿食物时手部关键点少）。
    mx0, mx1 = fx + 0.10 * fbw, fx + 0.90 * fbw
    my0, my1 = fy + 0.45 * fbh, fy + 1.35 * fbh
    mouth_pts = sum(1 for px, py in zip(xs, ys) if mx0 <= px <= mx1 and my0 <= py <= my1)
    wrist_in = mx0 <= wrist[0] <= mx1 and my0 <= wrist[1] <= my1
    hand_mouth = mouth_pts >= 2 or (wrist_in and mouth_pts >= 1)
    return near, overlap, wrist, hand_mouth


def _faces_close(a, b, ratio):
    """判断两张脸是否靠得特别近（像凑在一起说话/对答案）。"""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    dx = (ax + aw / 2.0) - (bx + bw / 2.0)
    dy = (ay + ah / 2.0) - (by + bh / 2.0)
    d = float(np.hypot(dx, dy))
    return d < ratio * max(aw, bw)


def _iou(a, b):
    """两个矩形框的重叠率，用于跟踪同一张脸。"""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / max(aw * ah + bw * bh - inter, 1e-6)


def _box_overlap(a, b):
    """两个 (x0, y0, x1, y1) 框的重叠率（取较小框面积作分母）。"""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    aa = max((a[2] - a[0]) * (a[3] - a[1]), 1e-6)
    bb = max((b[2] - b[0]) * (b[3] - b[1]), 1e-6)
    return inter / min(aa, bb)


def _select_face_boxes(detections, dw, dh, max_faces):
    """从检测结果中选出要分析的框。

    规则：按面积从大到小取前 max_faces 个（优先离镜头最近的人），
    过滤太小的脸（<50px）和重叠框。返回 (kept_boxes, skipped_count)。
    人数上限保证多人场景下不会越跑越慢（防卡机）。
    """
    kept = []
    skipped = 0
    if not detections:
        return kept, skipped
    ordered = sorted(detections,
                     key=lambda d: -(d.location_data.relative_bounding_box.width *
                                     d.location_data.relative_bounding_box.height))
    for det in ordered:
        bb = det.location_data.relative_bounding_box
        box = (bb.xmin * dw, bb.ymin * dh,
               (bb.xmin + bb.width) * dw, (bb.ymin + bb.height) * dh)
        if box[2] - box[0] < 50 or box[3] - box[1] < 50:
            skipped += 1                       # 脸太小，分析不了
            continue
        if any(_box_overlap(box, k) > 0.4 for k in kept):
            skipped += 1                       # 与已保留的框重叠
            continue
        if len(kept) >= max_faces:
            skipped += 1                       # 达到同时分析人数上限
            continue
        kept.append(box)
    return kept, skipped


class FaceTracker:
    """跟踪一张脸，累计各行为状态的持续时间，触发 / 解除报警。

    - 个人姿势基线：先学习本人正常姿势，只有明显偏离才算异常；
    - 所有"持续多久"按真实时间计算（不受帧率/轮流分析影响）；
    - 低头分档：轻度低头（绿色提示）、深度低头、趴桌（脸位置明显下降）。
    """

    def __init__(self, fid):
        self.fid = fid
        self.cond_since = {}             # 各条件开始时间（时间基准判定）
        self.mouth_hist = deque()        # (ts, bool) 最近约 5 秒嘴巴开合
        self.mar_hist = deque()          # (ts, mar) 最近约 5 秒嘴巴张合幅度（咀嚼判定）
        self.pitch_hist = deque()        # (ts, pitch) 最近约 5 秒俯仰
        self.wrist_hist = deque()        # (ts, (x, y)) 最近约 1 秒手腕位置
        self.last_bbox = None
        self.grace_until = {}            # 报警消退截止时间
        self.alerts = set()              # 当前生效的报警
        self.alert_since = {}            # 各报警开始时间
        self.alert_last_end = {}         # 各报警上次结束时间（冷却用）
        self.mild_since = None           # 轻度低头开始时间
        self.support_since = None        # 手撑头开始时间
        self.last_seen = 0.0
        # 个人姿势基线（自适应）
        self.pitch_base = None
        self.yaw_base = None
        self.face_y_base = None          # 脸在画面中的正常高度（像素）

    @staticmethod
    def _prune(dq, ts, age):
        while dq and ts - dq[0][0] > age:
            dq.popleft()

    def update(self, det, th, labels, ts):
        """输入本帧人脸指标，返回 (输出结果, 事件列表)。"""
        self.last_seen = ts
        self.last_bbox = det["bbox"]
        yaw, pitch = det["yaw_r"], det["pitch_r"]

        # ---- 个人姿势基线自适应 ----
        if self.pitch_base is None:
            self.pitch_base = pitch
        else:
            # 只有不处于低头状态时才更新基线，避免基线跟着低头漂移
            if pitch > self.pitch_base - th["pitch_mild_gap"] * 0.5:
                self.pitch_base = 0.95 * self.pitch_base + 0.05 * pitch
            self.pitch_base = max(0.42, min(0.62, self.pitch_base))
        if self.yaw_base is None:
            self.yaw_base = yaw
        else:
            if abs(yaw - self.yaw_base) < th["yaw_threshold"] * 0.8:
                self.yaw_base = 0.95 * self.yaw_base + 0.05 * yaw
            self.yaw_base = max(-0.15, min(0.15, self.yaw_base))

        # ---- 低头分档与头往下垂统计 ----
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
        droop = sum(1 for _t, p in self.pitch_hist
                    if p < self.pitch_base - th["pitch_mild_gap"] * 0.9) / \
            max(len(self.pitch_hist), 1)

        # ---- 趴桌判定：脸的位置明显低于平时（躺到桌面上） ----
        face_cy = det.get("face_cy")
        face_h = max(det.get("face_h", 1.0), 1e-6)
        if face_cy is not None:
            if self.face_y_base is None:
                self.face_y_base = face_cy
            else:
                if (face_cy - self.face_y_base) / face_h < th["lie_drop_ratio"] * 0.5:
                    self.face_y_base = 0.95 * self.face_y_base + 0.05 * face_cy
            drop = max(0.0, (face_cy - self.face_y_base) / face_h)
        else:
            drop = 0.0
        lying = drop >= th["lie_drop_ratio"]

        # ---- 手部：区分"撑头/托腮（贴脸）"与"玩手机（不贴脸）" ----
        hand_near = det.get("hand_near", False)
        touching = det.get("hand_overlap", 0.0) >= th["hand_touch_ratio"]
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
        phone = hand_near and (not touching) and \
            (delta >= th["pitch_mild_gap"] or hand_moving)
        supporting = hand_near and touching
        if supporting:
            if self.support_since is None:
                self.support_since = ts
        else:
            self.support_since = None

        # ---- 吃东西：手到嘴边 + 嘴巴规律张合（咀嚼） ----
        conds = {
            "look_left": yaw < self.yaw_base - th["yaw_threshold"],
            "look_right": yaw > self.yaw_base + th["yaw_threshold"],
            "look_down_deep": deep_down and not lying,
            "eyes_closed": det["ear"] < th["ear_threshold"],
            "mouth_open": det["mar"] > th["mar_threshold"],
            "hand_face": phone,
            "lying": lying,
            "multi": det.get("multi", False),
        }
        for name, active in conds.items():
            if active:
                self.cond_since.setdefault(name, ts)
            else:
                self.cond_since.pop(name, None)

        # ---- 时间窗口统计 ----
        self.mouth_hist.append((ts, conds.get("mouth_open", False)))
        self._prune(self.mouth_hist, ts, 5.0)
        mouth_ratio = 0.0
        if len(self.mouth_hist) >= 5:
            mouth_ratio = sum(1 for _t, v in self.mouth_hist if v) / len(self.mouth_hist)

        # 咀嚼：真实吃东西大多闭着嘴嚼（嘴巴张合幅度极小），用两种信号判断：
        #   1) 嘴巴张合幅度的规律波动（张嘴嚼）；
        #   2) 下巴的规律微颤（闭嘴嚼时下巴仍会随咀嚼小幅规律运动）。
        self.mar_hist.append((ts, det["mar"]))
        self._prune(self.mar_hist, ts, 5.0)
        chew = False
        eating = False
        eating_sneaky = False
        eating_obvious = False
        if th.get("eat_enabled", False):
            chew = False
            if len(self.mar_hist) >= 10 and ts - self.mar_hist[0][0] >= 3.0:
                marrs = [m for _t, m in self.mar_hist]
                mean = sum(marrs) / len(marrs)
                var = sum((m - mean) ** 2 for m in marrs) / len(marrs)
                std = var ** 0.5
                crosses = sum(1 for i in range(1, len(marrs))
                              if (marrs[i - 1] - mean) * (marrs[i] - mean) < 0)
                chew = th["chew_std_min"] <= std <= th["chew_std_max"] and \
                    crosses >= th["chew_transitions"]
            if not chew and len(self.pitch_hist) >= 10 and \
                    ts - self.pitch_hist[0][0] >= 3.0:
                prs = [p for _t, p in self.pitch_hist]
                pmean = sum(prs) / len(prs)
                pvar = sum((p - pmean) ** 2 for p in prs) / len(prs)
                pstd = pvar ** 0.5
                pcrosses = sum(1 for i in range(1, len(prs))
                               if (prs[i - 1] - pmean) * (prs[i] - pmean) < 0)
                chew = th["chew_pitch_min"] <= pstd <= th["chew_pitch_max"] and \
                    pcrosses >= th["chew_transitions"]
            eating = det.get("hand_mouth", False) and chew
            # 偷吃：低着头 + 手在嘴边 + 咀嚼；抬头吃 = 明显吃
            eating_sneaky = eating and delta >= th["pitch_mild_gap"]
            eating_obvious = eating and not eating_sneaky
            if eating:
                # 吃东西时不再同时报"玩手机"
                self.cond_since.pop("hand_face", None)
            for name, active in (("eat_obvious", eating_obvious),
                                 ("eat_sneaky", eating_sneaky)):
                if active:
                    self.cond_since.setdefault(name, ts)
                else:
                    self.cond_since.pop(name, None)

        # ---- 判定（时间基准：持续足够久才报警） ----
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
        cand = set()
        for key, dur in need.items():
            s = self.cond_since.get(key)
            if s is not None and ts - s >= dur:
                cand.add(key)

        # 交头接耳：一段时间内嘴巴频繁张开 + 头转向旁边
        side = "look_left" in self.cond_since or "look_right" in self.cond_since
        if mouth_ratio >= 0.5 and side:
            cand.add("talk")

        # 睡觉：闭眼持续足够久，且头在往下垂/低头（打瞌睡姿势）；趴桌时不重复
        s = self.cond_since.get("eyes_closed")
        if not lying and s is not None and ts - s >= th["sleep_duration"] and \
                (deep_down or droop >= th["droop_ratio"]):
            cand.add("sleep")

        if conds.get("multi"):
            cand.add("multi")

        # 消退缓冲（时间基准）：条件消失后报警再保留 0.4 秒，避免闪烁
        for key in list(cand):
            self.grace_until[key] = ts + 0.4
        active = set()
        for key, until in list(self.grace_until.items()):
            if until > ts:
                active.add(key)
            else:
                del self.grace_until[key]

        events = []
        cooldown = th.get("cooldown", 10.0)
        for key in sorted(active - self.alerts):
            self.alerts.add(key)
            if key not in self.alert_since:
                self.alert_since[key] = ts
            # 冷却期内：红框照常显示，但不重复发提醒（日志/声音/推送）
            if ts - self.alert_last_end.get(key, -1e9) < cooldown:
                continue
            events.append({"event": "start", "label": labels[key], "key": key,
                           "ts": ts, "fid": self.fid})
        for key in sorted(self.alerts - active):
            self.alerts.discard(key)
            dur = ts - self.alert_since.get(key, ts)
            self.alert_since.pop(key, None)
            self.alert_last_end[key] = ts
            events.append({"event": "end", "label": labels[key], "key": key,
                           "ts": ts, "fid": self.fid,
                           "detail": labels.get("_dur", "%.1fs") % dur})

        out = {"bbox": det["bbox"], "ok": not active,
               "labels": [labels[k] for k in sorted(active)], "fid": self.fid}
        # 绿色提示（无报警时）：手撑头/托腮 > 低头看卷子/书写，稳定 0.25 秒以上才显示
        if not active:
            if self.support_since is not None and ts - self.support_since >= 0.25:
                out["info"] = labels.get("supporting", "手撑头/托腮(正常)")
            elif self.mild_since is not None and ts - self.mild_since >= 0.25:
                out["info"] = labels.get("mild", "低头看卷子/书写(正常)")
        return out, events


class BehaviorEngine:
    """行为检测引擎：输入一帧画面，输出检测框、报警事件与统计。"""

    def __init__(self, cfg):
        self.cfg = cfg
        # 全范围人脸检测：对宽画面、远距离、多人场景更稳健
        self.face_detector = mp_face_detection.FaceDetection(
            model_selection=1, min_detection_confidence=0.35)
        # 每个人脸区域单独做关键点分析（裁剪后分析，多人/宽画面才稳定）
        self.face_mesh = mp_face_mesh.FaceMesh(
            max_num_faces=1, refine_landmarks=False,
            min_detection_confidence=0.35, min_tracking_confidence=0.5)
        self.hands = mp_hands.Hands(
            static_image_mode=False, max_num_hands=2, model_complexity=0,
            min_detection_confidence=0.5, min_tracking_confidence=0.5)
        # 只在"没有人脸"时才用姿态检测判断：人还在（埋头/转身）还是离座。
        # 模型文件缺失时自动降级（跳过姿态，离座判定照常工作）。
        self.pose = None
        if _pose_model_ready():
            try:
                self.pose = mp_pose.Pose(
                    static_image_mode=False, model_complexity=0,
                    min_detection_confidence=0.5, min_tracking_confidence=0.5)
            except Exception:
                self.pose = None
        self.trackers = []
        self.next_fid = 1
        self._face_idx = 0               # 分批轮流分析的起始位置
        self.no_face_since = None
        self.leave_active = False
        self.leave_since = 0.0
        self.face_hidden_active = False
        self.face_hidden_since = 0.0
        self.last_face_ts = None
        self.multi_active = False
        self._multi_count = 0
        self._fps = 10.0
        self._last_t = None

    def close(self):
        try:
            self.face_detector.close()
            self.face_mesh.close()
            self.hands.close()
            if self.pose is not None:
                self.pose.close()
        except Exception:
            pass

    def _th(self):
        """按模式 + 灵敏度合并出本帧使用的阈值。
        灵敏度只影响判定幅度，不影响持续时长（避免"一点点动静就报警"）。"""
        base = dict(DEFAULT_THRESHOLDS)
        base.update(self.cfg.get("thresholds") or {})
        mode = self.cfg.get("modes", {}).get(self.cfg.get("mode", "exam"), {})
        base.update(mode)
        s = float(self.cfg.get("sensitivity", 7))
        k = max(0.5, 1.7 - 0.1 * s)   # 灵敏度越高 k 越小 → 判定幅度阈值越小
        th = {}
        for key in ("yaw_threshold", "pitch_mild_gap", "pitch_deep_gap",
                    "ear_threshold", "mar_threshold"):
            th[key] = float(base.get(key, 0.25)) * k
        for key in ("pitch_deep_abs", "look_duration", "deep_down_duration",
                    "sleep_duration", "hand_face_duration", "face_hidden_duration",
                    "leave_duration", "cooldown", "hand_touch_ratio",
                    "hand_move_std", "droop_ratio", "multi_dist_ratio", "multi_duration",
                    "lie_drop_ratio", "lie_duration", "eat_duration",
                    "chew_transitions", "chew_std_min", "chew_std_max",
                    "chew_pitch_min", "chew_pitch_max"):
            th[key] = float(base.get(key, 2.0))
        # 吃东西识别：实验功能，默认关闭
        th["eat_enabled"] = bool(self.cfg.get("eat_detection", False))
        return th

    def _labels(self):
        mode = self.cfg.get("mode", "exam")
        if mode == "rollcall":
            return {"_dur": tr(self.cfg, "dur_seconds")}
        l = labels_for(self.cfg, mode)
        l["_dur"] = tr(self.cfg, "dur_seconds")
        return l

    def _detect_boxes(self, det_frame):
        """在检测帧上找出人脸框。返回 (kept_boxes, skipped, dw, dh)。"""
        dh, dw = det_frame.shape[:2]
        rgb = cv2.cvtColor(det_frame, cv2.COLOR_BGR2RGB)
        rgb.flags.writeable = False
        res = self.face_detector.process(rgb)
        kept, skipped = _select_face_boxes(
            res.detections, dw, dh, int(self.cfg.get("max_faces", 20)))
        return kept, skipped, dw, dh

    def _analyze_box(self, det_frame, box, dw, dh):
        """对一个人脸框做 468 关键点分析，返回指标 dict 或 None。"""
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        size = max(box[2] - box[0], box[3] - box[1]) * 1.9
        x0 = max(0, int(cx - size / 2))
        y0 = max(0, int(cy - size / 2))
        x1 = min(dw, int(cx + size / 2))
        y1 = min(dh, int(cy + size / 2))
        if x1 - x0 < 40 or y1 - y0 < 40:
            return None
        crop = det_frame[y0:y1, x0:x1]
        mr = self.face_mesh.process(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
        if not mr.multi_face_landmarks:
            return None
        lms = mr.multi_face_landmarks[0]
        cw, ch = x1 - x0, y1 - y0
        pts = [(x0 + p.x * cw, y0 + p.y * ch) for p in lms.landmark]
        return analyze_face(pts, dw, dh)

    def _has_body(self, frame):
        """判断画面里是否还有人（双肩可见），用于区分埋头/转身与离座。"""
        if self.pose is None:
            return False
        try:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = self.pose.process(rgb)
            if not res.pose_landmarks:
                return False
            lm = res.pose_landmarks.landmark
            # 双肩（11/12）都有一定可见度才认为人在
            return lm[11].visibility > 0.5 and lm[12].visibility > 0.5
        except Exception:
            return False

    def process(self, frame_bgr):
        """处理一帧画面，返回检测结果 dict。"""
        ts = time.time()
        if self._last_t is not None:
            dt = max(ts - self._last_t, 1e-3)
            self._fps = 0.9 * self._fps + 0.1 * min(1.0 / dt, 60.0)
        self._last_t = ts
        fps = self._fps

        h, w = frame_bgr.shape[:2]
        dw = min(int(self.cfg.get("detect_width", 1280)), max(w, 1))
        scale = dw / float(w)
        dh = max(1, int(h * scale))
        det_frame = cv2.resize(frame_bgr, (dw, dh)) if dw != w else frame_bgr

        th = self._th()
        boxes, skipped, dw, dh = self._detect_boxes(det_frame)
        rollcall = self.cfg.get("mode") == "rollcall"

        # ---- 分批轮流分析（防卡机，支持大班多人） ----
        batch_size = int(self.cfg.get("batch_size", 12))
        stagger = (not rollcall) and batch_size > 0 and len(boxes) > batch_size
        crowd_note = None
        if stagger:
            self._face_idx = self._face_idx % len(boxes)
            idxs = list(range(self._face_idx, min(self._face_idx + batch_size, len(boxes))))
            if len(idxs) < batch_size:
                idxs += list(range(0, batch_size - len(idxs)))
            self._face_idx = (self._face_idx + batch_size) % len(boxes)
            crowd_note = tr(self.cfg, "crowd_rotating", len(boxes), batch_size)
        else:
            idxs = list(range(len(boxes)))
        if skipped > 0:
            crowd_note = tr(self.cfg, "crowd_skipped", skipped)

        # ---- 两人靠拢：按全部框计算（靠得近才疑似交流） ----
        multi_flags = [False] * len(boxes)
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if _faces_close(boxes[i], boxes[j], th["multi_dist_ratio"]):
                    multi_flags[i] = True
                    multi_flags[j] = True
        multi_close = any(multi_flags)

        faces = []
        face_flags = []
        for idx in idxs:
            f = self._analyze_box(det_frame, boxes[idx], dw, dh)
            if f is not None:
                faces.append(f)
                face_flags.append(multi_flags[idx])

        # ---- 点名模式：不做行为报警，只输出人脸框（供点名识别） ----
        if rollcall:
            detections = []
            for i, f in enumerate(faces):
                x, y, bw, bh = f["bbox"]
                (ex0, ey0), (ex1, ey1) = f["eyes"]
                detections.append({
                    "bbox": (x / scale, y / scale, bw / scale, bh / scale),
                    "eyes": ((ex0 / scale, ey0 / scale), (ex1 / scale, ey1 / scale)),
                    "ok": True, "labels": [], "fid": i + 1})
            return {"detections": detections, "global_alerts": [],
                    "events": [], "fps": fps, "faces": len(detections), "ts": ts}

        # 手部检测用较小的帧（手通常在面部附近，分辨率足够）
        hw = min(int(self.cfg.get("hand_width", 640)), dw)
        if hw < dw:
            hh = max(1, int(dh * hw / dw))
            hand_frame = cv2.resize(det_frame, (hw, hh))
        else:
            hand_frame = det_frame
        hs = self.hands.process(cv2.cvtColor(hand_frame, cv2.COLOR_BGR2RGB))
        hand_lms = hs.multi_hand_landmarks or []

        # 没有人脸时，用姿态判断"人还在"（只在此时运行，不增加正常监测开销）
        body_present = False
        if not boxes:
            body_present = self._has_body(hand_frame)

        labels = self._labels()
        for k, det in enumerate(faces):
            near, overlap, wrist, hand_mouth = hand_features(hand_lms, det["bbox"], dw, dh)
            det["hand_near"] = near
            det["hand_overlap"] = overlap
            det["hand_wrist"] = wrist
            det["hand_mouth"] = hand_mouth
            det["multi"] = face_flags[k]
            det["face_cy"] = det["bbox"][1] + det["bbox"][3] / 2.0
            det["face_h"] = det["bbox"][3]

        # ---- 用人脸框重叠率把每张脸与跟踪器配对 ----
        detections = []
        events = []
        for det in faces:
            best_v, best_tr = 0.0, None
            for tr in self.trackers:
                if tr.last_bbox is None:
                    continue
                v = _iou(tr.last_bbox, det["bbox"])
                if v > best_v:
                    best_v, best_tr = v, tr
            if best_tr is not None and best_v > 0.3:
                out, evs = best_tr.update(det, th, labels, ts)
            else:
                tr = FaceTracker(self.next_fid)
                self.next_fid += 1
                self.trackers.append(tr)
                out, evs = tr.update(det, th, labels, ts)
            detections.append(out)
            # “两人靠拢”由引擎统一发一次事件，避免每人重复记录
            events += [e for e in evs if e.get("key") != "multi"]
        # 长时间没出现的人脸跟踪器移除（时间基准，兼容轮流分析）
        self.trackers = [tr for tr in self.trackers if ts - tr.last_seen <= 3.0]

        # ---- 两人靠拢（全局事件，持续约 1.5 秒才触发，分开后立即恢复） ----
        if multi_close:
            self._multi_count += 1
        else:
            self._multi_count = max(0, self._multi_count - 6)
        if multi_close and not self.multi_active and \
                self._multi_count >= th["multi_duration"] * fps:
            self.multi_active = True
            events.append({"event": "start", "label": labels["multi"], "key": "multi",
                           "ts": ts, "fid": 0})
        elif not multi_close and self.multi_active:
            self.multi_active = False
            events.append({"event": "end", "label": labels["multi"], "key": "multi",
                           "ts": ts, "fid": 0, "detail": ""})

        # ---- 无人脸时的全局判定：埋头/转身（人还在）或 离座（人没了） ----
        # 以"检测框"为准（关键点分析失败不代表没人）
        global_alerts = []
        if not boxes:
            recently_tracked = self.last_face_ts is not None and ts - self.last_face_ts < 30
            if body_present and recently_tracked:
                # 人还在但脸不见了 → 埋头/转身
                if self.no_face_since is None:
                    self.no_face_since = ts
                elif not self.face_hidden_active and \
                        ts - self.no_face_since >= th["face_hidden_duration"]:
                    self.face_hidden_active = True
                    self.face_hidden_since = ts
                    events.append({"event": "start", "label": tr(self.cfg, "lab_face_hidden"),
                                   "key": "face_hidden", "ts": ts, "fid": 0})
                if self.face_hidden_active:
                    global_alerts.append(tr(self.cfg, "lab_face_hidden"))
            else:
                # 没人 → 离座
                if self.no_face_since is None:
                    self.no_face_since = ts
                elif not self.leave_active and ts - self.no_face_since >= th["leave_duration"]:
                    self.leave_active = True
                    self.leave_since = ts
                    events.append({"event": "start", "label": tr(self.cfg, "lab_leave"),
                                   "key": "leave", "ts": ts, "fid": 0})
                if self.leave_active:
                    global_alerts.append(tr(self.cfg, "lab_leave"))
        else:
            self.last_face_ts = ts
            self.no_face_since = None
            if self.face_hidden_active:
                self.face_hidden_active = False
                events.append({"event": "end", "label": tr(self.cfg, "lab_face_hidden"),
                               "key": "face_hidden", "ts": ts, "fid": 0,
                               "detail": tr(self.cfg, "dur_seconds", ts - self.face_hidden_since)})
            if self.leave_active:
                self.leave_active = False
                events.append({"event": "end", "label": tr(self.cfg, "lab_leave"),
                               "key": "leave", "ts": ts, "fid": 0,
                               "detail": tr(self.cfg, "dur_seconds", ts - self.leave_since)})

        # 检测框坐标放大回原图尺寸
        for d in detections:
            x, y, bw, bh = d["bbox"]
            d["bbox"] = (x / scale, y / scale, bw / scale, bh / scale)

        return {"detections": detections, "global_alerts": global_alerts,
                "events": events, "fps": fps,
                "faces": len(detections), "ts": ts, "crowd_note": crowd_note}
