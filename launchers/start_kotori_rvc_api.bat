@echo off
chcp 65001 >nul
title Kotori RVC v2 Singing Cover API (127.0.0.1:7860)
cd /d d:\Codex\teliboka
set PYTHONIOENCODING=utf-8
echo ============================================================
echo   Kotori RVC v2 48kHz Singing Cover API (AstrBot Backend)
echo   Listen : http://127.0.0.1:7860/
echo   Tunnel : remote 172.17.0.1:7860 -^> local 127.0.0.1:7860
echo   Models : Kotori_V2_Pro (index=0.75) / Kotori_V2_Soft (0.60)
echo ============================================================
D:\Anaconda\envs\GPTSoVits\python.exe d:\Codex\teliboka\scripts\run_kotori_rvc_api.py
pause
