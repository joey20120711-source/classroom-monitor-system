@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="" (
    echo Drag and drop a photo or video file onto this script.
    pause
    exit /b
)
set "EXT=%~x1"
if /i "%EXT%"==".jpg" goto IMG
if /i "%EXT%"==".jpeg" goto IMG
if /i "%EXT%"==".png" goto IMG
if /i "%EXT%"==".bmp" goto IMG
python main.py --video "%~1"
pause
exit /b
:IMG
python main.py --image "%~1"
pause
