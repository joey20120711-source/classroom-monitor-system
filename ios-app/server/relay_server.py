# -*- coding: utf-8 -*-
"""课堂监测异常事件中转服务。

- Windows 监测程序把异常 POST 到 /api/report
- 老师手机上的"课堂监控助手"App 每 15 秒从 /api/events 拉取

部署（学校内网任意一台一直开着的电脑）：
  1. 安装 Python，然后执行：pip install flask
  2. 运行：python relay_server.py     （默认端口 5000）
  3. 把该电脑的地址（如 http://192.168.1.10:5000）填到：
     - Windows 监测程序"异常上报手机"输入框（http 开头的地址会被当作机器人地址发送）
     - 手机 App 的设置页
"""
import json
import threading
import time

from flask import Flask, jsonify, request

app = Flask(__name__)

EVENTS = []
MAX_EVENTS = 500
_lock = threading.Lock()


@app.route("/api/report", methods=["POST"])
def report():
    data = request.get_json(silent=True) or {}
    # 兼容两种格式：钉钉/企微机器人格式 或 直接的 label 字段
    content = ""
    if isinstance(data.get("text"), dict):
        content = data["text"].get("content", "")
    label = str(data.get("label") or content or "未知异常")
    with _lock:
        EVENTS.append({
            "id": int(time.time() * 1000),
            "time": str(data.get("time") or time.strftime("%H:%M:%S")),
            "label": label,
            "duration": str(data.get("duration") or ""),
        })
        del EVENTS[:-MAX_EVENTS]
    return jsonify({"ok": True})


@app.route("/api/events")
def events():
    with _lock:
        return jsonify(list(reversed(EVENTS))[:200])


if __name__ == "__main__":
    print("课堂监测中转服务已启动，监听 0.0.0.0:5000")
    app.run(host="0.0.0.0", port=5000)
