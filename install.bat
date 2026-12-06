@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ================================================================
echo   WorkHunter — Установка локального ИИ-агента поиска работы
echo   Код доступа в Telegram-канале: https://t.me/I2slim
echo ================================================================
echo.

where python >nul 2>nul
if %ERRORLEVEL% NEQ 0 (
    echo [X] Python 3.10+ не найден. Скачайте с https://www.python.org/downloads/ и отметьте "Add Python to PATH".
    pause
    exit /b 1
)

REM 1. Проверка кодового слова из Telegram-канала (SHA-256)
python launcher.py --verify-only
if %ERRORLEVEL% NEQ 0 (
    pause
    exit /b 1
)

REM 2. Создание виртуального окружения и установка пакетов
if not exist ".venv" (
    echo.
    echo [*] Создаю виртуальное окружение .venv...
    python -m venv .venv
)

echo [*] Устанавливаю зависимости Python...
.venv\Scripts\python.exe -m pip install --upgrade pip -q
.venv\Scripts\pip.exe install -r requirements.txt
if %ERRORLEVEL% NEQ 0 (
    echo [X] Ошибка установки зависимостей.
    pause
    exit /b 1
)

REM 3. Опциональная установка Chromium для автозаполнения анкет
echo.
set /p INSTALL_PW="Установить Chromium для автозаполнения Google Forms / ATS? [y/N]: "
if /I "%INSTALL_PW%"=="y" (
    echo [*] Загружаю Playwright Chromium...
    .venv\Scripts\playwright.exe install chromium
)

REM 4. Проверка локальной Ollama
echo.
echo [*] Проверяю локальную Ollama...
where ollama >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    echo [OK] Ollama установлена!
    set /p PULL_MODEL="Скачать рекомендуемую модель qwen2.5:3b (~2 ГБ)? [Y/n]: "
    if /I not "%PULL_MODEL%"=="n" (
        ollama pull qwen2.5:3b
    )
) else (
    echo [!] Локальная Ollama не найдена.
    echo     Для бесплатного локального ИИ скачайте Ollama: https://ollama.com/download
    echo     После установки выполните в терминале: ollama pull qwen2.5:3b
)

if not exist "data" mkdir data
if not exist "logs" mkdir logs
if not exist "cv_exports" mkdir cv_exports

echo.
echo ================================================================
echo   [OK] Установка завершена!
echo   Запустите start.bat и откройте http://127.0.0.1:8085
echo ================================================================
pause
