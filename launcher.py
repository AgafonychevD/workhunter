#!/usr/bin/env python3
"""
WorkHunter Cross-Platform Launcher & Access Code Verifier.
Поддерживает Linux, macOS и Windows:
- Проверяет кодовое слово из Telegram-канала https://t.me/I2slim (SHA-256 без открытого пароля в коде)
- Проверяет наличие локальной Ollama (http://127.0.0.1:11434) и выводит подсказку по моделям
- Запускает сервер WorkHunter и открывает веб-интерфейс в браузере
"""

import argparse
import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from backend import access_gate  # noqa: E402


def _sanitize_proxy_env() -> None:
    for var in ("ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy"):
        val = (os.environ.get(var) or "").strip()
        if val.lower().startswith("socks://"):
            os.environ[var] = "socks5://" + val[len("socks://"):]
    for no_var in ("NO_PROXY", "no_proxy"):
        existing = [x.strip() for x in (os.environ.get(no_var) or "").split(",") if x.strip()]
        for host in ("127.0.0.1", "localhost"):
            if host not in existing:
                existing.insert(0, host)
        os.environ[no_var] = ",".join(existing)


def prompt_for_access_code(mark_web_activated: bool = False) -> bool:
    print()
    print("=" * 64)
    print("  🔐 WorkHunter — Проверка кодового слова")
    print(f"  📲 Актуальный код доступа в Telegram-канале: {access_gate.TELEGRAM_CHANNEL_URL}")
    print("=" * 64)
    for attempt in range(1, 4):
        try:
            code = input(f"Введите кодовое слово ({attempt}/3): ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nОтменено пользователем.")
            return False
        if access_gate.verify_code(code):
            if mark_web_activated:
                access_gate.mark_activated(source="cli")
            print("✅ Код доступа принят!")
            return True
        print(f"❌ Неверный код. Проверьте актуальный код в Telegram: {access_gate.TELEGRAM_CHANNEL_URL}")
    print("\nПревышено число попыток. Получите код в Telegram-канале и повторите запуск.")
    return False


def check_ollama_hint() -> None:
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [m.get("name") for m in (data.get("models") or []) if m.get("name")]
            if models:
                print(f"🧠 Локальная Ollama онлайн · модели: {', '.join(models[:5])}")
            else:
                print("⚠️  Ollama запущена, но модели ещё не скачаны. Выполните: ollama pull qwen2.5:3b")
    except Exception:
        print("ℹ️  Локальная Ollama не запущена (будет работать быстрый скоринг <5 мс).")
        print("   Для локального ИИ установите Ollama (https://ollama.com/download) и выполните: ollama pull qwen2.5:3b")


def main() -> int:
    parser = argparse.ArgumentParser(description="WorkHunter Launcher")
    parser.add_argument("--verify-only", action="store_true", help="Только проверить кодовое слово (для скрипта установки)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8085")), help="Порт веб-сервера")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"), help="Хост веб-сервера")
    parser.add_argument("--no-browser", action="store_true", help="Не открывать браузер автоматически")
    args = parser.parse_args()

    if args.verify_only:
        ok = prompt_for_access_code(mark_web_activated=False)
        return 0 if ok else 1

    _sanitize_proxy_env()
    check_ollama_hint()

    url = f"http://{args.host}:{args.port}"
    if not access_gate.is_activated():
        print(f"🔐 При первом открытии {url} введите кодовое слово из {access_gate.TELEGRAM_CHANNEL_URL}")

    if not args.no_browser:
        def _open():
            time.sleep(1.5)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()

    print(f"🚀 Запускаю WorkHunter на {url}")
    import uvicorn
    uvicorn.run("backend.main:app", host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
