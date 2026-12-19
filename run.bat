@echo off
chcp 65001 >nul
title 课堂状态智能监测系统
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo.
    echo  [错误] 没有检测到 Python！
    echo  请先安装 Python 3.10 或 3.11（安装时务必勾选 "Add Python to PATH"）。
    echo  下载地址：https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

echo 正在检查/安装依赖（第一次运行需要几分钟，请耐心等待）...
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple --disable-pip-version-check
if errorlevel 1 (
    echo.
    echo  [错误] 依赖安装失败，请检查网络连接后重新运行本程序。
    pause
    exit /b 1
)

echo 正在补齐离线模型文件...
python -c "import mediapipe, os, shutil, sys; base = os.path.dirname(os.path.abspath(mediapipe.__file__)); pairs = [('models/pose_landmark_lite.tflite', 'modules/pose_landmark/pose_landmark_lite.tflite'), ('models/pose_detection.tflite', 'modules/pose_detection/pose_detection.tflite')]; [shutil.copyfile(s, os.path.join(base, d)) for s, d in pairs if os.path.exists(s) and not os.path.exists(os.path.join(base, d))]; print('模型文件已就绪')"

python main.py
pause
