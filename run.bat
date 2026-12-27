@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [1/2] Creating virtual environment...
    python -m venv .venv
    echo [2/2] Installing dependencies...
    .venv\Scripts\pip.exe install -r requirements.txt
)
start "" .venv\Scripts\pythonw.exe main.py
