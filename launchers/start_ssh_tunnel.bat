@echo off
chcp 65001 >nul
powershell -ExecutionPolicy Bypass -File "d:\Codex\teliboka\scripts\ssh_tunnel_watchdog.ps1"
pause
