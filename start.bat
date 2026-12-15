@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
set PATH=%~dp0ffmpeg\bin;%PATH%
start "" "%~dp0python\pythonw.exe" "%~dp0gui.py"
