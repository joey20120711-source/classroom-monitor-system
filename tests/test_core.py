# -*- coding: utf-8 -*-
"""Automated verification tests for Classroom Monitor v5.0."""

import os
import tempfile
import unittest

from core import APP_VERSION
from core.config import DEFAULT_CONFIG, load_config, save_config
from core.i18n import available_languages, labels_for, reload_locales, tr
from core.paths import DATA_DIR, LOCALES_DIR, MODELS_DIR
from core.tracker import StudentTracker, match_score
from services.updater import _parse_ver


class TestV5Core(unittest.TestCase):
    def test_version_and_dirs(self):
        self.assertEqual(APP_VERSION, "5.0.0")
        self.assertTrue(os.path.isdir(LOCALES_DIR))
        self.assertTrue(os.path.isdir(MODELS_DIR))

    def test_externalized_locales(self):
        langs = reload_locales()
        self.assertIn("zh_TW", langs)
        self.assertIn("zh_CN", langs)
        self.assertIn("en", langs)
        self.assertEqual(tr({"language": "zh_TW"}, "mode_exam"), "考試模式")
        self.assertEqual(tr({"language": "zh_CN"}, "mode_exam"), "考试模式")
        self.assertEqual(tr({"language": "en"}, "mode_exam"), "Exam")
        self.assertIn("look_left", labels_for({"language": "zh_TW"}, "exam"))

    def test_config_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "config.json")
            cfg = load_config(p)
            self.assertEqual(cfg["ai"]["pose_precision"], "lite")
            self.assertEqual(cfg["privacy"]["mode"], "off")
            cfg["ai"]["pose_precision"] = "full"
            cfg["privacy"]["mode"] = "blur_faces"
            self.assertTrue(save_config(cfg, p))
            cfg2 = load_config(p)
            self.assertEqual(cfg2["ai"]["pose_precision"], "full")
            self.assertEqual(cfg2["privacy"]["mode"], "blur_faces")

    def test_tracker_video_timestamp_accuracy(self):
        tracker = StudentTracker(fid=1)
        th = dict(DEFAULT_CONFIG["thresholds"])
        th["eat_enabled"] = False
        labels = labels_for({"language": "zh_TW"}, "exam")
        labels["_dur"] = "%.1f 秒"

        # Establish upright baseline at t=0.0
        det_ok = {"bbox": (100, 100, 80, 90), "yaw_r": 0.0, "pitch_r": 0.52,
                  "ear": 0.30, "mar": 0.10, "face_cy": 145.0, "face_h": 90.0}
        out, evs = tracker.update(det_ok, th, labels, ts=0.0)
        self.assertTrue(out["ok"])
        self.assertEqual(evs, [])

        # Look left continuously from t=1.0 to t=3.2 (duration > 2.0s)
        det_left = dict(det_ok, yaw_r=-0.40)
        tracker.update(det_left, th, labels, ts=1.0)
        out2, evs2 = tracker.update(det_left, th, labels, ts=3.2)
        self.assertFalse(out2["ok"])
        self.assertTrue(any(e["event"] == "start" and e["key"] == "look_left" for e in evs2))

    def test_match_score_and_semver(self):
        self.assertGreater(match_score((100, 100, 80, 80), (105, 102, 80, 80)), 0.8)
        self.assertEqual(match_score((0, 0, 50, 50), (500, 500, 50, 50)), 0.0)
        self.assertGreater(_parse_ver("v5.1.0"), _parse_ver("5.0.0"))
        self.assertEqual(_parse_ver("v5.0.0"), _parse_ver("5.0.0"))


if __name__ == "__main__":
    unittest.main()
