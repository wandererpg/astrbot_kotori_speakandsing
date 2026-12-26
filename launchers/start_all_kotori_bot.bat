@echo off
chcp 65001 >nul
title Kotori QQ Bot All-in-One Launcher (TTS 9880 + RVC 7860 + SSH Tunnel)
cd /d d:\Codex\teliboka

echo ============================================================
echo   Kotori QQ Bot Local Backend One-Click Launcher
echo   1) Kotori V2 v5dev TTS API       : 127.0.0.1:9880
echo   2) Kotori RVC v2 Singing API     : 127.0.0.1:7860
echo   3) Passwordless SSH Reverse Tunnel -^> Cloud Server (see tunnel_config.ini)
echo ============================================================

netstat -ano | findstr ":9880 " | findstr "LISTENING" >nul
if %errorlevel%==0 (
    echo [SKIP] Port 9880 ^(Kotori TTS^) is already listening.
) else (
    echo [START] Launching Kotori TTS API ^(9880^)...
    start "Kotori TTS API (9880)" cmd /k "d:\Codex\teliboka\start_kotori_tts_api.bat"
)

netstat -ano | findstr ":7860 " | findstr "LISTENING" >nul
if %errorlevel%==0 (
    echo [SKIP] Port 7860 ^(Kotori RVC^) is already listening.
) else (
    echo [START] Launching Kotori RVC Singing API ^(7860^)...
    start "Kotori RVC Singing API (7860)" cmd /k "d:\Codex\teliboka\start_kotori_rvc_api.bat"
)

echo [START] Launching SSH Reverse Tunnel ^(9880 + 7860^)...
start "Kotori SSH Tunnel" cmd /k "d:\Codex\teliboka\start_ssh_tunnel.bat"

echo.
echo All services launched! Keep the 3 minimized windows running while using QQ Bot.
timeout /t 5
