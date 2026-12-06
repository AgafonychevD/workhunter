#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p logs

if [ ! -d ".venv" ]; then
  echo "❌ Сначала выполните установку: ./install.sh"
  exit 1
fi

if [ -f logs/workhunter.pid ] && kill -0 "$(cat logs/workhunter.pid)" 2>/dev/null; then
  echo "WorkHunter уже запущен (PID $(cat logs/workhunter.pid)) → http://127.0.0.1:${PORT:-8085}"
  exit 0
fi

if pgrep -f "[l]auncher.py" >/dev/null 2>&1 || pgrep -f "[u]vicorn backend.main:app" >/dev/null 2>&1; then
  pkill -f "[l]auncher.py" 2>/dev/null || true
  pkill -f "[u]vicorn backend.main:app" 2>/dev/null || true
  sleep 0.8
fi

nohup .venv/bin/python launcher.py --port "${PORT:-8085}" --no-browser > logs/workhunter.log 2>&1 &
echo $! > logs/workhunter.pid
sleep 1.5
if kill -0 "$(cat logs/workhunter.pid)" 2>/dev/null; then
  echo "✅ WorkHunter запущен в фоне (PID $(cat logs/workhunter.pid)) → http://127.0.0.1:${PORT:-8085}"
  echo "   Логи: logs/workhunter.log | Остановить: ./stop.sh"
else
  echo "❌ Не удалось запустить WorkHunter. Последние строки logs/workhunter.log:"
  tail -n 20 logs/workhunter.log
  exit 1
fi
