"""
Гибкая 3-режимная интеграция Telegram для WorkHunter (работает БЕЗ ошибки my.telegram.org/apps!):

1. Режим «Каналы + Telegram Desktop» (РАБОТАЕТ СРАЗУ, 0 ключей, без my.telegram.org):
   - Бесплатный парсинг 38+ открытых Telegram-каналов с вакансиями напрямую через https://t.me/s/<channel>
     с извлечением реальных @username рекрутеров, email и ссылок на вакансии.
   - Отправка в 1 клик через нативный Telegram Desktop (tg://resolve?domain=...) и Web (https://t.me/...)
     с автосохранением адаптированного PDF-CV в папку cv_exports/tg_ready/.

2. Режим «Telegram-бот помощник» через @BotFather (РЕКОМЕНДУЕТСЯ · 30 секунд · НИКОГДА не даёт ошибку my.telegram.org!):
   - Создаётся прямо внутри Telegram у @BotFather (нужен только Bot Token).
   - Автоматически присылает готовый пакет отклика прямо в ваш Telegram (телефон или ПК):
     адаптированный PDF-CV + PDF-Портфолио + текст сопроводительного письма + кнопка «Написать @hr_recruiter».

3. Режим «MTProto / Telethon» (опционально для продвинутых пользователей, если my.telegram.org/apps выдал api_id и api_hash):
   - Поддерживает прокси (SOCKS5 / HTTP) из настроек и автоотправку напрямую в личку @username с защитой от спамблока.
"""

import asyncio
import io
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse

import httpx

from backend import db

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CV_TG_READY_DIR = BASE_DIR / "cv_exports" / "tg_ready"
SESSION_PREFIX = DATA_DIR / "workhunter_tg"

TG_VACANCY_ID_BASE = 6_000_000_000
TG_BOT_API_BASE = "https://api.telegram.org"

# Глобальная блокировка доступа к SQLite-файлу сессии Telethon
_tg_lock = asyncio.Lock()
# Блокировка getUpdates, чтобы фоновый поллер callback-кнопок и detect_bot_chat_id не конфликтовали (HTTP 409)
_bot_poll_lock = asyncio.Lock()
# Временное хранилище phone_code_hash между шагами входа
_pending_auth: Dict[str, str] = {}


def normalize_tg_username(raw: Optional[str]) -> str:
    if not raw:
        return ""
    s = str(raw).strip()
    s = re.sub(r"^https?://(?:www\.)?(?:t\.me|telegram\.me)/", "", s, flags=re.I)
    s = s.split("?")[0].split("/")[0].strip().lstrip("@")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9_]{3,31}$", s):
        return ""
    return f"@{s}"


def _parse_api_creds(settings: Dict[str, Any]) -> Tuple[Optional[int], str]:
    raw_id = str(settings.get("tg_api_id") or "").strip()
    api_hash = str(settings.get("tg_api_hash") or "").strip()
    try:
        api_id = int(raw_id) if raw_id else None
    except ValueError:
        api_id = None
    return api_id, api_hash


def _parse_telethon_proxy(proxy_url: Optional[str]):
    """Преобразует proxy_url (socks5://... или http://...) в формат, понятный Telethon."""
    if not proxy_url or not str(proxy_url).strip():
        return None
    p = str(proxy_url).strip()
    if p.lower().startswith("socks://"):
        p = "socks5://" + p[len("socks://"):]
    u = urlparse(p)
    if not u.hostname or not u.port:
        return None
    scheme = (u.scheme or "socks5").lower()
    if scheme in ("socks5", "socks5h"):
        ptype = "socks5"
    elif scheme in ("socks4", "socks4a"):
        ptype = "socks4"
    else:
        ptype = "http"
    return (ptype, u.hostname, int(u.port), True, u.username, u.password)


def _create_client(api_id: int, api_hash: str, proxy_url: Optional[str] = None):
    from telethon import TelegramClient

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    proxy_cfg = _parse_telethon_proxy(proxy_url)
    kwargs: Dict[str, Any] = {}
    if proxy_cfg:
        kwargs["proxy"] = proxy_cfg
    return TelegramClient(str(SESSION_PREFIX), api_id, api_hash, **kwargs)


def _bot_http_client(proxy_url: Optional[str] = None, timeout: float = 15.0) -> httpx.AsyncClient:
    kwargs: Dict[str, Any] = {"timeout": timeout, "follow_redirects": True}
    if proxy_url and str(proxy_url).strip():
        p = str(proxy_url).strip()
        if p.lower().startswith("socks://"):
            p = "socks5://" + p[len("socks://"):]
        kwargs["proxy"] = p
    return httpx.AsyncClient(**kwargs)


# ==================== ЕДИНЫЙ СТАТУС ВСЕХ 3 РЕЖИМОВ TELEGRAM ====================

async def get_telegram_status(settings: Dict[str, Any]) -> Dict[str, Any]:
    api_id, api_hash = _parse_api_creds(settings)
    bot_token = str(settings.get("tg_bot_token") or "").strip()
    bot_chat_id = str(settings.get("tg_bot_chat_id") or "").strip()
    bot_username = str(settings.get("tg_bot_username") or "").strip()
    sent_today = db.count_telegrams_sent_today()
    daily_limit = int(settings.get("tg_daily_limit") or 12)
    session_file = Path(f"{SESSION_PREFIX}.session")

    tg_sources = db.list_open_sources(kind="telegram_web", active_only=True)
    channels_count = len(tg_sources) or len(settings.get("tg_channels") or [])

    bot_configured = bool(bot_token)
    bot_connected = bool(bot_token and bot_chat_id)
    mtproto_configured = bool(api_id and api_hash)
    mtproto_connected = False
    mtproto_user = None
    mtproto_error = None

    if mtproto_configured and session_file.exists():
        async with _tg_lock:
            client = _create_client(api_id, api_hash, proxy_url=settings.get("proxy_url"))
            try:
                await client.connect()
                if await client.is_user_authorized():
                    me = await client.get_me()
                    mtproto_connected = True
                    mtproto_user = {
                        "id": me.id,
                        "username": f"@{me.username}" if me.username else "",
                        "first_name": me.first_name or "",
                        "phone": me.phone or "",
                    }
            except Exception as e:
                mtproto_error = str(e)
            finally:
                await client.disconnect()

    if mtproto_connected:
        active_mode = "mtproto"
        u_lbl = mtproto_user.get("username") or mtproto_user.get("first_name") or "OK"
        msg = f"MTProto подключён ({u_lbl}) · парсинг {channels_count} каналов активен"
    elif bot_connected:
        active_mode = "bot"
        msg = f"Бот @{bot_username or 'WorkHunterBot'} подключён (без my.telegram.org!) · парсинг {channels_count} каналов активен"
    else:
        active_mode = "desktop"
        msg = f"Парсинг {channels_count} каналов (t.me/s/) и отправка в Telegram Desktop работают сразу! Для доставки CV себе в Telegram подключите бота @BotFather."

    return {
        "web_scraper_ready": True,
        "desktop_ready": True,
        "channels_count": channels_count,
        "active_mode": active_mode,
        "bot_configured": bot_configured,
        "bot_connected": bot_connected,
        "bot_username": bot_username,
        "bot_chat_id": bot_chat_id,
        "mtproto_configured": mtproto_configured,
        "mtproto_connected": mtproto_connected,
        "configured": mtproto_configured or bot_configured,
        "connected": mtproto_connected or bot_connected,
        "user": mtproto_user or ({"username": f"@{bot_username}", "first_name": "Bot Companion"} if bot_connected else None),
        "sent_today": sent_today,
        "daily_limit": daily_limit,
        "message": msg,
        "error": mtproto_error,
    }


# ==================== РЕЖИМ 1: DESKTOP DISPATCH (0 КЛЮЧЕЙ, 0 ОШИБОК) ====================

def prepare_tg_desktop_dispatch(
    *,
    vacancy: Dict[str, Any],
    resume: Dict[str, Any],
    to_username: str,
    message_text: str,
    pdf_bytes: Optional[bytes] = None,
    portfolio_bytes: Optional[bytes] = None,
) -> Dict[str, Any]:
    """
    Сохраняет адаптированный PDF-CV (и опционально Портфолио) в локальную папку cv_exports/tg_ready/
    и формирует прямые ссылки tg://resolve (Telegram Desktop) и https://t.me/ (Web) с предзаполненным письмом.
    """
    handle = normalize_tg_username(to_username)
    clean_user = handle.lstrip("@")
    CV_TG_READY_DIR.mkdir(parents=True, exist_ok=True)

    safe_company = re.sub(r"[^a-zA-Zа-яА-ЯёЁ0-9_-]+", "_", str(vacancy.get("company_title") or "company"))[:28].strip("_") or "company"
    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(resume.get("slug") or "cv"))
    from backend.seed_resumes import build_safe_filename
    cand = db.get_all_settings(mask_secrets=False).get("candidate_profile")

    cv_path: Optional[str] = None
    if pdf_bytes:
        cv_file = CV_TG_READY_DIR / build_safe_filename(cand, f"CV_{safe_slug}_{safe_company}", ext="pdf")
        cv_file.write_bytes(pdf_bytes)
        cv_path = str(cv_file)

    port_path: Optional[str] = None
    if portfolio_bytes:
        p_file = CV_TG_READY_DIR / build_safe_filename(cand, "Portfolio", ext="pdf")
        p_file.write_bytes(portfolio_bytes)
        port_path = str(p_file)

    text_short = (message_text or "").strip()[:1200]
    enc_text = quote(text_short)
    tg_desktop_url = f"tg://resolve?domain={clean_user}&text={enc_text}" if clean_user else ""
    tg_web_url = f"https://t.me/{clean_user}?text={enc_text}" if clean_user else ""

    return {
        "ok": True,
        "to": handle,
        "tg_desktop_url": tg_desktop_url,
        "tg_web_url": tg_web_url,
        "cv_file_path": cv_path,
        "portfolio_file_path": port_path,
        "folder_path": str(CV_TG_READY_DIR),
        "message_text": text_short,
    }


# ==================== РЕЖИМ 2: TELEGRAM BOT COMPANION (@BotFather — БЕЗ my.telegram.org!) ====================

async def connect_telegram_bot(bot_token: str, proxy_url: Optional[str] = None) -> Dict[str, Any]:
    """Проверяет Bot Token из @BotFather, сохраняет его и пытается сразу найти chat_id пользователя."""
    token = (bot_token or "").strip()
    if not token or ":" not in token:
        return {
            "ok": False,
            "error": "Вставьте корректный токен бота от @BotFather (формат: 1234567890:AAH...).",
        }
    try:
        async with _bot_http_client(proxy_url=proxy_url) as client:
            r = await client.get(f"{TG_BOT_API_BASE}/bot{token}/getMe")
            data = r.json() if r.content else {}
            if r.status_code != 200 or not data.get("ok"):
                return {"ok": False, "error": data.get("description") or f"Неверный токен бота (HTTP {r.status_code})."}
            bot_info = data["result"]
            bot_username = bot_info.get("username") or ""

            # Пробуем сразу найти chat_id из последних сообщений (/start)
            chat_id = ""
            chat_user = ""
            ru = await client.get(f"{TG_BOT_API_BASE}/bot{token}/getUpdates", params={"limit": 20})
            if ru.status_code == 200:
                upd_data = ru.json() or {}
                for upd in reversed(upd_data.get("result") or []):
                    msg = upd.get("message") or upd.get("edited_message") or {}
                    ch = msg.get("chat") or {}
                    if ch.get("type") == "private" and ch.get("id"):
                        chat_id = str(ch["id"])
                        chat_user = ch.get("username") or ch.get("first_name") or ""
                        break

        patch: Dict[str, Any] = {
            "tg_bot_token": token,
            "tg_bot_username": bot_username,
        }
        if chat_id:
            patch["tg_bot_chat_id"] = chat_id
            patch["tg_mode"] = "bot"
        db.update_settings(patch)

        if chat_id:
            return {
                "ok": True,
                "connected": True,
                "bot_username": bot_username,
                "chat_id": chat_id,
                "bot_url": f"https://t.me/{bot_username}?start=workhunter",
                "message": f"Бот @{bot_username} подключён к вашему чату ({'@' + chat_user if chat_user else chat_id})!",
            }
        return {
            "ok": True,
            "connected": False,
            "needs_start": True,
            "bot_username": bot_username,
            "bot_url": f"https://t.me/{bot_username}?start=workhunter",
            "message": f"Токен @{bot_username} проверен! Откройте бота по ссылке t.me/{bot_username}, нажмите «Запустить (/start)» и затем кнопку «Определить мой чат».",
        }
    except Exception as e:
        return {"ok": False, "error": f"Не удалось подключиться к Telegram Bot API: {e}"}


async def detect_bot_chat_id(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Определяет chat_id владельца из последних апдейтов бота после нажатия /start."""
    token = str(settings.get("tg_bot_token") or "").strip()
    bot_username = str(settings.get("tg_bot_username") or "").strip()
    if not token:
        return {"ok": False, "error": "Сначала вставьте токен бота от @BotFather и нажмите «Подключить бота»."}
    try:
        async with _bot_poll_lock:
            async with _bot_http_client(proxy_url=settings.get("proxy_url")) as client:
                ru = await client.get(f"{TG_BOT_API_BASE}/bot{token}/getUpdates", params={"limit": 30})
                data = ru.json() if ru.content else {}
                if ru.status_code != 200 or not data.get("ok"):
                    return {"ok": False, "error": data.get("description") or f"HTTP {ru.status_code}"}
                chat_id = ""
                chat_user = ""
                for upd in reversed(data.get("result") or []):
                    msg = upd.get("message") or upd.get("edited_message") or {}
                    ch = msg.get("chat") or {}
                    if ch.get("type") == "private" and ch.get("id"):
                        chat_id = str(ch["id"])
                        chat_user = ch.get("username") or ch.get("first_name") or ""
                        break
                if not chat_id:
                    return {
                        "ok": False,
                        "error": f"Бот пока не получил /start. Откройте https://t.me/{bot_username} в Telegram, отправьте /start (или любое слово) и нажмите эту кнопку снова.",
                    }
                db.update_settings({"tg_bot_chat_id": chat_id, "tg_mode": "bot"})
                await client.post(
                    f"{TG_BOT_API_BASE}/bot{token}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": "✅ WorkHunter подключён! Буду присылать готовые чистые пакеты (1-стр. CV PDF + письмо со ссылкой на открытый документ портфолио в одном сообщении) — просто нажмите «Переслать → Скрыть имя отправителя» нужному HR.",
                    },
                )
                return {
                    "ok": True,
                    "connected": True,
                    "chat_id": chat_id,
                    "bot_username": bot_username,
                    "message": f"Чат подключён ({'@' + chat_user if chat_user else chat_id})! Отправили подтверждение в ваш Telegram.",
                }
    except Exception as e:
        return {"ok": False, "error": f"Ошибка определения чата: {e}"}


def disconnect_telegram_bot() -> Dict[str, Any]:
    db.update_settings({"tg_bot_token": "", "tg_bot_chat_id": "", "tg_bot_username": "", "tg_mode": "desktop"})
    return {"ok": True, "message": "Telegram-бот отключён."}


def _fit_tg_caption(text: str, max_len: int = 1020) -> Tuple[str, bool]:
    """Аккуратно подгоняет письмо под лимит подписи файла Telegram (1024 симв.), сохраняя подпись/контакты в конце."""
    clean = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if len(clean) <= max_len:
        return clean, False

    lines = clean.splitlines()
    suffix = ""
    body_lines = lines
    # Если последние 1-3 строки — подпись с контактами, сохраняем её в конце
    tail_cand = "\n".join(lines[-2:]).strip() if len(lines) >= 3 else ""
    if tail_cand and len(tail_cand) <= 170 and re.search(r"(@|с уважением|best regards|\+7|t\.me|контакты)", tail_cand, re.I):
        suffix = "\n\n" + tail_cand
        body_lines = lines[:-2]

    body = "\n".join(body_lines).strip()
    budget = max_len - len(suffix) - 2
    if budget < 200:
        suffix = ""
        body = clean
        budget = max_len - 2

    cut = body[:budget]
    # Режем по концу абзаца или предложения
    for sep in ("\n\n", "\n", ". ", "! ", "? "):
        pos = cut.rfind(sep)
        if pos >= int(budget * 0.55):
            cut = cut[: pos + (0 if sep.startswith("\n") else 1)].rstrip()
            break
    else:
        pos = cut.rfind(" ")
        cut = (cut[:pos] if pos > 0 else cut).rstrip(" ,;:-") + "…"

    return (cut + suffix).strip()[:max_len], True


async def send_application_via_bot(
    *,
    settings: Dict[str, Any],
    vacancy: Dict[str, Any],
    resume: Dict[str, Any],
    to_username: str,
    message_text: str,
    pdf_bytes: Optional[bytes] = None,
    pdf_filename: str = "Candidate_CV.pdf",
    extra_files: Optional[List[Tuple[bytes, str]]] = None,
) -> Dict[str, Any]:
    """
    Режим «Пересылка HR за 2 секунды» через @BotFather (0 риска спамблока, без my.telegram.org):
    1) Единый чистый пакет (sendMediaGroup для 2+ PDF или sendDocument для 1 PDF):
       PDF-CV + PDF-Портфолио + чистый текст письма в подписи БЕЗ служебных шапок WorkHunter.
       В Telegram жмёте «Переслать» → @hr → «Скрыть имя отправителя» — HR сразу получает всё одним блоком от вашего личного аккаунта!
    2) Компактный пульт управления прямо под пакетом:
       ник @hr (тап для копирования), кнопка «Открыть чат @hr», ссылка на вакансию и кнопка «✅ Отметить «Откликнулся»».
    """
    token = str(settings.get("tg_bot_token") or "").strip()
    chat_id = str(settings.get("tg_bot_chat_id") or "").strip()
    if not token or not chat_id:
        return {
            "ok": False,
            "requires_bot": True,
            "error": "Подключите Telegram-бота (@BotFather) в «Настройки → 05 · Telegram» (занимает 30 секунд, без my.telegram.org).",
        }

    handle = normalize_tg_username(to_username)
    clean_handle = handle.lstrip("@")
    vid = vacancy.get("id")
    title = str(vacancy.get("title") or "Вакансия")
    company = str(vacancy.get("company_title") or "Компания")
    vac_url = str(vacancy.get("apply_url") or vacancy.get("hirify_url") or "")
    clean_text = (message_text or "").strip()
    caption_text, was_trimmed = _fit_tg_caption(clean_text, max_len=1020)

    docs: List[Tuple[str, bytes]] = []
    if pdf_bytes:
        docs.append((pdf_filename, pdf_bytes))
    for ef_bytes, ef_name in (extra_files or []):
        if ef_bytes:
            docs.append((ef_name, ef_bytes))

    try:
        async with _bot_http_client(proxy_url=settings.get("proxy_url"), timeout=30.0) as client:
            package_msg_id: Optional[int] = None
            package_mode = "text"

            # ---------- Сообщение 1: Единый чистый пакет для пересылки HR (без шапок бота) ----------
            if len(docs) >= 2:
                package_mode = "media_group"
                media_arr: List[Dict[str, Any]] = []
                files_map: Dict[str, Tuple[str, bytes, str]] = {}
                last_idx = len(docs) - 1
                for idx, (fname, fbytes) in enumerate(docs[:10]):
                    attach_key = f"file{idx}"
                    item_obj: Dict[str, Any] = {
                        "type": "document",
                        "media": f"attach://{attach_key}",
                    }
                    # В Telegram для группы документов (Mode::Column) подпись на ПОСЛЕДНЕМ файле
                    # отображается единым блоком ровно внизу под всеми прикреплёнными PDF!
                    if idx == last_idx and caption_text:
                        item_obj["caption"] = caption_text
                    media_arr.append(item_obj)
                    files_map[attach_key] = (fname, fbytes, "application/pdf")

                r_pkg = await client.post(
                    f"{TG_BOT_API_BASE}/bot{token}/sendMediaGroup",
                    data={"chat_id": chat_id, "media": json.dumps(media_arr, ensure_ascii=False)},
                    files=files_map,
                )
                body_pkg = r_pkg.json() if r_pkg.content else {}
                if r_pkg.status_code != 200 or not body_pkg.get("ok"):
                    return {"ok": False, "error": body_pkg.get("description") or f"Bot API sendMediaGroup HTTP {r_pkg.status_code}"}
                res_list = body_pkg.get("result") or []
                if res_list and isinstance(res_list, list):
                    package_msg_id = res_list[-1].get("message_id")
            elif len(docs) == 1:
                package_mode = "document"
                fname, fbytes = docs[0]
                data_doc: Dict[str, Any] = {"chat_id": chat_id}
                if caption_text:
                    data_doc["caption"] = caption_text
                r_pkg = await client.post(
                    f"{TG_BOT_API_BASE}/bot{token}/sendDocument",
                    data=data_doc,
                    files={"document": (fname, fbytes, "application/pdf")},
                )
                body_pkg = r_pkg.json() if r_pkg.content else {}
                if r_pkg.status_code != 200 or not body_pkg.get("ok"):
                    return {"ok": False, "error": body_pkg.get("description") or f"Bot API sendDocument HTTP {r_pkg.status_code}"}
                package_msg_id = (body_pkg.get("result") or {}).get("message_id")
            else:
                package_mode = "text"
                r_pkg = await client.post(
                    f"{TG_BOT_API_BASE}/bot{token}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": clean_text[:4096] or "Отклик на вакансию",
                        "disable_web_page_preview": True,
                    },
                )
                body_pkg = r_pkg.json() if r_pkg.content else {}
                if r_pkg.status_code != 200 or not body_pkg.get("ok"):
                    return {"ok": False, "error": body_pkg.get("description") or f"Bot API sendMessage HTTP {r_pkg.status_code}"}
                package_msg_id = (body_pkg.get("result") or {}).get("message_id")

            # ---------- Сообщение 2: Компактный пульт пересылки под пакетом ----------
            files_label = "CV PDF + Портфолио PDF" if len(docs) >= 2 else ("CV PDF" if len(docs) == 1 else "только текст")
            ctrl_lines = [
                "👆 <b>Пакет выше готов к пересылке HR</b>",
                "<i>Переслать → вставить ник ниже → «Скрыть имя отправителя»</i>",
                "",
                f"💼 <b>{html_escape_tg(title)}</b> · {html_escape_tg(company)}",
                f"📎 {html_escape_tg(resume.get('short_label') or resume.get('slug') or 'CV')} ({files_label})",
            ]
            if handle:
                ctrl_lines.append(f"👤 HR (тап → копировать): <code>{html_escape_tg(handle)}</code>")
            else:
                ctrl_lines.append("👤 HR: <i>ник не указан — выберите контакт при пересылке</i>")
            if was_trimmed:
                ctrl_lines.append("ℹ️ <i>Текст в подписи к PDF аккуратно сокращён до лимита Telegram (1024 симв.).</i>")

            buttons: List[List[Dict[str, str]]] = []
            if clean_handle:
                buttons.append([{"text": f"✉️ Открыть чат {handle}", "url": f"https://t.me/{clean_handle}"}])
            row2: List[Dict[str, str]] = []
            if vid:
                row2.append({"text": "✅ Отметить «Откликнулся»", "callback_data": f"wh_applied:{vid}"})
            if vac_url.startswith("http"):
                row2.append({"text": "🔗 Вакансия", "url": vac_url})
            if row2:
                buttons.append(row2)

            ctrl_payload: Dict[str, Any] = {
                "chat_id": chat_id,
                "text": "\n".join(ctrl_lines),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
            if package_msg_id:
                ctrl_payload["reply_to_message_id"] = package_msg_id
                ctrl_payload["allow_sending_without_reply"] = True
            if buttons:
                ctrl_payload["reply_markup"] = {"inline_keyboard": buttons}

            await client.post(f"{TG_BOT_API_BASE}/bot{token}/sendMessage", json=ctrl_payload)

        return {
            "ok": True,
            "via": "bot",
            "package_mode": package_mode,
            "to": handle or f"chat:{chat_id}",
            "attached_pdf": bool(pdf_bytes),
            "attached_portfolio": bool(extra_files),
            "was_trimmed": was_trimmed,
            "message": (
                f"Единый пакет ({files_label} + чистое письмо) доставлен в ваш Telegram-бот! "
                + (f"Перешлите его {handle} («Скрыть имя отправителя») и нажмите «✅ Откликнулся» в боте." if handle else "Перешлите пакет HR («Скрыть имя отправителя»).")
            ),
        }
    except Exception as e:
        return {"ok": False, "error": f"Ошибка Telegram Bot API: {e}"}


def html_escape_tg(s: str) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class TelegramBotCallbackWorker:
    """
    Лёгкий фоновый обработчик inline-кнопок Telegram-бота (@BotFather):
    когда вы переслали пакет HR в Telegram и нажали «✅ Отметить «Откликнулся»»,
    WorkHunter сразу переводит вакансию в этап `applied` и обновляет кнопку в боте.
    """

    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._offset: Optional[int] = None
        self._stopping = False

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._loop())

    def stop(self) -> None:
        self._stopping = True
        if self._task and not self._task.done():
            self._task.cancel()

    async def _handle_callback(self, client: httpx.AsyncClient, token: str, owner_chat_id: str, cb: Dict[str, Any]) -> None:
        cb_id = cb.get("id")
        data = str(cb.get("data") or "")
        from_id = str((cb.get("from") or {}).get("id") or "")
        msg = cb.get("message") or {}
        msg_chat_id = str((msg.get("chat") or {}).get("id") or "")
        msg_id = msg.get("message_id")

        if owner_chat_id and from_id != owner_chat_id and msg_chat_id != owner_chat_id:
            if cb_id:
                await client.post(f"{TG_BOT_API_BASE}/bot{token}/answerCallbackQuery", json={"callback_query_id": cb_id, "text": "Нет доступа"})
            return

        if not (data.startswith("wh_applied:") or data.startswith("wh_prepared:")):
            return

        action, raw_vid = data.split(":", 1)
        try:
            vid = int(raw_vid)
        except ValueError:
            return

        new_stage = "applied" if action == "wh_applied" else "prepared"
        existing_app = db.get_application_by_vacancy(vid)
        vac = db.get_vacancy(vid)
        if existing_app:
            ci = dict(existing_app.get("contact_info") or {})
            ci["sent_via"] = "telegram_bot_forward" if new_stage == "applied" else ci.get("sent_via", "telegram_bot")
            db.upsert_application(
                {
                    "vacancy_id": vid,
                    "stage": new_stage,
                    "applied_via": "telegram_bot_forward" if new_stage == "applied" else (existing_app.get("applied_via") or "local"),
                    "contact_info": ci,
                }
            )
            if new_stage == "applied":
                handle = ci.get("telegram") or (ci.get("telegrams") or [""])[0] or "telegram_hr"
                db.log_sent_telegram(
                    vacancy_id=vid,
                    to_username=str(handle),
                    resume_slug=existing_app.get("resume_slug"),
                    tailored=True,
                    status="sent",
                )
        elif vac:
            db.upsert_application(
                {
                    "vacancy_id": vid,
                    "hirify_slug": vac.get("slug") or f"vac-{vid}",
                    "resume_slug": vac.get("ai_best_resume_slug"),
                    "stage": new_stage,
                    "applied_via": "telegram_bot_forward",
                }
            )

        toast_txt = "✅ Отмечено «Откликнулся» в WorkHunter!" if new_stage == "applied" else "↩ Возвращено в «Подготовлено»"
        if cb_id:
            await client.post(
                f"{TG_BOT_API_BASE}/bot{token}/answerCallbackQuery",
                json={"callback_query_id": cb_id, "text": toast_txt},
            )

        # Обновляем кнопку на пульте, сохраняя остальные URL-кнопки (чат @hr / вакансия)
        if msg_chat_id and msg_id:
            old_kb = ((msg.get("reply_markup") or {}).get("inline_keyboard")) or []
            new_kb: List[List[Dict[str, str]]] = []
            for row in old_kb:
                new_row: List[Dict[str, str]] = []
                for btn in row:
                    cbd = str(btn.get("callback_data") or "")
                    if cbd.startswith(("wh_applied:", "wh_prepared:")):
                        if new_stage == "applied":
                            new_row.append({"text": "✅ Откликнулся · ↩ Отменить", "callback_data": f"wh_prepared:{vid}"})
                        else:
                            new_row.append({"text": "✅ Отметить «Откликнулся»", "callback_data": f"wh_applied:{vid}"})
                    else:
                        new_row.append(btn)
                if new_row:
                    new_kb.append(new_row)
            if new_kb:
                await client.post(
                    f"{TG_BOT_API_BASE}/bot{token}/editMessageReplyMarkup",
                    json={"chat_id": msg_chat_id, "message_id": msg_id, "reply_markup": {"inline_keyboard": new_kb}},
                )

    async def _loop(self) -> None:
        while not self._stopping:
            try:
                settings = db.get_all_settings(mask_secrets=False)
                token = str(settings.get("tg_bot_token") or "").strip()
                chat_id = str(settings.get("tg_bot_chat_id") or "").strip()
                if not token or not chat_id:
                    await asyncio.sleep(5)
                    continue

                async with _bot_poll_lock:
                    async with _bot_http_client(proxy_url=settings.get("proxy_url"), timeout=20.0) as client:
                        params: Dict[str, Any] = {
                            "timeout": 12,
                            "limit": 20,
                            "allowed_updates": json.dumps(["callback_query"]),
                        }
                        if self._offset is not None:
                            params["offset"] = self._offset
                        r = await client.get(f"{TG_BOT_API_BASE}/bot{token}/getUpdates", params=params)
                        if r.status_code == 200 and r.content:
                            body = r.json() or {}
                            if body.get("ok"):
                                for upd in body.get("result") or []:
                                    uid = upd.get("update_id")
                                    if isinstance(uid, int):
                                        self._offset = uid + 1
                                    cb = upd.get("callback_query")
                                    if cb:
                                        try:
                                            await self._handle_callback(client, token, chat_id, cb)
                                        except Exception:
                                            pass
                        else:
                            await asyncio.sleep(5)
                await asyncio.sleep(0.4)
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(6)


bot_callback_worker = TelegramBotCallbackWorker()


# ==================== РЕЖИМ 3: ОПЦИОНАЛЬНЫЙ MTPROTO (TELETHON) ====================

async def send_login_code(settings: Dict[str, Any], phone: Optional[str] = None) -> Dict[str, Any]:
    api_id, api_hash = _parse_api_creds(settings)
    target_phone = (phone or settings.get("tg_phone") or "").strip()
    if not api_id or not api_hash:
        return {
            "ok": False,
            "error": "Для MTProto нужны api_id и api_hash с my.telegram.org/apps. Если сайт выдаёт ERROR — используйте «Telegram-бот (@BotFather)» или «Telegram Desktop» выше (они работают без my.telegram.org!).",
        }
    if not target_phone:
        return {"ok": False, "error": "Укажите номер телефона в международном формате, например +79001234567."}

    async with _tg_lock:
        client = _create_client(api_id, api_hash, proxy_url=settings.get("proxy_url"))
        try:
            await client.connect()
            if await client.is_user_authorized():
                me = await client.get_me()
                return {"ok": True, "already_authorized": True, "message": f"Вы уже авторизованы как @{me.username or me.first_name}"}
            sent = await client.send_code_request(target_phone)
            _pending_auth["phone"] = target_phone
            _pending_auth["phone_code_hash"] = sent.phone_code_hash
            return {
                "ok": True,
                "message": f"Код подтверждения отправлен в ваш Telegram на номер {target_phone}. Введите код ниже.",
            }
        except Exception as e:
            return {"ok": False, "error": f"Не удалось отправить код: {e}"}
        finally:
            await client.disconnect()


async def verify_login_code(
    settings: Dict[str, Any],
    code: str,
    password_2fa: Optional[str] = None,
    phone: Optional[str] = None,
) -> Dict[str, Any]:
    from telethon.errors import PasswordHashInvalidError, PhoneCodeInvalidError, SessionPasswordNeededError

    api_id, api_hash = _parse_api_creds(settings)
    target_phone = (phone or _pending_auth.get("phone") or settings.get("tg_phone") or "").strip()
    code_hash = _pending_auth.get("phone_code_hash")
    clean_code = re.sub(r"\D+", "", code or "")

    if not api_id or not api_hash:
        return {"ok": False, "error": "Не заданы API ID / API Hash."}
    if not code_hash and not password_2fa:
        return {"ok": False, "error": "Сначала нажмите «Отправить код»."}

    async with _tg_lock:
        client = _create_client(api_id, api_hash, proxy_url=settings.get("proxy_url"))
        try:
            await client.connect()
            if not await client.is_user_authorized():
                try:
                    await client.sign_in(phone=target_phone, code=clean_code, phone_code_hash=code_hash)
                except SessionPasswordNeededError:
                    if not password_2fa:
                        return {
                            "ok": False,
                            "needs_2fa": True,
                            "error": "В вашем Telegram включён облачный пароль (2FA). Введите его в поле «Облачный пароль 2FA» и нажмите «Войти».",
                        }
                    await client.sign_in(password=password_2fa)
            me = await client.get_me()
            _pending_auth.clear()
            db.update_settings({"tg_mode": "mtproto"})
            return {
                "ok": True,
                "user": {
                    "id": me.id,
                    "username": f"@{me.username}" if me.username else "",
                    "first_name": me.first_name or "",
                },
                "message": f"Успешный вход в Telegram (@{me.username or me.first_name})!",
            }
        except PhoneCodeInvalidError:
            return {"ok": False, "error": "Неверный код из Telegram. Проверьте цифры и попробуйте снова."}
        except PasswordHashInvalidError:
            return {"ok": False, "error": "Неверный облачный пароль (2FA)."}
        except Exception as e:
            return {"ok": False, "error": f"Ошибка входа в Telegram: {e}"}
        finally:
            await client.disconnect()


async def logout_telegram(settings: Dict[str, Any]) -> Dict[str, Any]:
    api_id, api_hash = _parse_api_creds(settings)
    session_file = Path(f"{SESSION_PREFIX}.session")
    async with _tg_lock:
        if api_id and api_hash and session_file.exists():
            client = _create_client(api_id, api_hash, proxy_url=settings.get("proxy_url"))
            try:
                await client.connect()
                await client.log_out()
            except Exception:
                pass
            finally:
                await client.disconnect()
        for f in DATA_DIR.glob("workhunter_tg.session*"):
            try:
                f.unlink()
            except Exception:
                pass
    _pending_auth.clear()
    return {"ok": True, "message": "MTProto-сессия Telegram отключена."}


async def send_telegram_application(
    *,
    settings: Dict[str, Any],
    to_username: str,
    message_text: str,
    pdf_bytes: Optional[bytes] = None,
    pdf_filename: str = "Candidate_CV.pdf",
    extra_files: Optional[List[Tuple[bytes, str]]] = None,
    vacancy: Optional[Dict[str, Any]] = None,
    resume: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Умная отправка в Telegram:
    - Если подключён MTProto (Telethon) → отправляет напрямую в личку @username рекрутера.
    - Если MTProto нет, но подключён Бот (@BotFather) → присылает готовый пакет отклика + кнопку чата прямо в ваш Telegram!
    - Иначе возвращает понятную подсказку о подключении @BotFather или использовании кнопки «Telegram Desktop (tg://)».
    """
    api_id, api_hash = _parse_api_creds(settings)
    handle = normalize_tg_username(to_username)
    if not handle:
        return {"ok": False, "error": "Некорректный Telegram-ник (пример: @hr_recruiter или t.me/hr_recruiter)."}

    session_file = Path(f"{SESSION_PREFIX}.session")
    has_mtproto = bool(api_id and api_hash and session_file.exists())

    # Фолбэк на Telegram-бота (@BotFather), если MTProto не подключён
    if not has_mtproto:
        if settings.get("tg_bot_token") and settings.get("tg_bot_chat_id"):
            return await send_application_via_bot(
                settings=settings,
                vacancy=vacancy or {"title": "Вакансия", "company_title": handle},
                resume=resume or {"short_label": "CV", "slug": "cv"},
                to_username=handle,
                message_text=message_text,
                pdf_bytes=pdf_bytes,
                pdf_filename=pdf_filename,
                extra_files=extra_files,
            )
        return {
            "ok": False,
            "requires_tg": True,
            "error": "Подключите Telegram-бота (@BotFather) в «Настройки → 05 · Telegram» (30 сек, без my.telegram.org) или нажмите «Telegram Desktop (tg://)» для отправки в 1 клик.",
        }

    from telethon.errors import FloodWaitError, PeerFloodError, UsernameInvalidError, UsernameNotOccupiedError

    text = (message_text or "").strip()
    if not text:
        return {"ok": False, "error": "Текст сообщения пуст."}

    async with _tg_lock:
        client = _create_client(api_id, api_hash, proxy_url=settings.get("proxy_url"))
        try:
            await client.connect()
            if not await client.is_user_authorized():
                return {"ok": False, "requires_tg": True, "error": "MTProto-сессия истекла — войдите заново или используйте @BotFather."}

            entity = await client.get_input_entity(handle.lstrip("@"))

            if pdf_bytes:
                bio = io.BytesIO(pdf_bytes)
                bio.name = pdf_filename
                if len(text) <= 1000:
                    await client.send_file(entity, file=bio, caption=text)
                else:
                    await client.send_message(entity, text)
                    await asyncio.sleep(0.8)
                    cand_name = (settings.get("candidate_profile") or {}).get("full_name") or "Кандидат"
                    await client.send_file(entity, file=bio, caption=f"Резюме (CV) — {cand_name}")
            else:
                await client.send_message(entity, text)

            for ef_bytes, ef_name in (extra_files or []):
                if ef_bytes:
                    await asyncio.sleep(0.7)
                    ef_bio = io.BytesIO(ef_bytes)
                    ef_bio.name = ef_name
                    cand_name = (settings.get("candidate_profile") or {}).get("full_name") or "Кандидат"
                    await client.send_file(entity, file=ef_bio, caption=f"Портфолио проектов — {cand_name}")

            return {"ok": True, "via": "mtproto", "to": handle, "attached_pdf": bool(pdf_bytes), "attached_portfolio": bool(extra_files)}
        except PeerFloodError:
            return {
                "ok": False,
                "flood_error": True,
                "error": "Telegram временно ограничил рассылку новым контактам (PeerFloodError). Остановите рассылку и сделайте паузу 24 часа.",
            }
        except FloodWaitError as e:
            return {
                "ok": False,
                "flood_error": True,
                "error": f"Telegram попросил подождать {e.seconds} сек (FloodWait).",
            }
        except (UsernameNotOccupiedError, UsernameInvalidError):
            return {"ok": False, "error": f"Пользователь {handle} не найден в Telegram."}
        except Exception as e:
            return {"ok": False, "error": f"Ошибка отправки в Telegram: {e}"}
        finally:
            await client.disconnect()


# ==================== ПАРСИНГ TELEGRAM-КАНАЛОВ (БЕЗ КЛЮЧЕЙ ЧЕРЕЗ t.me/s/!) ====================

async def scan_telegram_channels(
    settings: Dict[str, Any],
    channels: Optional[List[str]] = None,
    limit_per_channel: int = 20,
) -> Dict[str, Any]:
    """
    Читает открытые Telegram-каналы с вакансиями НАПРЯМУЮ через публичный веб-просмотр t.me/s/<channel>!
    НЕ требует my.telegram.org, api_id, api_hash или авторизации аккаунта!
    Извлекает РЕАЛЬНЫЕ @username рекрутеров, email и прямые ссылки на вакансии.
    """
    from backend.open_sources import fetch_telegram_web_channel

    if channels is not None:
        raw_channels = channels
    else:
        db_tg = [s["identifier"] for s in db.list_open_sources(kind="telegram_web", active_only=True)]
        cfg_tg = settings.get("tg_channels") or []
        raw_channels = list(dict.fromkeys([*cfg_tg, *db_tg]))

    clean_channels = [
        re.sub(r"^https?://(?:www\.)?(?:t\.me|telegram\.me)/(?:s/)?", "", str(c).strip(), flags=re.I)
        .lstrip("@")
        .split("/")[0]
        .split("?")[0]
        for c in raw_channels
        if str(c).strip()
    ]
    clean_channels = list(dict.fromkeys(c for c in clean_channels if c))
    if not clean_channels:
        return {"ok": False, "error": "Список Telegram-каналов пуст.", "items": []}

    sem = asyncio.Semaphore(8)
    items: List[Dict[str, Any]] = []
    warnings: List[str] = []

    async def _scan_one(ch: str) -> None:
        async with sem:
            res = await fetch_telegram_web_channel(ch, limit=limit_per_channel, pages=1, use_cache=False)
            if res.get("warning") and not res.get("items"):
                warnings.append(res["warning"])
            items.extend(res.get("items") or [])

    await asyncio.gather(*(_scan_one(ch) for ch in clean_channels[:40]))

    return {
        "ok": True,
        "mode": "public_web_tme",
        "items": items,
        "channels_scanned": len(clean_channels[:40]),
        "warnings": warnings[:15],
    }
