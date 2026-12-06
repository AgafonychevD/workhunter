#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ -f logs/workhunter.pid ]; then
  kill "$(cat logs/workhunter.pid)" 2>/dev/null || true
  rm -f logs/workhunter.pid
fi
pkill -f "[l]auncher.py" 2>/dev/null || true
pkill -f "[u]vicorn backend.main:app" 2>/dev/null || true
echo "⏹ WorkHunter остановлен."
