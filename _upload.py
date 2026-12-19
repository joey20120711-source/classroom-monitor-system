# -*- coding: utf-8 -*-
"""发布到 GitHub：创建公开仓库并上传全部文件（令牌从环境变量 GH_TOKEN 读取）。"""
import base64
import json
import os
import sys
import urllib.parse
import urllib.request

USER = "joey20120711-source"
REPO = "classroom-monitor-system"
TOKEN = os.environ.get("GH_TOKEN", "")
BASE = os.path.dirname(os.path.abspath(__file__))

if not TOKEN:
    print("缺少 GH_TOKEN 环境变量")
    sys.exit(2)

HEADERS = {
    "Authorization": "token " + TOKEN,
    "Accept": "application/vnd.github+json",
    "User-Agent": "class-monitor-uploader",
}


def api(method, url, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=HEADERS, method=method)
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read().decode("utf-8", "ignore")
        return r.status, json.loads(body) if body else {}


# 1. 创建仓库
print("创建仓库 %s/%s ..." % (USER, REPO))
try:
    st, info = api("POST", "https://api.github.com/user/repos", {
        "name": REPO,
        "description": "课堂状态智能监测系统：摄像头自动识别学生上课状态与考试异常行为（离线运行）",
        "public": True,
        "homepage": "",
    })
    print("  仓库创建成功:", info.get("html_url"))
except urllib.error.HTTPError as e:
    if e.code == 422:
        print("  仓库已存在，直接上传文件。")
    else:
        print("  创建仓库失败:", e.code, e.read().decode("utf-8", "ignore")[:200])
        sys.exit(1)

# 2. 上传文件
FILES = []
for root, dirs, names in os.walk(BASE):
    dirs[:] = [d for d in dirs if d not in ("__pycache__",)]
    for n in names:
        if n.endswith((".pyc",)):
            continue
        full = os.path.join(root, n)
        rel = os.path.relpath(full, BASE).replace("\\", "/")
        FILES.append((full, rel))
FILES.sort(key=lambda x: x[1])

ok = 0
failed = []
for full, rel in FILES:
    with open(full, "rb") as f:
        raw = f.read()
    content = base64.b64encode(raw).decode("ascii")
    url = "https://api.github.com/repos/%s/%s/contents/%s" % (
        USER, REPO, urllib.parse.quote(rel, safe="/"))
    payload = {"message": "首次上传：%s" % rel, "content": content}
    try:
        st, _ = api("PUT", url, payload)
        if st in (200, 201):
            ok += 1
            print("  上传成功: %s (%d 字节)" % (rel, len(raw)))
        else:
            failed.append((rel, "HTTP %s" % st))
            print("  异常状态: %s -> HTTP %s" % (rel, st))
    except Exception as e:
        msg = str(e)
        if hasattr(e, "read"):
            try:
                msg = e.read().decode("utf-8", "ignore")[:160]
            except Exception:
                pass
        failed.append((rel, msg))
        print("  上传失败: %s -> %s" % (rel, msg))

print("\n完成：成功 %d 个文件，失败 %d 个" % (ok, len(failed)))
print("仓库地址: https://github.com/%s/%s" % (USER, REPO))
sys.exit(1 if failed else 0)
