#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "ℹ️  Виртуальное окружение ещё не создано — запускаю установку ./install.sh..."
  chmod +x install.sh
  ./install.sh
fi

PORT="${PORT:-8085}"
exec .venv/bin/python launcher.py --port "${PORT}" "$@"
