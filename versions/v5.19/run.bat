@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d %~dp0
set PATH=%~dp0ffmpeg\bin;%PATH%
start "" http://127.0.0.1:8765
%~dp0python\python.exe app.py 8765
pause
