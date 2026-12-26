@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=D:\Anaconda\envs\GPTSoVits;D:\Anaconda\envs\GPTSoVits\Scripts;D:\Anaconda\envs\GPTSoVits\Library\bin;%PATH%"
echo [Kotori GPT-SoVITS v5] Starting Main WebUI (port 9874)...
"D:\Anaconda\envs\GPTSoVits\python.exe" webui.py zh_CN
pause
