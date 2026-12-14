@echo off
cd /d %~dp0
set PATH=%~dp0ffmpeg\bin;%PATH%
start "" http://127.0.0.1:8765
%~dp0python\python.exe app.py 8765
pause
