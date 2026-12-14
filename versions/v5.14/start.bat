@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d %~dp0
set PATH=%~dp0ffmpeg\bin;%PATH%
start "" /min %~dp0python\python.exe app.py 8765
timeout /t 2 /nobreak >nul
where msedge >nul 2>nul
if %errorlevel%==0 (
  start "" msedge --app=http://127.0.0.1:8765
) else (
  start "" chrome --app=http://127.0.0.1:8765
)
