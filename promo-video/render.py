# -*- coding: utf-8 -*-
"""Frame-accurate Parallel Headless Chrome (CDP) + FFmpeg video renderer.

Modes:
  python render.py --preview   Render 10 keyframe PNGs (one per scene) for visual QA
  python render.py --full      Render 56.0s 1280x720@30fps H.264 MP4 (4 parallel workers) + BGM
"""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request

import imageio_ffmpeg
import websocket

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SCENE_HTML = os.path.join(SCRIPT_DIR, "scene.html")
DEFAULT_BGM = r"C:\Users\Administrator\.gemini\antigravity\brain\5b991c67-08c7-405a-a8f6-28c4db0870f3\.user_uploaded\media_1798355530620_1e5e50c9.mp4"
DEFAULT_OUT = os.path.join(SCRIPT_DIR, "ClassroomMonitor_v5_Promo.mp4")

WIDTH = 1280
HEIGHT = 720
FPS = 30
DURATION = 56.0


def find_browser() -> str:
    for p in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if os.path.exists(p):
            return p
    raise FileNotFoundError("Neither Chrome nor Edge was found.")


class CDPController:
    """Minimal Chrome DevTools Protocol client via websocket-client."""

    def __init__(self, port: int = 9333):
        self.port = port
        self.proc = None
        self.ws = None
        self.msg_id = 0
        self.user_data = tempfile.mkdtemp(prefix=f"cm_cdp_{port}_")

    def start(self, html_path: str) -> None:
        browser = find_browser()
        url = "file:///" + html_path.replace("\\", "/") + "?headless=1"
        cmd = [
            browser,
            "--headless=new",
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.user_data}",
            f"--window-size={WIDTH},{HEIGHT}",
            "--force-device-scale-factor=1",
            "--hide-scrollbars",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--no-first-run",
            "--no-default-browser-check",
            url,
        ]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = None
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=2) as r:
                    tabs = json.loads(r.read().decode("utf-8"))
                page = next((t for t in tabs if t.get("type") == "page"), None)
                if page and page.get("webSocketDebuggerUrl"):
                    ws_url = page["webSocketDebuggerUrl"]
                    break
            except Exception:
                time.sleep(0.2)
        if not ws_url:
            raise RuntimeError(f"Failed to connect to headless browser CDP on port {self.port}.")
        self.ws = websocket.create_connection(ws_url, timeout=30)
        self.call("Emulation.setDeviceMetricsOverride", {
            "width": WIDTH, "height": HEIGHT, "deviceScaleFactor": 1, "mobile": False,
        })
        self.call("Runtime.evaluate", {"expression": "window.__HEADLESS_RENDER__ = true;"})
        time.sleep(0.3)

    def call(self, method: str, params: dict | None = None) -> dict:
        self.msg_id += 1
        cid = self.msg_id
        self.ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            raw = self.ws.recv()
            msg = json.loads(raw)
            if msg.get("id") == cid:
                if "error" in msg:
                    raise RuntimeError(f"CDP error on {method}: {msg['error']}")
                return msg.get("result") or {}

    def capture_at(self, t: float, fmt: str = "jpeg", quality: int = 92) -> bytes:
        self.call("Runtime.evaluate", {"expression": f"window.renderFrame({t:.5f});"})
        params = {"format": fmt}
        if fmt == "jpeg":
            params["quality"] = quality
        res = self.call("Page.captureScreenshot", params)
        return base64.b64decode(res["data"])

    def close(self) -> None:
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        try:
            if self.proc:
                self.proc.terminate()
                self.proc.wait(timeout=5)
        except Exception:
            pass
        shutil.rmtree(self.user_data, ignore_errors=True)


def render_previews() -> None:
    out_dir = os.path.join(SCRIPT_DIR, "previews")
    os.makedirs(out_dir, exist_ok=True)
    marks = [
        ("01_chaos.png", 1.8),
        ("02_command.png", 10.7),
        ("03_engines.png", 15.2),
        ("04_apple_ui_skel.png", 24.4),
        ("05_anomaly_laser.png", 28.75),
        ("06_websocket_phone.png", 35.6),
        ("07a_reports.png", 41.6),
        ("07b_github.png", 45.4),
        ("08a_swirl.png", 48.2),
        ("08b_finale_logo.png", 52.8),
    ]
    cdp = CDPController(port=9335)
    try:
        cdp.start(SCENE_HTML)
        for fname, ts in marks:
            raw = cdp.capture_at(ts, fmt="png")
            dst = os.path.join(out_dir, fname)
            with open(dst, "wb") as f:
                f.write(raw)
            print(f"Saved preview {fname} @ t={ts:.2f}s ({len(raw)//1024} KB)", flush=True)
    finally:
        cdp.close()


def _render_chunk(worker_idx: int, start_frame: int, end_frame: int, chunk_path: str, ff: str) -> str:
    port = 9340 + worker_idx
    log_path = chunk_path + ".log"
    ff_cmd = [
        ff, "-y", "-loglevel", "error",
        "-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", str(FPS), "-i", "-",
        "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
        chunk_path,
    ]
    with open(log_path, "wb") as err_f:
        ff_proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_f)
        cdp = CDPController(port=port)
        t0 = time.time()
        try:
            cdp.start(SCENE_HTML)
            total = end_frame - start_frame
            for idx, frame_no in enumerate(range(start_frame, end_frame), start=1):
                jpg = cdp.capture_at(frame_no / float(FPS), fmt="jpeg", quality=92)
                ff_proc.stdin.write(jpg)
                if idx % 70 == 0 or idx == total:
                    rate = idx / max(time.time() - t0, 0.1)
                    print(f"  [W{worker_idx}] {idx:3d}/{total} frames ({rate:.1f} fps)", flush=True)
            ff_proc.stdin.close()
            rc = ff_proc.wait()
            if rc != 0:
                with open(log_path, "r", encoding="utf-8", errors="ignore") as lf:
                    raise RuntimeError(f"Worker {worker_idx} FFmpeg failed ({rc}): {lf.read()}")
        finally:
            cdp.close()
    return chunk_path


def render_full_video(bgm_path: str, out_path: str, workers: int = 4) -> None:
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    total_frames = int(round(DURATION * FPS))
    tmp_dir = tempfile.mkdtemp(prefix="cm_promo_chunks_")
    t0 = time.time()
    print(f"Rendering {total_frames} frames ({WIDTH}x{HEIGHT} @ {FPS}fps) across {workers} parallel workers...", flush=True)
    try:
        step = (total_frames + workers - 1) // workers
        tasks = []
        chunk_paths = []
        for wi in range(workers):
            sf = wi * step
            ef = min(total_frames, (wi + 1) * step)
            if sf >= ef:
                continue
            cp = os.path.join(tmp_dir, f"chunk_{wi}.mp4")
            chunk_paths.append(cp)
            tasks.append((wi, sf, ef, cp))

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_render_chunk, wi, sf, ef, cp, ff) for wi, sf, ef, cp in tasks]
            for fut in as_completed(futs):
                fut.result()

        concat_list = os.path.join(tmp_dir, "concat.txt")
        with open(concat_list, "w", encoding="utf-8") as f:
            for cp in chunk_paths:
                f.write(f"file '{cp.replace(chr(92), '/')}'\n")

        print("Concatenating chunks & muxing BGM audio...", flush=True)
        mux_cmd = [
            ff, "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", concat_list,
            "-ss", "0", "-t", f"{DURATION:.2f}", "-i", bgm_path,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-af", f"afade=t=in:st=0:d=0.4,afade=t=out:st={DURATION - 2.6:.2f}:d=2.6",
            "-movflags", "+faststart",
            "-shortest",
            out_path,
        ]
        subprocess.run(mux_cmd, check=True)
        size_mb = os.path.getsize(out_path) / 1048576.0
        print(f"DONE! Saved {out_path} ({size_mb:.2f} MB) in {time.time() - t0:.1f}s", flush=True)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--bgm", default=DEFAULT_BGM)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args()
    if args.preview:
        render_previews()
    elif args.full:
        render_full_video(args.bgm, args.out, workers=args.workers)
    else:
        render_previews()
