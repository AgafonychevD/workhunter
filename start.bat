@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [*] Запускаю первичную установку install.bat...
    call install.bat
    if %ERRORLEVEL% NEQ 0 exit /b 1
)

if "%PORT%"=="" set PORT=8085
echo [*] Запускаю WorkHunter на http://127.0.0.1:%PORT%
.venv\Scripts\python.exe launcher.py --port %PORT%
pause
