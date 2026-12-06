#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "================================================================"
echo "  🚀 WorkHunter — Установка локального ИИ-агента поиска работы"
echo "  📲 Код доступа в Telegram-канале: https://t.me/I2slim"
echo "================================================================"

if ! command -v python3 >/dev/null 2>&1; then
  echo "❌ Не найден Python 3. Установите Python 3.10+ (https://www.python.org/downloads/) и повторите."
  exit 1
fi

# 1. Проверка кодового слова из Telegram-канала (SHA-256)
python3 launcher.py --verify-only

# 2. Виртуальное окружение и зависимости
if [ ! -d ".venv" ]; then
  echo ""
  echo "📦 Создаю виртуальное окружение .venv..."
  python3 -m venv .venv
fi

echo "📦 Устанавливаю зависимости Python (FastAPI, WeasyPrint, Playwright, Telethon)..."
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt

# 3. Опциональная установка Chromium для автозаполнения форм (Google Forms / ATS)
echo ""
read -r -p "🌐 Установить браузер Chromium для автозаполнения анкет (Google Forms / ATS)? [y/N]: " INSTALL_PW || INSTALL_PW="n"
if [[ "${INSTALL_PW,,}" == "y" || "${INSTALL_PW,,}" == "yes" || "${INSTALL_PW,,}" == "д" ]]; then
  echo "⏳ Загружаю Playwright Chromium..."
  .venv/bin/playwright install chromium || echo "⚠️  Не удалось установить Chromium сейчас — можно сделать позже: .venv/bin/playwright install chromium"
fi

# 4. Проверка локальной Ollama
echo ""
echo "🧠 Проверяю локальную Ollama..."
if command -v ollama >/dev/null 2>&1; then
  echo "✅ Ollama найдена: $(ollama --version 2>/dev/null || echo 'OK')"
  if ollama list 2>/dev/null | grep -q "qwen2.5"; then
    echo "✅ Модель qwen2.5 уже установлена!"
  else
    read -r -p "📥 Скачать рекомендуемую модель qwen2.5:3b (~2 ГБ) для локального ИИ? [Y/n]: " PULL_MODEL || PULL_MODEL="y"
    if [[ -z "${PULL_MODEL}" || "${PULL_MODEL,,}" == "y" || "${PULL_MODEL,,}" == "yes" || "${PULL_MODEL,,}" == "д" ]]; then
      ollama pull qwen2.5:3b || echo "⚠️  Выполните позже вручную: ollama pull qwen2.5:3b"
    fi
  fi
else
  echo "⚠️  Локальная Ollama не установлена."
  echo "   WorkHunter умеет работать с быстрым скорингом (<5 мс) и без неё,"
  echo "   но для локального ИИ-анализа, писем и аудита резюме установите Ollama:"
  echo "   • Linux:  curl -fsSL https://ollama.com/install.sh | sh"
  echo "   • macOS:  https://ollama.com/download"
  echo "   После установки выполните: ollama pull qwen2.5:3b"
fi

mkdir -p data logs cv_exports
chmod +x start.sh start_daemon.sh stop.sh

echo ""
echo "================================================================"
echo "  ✅ Установка WorkHunter завершена!"
echo "  ▶  Запуск:        ./start.sh"
echo "  ▶  Запуск в фоне: ./start_daemon.sh"
echo "  🌐 Интерфейс:     http://127.0.0.1:8085"
echo "================================================================"
