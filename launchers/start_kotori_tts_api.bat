@echo off
chcp 65001 >nul
cd /d "d:\Codex\teliboka\GPT-SoVITS"
set "PATH=D:\Anaconda\envs\GPTSoVits;D:\Anaconda\envs\GPTSoVits\Scripts;D:\Anaconda\envs\GPTSoVits\Library\bin;%PATH%"
echo ============================================================
echo   Kotori V2 (GPT-SoVITS v5dev) QQ Bot TTS API Server
echo   Endpoint: http://127.0.0.1:9880  (/tts  and  /health)
echo ============================================================
"D:\Anaconda\envs\GPTSoVits\python.exe" "d:\Codex\teliboka\scripts\run_kotori_tts_api.py" -a 127.0.0.1 -p 9880
pause
