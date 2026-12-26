@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=D:\Anaconda\envs\ApplioRVC;D:\Anaconda\envs\ApplioRVC\Scripts;D:\Anaconda\envs\ApplioRVC\Library\bin;%PATH%"
echo [Kotori RVC v2 - Applio] Starting WebUI...
"D:\Anaconda\envs\ApplioRVC\python.exe" app.py --open
pause
