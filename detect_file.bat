@echo off
cd /d "%~dp0"

if "%~1"=="" (
    echo.
    echo  Usage: drag a photo or video onto this icon.
    echo  The annotated result is saved next to the original file with "_detected" appended.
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
