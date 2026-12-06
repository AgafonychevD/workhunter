"""
SQLite хранилище для WorkHunter: резюме, профиль кандидата, настройки, пресеты поиска,
кэш вакансий, трекер откликов и журнал запусков ИИ-охоты.
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.seed_resumes import (
    CANDIDATE_PROFILE,
    DEFAULT_AI_FILTER_RULES,
    DEFAULT_RESUMES,
    DEFAULT_SEARCH_PRESETS,
    format_resume_text,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "workhunter.db"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


DEFAULT_SETTINGS: Dict[str, Any] = {
    "hirify_api_key": "",
    "ai_provider": "ollama",  # ollama | openai | heuristic
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen2.5:3b",
    "openai_base_url": "https://api.openai.com/v1",
    "openai_api_key": "",
    "openai_model": "gpt-4o-mini",
    "ai_filter_rules": DEFAULT_AI_FILTER_RULES,
    "stop_keywords": [
        "1с", "1c", "холодные звонки", "холодных продаж", "колл-центр",
        "бухгалтер", "юрист", "вахта", "казино", "криптоскам",
    ],
    "min_match_score": 60,
    "auto_generate_letter": True,
    "hunt_use_llm": False,  # По умолчанию мгновенный скоринг; LLM можно включить или вызывать по клику
    "hunt_limit_per_preset": 10,
    "hunt_max_vacancies": 20,  # Жёсткий лимит вакансий за один запуск ИИ-охоты (быстро и управляемо)
    "hunt_include_hh": False,  # Устаревший флаг Hirify/hh — отключён в пользу собственной открытой базы
    "hunt_include_global": True,  # Подключать Global + ATS-борды компаний (Greenhouse, Ashby, Lever, WorkingNomads, WWR и др.)
    "hunt_interval_minutes": 0,  # 0 = ручной запуск
    "default_sources": [
        "hh_public", "telegram_web", "cis", "startups", "gamedev", "getmatch", "habr", "geekjob", "ru_companies",
        "ats", "workingnomads", "wwr", "jobicy", "remotive",
    ],
    "default_tone": "balanced",  # balanced | startup | telegram_short
    "theme": "light",
    "candidate_profile": CANDIDATE_PROFILE,
    "portfolio_data": None,  # Кастомные проекты портфолио (None = стартовый редактируемый шаблон)
    # Ссылка на открытый документ портфолио (Google Drive / Яндекс Диск / Notion — вставляется в 1-стр. резюме и письма)
    "portfolio_doc_url": "",
    "portfolio_send_mode": "link",  # link | pdf
    # Прямая отправка на корпоративную почту HR (Gmail / Яндекс / Mail.ru SMTP)
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 465,
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from_name": "",
    "email_daily_limit": 20,
    # Опциональный HTTP/SOCKS прокси (например, для LinkedIn без системного VPN)
    "proxy_url": "",
    # Telegram: 3 режима — Web-парсер + Desktop (0 настроек), Бот @BotFather, MTProto (опционально)
    "tg_mode": "desktop",  # desktop | bot | mtproto
    "tg_bot_token": "",
    "tg_bot_chat_id": "",
    "tg_bot_username": "",
    "tg_api_id": "",
    "tg_api_hash": "",
    "tg_phone": "",
    "tg_daily_limit": 12,
    "tg_channels": [
        "forproducts", "product_jobs", "hireproproduct", "product_and_project", "jobs_pm",
        "foranalysts", "datajob", "datasciencejobs", "data_hr", "analytics_jobs",
        "marketing_jobs", "digital_jobster", "digital_hr", "dnative_job", "rabota_go",
        "theyseeku", "careerspace", "normrabota", "remocate", "geekjobs",
        "habr_career", "budujobs", "noexperience", "gamedevjob",
    ],
}


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS resumes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                short_label TEXT NOT NULL,
                color TEXT NOT NULL DEFAULT '#F03D4B',
                is_active INTEGER NOT NULL DEFAULT 1,
                target_roles TEXT NOT NULL DEFAULT '[]',
                search_queries TEXT NOT NULL DEFAULT '[]',
                skills TEXT NOT NULL DEFAULT '[]',
                summary TEXT NOT NULL DEFAULT '',
                experience TEXT NOT NULL DEFAULT '[]',
                full_text TEXT NOT NULL DEFAULT '',
                ai_review TEXT DEFAULT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS search_presets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                search TEXT NOT NULL DEFAULT '',
                sources TEXT NOT NULL DEFAULT '["hh_public","telegram_web","getmatch","habr","geekjob","ru_companies"]',
                work_format TEXT NOT NULL DEFAULT '["remote","hybrid","office"]',
                city TEXT NOT NULL DEFAULT '',
                grade TEXT NOT NULL DEFAULT '[]',
                my_location TEXT NOT NULL DEFAULT 'russia',
                worldwide_remote INTEGER NOT NULL DEFAULT 0,
                period TEXT NOT NULL DEFAULT 'month',
                salary_from INTEGER DEFAULT NULL,
                resume_slug TEXT DEFAULT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vacancies (
                id INTEGER PRIMARY KEY,
                slug TEXT NOT NULL,
                title TEXT NOT NULL,
                company_title TEXT,
                source TEXT,
                source_secondary TEXT,
                work_format TEXT DEFAULT '[]',
                work_type TEXT,
                grades TEXT DEFAULT '[]',
                tags TEXT DEFAULT '[]',
                main_stack TEXT DEFAULT '[]',
                salary_json TEXT,
                salary_usd INTEGER,
                salary_display TEXT,
                english_level TEXT,
                vacancy_language TEXT,
                regions TEXT DEFAULT '[]',
                cities TEXT DEFAULT '[]',
                remote_type TEXT,
                remote_restrictions TEXT DEFAULT '[]',
                tldr TEXT,
                description_html TEXT,
                description_text TEXT,
                hirify_url TEXT,
                apply_url TEXT,
                can_apply_directly INTEGER DEFAULT 0,
                hirify_score INTEGER,
                evaluation_json TEXT,
                salary_stats_json TEXT,
                published_at TEXT,
                is_scam INTEGER DEFAULT 0,
                is_hidden INTEGER DEFAULT 0,
                revealed_contacts_json TEXT,
                ai_score INTEGER DEFAULT NULL,
                ai_verdict TEXT DEFAULT NULL,
                ai_best_resume_slug TEXT DEFAULT NULL,
                ai_summary TEXT DEFAULT NULL,
                ai_pros TEXT DEFAULT '[]',
                ai_cons TEXT DEFAULT '[]',
                ai_matched_skills TEXT DEFAULT '[]',
                ai_reject_reason TEXT DEFAULT NULL,
                ai_evaluated_by TEXT DEFAULT NULL,
                raw_json TEXT,
                fetched_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vacancy_id INTEGER UNIQUE NOT NULL,
                hirify_slug TEXT NOT NULL,
                hirify_application_id INTEGER DEFAULT NULL,
                hirify_tracker_id INTEGER DEFAULT NULL,
                resume_slug TEXT DEFAULT NULL,
                stage TEXT NOT NULL DEFAULT 'prepared',
                cover_letter TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                ai_match_score INTEGER DEFAULT NULL,
                ai_verdict TEXT DEFAULT NULL,
                ai_reason TEXT DEFAULT NULL,
                applied_via TEXT DEFAULT 'local',
                contact_info TEXT DEFAULT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (vacancy_id) REFERENCES vacancies(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS hunt_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT DEFAULT NULL,
                status TEXT NOT NULL DEFAULT 'running',
                source_filter TEXT DEFAULT 'all',
                checked_count INTEGER NOT NULL DEFAULT 0,
                matched_count INTEGER NOT NULL DEFAULT 0,
                filtered_count INTEGER NOT NULL DEFAULT 0,
                prepared_count INTEGER NOT NULL DEFAULT 0,
                error_message TEXT DEFAULT NULL,
                events_json TEXT NOT NULL DEFAULT '[]'
            );

            CREATE TABLE IF NOT EXISTS sent_emails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vacancy_id INTEGER,
                to_email TEXT NOT NULL,
                subject TEXT NOT NULL,
                resume_slug TEXT,
                tailored INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'sent',
                error_message TEXT DEFAULT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sent_telegrams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vacancy_id INTEGER,
                to_username TEXT NOT NULL,
                resume_slug TEXT,
                tailored INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'sent',
                error_message TEXT DEFAULT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS open_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                identifier TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'it_general',
                region TEXT NOT NULL DEFAULT 'ru',
                url TEXT DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                priority INTEGER NOT NULL DEFAULT 20,
                last_synced_at TEXT DEFAULT NULL,
                last_status TEXT DEFAULT 'ready',
                last_error TEXT DEFAULT NULL,
                vacancies_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(kind, identifier)
            );

            CREATE INDEX IF NOT EXISTS idx_vacancies_ai_score ON vacancies(ai_score DESC);
            CREATE INDEX IF NOT EXISTS idx_vacancies_source ON vacancies(source_secondary);
            CREATE INDEX IF NOT EXISTS idx_applications_stage ON applications(stage);
            CREATE INDEX IF NOT EXISTS idx_sent_emails_created ON sent_emails(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_sent_tg_created ON sent_telegrams(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_open_sources_kind ON open_sources(kind, is_active);
            """
        )

        now = utc_now_iso()
        # Seed default settings without overwriting user edits
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                (k, json.dumps(v, ensure_ascii=False), now),
            )

        # Ensure city column exists for older DBs
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(search_presets)").fetchall()]
        if "city" not in cols:
            conn.execute("ALTER TABLE search_presets ADD COLUMN city TEXT NOT NULL DEFAULT ''")

        # Seed starter template resumes if table is empty
        cnt = conn.execute("SELECT COUNT(*) AS c FROM resumes").fetchone()["c"]
        if cnt == 0:
            for r in DEFAULT_RESUMES:
                conn.execute(
                    """
                    INSERT INTO resumes (
                        slug, title, short_label, color, is_active,
                        target_roles, search_queries, skills, summary,
                        experience, full_text, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        r["slug"],
                        r["title"],
                        r["short_label"],
                        r["color"],
                        r["is_active"],
                        json.dumps(r["target_roles"], ensure_ascii=False),
                        json.dumps(r["search_queries"], ensure_ascii=False),
                        json.dumps(r["skills"], ensure_ascii=False),
                        r["summary"],
                        json.dumps(r["experience"], ensure_ascii=False),
                        r["full_text"],
                        now,
                        now,
                    ),
                )

        # Seed default search presets if empty
        pcnt = conn.execute("SELECT COUNT(*) AS c FROM search_presets").fetchone()["c"]
        if pcnt == 0:
            for p in DEFAULT_SEARCH_PRESETS:
                conn.execute(
                    """
                    INSERT INTO search_presets (
                        name, search, sources, work_format, city, grade,
                        my_location, worldwide_remote, period, salary_from,
                        resume_slug, is_active, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        p["name"],
                        p["search"],
                        json.dumps(p["sources"], ensure_ascii=False),
                        json.dumps(p.get("work_format", ["remote", "hybrid", "office"]), ensure_ascii=False),
                        p.get("city", ""),
                        json.dumps(p["grade"], ensure_ascii=False),
                        p["my_location"],
                        1 if p.get("worldwide_remote") else 0,
                        p.get("period", "month"),
                        p.get("salary_from"),
                        p.get("resume_slug"),
                        p.get("is_active", 1),
                        now,
                    ),
                )

        # Seed built-in open sources if empty (or sync new entries)
        os_cnt = conn.execute("SELECT COUNT(*) AS c FROM open_sources").fetchone()["c"]
        if os_cnt == 0:
            from backend.open_sources import DEFAULT_OPEN_SOURCES

            for src in DEFAULT_OPEN_SOURCES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO open_sources (
                        kind, identifier, name, category, region, url, is_active, priority, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        src["kind"],
                        src["identifier"],
                        src["name"],
                        src.get("category", "it_general"),
                        src.get("region", "ru"),
                        src.get("url", ""),
                        int(src.get("priority", 20)),
                        now,
                    ),
                )


def _loads(val: Optional[str], fallback: Any):
    if val is None or val == "":
        return fallback
    try:
        return json.loads(val)
    except Exception:
        return fallback


# ---------------- Settings ----------------

def get_all_settings(mask_secrets: bool = False) -> Dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    result = dict(DEFAULT_SETTINGS)
    for row in rows:
        result[row["key"]] = _loads(row["value"], DEFAULT_SETTINGS.get(row["key"]))
    # Allow env var overrides if DB key is empty
    if not result.get("hirify_api_key") and os.environ.get("HIRIFY_AGENT_KEY"):
        result["hirify_api_key"] = os.environ["HIRIFY_AGENT_KEY"]
    if mask_secrets:
        result["hirify_api_key_set"] = bool(result.get("hirify_api_key"))
        result["openai_api_key_set"] = bool(result.get("openai_api_key"))
        result["smtp_password_set"] = bool(result.get("smtp_password"))
        result["tg_api_hash_set"] = bool(result.get("tg_api_hash"))
        result["tg_bot_token_set"] = bool(result.get("tg_bot_token"))
        if result.get("hirify_api_key"):
            k = str(result["hirify_api_key"])
            result["hirify_api_key"] = (k[:4] + "••••" + k[-4:]) if len(k) > 10 else "••••••••"
        if result.get("openai_api_key"):
            k = str(result["openai_api_key"])
            result["openai_api_key"] = (k[:4] + "••••" + k[-4:]) if len(k) > 10 else "••••••••"
        if result.get("smtp_password"):
            result["smtp_password"] = "••••••••••••"
        if result.get("tg_api_hash"):
            result["tg_api_hash"] = "••••••••••••"
        if result.get("tg_bot_token"):
            k = str(result["tg_bot_token"])
            result["tg_bot_token"] = (k[:6] + "••••" + k[-4:]) if len(k) > 14 else "••••••••••••"
    return result


def update_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    now = utc_now_iso()
    with get_conn() as conn:
        for k, v in patch.items():
            # Don't overwrite secrets with masked placeholders
            if k in ("hirify_api_key", "openai_api_key", "smtp_password", "tg_api_hash", "tg_bot_token") and isinstance(v, str) and "••••" in v:
                continue
            if k in ("hirify_api_key_set", "openai_api_key_set", "smtp_password_set", "tg_api_hash_set", "tg_bot_token_set"):
                continue
            if k == "proxy_url" and isinstance(v, str):
                pv = v.strip()
                if pv.lower().startswith("socks://"):
                    v = "socks5://" + pv[len("socks://"):]
                else:
                    v = pv
            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (k, json.dumps(v, ensure_ascii=False), now),
            )
        if "candidate_profile" in patch and isinstance(patch["candidate_profile"], dict):
            cand = patch["candidate_profile"]
            for rrow in conn.execute("SELECT * FROM resumes").fetchall():
                r_obj = _row_to_resume(rrow)
                new_ft = format_resume_text(r_obj, candidate=cand)
                conn.execute(
                    "UPDATE resumes SET full_text=?, updated_at=? WHERE slug=?",
                    (new_ft, now, r_obj["slug"]),
                )
    return get_all_settings(mask_secrets=True)


# ---------------- Resumes ----------------

def _row_to_resume(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "slug": row["slug"],
        "title": row["title"],
        "short_label": row["short_label"],
        "color": row["color"],
        "is_active": bool(row["is_active"]),
        "target_roles": _loads(row["target_roles"], []),
        "search_queries": _loads(row["search_queries"], []),
        "skills": _loads(row["skills"], []),
        "summary": row["summary"],
        "experience": _loads(row["experience"], []),
        "full_text": row["full_text"],
        "ai_review": _loads(row["ai_review"], None),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_resumes(active_only: bool = False) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        if active_only:
            rows = conn.execute("SELECT * FROM resumes WHERE is_active = 1 ORDER BY id ASC").fetchall()
        else:
            rows = conn.execute("SELECT * FROM resumes ORDER BY id ASC").fetchall()
    return [_row_to_resume(r) for r in rows]


def get_resume_by_slug(slug: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM resumes WHERE slug = ?", (slug,)).fetchone()
    return _row_to_resume(row) if row else None


def save_resume(data: Dict[str, Any], slug: Optional[str] = None) -> Dict[str, Any]:
    now = utc_now_iso()
    target_slug = slug or data.get("slug") or f"resume-{int(datetime.now().timestamp())}"
    existing = get_resume_by_slug(target_slug)

    merged = {
        "slug": target_slug,
        "title": data.get("title", existing["title"] if existing else "Новое резюме"),
        "short_label": data.get("short_label", existing["short_label"] if existing else "Резюме"),
        "color": data.get("color", existing["color"] if existing else "#F03D4B"),
        "is_active": int(bool(data.get("is_active", existing["is_active"] if existing else True))),
        "target_roles": data.get("target_roles", existing["target_roles"] if existing else []),
        "search_queries": data.get("search_queries", existing["search_queries"] if existing else []),
        "skills": data.get("skills", existing["skills"] if existing else []),
        "summary": data.get("summary", existing["summary"] if existing else ""),
        "experience": data.get("experience", existing["experience"] if existing else []),
    }
    full_text = data.get("full_text")
    if not full_text:
        cand = get_all_settings(mask_secrets=False).get("candidate_profile") or CANDIDATE_PROFILE
        full_text = format_resume_text(merged, candidate=cand)

    with get_conn() as conn:
        if existing:
            conn.execute(
                """
                UPDATE resumes SET
                    title=?, short_label=?, color=?, is_active=?,
                    target_roles=?, search_queries=?, skills=?,
                    summary=?, experience=?, full_text=?, updated_at=?
                WHERE slug=?
                """,
                (
                    merged["title"],
                    merged["short_label"],
                    merged["color"],
                    merged["is_active"],
                    json.dumps(merged["target_roles"], ensure_ascii=False),
                    json.dumps(merged["search_queries"], ensure_ascii=False),
                    json.dumps(merged["skills"], ensure_ascii=False),
                    merged["summary"],
                    json.dumps(merged["experience"], ensure_ascii=False),
                    full_text,
                    now,
                    target_slug,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO resumes (
                    slug, title, short_label, color, is_active,
                    target_roles, search_queries, skills, summary,
                    experience, full_text, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    target_slug,
                    merged["title"],
                    merged["short_label"],
                    merged["color"],
                    merged["is_active"],
                    json.dumps(merged["target_roles"], ensure_ascii=False),
                    json.dumps(merged["search_queries"], ensure_ascii=False),
                    json.dumps(merged["skills"], ensure_ascii=False),
                    merged["summary"],
                    json.dumps(merged["experience"], ensure_ascii=False),
                    full_text,
                    now,
                    now,
                ),
            )
    return get_resume_by_slug(target_slug)  # type: ignore


def save_resume_ai_review(slug: str, review: Dict[str, Any]) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE resumes SET ai_review=?, updated_at=? WHERE slug=?",
            (json.dumps(review, ensure_ascii=False), utc_now_iso(), slug),
        )


def delete_resume(slug: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM resumes WHERE slug=?", (slug,))
        return cur.rowcount > 0


# ---------------- Search Presets ----------------

def _row_to_preset(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "name": row["name"],
        "search": row["search"],
        "sources": _loads(row["sources"], ["hh_public", "telegram_web", "getmatch", "habr", "geekjob", "ru_companies"]),
        "work_format": _loads(row["work_format"], ["remote", "hybrid", "office"]),
        "city": (row["city"] if "city" in keys else "") or "",
        "grade": _loads(row["grade"], []),
        "my_location": row["my_location"],
        "worldwide_remote": bool(row["worldwide_remote"]),
        "period": row["period"],
        "salary_from": row["salary_from"],
        "resume_slug": row["resume_slug"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
    }


def list_search_presets(active_only: bool = False) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        q = "SELECT * FROM search_presets" + (" WHERE is_active = 1" if active_only else "") + " ORDER BY id ASC"
        rows = conn.execute(q).fetchall()
    return [_row_to_preset(r) for r in rows]


def create_search_preset(data: Dict[str, Any]) -> Dict[str, Any]:
    now = utc_now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO search_presets (
                name, search, sources, work_format, city, grade,
                my_location, worldwide_remote, period, salary_from,
                resume_slug, is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("name") or data.get("search") or "Новый поиск",
                data.get("search", ""),
                json.dumps(
                    data.get("sources", ["hh_public", "telegram_web", "getmatch", "habr", "geekjob", "ru_companies", "ats", "workingnomads", "wwr", "jobicy", "remotive"]),
                    ensure_ascii=False,
                ),
                json.dumps(data.get("work_format", ["remote", "hybrid", "office"]), ensure_ascii=False),
                str(data.get("city") or "").strip(),
                json.dumps(data.get("grade", []), ensure_ascii=False),
                data.get("my_location", "russia"),
                1 if data.get("worldwide_remote") else 0,
                data.get("period", "month"),
                data.get("salary_from"),
                data.get("resume_slug"),
                1 if data.get("is_active", True) else 0,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM search_presets WHERE id=?", (cur.lastrowid,)).fetchone()
    return _row_to_preset(row)


def update_search_preset(preset_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM search_presets WHERE id=?", (preset_id,)).fetchone()
        if not row:
            return None
        existing = _row_to_preset(row)
        conn.execute(
            """
            UPDATE search_presets SET
                name=?, search=?, sources=?, work_format=?, city=?, grade=?,
                my_location=?, worldwide_remote=?, period=?, salary_from=?,
                resume_slug=?, is_active=?
            WHERE id=?
            """,
            (
                data.get("name", existing["name"]),
                data.get("search", existing["search"]),
                json.dumps(data.get("sources", existing["sources"]), ensure_ascii=False),
                json.dumps(data.get("work_format", existing["work_format"]), ensure_ascii=False),
                str(data.get("city", existing.get("city", "")) or "").strip(),
                json.dumps(data.get("grade", existing["grade"]), ensure_ascii=False),
                data.get("my_location", existing["my_location"]),
                1 if data.get("worldwide_remote", existing["worldwide_remote"]) else 0,
                data.get("period", existing["period"]),
                data.get("salary_from", existing["salary_from"]),
                data.get("resume_slug", existing["resume_slug"]),
                1 if data.get("is_active", existing["is_active"]) else 0,
                preset_id,
            ),
        )
        updated = conn.execute("SELECT * FROM search_presets WHERE id=?", (preset_id,)).fetchone()
    return _row_to_preset(updated)


def delete_search_preset(preset_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM search_presets WHERE id=?", (preset_id,))
        return cur.rowcount > 0


# ---------------- Vacancies ----------------

def _row_to_vacancy(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "slug": row["slug"],
        "title": row["title"],
        "company_title": row["company_title"],
        "source": row["source"],
        "source_secondary": row["source_secondary"],
        "work_format": _loads(row["work_format"], []),
        "work_type": row["work_type"],
        "grades": _loads(row["grades"], []),
        "tags": _loads(row["tags"], []),
        "main_stack": _loads(row["main_stack"], []),
        "salary": _loads(row["salary_json"], None),
        "salary_usd": row["salary_usd"],
        "salary_display": row["salary_display"],
        "english_level": row["english_level"],
        "vacancy_language": row["vacancy_language"],
        "regions": _loads(row["regions"], []),
        "cities": _loads(row["cities"], []),
        "remote_type": row["remote_type"],
        "remote_restrictions": _loads(row["remote_restrictions"], []),
        "tldr": row["tldr"],
        "description_html": row["description_html"],
        "description_text": row["description_text"],
        "hirify_url": row["hirify_url"],
        "apply_url": row["apply_url"],
        "can_apply_directly": bool(row["can_apply_directly"]),
        "hirify_score": row["hirify_score"],
        "evaluation": _loads(row["evaluation_json"], None),
        "salary_stats": _loads(row["salary_stats_json"], None),
        "published_at": row["published_at"],
        "is_scam": bool(row["is_scam"]),
        "is_hidden": bool(row["is_hidden"]),
        "revealed_contacts": _loads(row["revealed_contacts_json"], None),
        "ai_score": row["ai_score"],
        "ai_verdict": row["ai_verdict"],
        "ai_best_resume_slug": row["ai_best_resume_slug"],
        "ai_summary": row["ai_summary"],
        "ai_pros": _loads(row["ai_pros"], []),
        "ai_cons": _loads(row["ai_cons"], []),
        "ai_matched_skills": _loads(row["ai_matched_skills"], []),
        "ai_reject_reason": row["ai_reject_reason"],
        "ai_evaluated_by": row["ai_evaluated_by"],
        "fetched_at": row["fetched_at"],
        "updated_at": row["updated_at"],
    }


def _safe_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, dict):
        v = val.get("name") or val.get("title") or val.get("label") or val.get("code")
        return str(v) if v is not None else json.dumps(val, ensure_ascii=False)
    if isinstance(val, (list, tuple)):
        return ", ".join(str(x) for x in val if x is not None)
    return str(val)


def upsert_vacancy(v: Dict[str, Any]) -> Dict[str, Any]:
    now = utc_now_iso()
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM vacancies WHERE id=?", (v["id"],)).fetchone()
        # Preserve richer existing fields when updating with a compact list card
        desc_html = v.get("description_html") or (existing["description_html"] if existing else None)
        desc_text = v.get("description_text") or (existing["description_text"] if existing else None)
        eval_json = (
            json.dumps(v["evaluation"], ensure_ascii=False)
            if v.get("evaluation") is not None
            else (existing["evaluation_json"] if existing else None)
        )
        sal_stats_json = (
            json.dumps(v["salary_stats"], ensure_ascii=False)
            if v.get("salary_stats") is not None
            else (existing["salary_stats_json"] if existing else None)
        )
        revealed_json = (
            json.dumps(v["revealed_contacts"], ensure_ascii=False)
            if v.get("revealed_contacts") is not None
            else (existing["revealed_contacts_json"] if existing else None)
        )
        is_hidden = int(v["is_hidden"]) if "is_hidden" in v else (existing["is_hidden"] if existing else 0)

        # Preserve LLM evaluation if new score is absent or only heuristic vs existing LLM
        ai_score = v.get("ai_score")
        ai_verdict = v.get("ai_verdict")
        ai_best_resume_slug = v.get("ai_best_resume_slug")
        ai_summary = v.get("ai_summary")
        ai_pros = v.get("ai_pros")
        ai_cons = v.get("ai_cons")
        ai_matched_skills = v.get("ai_matched_skills")
        ai_reject_reason = v.get("ai_reject_reason")
        ai_evaluated_by = v.get("ai_evaluated_by")

        if existing and existing["ai_evaluated_by"] == "llm" and ai_evaluated_by != "llm":
            ai_score = existing["ai_score"]
            ai_verdict = existing["ai_verdict"]
            ai_best_resume_slug = existing["ai_best_resume_slug"]
            ai_summary = existing["ai_summary"]
            ai_pros = _loads(existing["ai_pros"], [])
            ai_cons = _loads(existing["ai_cons"], [])
            ai_matched_skills = _loads(existing["ai_matched_skills"], [])
            ai_reject_reason = existing["ai_reject_reason"]
            ai_evaluated_by = existing["ai_evaluated_by"]
        elif existing and ai_score is None:
            ai_score = existing["ai_score"]
            ai_verdict = existing["ai_verdict"]
            ai_best_resume_slug = existing["ai_best_resume_slug"]
            ai_summary = existing["ai_summary"]
            ai_pros = _loads(existing["ai_pros"], [])
            ai_cons = _loads(existing["ai_cons"], [])
            ai_matched_skills = _loads(existing["ai_matched_skills"], [])
            ai_reject_reason = existing["ai_reject_reason"]
            ai_evaluated_by = existing["ai_evaluated_by"]

        conn.execute(
            """
            INSERT INTO vacancies (
                id, slug, title, company_title, source, source_secondary,
                work_format, work_type, grades, tags, main_stack,
                salary_json, salary_usd, salary_display, english_level,
                vacancy_language, regions, cities, remote_type,
                remote_restrictions, tldr, description_html, description_text,
                hirify_url, apply_url, can_apply_directly, hirify_score,
                evaluation_json, salary_stats_json, published_at, is_scam,
                is_hidden, revealed_contacts_json, ai_score, ai_verdict,
                ai_best_resume_slug, ai_summary, ai_pros, ai_cons,
                ai_matched_skills, ai_reject_reason, ai_evaluated_by,
                raw_json, fetched_at, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?
            )
            ON CONFLICT(id) DO UPDATE SET
                slug=excluded.slug,
                title=excluded.title,
                company_title=COALESCE(excluded.company_title, vacancies.company_title),
                source=excluded.source,
                source_secondary=excluded.source_secondary,
                work_format=excluded.work_format,
                work_type=excluded.work_type,
                grades=excluded.grades,
                tags=excluded.tags,
                main_stack=excluded.main_stack,
                salary_json=COALESCE(excluded.salary_json, vacancies.salary_json),
                salary_usd=COALESCE(excluded.salary_usd, vacancies.salary_usd),
                salary_display=COALESCE(excluded.salary_display, vacancies.salary_display),
                english_level=COALESCE(excluded.english_level, vacancies.english_level),
                vacancy_language=COALESCE(excluded.vacancy_language, vacancies.vacancy_language),
                regions=excluded.regions,
                cities=excluded.cities,
                remote_type=excluded.remote_type,
                remote_restrictions=excluded.remote_restrictions,
                tldr=COALESCE(excluded.tldr, vacancies.tldr),
                description_html=excluded.description_html,
                description_text=excluded.description_text,
                hirify_url=excluded.hirify_url,
                apply_url=COALESCE(excluded.apply_url, vacancies.apply_url),
                can_apply_directly=excluded.can_apply_directly,
                hirify_score=COALESCE(excluded.hirify_score, vacancies.hirify_score),
                evaluation_json=excluded.evaluation_json,
                salary_stats_json=excluded.salary_stats_json,
                published_at=COALESCE(excluded.published_at, vacancies.published_at),
                is_scam=excluded.is_scam,
                is_hidden=excluded.is_hidden,
                revealed_contacts_json=excluded.revealed_contacts_json,
                ai_score=excluded.ai_score,
                ai_verdict=excluded.ai_verdict,
                ai_best_resume_slug=excluded.ai_best_resume_slug,
                ai_summary=excluded.ai_summary,
                ai_pros=excluded.ai_pros,
                ai_cons=excluded.ai_cons,
                ai_matched_skills=excluded.ai_matched_skills,
                ai_reject_reason=excluded.ai_reject_reason,
                ai_evaluated_by=excluded.ai_evaluated_by,
                updated_at=excluded.updated_at
            """,
            (
                v["id"],
                _safe_str(v["slug"]) or str(v["id"]),
                _safe_str(v["title"]) or "Вакансия",
                _safe_str(v.get("company_title")),
                _safe_str(v.get("source")),
                _safe_str(v.get("source_secondary")),
                json.dumps(v.get("work_format") or [], ensure_ascii=False),
                _safe_str(v.get("work_type")),
                json.dumps(v.get("grades") or [], ensure_ascii=False),
                json.dumps(v.get("tags") or [], ensure_ascii=False),
                json.dumps(v.get("main_stack") or [], ensure_ascii=False),
                json.dumps(v.get("salary"), ensure_ascii=False) if v.get("salary") else None,
                v.get("salary_usd"),
                _safe_str(v.get("salary_display")),
                _safe_str(v.get("english_level")),
                _safe_str(v.get("vacancy_language")),
                json.dumps(v.get("regions") or [], ensure_ascii=False),
                json.dumps(v.get("cities") or [], ensure_ascii=False),
                _safe_str(v.get("remote_type")),
                json.dumps(v.get("remote_restrictions") or [], ensure_ascii=False),
                _safe_str(v.get("tldr")),
                _safe_str(desc_html),
                _safe_str(desc_text),
                _safe_str(v.get("hirify_url")),
                _safe_str(v.get("apply_url")),
                1 if v.get("can_apply_directly") else 0,
                v.get("hirify_score"),
                eval_json,
                sal_stats_json,
                v.get("published_at"),
                1 if v.get("is_scam") else 0,
                is_hidden,
                revealed_json,
                ai_score,
                ai_verdict,
                ai_best_resume_slug,
                ai_summary,
                json.dumps(ai_pros or [], ensure_ascii=False),
                json.dumps(ai_cons or [], ensure_ascii=False),
                json.dumps(ai_matched_skills or [], ensure_ascii=False),
                ai_reject_reason,
                ai_evaluated_by,
                None,  # Keep DB compact
                existing["fetched_at"] if existing else now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM vacancies WHERE id=?", (v["id"],)).fetchone()
    return _row_to_vacancy(row)


def get_vacancy(vacancy_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM vacancies WHERE id=?", (vacancy_id,)).fetchone()
    return _row_to_vacancy(row) if row else None


def set_vacancy_hidden(vacancy_id: int, hidden: bool) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE vacancies SET is_hidden=?, updated_at=? WHERE id=?",
            (1 if hidden else 0, utc_now_iso(), vacancy_id),
        )
        return cur.rowcount > 0


def save_vacancy_contacts(vacancy_id: int, contacts: Dict[str, Any]) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE vacancies SET revealed_contacts_json=?, updated_at=? WHERE id=?",
            (json.dumps(contacts, ensure_ascii=False), utc_now_iso(), vacancy_id),
        )


def list_cached_vacancies(
    source: Optional[str] = None,
    min_score: Optional[int] = None,
    include_hidden: bool = False,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    clauses = []
    params: List[Any] = []
    if not include_hidden:
        clauses.append("is_hidden = 0")
        clauses.append("(hirify_url IS NULL OR hirify_url NOT LIKE '%hirify.me%')")
    if source and source != "all":
        clauses.append("source_secondary = ?")
        params.append(source)
    if min_score is not None:
        clauses.append("COALESCE(ai_score, 0) >= ?")
        params.append(min_score)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM vacancies {where} ORDER BY COALESCE(ai_score, 0) DESC, updated_at DESC LIMIT ?",
            params,
        ).fetchall()
    return [_row_to_vacancy(r) for r in rows]


# ---------------- Applications ----------------

def _row_to_application(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "vacancy_id": row["vacancy_id"],
        "hirify_slug": row["hirify_slug"],
        "hirify_application_id": row["hirify_application_id"],
        "hirify_tracker_id": row["hirify_tracker_id"],
        "resume_slug": row["resume_slug"],
        "stage": row["stage"],
        "cover_letter": row["cover_letter"] or "",
        "notes": row["notes"] or "",
        "ai_match_score": row["ai_match_score"],
        "ai_verdict": row["ai_verdict"],
        "ai_reason": row["ai_reason"],
        "applied_via": row["applied_via"],
        "contact_info": _loads(row["contact_info"], None),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        # Joined vacancy info when available
        "vacancy": {
            "id": row["v_id"],
            "slug": row["v_slug"],
            "title": row["v_title"],
            "company_title": row["v_company"],
            "source_secondary": row["v_source"],
            "work_format": _loads(row["v_work_format"], []),
            "grades": _loads(row["v_grades"], []),
            "salary_display": row["v_salary_display"],
            "hirify_url": row["v_hirify_url"],
            "apply_url": row["v_apply_url"],
            "can_apply_directly": bool(row["v_can_apply"]),
            "tldr": row["v_tldr"],
            "tags": _loads(row["v_tags"], []),
            "ai_pros": _loads(row["v_ai_pros"], []),
            "ai_cons": _loads(row["v_ai_cons"], []),
            "ai_reject_reason": row["v_ai_reject_reason"],
            "published_at": row["v_published_at"],
            "revealed_contacts": _loads(row["v_revealed_contacts"], None),
        } if "v_id" in row.keys() and row["v_id"] is not None else None,
    }


APP_SELECT_SQL = """
SELECT
    a.*,
    v.id AS v_id, v.slug AS v_slug, v.title AS v_title, v.company_title AS v_company,
    v.source_secondary AS v_source, v.work_format AS v_work_format, v.grades AS v_grades,
    v.salary_display AS v_salary_display, v.hirify_url AS v_hirify_url, v.apply_url AS v_apply_url,
    v.can_apply_directly AS v_can_apply, v.tldr AS v_tldr, v.tags AS v_tags,
    v.ai_pros AS v_ai_pros, v.ai_cons AS v_ai_cons, v.ai_reject_reason AS v_ai_reject_reason,
    v.published_at AS v_published_at, v.revealed_contacts_json AS v_revealed_contacts
FROM applications a
LEFT JOIN vacancies v ON v.id = a.vacancy_id
"""


def upsert_application(data: Dict[str, Any]) -> Dict[str, Any]:
    now = utc_now_iso()
    vacancy_id = int(data["vacancy_id"])
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM applications WHERE vacancy_id=?", (vacancy_id,)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE applications SET
                    hirify_slug=COALESCE(?, hirify_slug),
                    hirify_application_id=COALESCE(?, hirify_application_id),
                    hirify_tracker_id=COALESCE(?, hirify_tracker_id),
                    resume_slug=COALESCE(?, resume_slug),
                    stage=COALESCE(?, stage),
                    cover_letter=COALESCE(?, cover_letter),
                    notes=COALESCE(?, notes),
                    ai_match_score=COALESCE(?, ai_match_score),
                    ai_verdict=COALESCE(?, ai_verdict),
                    ai_reason=COALESCE(?, ai_reason),
                    applied_via=COALESCE(?, applied_via),
                    contact_info=COALESCE(?, contact_info),
                    updated_at=?
                WHERE vacancy_id=?
                """,
                (
                    data.get("hirify_slug"),
                    data.get("hirify_application_id"),
                    data.get("hirify_tracker_id"),
                    data.get("resume_slug"),
                    data.get("stage"),
                    data.get("cover_letter"),
                    data.get("notes"),
                    data.get("ai_match_score"),
                    data.get("ai_verdict"),
                    data.get("ai_reason"),
                    data.get("applied_via"),
                    json.dumps(data["contact_info"], ensure_ascii=False) if data.get("contact_info") is not None else None,
                    now,
                    vacancy_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO applications (
                    vacancy_id, hirify_slug, hirify_application_id, hirify_tracker_id,
                    resume_slug, stage, cover_letter, notes, ai_match_score,
                    ai_verdict, ai_reason, applied_via, contact_info, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vacancy_id,
                    data.get("hirify_slug", str(vacancy_id)),
                    data.get("hirify_application_id"),
                    data.get("hirify_tracker_id"),
                    data.get("resume_slug"),
                    data.get("stage", "prepared"),
                    data.get("cover_letter", ""),
                    data.get("notes", ""),
                    data.get("ai_match_score"),
                    data.get("ai_verdict"),
                    data.get("ai_reason"),
                    data.get("applied_via", "local"),
                    json.dumps(data["contact_info"], ensure_ascii=False) if data.get("contact_info") is not None else None,
                    now,
                    now,
                ),
            )
        row = conn.execute(APP_SELECT_SQL + " WHERE a.vacancy_id=?", (vacancy_id,)).fetchone()
    return _row_to_application(row)


def list_applications(
    stage: Optional[str] = None,
    resume_slug: Optional[str] = None,
    q: Optional[str] = None,
) -> List[Dict[str, Any]]:
    clauses = []
    params: List[Any] = []
    if stage and stage != "all":
        if stage == "active":
            clauses.append("a.stage != 'filtered_out'")
        else:
            clauses.append("a.stage = ?")
            params.append(stage)
    if resume_slug and resume_slug != "all":
        clauses.append("a.resume_slug = ?")
        params.append(resume_slug)
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(v.title LIKE ? OR v.company_title LIKE ? OR a.hirify_slug LIKE ? OR a.notes LIKE ?)")
        params.extend([like, like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_conn() as conn:
        rows = conn.execute(
            f"{APP_SELECT_SQL} {where} ORDER BY a.updated_at DESC",
            params,
        ).fetchall()
    return [_row_to_application(r) for r in rows]


def get_application_by_id(app_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(APP_SELECT_SQL + " WHERE a.id=?", (app_id,)).fetchone()
    return _row_to_application(row) if row else None


def get_application_by_vacancy(vacancy_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(APP_SELECT_SQL + " WHERE a.vacancy_id=?", (vacancy_id,)).fetchone()
    return _row_to_application(row) if row else None


def delete_application(app_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM applications WHERE id=?", (app_id,))
        return cur.rowcount > 0


# ---------------- Hunt Runs & Stats ----------------

def create_hunt_run(source_filter: str = "all") -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO hunt_runs (started_at, status, source_filter) VALUES (?, 'running', ?)",
            (utc_now_iso(), source_filter),
        )
        return int(cur.lastrowid)


def update_hunt_run(
    run_id: int,
    *,
    status: Optional[str] = None,
    checked_count: Optional[int] = None,
    matched_count: Optional[int] = None,
    filtered_count: Optional[int] = None,
    prepared_count: Optional[int] = None,
    error_message: Optional[str] = None,
    events: Optional[List[Dict[str, Any]]] = None,
    finished: bool = False,
) -> None:
    sets = []
    params: List[Any] = []
    if status is not None:
        sets.append("status=?")
        params.append(status)
    if checked_count is not None:
        sets.append("checked_count=?")
        params.append(checked_count)
    if matched_count is not None:
        sets.append("matched_count=?")
        params.append(matched_count)
    if filtered_count is not None:
        sets.append("filtered_count=?")
        params.append(filtered_count)
    if prepared_count is not None:
        sets.append("prepared_count=?")
        params.append(prepared_count)
    if error_message is not None:
        sets.append("error_message=?")
        params.append(error_message)
    if events is not None:
        sets.append("events_json=?")
        params.append(json.dumps(events[-50:], ensure_ascii=False))
    if finished:
        sets.append("finished_at=?")
        params.append(utc_now_iso())
    if not sets:
        return
    params.append(run_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE hunt_runs SET {', '.join(sets)} WHERE id=?", params)


def list_hunt_runs(limit: int = 10) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM hunt_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [
        {
            "id": r["id"],
            "started_at": r["started_at"],
            "finished_at": r["finished_at"],
            "status": r["status"],
            "source_filter": r["source_filter"],
            "checked_count": r["checked_count"],
            "matched_count": r["matched_count"],
            "filtered_count": r["filtered_count"],
            "prepared_count": r["prepared_count"],
            "error_message": r["error_message"],
            "events": _loads(r["events_json"], []),
        }
        for r in rows
    ]


def get_dashboard_stats() -> Dict[str, Any]:
    with get_conn() as conn:
        total_vacancies = conn.execute("SELECT COUNT(*) AS c FROM vacancies WHERE is_hidden = 0").fetchone()["c"]
        stage_rows = conn.execute("SELECT stage, COUNT(*) AS c FROM applications GROUP BY stage").fetchall()
        source_rows = conn.execute(
            "SELECT COALESCE(source_secondary, source, 'other') AS src, COUNT(*) AS c FROM vacancies WHERE is_hidden = 0 GROUP BY src"
        ).fetchall()
        resume_rows = conn.execute(
            "SELECT resume_slug, COUNT(*) AS c FROM applications WHERE stage != 'filtered_out' GROUP BY resume_slug"
        ).fetchall()
        recent_24h = conn.execute(
            "SELECT COUNT(*) AS c FROM applications WHERE stage != 'filtered_out' AND created_at >= datetime('now', '-1 day')"
        ).fetchone()["c"]
        checked_24h = conn.execute(
            "SELECT COALESCE(SUM(checked_count), 0) AS s FROM hunt_runs WHERE started_at >= datetime('now', '-1 day')"
        ).fetchone()["s"]

    stages = {r["stage"]: r["c"] for r in stage_rows}
    sent_total = (
        stages.get("applied", 0)
        + stages.get("viewed", 0)
        + stages.get("interview", 0)
        + stages.get("test_task", 0)
        + stages.get("offer", 0)
        + stages.get("rejected", 0)
    )
    interviews = stages.get("interview", 0) + stages.get("test_task", 0) + stages.get("offer", 0)
    conversion = round((interviews / sent_total) * 100, 1) if sent_total > 0 else 0.0

    return {
        "total_vacancies_cached": total_vacancies,
        "checked_24h": checked_24h,
        "actions_24h": recent_24h,
        "prepared": stages.get("prepared", 0),
        "applied": sent_total,
        "interviews": interviews,
        "offers": stages.get("offer", 0),
        "rejected": stages.get("rejected", 0),
        "filtered_out": stages.get("filtered_out", 0),
        "conversion_rate": conversion,
        "stages": stages,
        "by_source": {r["src"]: r["c"] for r in source_rows},
        "by_resume": {r["resume_slug"] or "unassigned": r["c"] for r in resume_rows},
        "emails_sent_today": count_emails_sent_today(),
        "tg_sent_today": count_telegrams_sent_today(),
    }


# ---------------- Sent HR Emails & Telegrams Log ----------------

def count_telegrams_sent_today() -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM sent_telegrams WHERE status='sent' AND created_at >= datetime('now', '-1 day')"
        ).fetchone()
    return int(row["c"]) if row else 0


def log_sent_telegram(
    *,
    vacancy_id: Optional[int],
    to_username: str,
    resume_slug: Optional[str],
    tailored: bool = True,
    status: str = "sent",
    error_message: Optional[str] = None,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sent_telegrams (vacancy_id, to_username, resume_slug, tailored, status, error_message, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (vacancy_id, to_username, resume_slug, 1 if tailored else 0, status, error_message, utc_now_iso()),
        )
        return int(cur.lastrowid)

def count_emails_sent_today() -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM sent_emails WHERE status='sent' AND created_at >= datetime('now', '-1 day')"
        ).fetchone()
    return int(row["c"]) if row else 0


def was_email_sent_recently(to_email: str, hours: int = 24) -> bool:
    if not to_email:
        return False
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM sent_emails WHERE LOWER(to_email)=LOWER(?) AND status='sent' AND created_at >= datetime('now', ?)",
            (to_email.strip(), f"-{int(hours)} hours"),
        ).fetchone()
    return bool(row and row["c"] > 0)


def log_sent_email(
    *,
    vacancy_id: Optional[int],
    to_email: str,
    subject: str,
    resume_slug: Optional[str],
    tailored: bool = True,
    status: str = "sent",
    error_message: Optional[str] = None,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sent_emails (vacancy_id, to_email, subject, resume_slug, tailored, status, error_message, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (vacancy_id, to_email, subject, resume_slug, 1 if tailored else 0, status, error_message, utc_now_iso()),
        )
        return int(cur.lastrowid)


def list_sent_emails(limit: int = 30) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM sent_emails ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "vacancy_id": r["vacancy_id"],
            "to_email": r["to_email"],
            "subject": r["subject"],
            "resume_slug": r["resume_slug"],
            "tailored": bool(r["tailored"]),
            "status": r["status"],
            "error_message": r["error_message"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]


# ---------------- Own Open-Sources Registry & Local DB Search ----------------

def _row_to_open_source(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "identifier": row["identifier"],
        "name": row["name"],
        "category": row["category"],
        "region": row["region"],
        "url": row["url"] or "",
        "is_active": bool(row["is_active"]),
        "priority": row["priority"],
        "last_synced_at": row["last_synced_at"],
        "last_status": row["last_status"] or "ready",
        "last_error": row["last_error"],
        "vacancies_count": row["vacancies_count"],
        "created_at": row["created_at"],
    }


def list_open_sources(
    kind: Optional[str] = None,
    category: Optional[str] = None,
    active_only: bool = False,
    q: Optional[str] = None,
) -> List[Dict[str, Any]]:
    clauses = []
    params: List[Any] = []
    if active_only:
        clauses.append("is_active = 1")
    if kind and kind != "all":
        if kind == "ats":
            clauses.append("(kind LIKE 'ats_%' OR kind = 'rss_feed')")
        elif kind == "gamedev":
            clauses.append("(kind = 'gamedev_board' OR category = 'gamedev')")
        elif kind == "cis":
            clauses.append("(kind = 'cis_board' OR region = 'cis' OR category = 'cis_remote')")
        elif kind == "startups":
            clauses.append("(kind = 'startup_board' OR category = 'startups')")
        else:
            clauses.append("kind = ?")
            params.append(kind)
    if category and category != "all":
        clauses.append("category = ?")
        params.append(category)
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(name LIKE ? OR identifier LIKE ? OR url LIKE ?)")
        params.extend([like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM open_sources {where} ORDER BY priority ASC, id ASC",
            params,
        ).fetchall()
    return [_row_to_open_source(r) for r in rows]


def get_open_sources_stats() -> Dict[str, Any]:
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM open_sources").fetchone()["c"]
        active = conn.execute("SELECT COUNT(*) AS c FROM open_sources WHERE is_active = 1").fetchone()["c"]
        by_kind_rows = conn.execute(
            "SELECT kind, COUNT(*) AS total, SUM(CASE WHEN is_active = 1 THEN 1 ELSE 0 END) AS active, SUM(vacancies_count) AS vacs FROM open_sources GROUP BY kind"
        ).fetchall()
        last_sync_row = conn.execute("SELECT MAX(last_synced_at) AS ts FROM open_sources").fetchone()
        own_vacancies = conn.execute(
            "SELECT COUNT(*) AS c FROM vacancies WHERE is_hidden = 0 AND (hirify_url IS NULL OR hirify_url NOT LIKE '%hirify.me%')"
        ).fetchone()["c"]
        gamedev_sources = conn.execute(
            "SELECT COUNT(*) AS c FROM open_sources WHERE is_active = 1 AND (kind = 'gamedev_board' OR category = 'gamedev')"
        ).fetchone()["c"]
        cis_sources = conn.execute(
            "SELECT COUNT(*) AS c FROM open_sources WHERE is_active = 1 AND (kind = 'cis_board' OR region = 'cis' OR category = 'cis_remote')"
        ).fetchone()["c"]
        startup_sources = conn.execute(
            "SELECT COUNT(*) AS c FROM open_sources WHERE is_active = 1 AND (kind = 'startup_board' OR category = 'startups')"
        ).fetchone()["c"]
    by_kind = {
        r["kind"]: {"total": r["total"], "active": r["active"] or 0, "vacancies": r["vacs"] or 0}
        for r in by_kind_rows
    }
    ats_total = sum(v["active"] for k, v in by_kind.items() if k.startswith("ats_") or k == "rss_feed")
    return {
        "total": total,
        "active": active,
        "own_vacancies_indexed": own_vacancies,
        "telegram_channels": (by_kind.get("telegram_web") or {}).get("active", 0),
        "gamedev_boards": (by_kind.get("gamedev_board") or {}).get("active", 0),
        "gamedev_sources": gamedev_sources,
        "cis_boards": (by_kind.get("cis_board") or {}).get("active", 0),
        "cis_sources": cis_sources,
        "startup_boards": (by_kind.get("startup_board") or {}).get("active", 0),
        "startup_sources": startup_sources,
        "ru_companies": (by_kind.get("ru_company") or {}).get("active", 0),
        "ru_boards": (by_kind.get("ru_board") or {}).get("active", 0),
        "global_boards": (by_kind.get("global_board") or {}).get("active", 0),
        "ats_boards": ats_total,
        "by_kind": by_kind,
        "last_synced_at": last_sync_row["ts"] if last_sync_row else None,
    }


def add_open_source(
    *,
    kind: str,
    identifier: str,
    name: Optional[str] = None,
    category: str = "it_general",
    region: str = "ru",
    url: str = "",
    priority: int = 15,
) -> Dict[str, Any]:
    now = utc_now_iso()
    clean_kind = kind.strip().lower()
    clean_id = identifier.strip()
    if clean_kind == "telegram_web":
        clean_id = clean_id.replace("https://t.me/s/", "").replace("https://t.me/", "").replace("http://t.me/", "").lstrip("@").split("/")[0].split("?")[0].strip()
        if not url:
            url = f"https://t.me/{clean_id}"
        if not name:
            name = f"@{clean_id}"
    elif clean_kind == "ats_greenhouse":
        clean_id = clean_id.rstrip("/").split("/")[-1].strip()
        if not url:
            url = f"https://boards.greenhouse.io/{clean_id}"
        if not name:
            name = f"{clean_id.title()} (Greenhouse)"
        region = "global"
        category = "ats_company"
    elif clean_kind == "ats_ashby":
        clean_id = clean_id.rstrip("/").split("/")[-1].strip()
        if not url:
            url = f"https://jobs.ashbyhq.com/{clean_id}"
        if not name:
            name = f"{clean_id.title()} (Ashby)"
        region = "global"
        category = "ats_company"
    elif clean_kind == "ats_lever":
        clean_id = clean_id.rstrip("/").split("/")[-1].strip()
        if not url:
            url = f"https://jobs.lever.co/{clean_id}"
        if not name:
            name = f"{clean_id.title()} (Lever)"
        region = "global"
        category = "ats_company"
    elif clean_kind == "ats_smartrecruiters":
        clean_id = clean_id.rstrip("/").split("/")[-1].strip()
        if not url:
            url = f"https://jobs.smartrecruiters.com/{clean_id}"
        if not name:
            name = f"{clean_id} (SmartRecruiters)"
        region = "global"
        category = "ats_company"
    elif clean_kind == "ats_workable":
        clean_id = clean_id.rstrip("/").split("/")[-1].strip()
        if not url:
            url = f"https://apply.workable.com/{clean_id}"
        if not name:
            name = f"{clean_id.title()} (Workable)"
        region = "global"
        category = "ats_company"
    elif clean_kind == "ats_recruitee":
        clean_id = clean_id.replace("https://", "").replace("http://", "").split(".recruitee.com")[0].strip("/").strip()
        if not url:
            url = f"https://{clean_id}.recruitee.com"
        if not name:
            name = f"{clean_id.title()} (Recruitee)"
        region = "global"
        category = "ats_company"
    elif clean_kind == "rss_feed":
        if not url:
            url = clean_id
        if not name:
            name = clean_id[:45]
        category = "ats_company"

    if not clean_id:
        raise ValueError("Идентификатор источника не может быть пустым")

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO open_sources (kind, identifier, name, category, region, url, is_active, priority, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
            ON CONFLICT(kind, identifier) DO UPDATE SET
                name = excluded.name,
                is_active = 1,
                url = COALESCE(NULLIF(excluded.url, ''), open_sources.url)
            """,
            (clean_kind, clean_id, name or clean_id, category, region, url, priority, now),
        )
        row = conn.execute(
            "SELECT * FROM open_sources WHERE kind=? AND identifier=?",
            (clean_kind, clean_id),
        ).fetchone()
    return _row_to_open_source(row)


def update_open_source(source_id: int, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM open_sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            return None
        is_active = int(bool(patch["is_active"])) if "is_active" in patch else row["is_active"]
        name = str(patch["name"]).strip() if patch.get("name") else row["name"]
        category = str(patch["category"]).strip() if patch.get("category") else row["category"]
        conn.execute(
            "UPDATE open_sources SET is_active=?, name=?, category=? WHERE id=?",
            (is_active, name, category, source_id),
        )
        updated = conn.execute("SELECT * FROM open_sources WHERE id=?", (source_id,)).fetchone()
    return _row_to_open_source(updated)


def mark_open_source_sync(source_id: int, *, status: str, vacancies_count: int, error: Optional[str] = None) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE open_sources
            SET last_synced_at=?, last_status=?, last_error=?, vacancies_count=?
            WHERE id=?
            """,
            (utc_now_iso(), status, error, int(vacancies_count), source_id),
        )


def delete_open_source(source_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM open_sources WHERE id=?", (source_id,))
        return cur.rowcount > 0


def _norm_wf_set(vals: Optional[List[str]]) -> set:
    out = set()
    for w in (vals or []):
        wl = str(w or "").strip().lower()
        if wl in ("onsite", "on-site", "in-office", "office", "офис"):
            out.add("office")
        elif wl in ("hybrid", "гибрид"):
            out.add("hybrid")
        elif wl in ("remote", "удалёнка", "удаленка", "удаленно"):
            out.add("remote")
    return out


def _city_matches_vacancy(city_query: str, v: Dict[str, Any]) -> bool:
    cq = (city_query or "").strip().lower()
    if not cq:
        return True
    aliases = {
        "москва": ("москв", "moscow", "мск"),
        "moscow": ("москв", "moscow", "мск"),
        "мск": ("москв", "moscow", "мск"),
        "санкт-петербург": ("петербург", "питер", "спб", "saint petersburg", "st. petersburg", "st petersburg"),
        "спб": ("петербург", "питер", "спб", "saint petersburg", "st. petersburg"),
        "питер": ("петербург", "питер", "спб", "saint petersburg"),
        "екатеринбург": ("екатеринбург", "екб", "ekaterinburg", "yekaterinburg"),
        "казань": ("казан", "kazan"),
        "новосибирск": ("новосибирск", "novosibirsk"),
        "нижний новгород": ("нижн", "nizhny"),
        "краснодар": ("краснодар", "krasnodar"),
        "ростов-на-дону": ("ростов", "rostov"),
        "минск": ("минск", "minsk"),
        "алматы": ("алмат", "almaty"),
        "астана": ("астан", "astana"),
        "ташкент": ("ташкент", "tashkent"),
        "тбилиси": ("тбилис", "tbilisi"),
        "ереван": ("ереван", "yerevan"),
    }
    needles = aliases.get(cq, (cq[:5] if len(cq) >= 6 else cq,))
    loc_blob = " ".join([
        " ".join(str(c) for c in (v.get("cities") or [])),
        " ".join(str(r) for r in (v.get("regions") or [])),
        str(v.get("tldr") or ""),
        str(v.get("title") or ""),
        str(v.get("description_text") or "")[:600],
    ]).lower()
    return any(n in loc_blob for n in needles)


def search_local_vacancies(
    *,
    search: str = "",
    sources: Optional[List[str]] = None,
    work_format: Optional[List[str]] = None,
    city: str = "",
    salary_from: Optional[int] = None,
    only_direct_contact: bool = False,
    hide_rejected: bool = False,
    sort_by: str = "ai_score",
    limit: int = 80,
    expand_tokens: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Мгновенный поиск по собственной локальной SQLite-базе вакансий (поддержка удалёнки, гибрида, офиса и города)."""
    clauses = [
        "is_hidden = 0",
    ]
    params: List[Any] = []
    if sources and "all" not in sources and "local_db" not in sources:
        clean_s = [s for s in sources if s]
        if clean_s:
            placeholders = ",".join("?" for _ in clean_s)
            clauses.append(f"source_secondary IN ({placeholders})")
            params.extend(clean_s)
    if salary_from:
        clauses.append("COALESCE(salary_usd, 0) >= ?")
        params.append(int(salary_from))
    if hide_rejected:
        clauses.append("(ai_verdict IS NULL OR ai_verdict != 'reject')")

    where = "WHERE " + " AND ".join(clauses)
    order = "COALESCE(ai_score, 0) DESC, updated_at DESC"
    if sort_by == "newest":
        order = "COALESCE(published_at, updated_at) DESC"
    elif sort_by == "salary":
        order = "COALESCE(salary_usd, 0) DESC, COALESCE(ai_score, 0) DESC"

    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM vacancies {where} ORDER BY {order} LIMIT 400",
            params,
        ).fetchall()

    tokens = [t.lower() for t in (expand_tokens or []) if len(t) >= 2]
    if not tokens and search.strip():
        tokens = [t.lower() for t in search.strip().split() if len(t) >= 2]
    want_wf = _norm_wf_set(work_format)
    city_q = (city or "").strip()

    out: List[Tuple[int, Dict[str, Any]]] = []
    for row in rows:
        v = _row_to_vacancy(row)
        if want_wf and len(want_wf) < 3:
            vwf = _norm_wf_set(v.get("work_format"))
            if vwf and not (want_wf & vwf):
                continue
        if city_q:
            vwf = _norm_wf_set(v.get("work_format"))
            # Если пользователь выбрал город + также допускает удалёнку, сохраняем совпадения по городу И удалёнку без конфликта;
            # если ищет только офис/гибрид — строго совпадение по городу
            if not _city_matches_vacancy(city_q, v):
                if not ("remote" in want_wf and "remote" in vwf):
                    continue
        if only_direct_contact:
            rc = v.get("revealed_contacts") or {}
            if not (rc.get("telegrams") or rc.get("emails")):
                continue
        if tokens:
            tl = (v.get("title") or "").lower()
            blob = f"{tl} {(v.get('company_title') or '').lower()} {' '.join(v.get('tags') or []).lower()} {(v.get('description_text') or '')[:900].lower()}"
            sc = sum(3 for t in tokens if t in tl) + sum(1 for t in tokens if t in blob)
            if sc == 0:
                continue
        else:
            sc = 1
        out.append((sc, v))

    if sort_by == "ai_score":
        out.sort(key=lambda x: ((x[1].get("ai_score") or 0) + min(x[0] * 3, 24)), reverse=True)
    return [x[1] for x in out[:limit]]
