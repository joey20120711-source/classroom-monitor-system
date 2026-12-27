# -*- coding: utf-8 -*-
"""Notification & bidirectional WebSocket remote-control bridge.

Supports:
  - ServerChan (WeChat)
  - DingTalk / WeCom Webhook
  - Classroom Monitor Relay Server v5 (HTTP + WebSocket for real-time alerts,
    live status broadcast, and remote Pause / Resume / Mode Switch from iOS or PWA)
"""

from __future__ import annotations

import base64
import json
import os
import queue
import threading
import time
import urllib.parse
import urllib.request

from core.i18n import tr


class PushWorker(threading.Thread):
    """Outbound notification worker + optional bidirectional relay WebSocket client."""

    def __init__(self, cfg: dict, out_q, on_remote_cmd=None):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.out_q = out_q
        self.on_remote_cmd = on_remote_cmd
        self.q: queue.Queue = queue.Queue()
        self.last_send = 0.0
        self.hour_start = time.time()
        self.hour_count = 0
        self._stop = threading.Event()
        self._ws_thread: threading.Thread | None = None

    def send(self, text: str, crop_path: str | None = None, meta: dict | None = None) -> None:
        self.q.put({"text": text, "crop": crop_path, "meta": meta or {}})

    def start_remote_bridge(self) -> None:
        """Start background WebSocket listener for remote commands (if relay URL configured)."""
        if self._ws_thread and self._ws_thread.is_alive():
            return
        self._ws_thread = threading.Thread(target=self._ws_loop, daemon=True)
        self._ws_thread.start()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        self.start_remote_bridge()
        while not self._stop.is_set():
            try:
                item = self.q.get(timeout=1.0)
            except queue.Empty:
                continue
            now = time.time()
            if now - self.hour_start > 3600:
                self.hour_start = now
                self.hour_count = 0
            if self.hour_count >= 30:
                self.out_q.put(("status", "", tr(self.cfg, "log_push_limit")))
                continue
            if now - self.last_send < 15:
                continue
            self.hour_count += 1
            self.last_send = now
            try:
                self._do_send(item["text"], item.get("crop"), item.get("meta") or {})
                self.out_q.put(("status", "", tr(self.cfg, "log_push_sent")))
            except Exception as exc:
                self.out_q.put(("status", "", tr(self.cfg, "log_push_failed", exc)))

    def _do_send(self, text: str, crop_path: str | None, meta: dict) -> None:
        push = self.cfg.get("push") or {}
        key = (push.get("key") or "").strip()
        if not key:
            return
        title = tr(self.cfg, "push_title")
        if key.lower().startswith("http"):
            payload = {
                "msgtype": "text",
                "text": {"content": f"[{title}] {text}"},
                "label": text,
                "time": time.strftime("%H:%M:%S"),
                "mode": self.cfg.get("mode", "exam"),
                "focus_rate": meta.get("focus_rate"),
            }
            if crop_path and os.path.exists(crop_path):
                try:
                    with open(crop_path, "rb") as f:
                        payload["image_b64"] = base64.b64encode(f.read()).decode("ascii")
                except Exception:
                    pass
            headers = {"Content-Type": "application/json"}
            token = (push.get("token") or "").strip()
            if token:
                headers["X-Auth-Token"] = token
            req = urllib.request.Request(key, data=json.dumps(payload).encode("utf-8"), headers=headers)
            with urllib.request.urlopen(req, timeout=10) as r:
                if r.status != 200:
                    raise RuntimeError(f"HTTP {r.status}")
        else:
            url = f"https://sctapi.ftqq.com/{urllib.parse.quote(key)}.send"
            data = urllib.parse.urlencode({"title": title, "desp": text}).encode("utf-8")
            req = urllib.request.Request(url, data=data)
            with urllib.request.urlopen(req, timeout=10) as r:
                body = r.read().decode("utf-8", "ignore")
                if '"code":0' not in body.replace(" ", ""):
                    raise RuntimeError(body[:100])

    def _relay_ws_url(self) -> str | None:
        push = self.cfg.get("push") or {}
        if not push.get("enable_remote_control", True):
            return None
        key = (push.get("key") or "").strip()
        if not key.lower().startswith("http") or "/api/report" not in key:
            return None
        ws_url = key.replace("https://", "wss://").replace("http://", "ws://")
        ws_url = ws_url.split("/api/report")[0] + "/ws/desktop"
        token = (push.get("token") or "").strip()
        if token:
            ws_url += f"?token={urllib.parse.quote(token)}"
        return ws_url

    def _ws_loop(self) -> None:
        """Listen for remote control commands (pause / resume / set_mode) over WebSocket."""
        try:
            import websocket  # optional websocket-client
        except Exception:
            return
        while not self._stop.is_set():
            ws_url = self._relay_ws_url()
            if not ws_url:
                time.sleep(5)
                continue
            try:
                ws = websocket.create_connection(ws_url, timeout=10)
                ws.settimeout(2.0)
                while not self._stop.is_set():
                    try:
                        raw = ws.recv()
                        if not raw:
                            break
                        msg = json.loads(raw)
                        if msg.get("type") == "command" and self.on_remote_cmd:
                            self.on_remote_cmd(msg)
                    except websocket.WebSocketTimeoutException:
                        continue
                ws.close()
            except Exception:
                time.sleep(5)
