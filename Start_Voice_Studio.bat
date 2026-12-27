@echo off
chcp 65001 >nul
title Voice Studio Launcher
set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
cd /d "%ROOT_DIR%"

REM Auto-detect GPTSoVits Conda pythonw.exe (or fallback to pythonw / python on PATH)
set "PYW="
for %%P in (
    "%STUDIO_GSV_PYTHON%"
    "%USERPROFILE%\anaconda3\envs\GPTSoVits\pythonw.exe"
    "%USERPROFILE%\miniconda3\envs\GPTSoVits\pythonw.exe"
    "D:\Anaconda\envs\GPTSoVits\pythonw.exe"
    "C:\Anaconda3\envs\GPTSoVits\pythonw.exe"
    "C:\ProgramData\anaconda3\envs\GPTSoVits\pythonw.exe"
) do (
    if not defined PYW if exist "%%~P" set "PYW=%%~P"
)
if not defined PYW set "PYW=pythonw.exe"

REM 1. Start Studio backend (127.0.0.1:8860) if not already listening
netstat -ano | findstr ":8860 " | findstr "LISTENING" >nul
if %errorlevel% neq 0 (
    start "" /B "%PYW%" "%ROOT_DIR%\kotori_studio\run_studio.py"
)

REM 2. Wait for Studio API ready (max ~10s)
powershell -NoProfile -Command "for($i=0;$i-lt 25;$i++){try{if((Invoke-WebRequest 'http://127.0.0.1:8860/api/health' -TimeoutSec 1 -UseBasicParsing).StatusCode -eq 200){exit 0}}catch{}; Start-Sleep -Milliseconds 400}"

REM 3. Open native borderless desktop window via Edge --app (fallback to Chrome or default browser)
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if exist "%EDGE%" (
    start "" "%EDGE%" --app=http://127.0.0.1:8860 --window-size=1440,920
) else if exist "%CHROME%" (
    start "" "%CHROME%" --app=http://127.0.0.1:8860 --window-size=1440,920
) else (
    start "" "http://127.0.0.1:8860"
)
