"""
WorkHunter Access Gate — локальная проверка кодового слова из Telegram-канала.
Кодовое слово хранится исключительно в виде salted SHA-256 хэша (в открытом виде в коде отсутствует).
После успешной активации состояние сохраняется локально в data/.activation (добавлен в .gitignore).
"""

import hashlib
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
ACTIVATION_FILE = DATA_DIR / ".activation"

TELEGRAM_CHANNEL_URL = "https://t.me/I2slim"
TELEGRAM_CHANNEL_HANDLE = "@I2slim"

_GATE_SALT = "wh_tg_gate_v1:"
_ACCESS_CODE_SHA256 = "b01027360fcf2ff63b0ca354be9c40594857b01a3e1065b48e8c011a206c1278"


def compute_code_hash(code: str) -> str:
    normalized = (code or "").strip().lower()
    return hashlib.sha256((_GATE_SALT + normalized).encode("utf-8")).hexdigest()


def verify_code(code: str) -> bool:
    if not code or not code.strip():
        return False
    digest = compute_code_hash(code)
    return hmac.compare_digest(digest, _ACCESS_CODE_SHA256)


def _expected_token() -> str:
    return hashlib.sha256(f"wh_activated_v1:{_ACCESS_CODE_SHA256}".encode("utf-8")).hexdigest()


def is_activated() -> bool:
    try:
        if not ACTIVATION_FILE.exists():
            return False
        raw = json.loads(ACTIVATION_FILE.read_text(encoding="utf-8"))
        token = str(raw.get("token") or "")
        return bool(token) and hmac.compare_digest(token, _expected_token())
    except Exception:
        return False


def mark_activated(source: str = "web") -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "activated": True,
        "token": _expected_token(),
        "source": source,
        "activated_at": datetime.now(timezone.utc).isoformat(),
    }
    ACTIVATION_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def verify_and_activate(code: str, source: str = "web") -> Dict[str, Any]:
    if not verify_code(code):
        return {
            "ok": False,
            "activated": False,
            "error": f"Неверный код доступа. Актуальный код опубликован в Telegram-канале {TELEGRAM_CHANNEL_HANDLE}.",
            "channel_url": TELEGRAM_CHANNEL_URL,
            "channel_handle": TELEGRAM_CHANNEL_HANDLE,
        }
    mark_activated(source=source)
    return {
        "ok": True,
        "activated": True,
        "message": "Доступ успешно активирован! Добро пожаловать в WorkHunter.",
        "channel_url": TELEGRAM_CHANNEL_URL,
        "channel_handle": TELEGRAM_CHANNEL_HANDLE,
    }


def get_gate_status() -> Dict[str, Any]:
    return {
        "activated": is_activated(),
        "channel_url": TELEGRAM_CHANNEL_URL,
        "channel_handle": TELEGRAM_CHANNEL_HANDLE,
    }
