# -*- coding: utf-8 -*-
"""Classroom Monitor v5.0 Bidirectional WebSocket Relay Server & Apple-Style PWA.

Features:
  - Real-time WebSocket push to iOS App & Web PWA (/ws/clients)
  - Real-time WebSocket remote control to Windows Desktop Monitor (/ws/desktop)
  - Built-in Apple iOS/macOS-style Progressive Web App (/) for Android / iPad / Browser
  - Optional X-Auth-Token protection via RELAY_TOKEN env var

Run:
  pip install -r requirements.txt
  python relay_server.py
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

app = FastAPI(title="Classroom Monitor Relay v5.0")

RELAY_TOKEN = os.environ.get("RELAY_TOKEN", "").strip()
EVENTS: list[dict[str, Any]] = []
MAX_EVENTS = 500
STATE: dict[str, Any] = {
    "mode": "exam",
    "paused": False,
    "focus_rate": 100.0,
    "desktop_connected": False,
}

CLIENT_SOCKETS: set[WebSocket] = set()
DESKTOP_SOCKETS: set[WebSocket] = set()


def _check_token(token: str | None) -> bool:
    return (not RELAY_TOKEN) or (token == RELAY_TOKEN)


async def _broadcast_clients(payload: dict) -> None:
    dead = []
    msg = json.dumps(payload, ensure_ascii=False)
    for ws in list(CLIENT_SOCKETS):
        try:
            await ws.send_text(msg)
        except Exception:
            dead.append(ws)
    for ws in dead:
        CLIENT_SOCKETS.discard(ws)


async def _send_to_desktop(cmd: dict) -> int:
    dead = []
    sent = 0
    msg = json.dumps(cmd, ensure_ascii=False)
    for ws in list(DESKTOP_SOCKETS):
        try:
            await ws.send_text(msg)
            sent += 1
        except Exception:
            dead.append(ws)
    for ws in dead:
        DESKTOP_SOCKETS.discard(ws)
    return sent


@app.post("/api/report")
async def report_event(request: Request):
    if not _check_token(request.headers.get("X-Auth-Token")):
        raise HTTPException(status_code=401, detail="Invalid token")
    data = await request.json()
    content = ""
    if isinstance(data.get("text"), dict):
        content = data["text"].get("content", "")
    event = {
        "id": int(time.time() * 1000),
        "time": str(data.get("time") or time.strftime("%H:%M:%S")),
        "label": str(data.get("label") or content or "未知異常"),
        "duration": str(data.get("duration") or ""),
        "image_b64": data.get("image_b64") or "",
        "focus_rate": data.get("focus_rate"),
    }
    if data.get("mode"):
        STATE["mode"] = data["mode"]
    if data.get("focus_rate") is not None:
        STATE["focus_rate"] = data["focus_rate"]
    EVENTS.append(event)
    del EVENTS[:-MAX_EVENTS]
    await _broadcast_clients({"type": "event", "event": event, "state": STATE})
    return JSONResponse({"ok": True})


@app.get("/api/events")
async def get_events(token: str = ""):
    if not _check_token(token):
        raise HTTPException(status_code=401, detail="Invalid token")
    return JSONResponse(list(reversed(EVENTS))[:200])


@app.get("/api/state")
async def get_state():
    return JSONResponse(STATE)


@app.post("/api/command")
async def post_command(request: Request):
    if not _check_token(request.headers.get("X-Auth-Token")):
        raise HTTPException(status_code=401, detail="Invalid token")
    data = await request.json()
    action = str(data.get("action") or "")
    if action == "pause":
        STATE["paused"] = True
    elif action == "resume":
        STATE["paused"] = False
    elif action == "set_mode" and data.get("mode") in ("exam", "class", "rollcall"):
        STATE["mode"] = data["mode"]
    cmd = {"type": "command", "action": action, "mode": data.get("mode")}
    delivered = await _send_to_desktop(cmd)
    await _broadcast_clients({"type": "state", "state": STATE})
    return JSONResponse({"ok": True, "delivered": delivered, "state": STATE})


@app.websocket("/ws/desktop")
async def ws_desktop(ws: WebSocket, token: str = ""):
    if not _check_token(token):
        await ws.close(code=1008)
        return
    await ws.accept()
    DESKTOP_SOCKETS.add(ws)
    STATE["desktop_connected"] = True
    await _broadcast_clients({"type": "state", "state": STATE})
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
                if msg.get("type") == "state":
                    STATE.update(msg.get("state") or {})
                    await _broadcast_clients({"type": "state", "state": STATE})
            except Exception:
                pass
    except WebSocketDisconnect:
        pass
    finally:
        DESKTOP_SOCKETS.discard(ws)
        STATE["desktop_connected"] = bool(DESKTOP_SOCKETS)
        await _broadcast_clients({"type": "state", "state": STATE})


@app.websocket("/ws/clients")
async def ws_clients(ws: WebSocket, token: str = ""):
    if not _check_token(token):
        await ws.close(code=1008)
        return
    await ws.accept()
    CLIENT_SOCKETS.add(ws)
    await ws.send_text(json.dumps({
        "type": "init",
        "state": STATE,
        "events": list(reversed(EVENTS))[:100],
    }, ensure_ascii=False))
    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            if msg.get("type") == "command":
                action = msg.get("action")
                if action == "pause":
                    STATE["paused"] = True
                elif action == "resume":
                    STATE["paused"] = False
                elif action == "set_mode" and msg.get("mode") in ("exam", "class", "rollcall"):
                    STATE["mode"] = msg["mode"]
                await _send_to_desktop(msg)
                await _broadcast_clients({"type": "state", "state": STATE})
    except WebSocketDisconnect:
        pass
    finally:
        CLIENT_SOCKETS.discard(ws)


@app.get("/manifest.json")
async def manifest():
    return JSONResponse({
        "name": "課堂監控助手",
        "short_name": "課堂監控",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#F5F5F7",
        "theme_color": "#007AFF",
    })


@app.get("/sw.js")
async def service_worker():
    return PlainTextResponse(
        "self.addEventListener('install', e => self.skipWaiting());"
        "self.addEventListener('fetch', e => e.respondWith(fetch(e.request)));",
        media_type="application/javascript",
    )


PWA_HTML = """<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<link rel="manifest" href="/manifest.json">
<title>課堂監控助手 · Classroom Monitor</title>
<style>
  :root {
    --bg: #F5F5F7; --card: rgba(255,255,255,0.88); --text: #1D1D1F; --muted: #6E6E73;
    --border: rgba(0,0,0,0.08); --accent: #007AFF; --green: #34C759; --red: #FF3B30;
    --orange: #FF9500; --seg: #E5E5EA; --seg-active: #FFFFFF;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #161618; --card: rgba(36,36,40,0.88); --text: #F5F5F7; --muted: #98989D;
      --border: rgba(255,255,255,0.1); --accent: #0A84FF; --green: #30D158; --red: #FF453A;
      --orange: #FF9F0A; --seg: #2C2C31; --seg-active: #3E3E45;
    }
  }
  * { box-sizing: border-box; -webkit-font-smoothing: antialiased; }
  body {
    margin: 0; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Microsoft YaHei UI", sans-serif;
  }
  header {
    position: sticky; top: 0; z-index: 10; padding: 14px 20px;
    backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px);
    background: var(--card); border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between;
  }
  .title { font-size: 18px; font-weight: 700; letter-spacing: -0.3px; }
  .pill {
    font-size: 12px; font-weight: 600; padding: 5px 11px; border-radius: 999px;
    background: rgba(52,199,89,0.14); color: var(--green);
  }
  .pill.off { background: rgba(255,59,48,0.14); color: var(--red); }
  main { max-width: 720px; margin: 18px auto; padding: 0 16px 40px; }
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 16px; padding: 16px; margin-bottom: 14px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.03);
  }
  .row { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .seg {
    display: flex; background: var(--seg); padding: 3px; border-radius: 10px; gap: 3px; flex: 1;
  }
  .seg button {
    flex: 1; border: 0; background: transparent; color: var(--muted);
    padding: 8px 10px; border-radius: 8px; font-weight: 600; font-size: 13px; cursor: pointer;
  }
  .seg button.active { background: var(--seg-active); color: var(--text); box-shadow: 0 1px 4px rgba(0,0,0,0.08); }
  .btn {
    border: 0; border-radius: 10px; padding: 9px 16px; font-weight: 600; font-size: 13px;
    cursor: pointer; background: var(--accent); color: #fff;
  }
  .btn.paused { background: var(--orange); }
  .kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 14px; }
  .kpi { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 14px; }
  .kpi .k { font-size: 12px; color: var(--muted); }
  .kpi .v { font-size: 24px; font-weight: 700; margin-top: 4px; }
  .event {
    display: flex; gap: 12px; align-items: center; padding: 12px 0;
    border-bottom: 1px solid var(--border);
  }
  .event:last-child { border-bottom: 0; }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--red); flex-shrink: 0; }
  .ev-label { font-weight: 600; font-size: 14px; }
  .ev-time { font-size: 12px; color: var(--muted); margin-top: 2px; }
  .thumb { width: 64px; height: 48px; object-fit: cover; border-radius: 8px; border: 1px solid var(--border); }
</style>
</head>
<body>
<header>
  <div class="title">課堂監控助手</div>
  <div id="wsPill" class="pill off">● 連線中…</div>
</header>
<main>
  <div class="kpis">
    <div class="kpi"><div class="k">課堂專注度</div><div id="kpiFocus" class="v" style="color:var(--green)">100%</div></div>
    <div class="kpi"><div class="k">異常次數</div><div id="kpiAlerts" class="v" style="color:var(--red)">0</div></div>
    <div class="kpi"><div class="k">電腦端</div><div id="kpiDesk" class="v" style="font-size:15px;margin-top:10px;color:var(--muted)">離線</div></div>
  </div>
  <div class="card">
    <div style="font-size:12px;color:var(--muted);margin-bottom:8px;">遠端控制（即時 WebSocket）</div>
    <div class="row">
      <div class="seg" id="modeSeg">
        <button data-mode="exam" onclick="setMode('exam')">考試模式</button>
        <button data-mode="class" onclick="setMode('class')">上課模式</button>
        <button data-mode="rollcall" onclick="setMode('rollcall')">點名模式</button>
      </div>
      <button id="pauseBtn" class="btn" onclick="togglePause()">暫停</button>
    </div>
  </div>
  <div class="card">
    <div style="font-size:13px;font-weight:700;margin-bottom:6px;">即時異常時間軸</div>
    <div id="feed"><div style="color:var(--muted);font-size:13px;padding:12px 0;">目前無異常紀錄</div></div>
  </div>
</main>
<script>
let ws, state = {mode: 'exam', paused: false, focus_rate: 100, desktop_connected: false}, events = [];
function renderState() {
  document.querySelectorAll('#modeSeg button').forEach(b => b.classList.toggle('active', b.dataset.mode === state.mode));
  const pb = document.getElementById('pauseBtn');
  pb.textContent = state.paused ? '繼續監測' : '暫停';
  pb.classList.toggle('paused', state.paused);
  document.getElementById('kpiFocus').textContent = Math.round(state.focus_rate ?? 100) + '%';
  document.getElementById('kpiDesk').textContent = state.desktop_connected ? '線上' : '離線';
  document.getElementById('kpiDesk').style.color = state.desktop_connected ? 'var(--green)' : 'var(--muted)';
}
function renderEvents() {
  document.getElementById('kpiAlerts').textContent = events.length;
  const el = document.getElementById('feed');
  if (!events.length) { el.innerHTML = '<div style="color:var(--muted);font-size:13px;padding:12px 0;">目前無異常紀錄</div>'; return; }
  el.innerHTML = events.slice(0, 60).map(e => `
    <div class="event">
      <div class="dot"></div>
      <div style="flex:1">
        <div class="ev-label">${e.label}</div>
        <div class="ev-time">${e.time}${e.duration ? ' · ' + e.duration : ''}</div>
      </div>
      ${e.image_b64 ? `<img class="thumb" src="data:image/jpeg;base64,${e.image_b64}">` : ''}
    </div>`).join('');
}
function sendCmd(payload) {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify({type: 'command', ...payload}));
}
function setMode(m) { sendCmd({action: 'set_mode', mode: m}); }
function togglePause() { sendCmd({action: state.paused ? 'resume' : 'pause'}); }
function connect() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  ws = new WebSocket(`${proto}://${location.host}/ws/clients`);
  ws.onopen = () => {
    const p = document.getElementById('wsPill');
    p.textContent = '● 即時連線'; p.classList.remove('off');
  };
  ws.onclose = () => {
    const p = document.getElementById('wsPill');
    p.textContent = '● 重新連線中…'; p.classList.add('off');
    setTimeout(connect, 2500);
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === 'init') { state = msg.state || state; events = msg.events || []; renderState(); renderEvents(); }
    else if (msg.type === 'event') { if (msg.state) state = msg.state; events.unshift(msg.event); renderState(); renderEvents(); }
    else if (msg.type === 'state') { state = msg.state || state; renderState(); }
  };
}
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
connect();
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def pwa_index():
    return HTMLResponse(PWA_HTML)


if __name__ == "__main__":
    import uvicorn
    print("Classroom Monitor Relay Server v5.0 running on http://0.0.0.0:5000")
    uvicorn.run(app, host="0.0.0.0", port=5000)
