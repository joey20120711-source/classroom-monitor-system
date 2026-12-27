# -*- coding: utf-8 -*-
"""GitHub Releases version checker & one-click portable updater (preserves data/)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.request

from core import APP_VERSION
from core.paths import APP_DIR


def _parse_ver(v: str) -> tuple[int, ...]:
    v = (v or "").strip().lstrip("vV")
    parts = []
    for seg in v.split("."):
        num = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts or [0])


def check_latest_release(repo: str, timeout: int = 8) -> dict:
    """Query GitHub Releases API for latest version.

    Returns dict: {"ok": bool, "has_update": bool, "latest": str, "current": str,
                   "download_url": str, "html_url": str, "notes": str, "error": str}
    """
    repo = (repo or "").strip().strip("/")
    if not repo or "/" not in repo:
        return {"ok": False, "has_update": False, "current": APP_VERSION,
                "error": "GitHub repository not configured (owner/repo)."}
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": f"ClassMonitor/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "ignore"))
        tag = str(data.get("tag_name") or "").lstrip("vV")
        assets = data.get("assets") or []
        zip_asset = next(
            (a for a in assets if str(a.get("name", "")).lower().endswith(".zip")),
            None,
        )
        return {
            "ok": True,
            "has_update": _parse_ver(tag) > _parse_ver(APP_VERSION),
            "latest": tag or APP_VERSION,
            "current": APP_VERSION,
            "download_url": zip_asset.get("browser_download_url", "") if zip_asset else "",
            "html_url": data.get("html_url", ""),
            "notes": str(data.get("body") or "")[:600],
            "error": "",
        }
    except Exception as exc:
        return {"ok": False, "has_update": False, "current": APP_VERSION, "error": str(exc)}


def download_and_apply_update(download_url: str, on_progress=None) -> tuple[bool, str]:
    """Download portable zip and launch a safe PowerShell updater that preserves `data/`."""
    if not download_url:
        return False, "No downloadable zip asset found in release."
    tmp_dir = tempfile.mkdtemp(prefix="cm_update_")
    zip_path = os.path.join(tmp_dir, "update.zip")
    try:
        req = urllib.request.Request(download_url, headers={"User-Agent": f"ClassMonitor/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=60) as r, open(zip_path, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0)
            read = 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                read += len(chunk)
                if on_progress and total:
                    on_progress(min(100, int(read * 100 / total)))
    except Exception as exc:
        return False, f"Download failed: {exc}"

    # Write a clean update script that waits for app exit, extracts new files,
    # and explicitly skips overwriting `data/`!
    script_path = os.path.join(tmp_dir, "apply_update.ps1")
    exe_cmd = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{sys.executable}" "{os.path.join(APP_DIR, "main.py")}"'
    ps_script = f'''
Start-Sleep -Seconds 2
$extract = "{os.path.join(tmp_dir, "extracted")}"
Expand-Archive -Path "{zip_path}" -DestinationPath $extract -Force
$src = $extract
$items = Get-ChildItem -Path $src
if ($items.Count -eq 1 -and $items[0].PSIsContainer) {{ $src = $items[0].FullName }}
Get-ChildItem -Path $src | Where-Object {{ $_.Name -ne "data" }} | ForEach-Object {{
    Copy-Item -Path $_.FullName -Destination "{APP_DIR}" -Recurse -Force
}}
Start-Process -FilePath "cmd.exe" -ArgumentList '/c start "" {exe_cmd}' -WindowStyle Hidden
'''
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(ps_script)

    subprocess.Popen(
        ["powershell", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", script_path],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return True, "Updater launched; restarting with data/ preserved."
