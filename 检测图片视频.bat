@echo off
chcp 65001 >nul
cd /d "%~dp0"

if "%~1"=="" (
    echo.
    echo  使用方法：把一张照片或一段视频直接拖到这个图标上。
    echo  检测结果会保存在原文件旁边，文件名后面带 "_检测结果"。
    echo.
    pause
    exit /b 1
)

set "flag=--image"
if /i "%~x1"==".mp4" set "flag=--video"
if /i "%~x1"==".avi" set "flag=--video"
if /i "%~x1"==".mov" set "flag=--video"
if /i "%~x1"==".mkv" set "flag=--video"
if /i "%~x1"==".wmv" set "flag=--video"

python main.py %flag% "%~1"
pause
