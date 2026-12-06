"""
WorkHunter — FastAPI backend & SPA server.
Локальный ИИ-агент поиска работы на открытых источниках (офис, гибрид, удалёнка · 200+ источников + локальная Ollama).
"""

import asyncio
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from urllib.parse import quote


def _sanitize_proxy_env() -> None:
    """
    Ubuntu/GNOME VPN клиенты часто выставляют ALL_PROXY=socks://127.0.0.1:10808/,
    но httpx принимает только схему socks5:// (иначе падает с ValueError: Unknown scheme).
    Также гарантируем, что локальный Ollama (127.0.0.1 / localhost) идёт напрямую без прокси.
    """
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


_sanitize_proxy_env()

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import access_gate, db
from backend.ai_engine import (
    append_portfolio_link_if_missing,
    check_ollama_status,
    deep_evaluate_vacancy,
    generate_cover_letter,
    heuristic_evaluate,
    review_resume,
)
from backend.batch_worker import batch_worker
from backend.cv_builder import PROFILE_KPIS, export_all_cvs, get_avatar_path, render_cv_html, render_cv_pdf_bytes
from backend.portfolio_builder import (
    export_portfolio_pdf,
    get_portfolio_data,
    render_portfolio_html,
    render_portfolio_pdf_bytes,
)
from backend.seed_resumes import build_safe_filename
from backend.extra_sources import (
    EXTRA_SOURCE_KEYS,
    SOURCE_PRIORITY_RANK,
    _expand_query_tokens,
    check_linkedin_connectivity,
    fetch_geekjob_detail,
    fetch_habr_detail,
    fetch_hh_public_detail,
    fetch_linkedin_detail,
    grade_query_hint,
    matches_grade_filter,
    search_extra_source,
    sort_sources_by_priority,
)
from backend.open_sources import fetch_ingamejob_detail, open_source_sync_worker
from backend.hr_mailer import (
    build_email_subject,
    find_company_hr_contacts,
    send_hr_email,
    test_smtp_connection,
)
from backend.form_autofiller import autofill_worker
from backend.hunt_worker import hunt_worker
from backend.telegram_client import (
    bot_callback_worker,
    connect_telegram_bot,
    detect_bot_chat_id,
    disconnect_telegram_bot,
    get_telegram_status,
    logout_telegram,
    normalize_tg_username,
    prepare_tg_desktop_dispatch,
    scan_telegram_channels,
    send_application_via_bot,
    send_login_code,
    send_telegram_application,
    verify_login_code,
)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"


async def _scheduler_loop() -> None:
    """Опциональный фоновый планировщик ИИ-охоты (если в настройках задан интервал > 0)."""
    last_run_ts = 0.0
    while True:
        await asyncio.sleep(30)
        try:
            settings = db.get_all_settings(mask_secrets=False)
            interval = int(settings.get("hunt_interval_minutes") or 0)
            if interval <= 0:
                continue
            now_ts = asyncio.get_event_loop().time()
            if not hunt_worker.state["is_running"] and (now_ts - last_run_ts) >= interval * 60:
                last_run_ts = now_ts
                await hunt_worker.start(source_filter="all")
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    sched_task = asyncio.create_task(_scheduler_loop())
    bot_callback_worker.start()
    try:
        yield
    finally:
        bot_callback_worker.stop()
        sched_task.cancel()
        await autofill_worker.shutdown()


app = FastAPI(
    title="WorkHunter API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_GATE_EXEMPT_PREFIXES = (
    "/api/activation/",
    "/api/health",
    "/api/profile/photo",
)


@app.middleware("http")
async def activation_gate_middleware(request: Request, call_next):
    path = request.url.path or ""
    if path.startswith("/api/") and not any(path.startswith(p) for p in _GATE_EXEMPT_PREFIXES):
        if not access_gate.is_activated():
            return JSONResponse(
                status_code=403,
                content={
                    "detail": f"Требуется активация кодовым словом из Telegram-канала {access_gate.TELEGRAM_CHANNEL_HANDLE}",
                    "code": "ACTIVATION_REQUIRED",
                    "channel_url": access_gate.TELEGRAM_CHANNEL_URL,
                    "channel_handle": access_gate.TELEGRAM_CHANNEL_HANDLE,
                },
            )
    return await call_next(request)


# ---------------- Activation Gate & Health & Profile Photo ----------------

class ActivationVerifyRequest(BaseModel):
    code: str


@app.get("/api/health")
async def api_health():
    return {"ok": True, "activated": access_gate.is_activated()}


@app.get("/api/activation/status")
async def api_activation_status():
    return access_gate.get_gate_status()


@app.post("/api/activation/verify")
async def api_activation_verify(req: ActivationVerifyRequest):
    return access_gate.verify_and_activate(req.code, source="web")


@app.get("/api/profile/photo")
async def api_get_profile_photo():
    avatar = get_avatar_path()
    headers = {"Cache-Control": "no-store"}
    if avatar and avatar.exists():
        return FileResponse(avatar, headers=headers)
    return FileResponse(FRONTEND_DIR / "assets" / "default_avatar.svg", media_type="image/svg+xml", headers=headers)


class PhotoUploadRequest(BaseModel):
    data_url: str


@app.post("/api/profile/photo")
async def api_upload_profile_photo(req: PhotoUploadRequest):
    import base64

    m = re.match(r"^data:image/(jpeg|jpg|png|webp);base64,(.+)$", (req.data_url or "").strip(), re.I | re.S)
    if not m:
        raise HTTPException(status_code=400, detail="Поддерживаются только изображения JPG, PNG или WEBP")
    ext = "jpg" if m.group(1).lower() in ("jpeg", "jpg") else m.group(1).lower()
    try:
        data = base64.b64decode(m.group(2))
    except Exception:
        raise HTTPException(status_code=400, detail="Некорректные данные изображения")
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Файл слишком большой (максимум 5 МБ)")
    db.DATA_DIR.mkdir(parents=True, exist_ok=True)
    for old in ("avatar.jpg", "avatar.jpeg", "avatar.png", "avatar.webp"):
        p = db.DATA_DIR / old
        if p.exists():
            p.unlink(missing_ok=True)
    out = db.DATA_DIR / f"avatar.{ext}"
    out.write_bytes(data)
    return {"ok": True, "photo_url": "/api/profile/photo"}


@app.delete("/api/profile/photo")
async def api_delete_profile_photo():
    for old in ("avatar.jpg", "avatar.jpeg", "avatar.png", "avatar.webp"):
        p = db.DATA_DIR / old
        if p.exists():
            p.unlink(missing_ok=True)
    return {"ok": True, "photo_url": "/api/profile/photo"}


# ---------------- Pydantic Models ----------------

class EvaluateRequest(BaseModel):
    use_llm: bool = True


class CoverLetterRequest(BaseModel):
    resume_slug: Optional[str] = None
    tone: str = "balanced"
    lang: Optional[str] = None
    use_llm: bool = False


class ApplicationCreateRequest(BaseModel):
    vacancy_id: int
    resume_slug: Optional[str] = None
    stage: str = "prepared"
    cover_letter: str = ""
    notes: str = ""
    submit_hirify: bool = False
    sync_hirify_tracker: bool = False


class ApplicationPatchRequest(BaseModel):
    resume_slug: Optional[str] = None
    stage: Optional[str] = None
    cover_letter: Optional[str] = None
    notes: Optional[str] = None
    contact_info: Optional[Dict[str, Any]] = None
    sync_hirify_tracker: bool = False


class BatchFindEmailsRequest(BaseModel):
    force_refresh: bool = False


class BatchSendLettersRequest(BaseModel):
    attach_pdf: bool = True
    tailored_cv: bool = True
    attach_portfolio: bool = False
    delay_seconds: float = 4.5


class BatchAutoApplyRequest(BaseModel):
    attach_pdf: bool = True
    tailored_cv: bool = True
    attach_portfolio: bool = False
    auto_find_missing_emails: bool = True
    delay_seconds: float = 4.0


class HuntStartRequest(BaseModel):
    source_filter: str = "all"
    grade_filter: str = "all"
    work_format_filter: str = "all"
    city_filter: str = ""
    preset_ids: Optional[List[int]] = None
    use_llm: Optional[bool] = None
    limit_per_preset: Optional[int] = None
    max_vacancies: Optional[int] = None
    include_hh: Optional[bool] = None
    include_global: Optional[bool] = None


class OpenSourceCreateRequest(BaseModel):
    kind: str = "telegram_web"
    identifier: str
    name: Optional[str] = None
    category: str = "it_general"
    region: str = "ru"
    url: str = ""


class OpenSourceBulkImportRequest(BaseModel):
    text: str
    default_kind: str = "telegram_web"


class OpenSourcePatchRequest(BaseModel):
    is_active: Optional[bool] = None
    name: Optional[str] = None
    category: Optional[str] = None


class OpenSourceSyncRequest(BaseModel):
    scope: str = "fast"  # fast | all | telegram_web | ru_company | ru_board | ats | global_board
    auto_prepare: bool = True


class TelegramBotConnectRequest(BaseModel):
    bot_token: str


class TelegramDesktopDispatchRequest(BaseModel):
    to_username: str = ""
    message_text: str = ""
    resume_slug: Optional[str] = None
    tailored_cv: bool = True
    attach_portfolio: bool = False


class ResumeReviewRequest(BaseModel):
    vacancy_id: Optional[int] = None
    use_llm: bool = True


class HideRequest(BaseModel):
    hidden: bool = True


class FindHrEmailRequest(BaseModel):
    custom_domain: Optional[str] = None


class SendHrEmailRequest(BaseModel):
    to_email: str
    subject: Optional[str] = None
    body_text: str
    resume_slug: Optional[str] = None
    attach_pdf: bool = True
    tailored_cv: bool = True
    attach_portfolio: bool = False


class TelegramCodeRequest(BaseModel):
    phone: Optional[str] = None


class TelegramVerifyRequest(BaseModel):
    code: str
    password_2fa: Optional[str] = None
    phone: Optional[str] = None


class SendTelegramRequest(BaseModel):
    to_username: str
    message_text: str
    resume_slug: Optional[str] = None
    attach_pdf: bool = True
    tailored_cv: bool = True
    attach_portfolio: bool = False


class ScanTelegramChannelsRequest(BaseModel):
    channels: Optional[List[str]] = None
    limit_per_channel: int = 20


class BatchSendTelegramsRequest(BaseModel):
    attach_pdf: bool = True
    tailored_cv: bool = True
    attach_portfolio: bool = False
    delay_seconds: float = 12.0


class AutofillStartRequest(BaseModel):
    url: str
    vacancy_id: Optional[int] = None
    resume_slug: Optional[str] = None
    cover_letter: Optional[str] = None
    tailored_cv: bool = True
    attach_portfolio: bool = False
    use_llm: bool = True


class AutofillOpenProfileRequest(BaseModel):
    url: str = "https://accounts.google.com/"


class AutofillStopRequest(BaseModel):
    close_browser: bool = False


# ---------------- Bootstrap & Stats ----------------

@app.get("/api/bootstrap")
async def api_bootstrap():
    settings_masked = db.get_all_settings(mask_secrets=True)
    settings_raw = db.get_all_settings(mask_secrets=False)
    ollama = await check_ollama_status(settings_raw.get("ollama_url") or "http://127.0.0.1:11434")
    tg_status = await get_telegram_status(settings_raw)
    return {
        "stats": db.get_dashboard_stats(),
        "open_sources_stats": db.get_open_sources_stats(),
        "sync_status": open_source_sync_worker.get_status(),
        "settings": settings_masked,
        "resumes": db.list_resumes(),
        "presets": db.list_search_presets(),
        "hunt_status": hunt_worker.get_status(),
        "batch_status": batch_worker.get_status(),
        "autofill_status": autofill_worker.get_status(),
        "recent_runs": db.list_hunt_runs(limit=6),
        "ollama": ollama,
        "telegram": tg_status,
    }


@app.get("/api/stats")
async def api_stats():
    return {
        "stats": db.get_dashboard_stats(),
        "open_sources_stats": db.get_open_sources_stats(),
        "hunt_status": hunt_worker.get_status(),
    }


# ---------------- Vacancies (Own Open-Source Database + Live Direct Scrapers, ZERO Hirify) ----------------

@app.get("/api/vacancies/search")
async def api_search_vacancies(
    search: str = Query(default=""),
    sources: str = Query(default="hh_public,telegram_web,cis,startups,gamedev,getmatch,habr,geekjob,ru_companies,ats,workingnomads,wwr,jobicy,remotive"),
    work_format: str = Query(default=""),
    city: str = Query(default=""),
    grade: str = Query(default=""),
    my_location: str = Query(default="russia"),
    worldwide_remote: bool = Query(default=False),
    period: str = Query(default="month"),
    sort_by: str = Query(default="ai_score"),
    salary_from: Optional[int] = Query(default=None),
    english_level: str = Query(default=""),
    vacancy_language: str = Query(default=""),
    only_direct_contact: bool = Query(default=False),
    hide_rejected: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=20, ge=1, le=60),
):
    settings = db.get_all_settings(mask_secrets=False)
    resumes = db.list_resumes(active_only=True) or db.list_resumes()

    alias_map = {"telegram": "telegram_web", "ru": "ru_companies", "hh": "hh_public"}
    if sources == "all" or not sources.strip():
        req_sources = ["hh_public", "telegram_web", "cis", "startups", "gamedev", "getmatch", "habr", "geekjob", "ru_companies", "ats", "workingnomads", "wwr", "jobicy", "remotive"]
    else:
        raw_s = [alias_map.get(s.strip().lower(), s.strip().lower()) for s in sources.split(",") if s.strip()]
        req_sources = sort_sources_by_priority([s for s in raw_s if s in EXTRA_SOURCE_KEYS or s == "local_db"])
        if not req_sources:
            req_sources = ["hh_public", "telegram_web", "cis", "startups", "gamedev", "getmatch", "habr", "geekjob", "ru_companies"]

    wf_list = [w.strip() for w in work_format.split(",") if w.strip()] if work_format else []
    city_q = (city or "").strip()
    proxy_url = settings.get("proxy_url") or None

    raw_items: List[Dict[str, Any]] = []
    warnings: List[str] = []

    # 1. Мгновенно подмешиваем уже проиндексированные вакансии из собственной локальной SQLite-базы
    local_only = req_sources == ["local_db"]
    live_sources = [s for s in req_sources if s in EXTRA_SOURCE_KEYS]

    local_hits = db.search_local_vacancies(
        search=search,
        sources=None if local_only else live_sources,
        work_format=wf_list,
        city=city_q,
        salary_from=salary_from,
        only_direct_contact=only_direct_contact,
        hide_rejected=hide_rejected,
        sort_by=sort_by,
        limit=120 if local_only else 40,
        expand_tokens=_expand_query_tokens(search) if search.strip() else None,
    )
    raw_items.extend(local_hits)

    # 2. Параллельно опрашиваем выбранные живые открытые площадки (на 1-й странице или если база ещё не заполнена)
    if live_sources and (page == 1 or len(local_hits) < per_page):
        ex_query = grade_query_hint(search, grade) if grade else search
        ex_limit = 20 if len(live_sources) <= 2 else 10
        ex_fetch_lim = min(ex_limit * 2, 28) if grade else ex_limit
        tasks = [
            search_extra_source(
                ex,
                search=ex_query,
                work_format=wf_list,
                my_location=my_location,
                city=city_q,
                limit=ex_fetch_lim,
                proxy_url=proxy_url,
            )
            for ex in live_sources
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for name, res in zip(live_sources, results):
            if isinstance(res, Exception):
                warnings.append(f"{name}: {res}")
                continue
            if res.get("warning"):
                warnings.append(res["warning"])
            raw_items.extend(res.get("items") or [])

    enriched: List[Dict[str, Any]] = []
    seen_ids = set()
    for item in raw_items:
        vid = item.get("id")
        if not vid or vid in seen_ids:
            continue
        seen_ids.add(vid)
        if grade and not matches_grade_filter(item, grade):
            continue
        if salary_from and (item.get("salary_usd") or 0) < salary_from:
            continue
        if only_direct_contact:
            rc = item.get("revealed_contacts") or {}
            if not (item.get("direct_telegrams") or item.get("direct_emails") or rc.get("telegrams") or rc.get("emails")):
                continue

        it_copy = dict(item)
        it_copy.pop("direct_telegrams", None)
        it_copy.pop("direct_emails", None)
        ev = heuristic_evaluate(it_copy, resumes, settings)
        it_copy.update(ev)
        saved = db.upsert_vacancy(it_copy)
        if saved.get("is_hidden"):
            continue
        if hide_rejected and saved.get("ai_verdict") == "reject":
            continue
        app_rec = db.get_application_by_vacancy(saved["id"])
        saved["application"] = (
            {"id": app_rec["id"], "stage": app_rec["stage"], "resume_slug": app_rec["resume_slug"]}
            if app_rec
            else None
        )
        enriched.append(saved)

    def _src_rank(v: Dict[str, Any]) -> int:
        return SOURCE_PRIORITY_RANK.get((v.get("source_secondary") or v.get("source") or "").lower(), 50)

    if sort_by == "ai_score":
        enriched.sort(key=lambda x: (-(x.get("ai_score") or 0), _src_rank(x)))
    elif sort_by == "salary":
        enriched.sort(key=lambda x: (-(x.get("salary_usd") or 0), -(x.get("ai_score") or 0)))
    elif sort_by == "newest":
        enriched.sort(key=lambda x: str(x.get("published_at") or x.get("updated_at") or ""), reverse=True)
    else:
        enriched.sort(key=lambda x: (_src_rank(x), -(x.get("ai_score") or 0)))

    total_count = len(enriched)
    last_page = max(1, (total_count + per_page - 1) // per_page)
    start_idx = (page - 1) * per_page
    page_items = enriched[start_idx : start_idx + per_page]

    return {
        "mode": "own_open_db",
        "items": page_items,
        "total": total_count,
        "page": page,
        "last_page": last_page,
        "per_page": per_page,
        "warnings": warnings,
    }


@app.get("/api/vacancies/cached")
async def api_cached_vacancies(
    source: str = Query(default="all"),
    min_score: Optional[int] = Query(default=None),
    limit: int = Query(default=80, ge=1, le=200),
):
    items = db.list_cached_vacancies(source=source, min_score=min_score, limit=limit)
    for item in items:
        app_rec = db.get_application_by_vacancy(item["id"])
        item["application"] = (
            {"id": app_rec["id"], "stage": app_rec["stage"], "resume_slug": app_rec["resume_slug"]}
            if app_rec
            else None
        )
    return {"items": items, "total": len(items)}


@app.get("/api/vacancies/{vacancy_id}")
async def api_vacancy_detail(vacancy_id: int, refresh: bool = False):
    settings = db.get_all_settings(mask_secrets=False)
    resumes = db.list_resumes(active_only=True) or db.list_resumes()
    cached = db.get_vacancy(vacancy_id)
    if not cached:
        raise HTTPException(status_code=404, detail="Вакансия не найдена в локальной базе")

    src_sec = (cached.get("source_secondary") or "").lower()
    needs_detail = refresh or (
        src_sec in ("hh_public", "habr", "linkedin", "geekjob", "gamedev")
        and len(cached.get("description_text") or "") < 260
    )

    if needs_detail:
        try:
            if src_sec == "hh_public":
                extra = await fetch_hh_public_detail(cached.get("slug") or cached.get("apply_url") or "")
                if extra.get("description_text"):
                    merged = {**cached, **{k: v for k, v in extra.items() if v}}
                    merged.update(heuristic_evaluate(merged, resumes, settings))
                    cached = db.upsert_vacancy(merged)
            elif src_sec == "habr" and cached.get("hirify_url"):
                extra = await fetch_habr_detail(cached["hirify_url"])
                if extra.get("description_text"):
                    merged = {**cached, **{k: v for k, v in extra.items() if v}}
                    merged.update(heuristic_evaluate(merged, resumes, settings))
                    cached = db.upsert_vacancy(merged)
            elif src_sec == "linkedin":
                jid = str(cached.get("slug") or "").replace("linkedin-", "")
                extra = await fetch_linkedin_detail(jid, proxy_url=settings.get("proxy_url"))
                if extra.get("description_text"):
                    merged = {**cached, **{k: v for k, v in extra.items() if v}}
                    merged.update(heuristic_evaluate(merged, resumes, settings))
                    cached = db.upsert_vacancy(merged)
            elif src_sec == "geekjob":
                gid = str(cached.get("slug") or "").replace("geekjob-", "")
                extra = await fetch_geekjob_detail(gid)
                if extra.get("description_text"):
                    merged = {**cached, **{k: v for k, v in extra.items() if v}}
                    merged.update(heuristic_evaluate(merged, resumes, settings))
                    cached = db.upsert_vacancy(merged)
            elif src_sec == "gamedev" and "ingamejob.com" in (cached.get("hirify_url") or ""):
                extra = await fetch_ingamejob_detail(cached["hirify_url"])
                if extra.get("description_text"):
                    merged = {**cached, **{k: v for k, v in extra.items() if v}}
                    merged.update(heuristic_evaluate(merged, resumes, settings))
                    cached = db.upsert_vacancy(merged)
        except Exception:
            pass

    app_rec = db.get_application_by_vacancy(vacancy_id)
    cached["application"] = app_rec
    return cached


@app.post("/api/vacancies/{vacancy_id}/evaluate")
async def api_evaluate_vacancy(vacancy_id: int, req: EvaluateRequest):
    settings = db.get_all_settings(mask_secrets=False)
    resumes = db.list_resumes(active_only=True) or db.list_resumes()
    vacancy = db.get_vacancy(vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Вакансия не найдена в локальной базе")

    ev = await deep_evaluate_vacancy(vacancy, resumes, settings, use_llm=req.use_llm)
    llm_note = ev.pop("llm_note", None)
    vacancy.update(ev)
    saved = db.upsert_vacancy(vacancy)
    if llm_note:
        saved["llm_note"] = llm_note
    return saved


@app.post("/api/vacancies/{vacancy_id}/cover-letter")
async def api_generate_cover_letter(vacancy_id: int, req: CoverLetterRequest):
    settings = db.get_all_settings(mask_secrets=False)
    vacancy = db.get_vacancy(vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Вакансия не найдена в локальной базе")

    slug = req.resume_slug or vacancy.get("ai_best_resume_slug")
    resume = db.get_resume_by_slug(slug) if slug else None
    if not resume:
        all_r = db.list_resumes()
        resume = all_r[0] if all_r else None
    if not resume:
        raise HTTPException(status_code=400, detail="Сначала создайте хотя бы одно резюме")

    result = await generate_cover_letter(
        vacancy=vacancy,
        resume=resume,
        settings=settings,
        tone=req.tone,
        lang=req.lang,
        use_llm=req.use_llm,
    )
    result["resume_slug"] = resume["slug"]
    result["resume_title"] = resume["short_label"]
    return result


@app.post("/api/vacancies/{vacancy_id}/reveal")
async def api_reveal_vacancy(vacancy_id: int):
    """Бесплатное извлечение контактов HR прямо из текста вакансии и официального сайта компании (без Hirify)."""
    vacancy = db.get_vacancy(vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Вакансия не найдена")
    res = await find_company_hr_contacts(
        company_name=vacancy.get("company_title") or "",
        vacancy_text=(vacancy.get("description_text") or "") + "\n" + (vacancy.get("tldr") or ""),
        apply_url=vacancy.get("apply_url") or vacancy.get("hirify_url"),
        revealed_contacts=vacancy.get("revealed_contacts"),
    )
    contacts_data = {
        "emails": [e["email"] for e in (res.get("emails") or []) if isinstance(e, dict) and e.get("email")],
        "telegrams": res.get("telegrams") or [],
        "career_portal_url": res.get("career_portal_url") or "",
        "domain": res.get("domain") or "",
    }
    db.save_vacancy_contacts(vacancy_id, contacts_data)
    return {"ok": True, "data": contacts_data}


@app.post("/api/vacancies/{vacancy_id}/hide")
async def api_hide_vacancy(vacancy_id: int, req: HideRequest):
    ok = db.set_vacancy_hidden(vacancy_id, req.hidden)
    return {"ok": ok, "hidden": req.hidden}


# ---------------- Tailored CV per Vacancy ----------------

def _resolve_vacancy_and_resume(vacancy_id: int, resume_slug: Optional[str]):
    vacancy = db.get_vacancy(vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Вакансия не найдена в кэше")
    slug = resume_slug or vacancy.get("ai_best_resume_slug")
    resume = db.get_resume_by_slug(slug) if slug else None
    if not resume:
        all_r = db.list_resumes()
        resume = all_r[0] if all_r else None
    if not resume:
        raise HTTPException(status_code=400, detail="Нет доступных резюме")
    return vacancy, resume


@app.get("/api/vacancies/{vacancy_id}/tailored-cv.html", response_class=HTMLResponse)
async def api_tailored_cv_html(vacancy_id: int, resume_slug: Optional[str] = None):
    vacancy, resume = _resolve_vacancy_and_resume(vacancy_id, resume_slug)
    settings = db.get_all_settings(mask_secrets=False)
    html_str = render_cv_html(
        resume,
        candidate=settings.get("candidate_profile"),
        include_print_toolbar=True,
        tailor_vacancy=vacancy,
        portfolio_doc_url=settings.get("portfolio_doc_url"),
    )
    return HTMLResponse(content=html_str)


@app.get("/api/vacancies/{vacancy_id}/tailored-cv.pdf")
async def api_tailored_cv_pdf(vacancy_id: int, resume_slug: Optional[str] = None):
    vacancy, resume = _resolve_vacancy_and_resume(vacancy_id, resume_slug)
    settings = db.get_all_settings(mask_secrets=False)
    pdf_bytes = render_cv_pdf_bytes(
        resume,
        candidate=settings.get("candidate_profile"),
        tailor_vacancy=vacancy,
        portfolio_doc_url=settings.get("portfolio_doc_url"),
    )
    safe_slug = resume["slug"]
    cand = settings.get("candidate_profile")
    fname = build_safe_filename(cand, f"CV_{safe_slug}_{vacancy_id}", "pdf")
    encoded = quote(fname)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"; filename*=UTF-8\'\'{encoded}'
        },
    )


# ---------------- HR Email Finder & Direct SMTP Sender ----------------

@app.post("/api/vacancies/{vacancy_id}/find-hr-email")
async def api_find_hr_email(vacancy_id: int, req: FindHrEmailRequest):
    vacancy = db.get_vacancy(vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Вакансия не найдена")
    settings = db.get_all_settings(mask_secrets=False)
    result = await find_company_hr_contacts(
        company_name=vacancy.get("company_title") or "",
        vacancy_text=(vacancy.get("description_text") or "") + "\n" + (vacancy.get("tldr") or ""),
        apply_url=vacancy.get("apply_url") or vacancy.get("hirify_url"),
        revealed_contacts=vacancy.get("revealed_contacts"),
        custom_domain=req.custom_domain,
    )
    best_resume = db.get_resume_by_slug(vacancy.get("ai_best_resume_slug") or "") or (db.list_resumes()[0] if db.list_resumes() else {"short_label": "CV"})
    cand_name = (settings.get("candidate_profile") or {}).get("full_name") or ""
    result["suggested_subject"] = build_email_subject(vacancy.get("title") or "Вакансия", best_resume["short_label"], cand_name)
    # Если по вакансии уже есть запись в трекере — обновляем сохранённые контакты и карьерный портал
    existing_app = db.get_application_by_vacancy(vacancy_id)
    if existing_app:
        prev_ci = dict(existing_app.get("contact_info") or {})
        found_tgs = result.get("telegrams") or []
        updated_ci = {
            **prev_ci,
            "email": result.get("best_email") or "",
            "domain": result.get("domain") or "",
            "website_url": result.get("website_url") or "",
            "career_portal_url": result.get("career_portal_url") or "",
            "career_portal_name": result.get("career_portal_name") or "",
            "portal_note": result.get("portal_note") or "",
            "emails": result.get("emails") or [],
            "telegrams": found_tgs or (prev_ci.get("telegrams") or []),
            "telegram": prev_ci.get("telegram") or (found_tgs[0] if found_tgs else ""),
            "searched": True,
        }
        db.upsert_application({"vacancy_id": vacancy_id, "contact_info": updated_ci})
    return result


@app.post("/api/vacancies/{vacancy_id}/send-hr-email")
async def api_send_hr_email(vacancy_id: int, req: SendHrEmailRequest):
    vacancy, resume = _resolve_vacancy_and_resume(vacancy_id, req.resume_slug)
    settings = db.get_all_settings(mask_secrets=False)

    daily_limit = int(settings.get("email_daily_limit") or 20)
    sent_today = db.count_emails_sent_today()
    if sent_today >= daily_limit:
        return {
            "ok": False,
            "error": f"Достигнут безопасный дневной лимит ({sent_today}/{daily_limit} писем за 24 ч), чтобы Gmail не попал в спам.",
        }

    cand = settings.get("candidate_profile") or {}
    subject = (req.subject or "").strip() or build_email_subject(vacancy.get("title") or "Вакансия", resume["short_label"], cand.get("full_name") or "")
    body_text = append_portfolio_link_if_missing(
        req.body_text,
        settings.get("portfolio_doc_url"),
        lang=str(vacancy.get("vacancy_language") or "ru"),
    )
    pdf_bytes = None
    pdf_filename = build_safe_filename(cand, f"CV_{resume['slug']}", "pdf")
    if req.attach_pdf:
        pdf_bytes = render_cv_pdf_bytes(
            resume,
            candidate=cand,
            tailor_vacancy=vacancy if req.tailored_cv else None,
            portfolio_doc_url=settings.get("portfolio_doc_url"),
        )
    extra_att = None
    if req.attach_portfolio:
        port_bytes = render_portfolio_pdf_bytes(candidate=cand, custom_data=settings.get("portfolio_data"))
        extra_att = [(port_bytes, build_safe_filename(cand, "Portfolio", "pdf"))]

    res = await send_hr_email(
        settings=settings,
        to_email=req.to_email,
        subject=subject,
        body_text=body_text,
        pdf_bytes=pdf_bytes,
        pdf_filename=pdf_filename,
        extra_attachments=extra_att,
    )

    db.log_sent_email(
        vacancy_id=vacancy_id,
        to_email=req.to_email.strip(),
        subject=subject,
        resume_slug=resume["slug"],
        tailored=req.tailored_cv,
        status="sent" if res.get("ok") else "error",
        error_message=res.get("error"),
    )

    if res.get("ok"):
        app_rec = db.upsert_application(
            {
                "vacancy_id": vacancy_id,
                "hirify_slug": vacancy["slug"],
                "resume_slug": resume["slug"],
                "stage": "applied",
                "cover_letter": req.body_text,
                "ai_match_score": vacancy.get("ai_score"),
                "ai_verdict": vacancy.get("ai_verdict"),
                "ai_reason": vacancy.get("ai_summary"),
                "applied_via": "hr_email",
                "contact_info": {"email": req.to_email.strip(), "sent_via": "smtp"},
            }
        )
        res["application"] = app_rec
        res["sent_today"] = sent_today + 1
        res["daily_limit"] = daily_limit

    return res


@app.post("/api/integrations/smtp-test")
async def api_smtp_test():
    settings = db.get_all_settings(mask_secrets=False)
    return await test_smtp_connection(settings)


@app.get("/api/emails/recent")
async def api_recent_emails():
    settings = db.get_all_settings(mask_secrets=True)
    return {
        "items": db.list_sent_emails(limit=30),
        "sent_today": db.count_emails_sent_today(),
        "daily_limit": int(settings.get("email_daily_limit") or 20),
    }


# ---------------- Applications Tracker ----------------

@app.get("/api/applications")
async def api_list_applications(
    stage: str = Query(default="all"),
    resume_slug: str = Query(default="all"),
    q: str = Query(default=""),
):
    items = db.list_applications(stage=stage, resume_slug=resume_slug, q=q)
    return {"items": items, "stats": db.get_dashboard_stats()}


@app.post("/api/applications")
async def api_create_application(req: ApplicationCreateRequest):
    vacancy = db.get_vacancy(req.vacancy_id)
    if not vacancy:
        raise HTTPException(status_code=404, detail="Вакансия не найдена в локальной базе")

    # Подтягиваем уже извлечённые контакты HR (Telegram / Email) из вакансии, если есть
    rc = vacancy.get("revealed_contacts") or {}
    existing_app = db.get_application_by_vacancy(vacancy["id"])
    ci = dict((existing_app or {}).get("contact_info") or {})
    if isinstance(rc, dict):
        if rc.get("telegrams") and not ci.get("telegram"):
            ci["telegram"] = rc["telegrams"][0]
            ci["telegrams"] = rc["telegrams"]
        if rc.get("emails") and not ci.get("email"):
            ci["email"] = rc["emails"][0]
            ci["emails"] = [{"email": e, "kind": "hr", "source_label": "Из текста вакансии"} for e in rc["emails"]]

    app_rec = db.upsert_application(
        {
            "vacancy_id": vacancy["id"],
            "hirify_slug": vacancy["slug"],
            "resume_slug": req.resume_slug or vacancy.get("ai_best_resume_slug"),
            "stage": req.stage,
            "cover_letter": req.cover_letter,
            "notes": req.notes,
            "ai_match_score": vacancy.get("ai_score"),
            "ai_verdict": vacancy.get("ai_verdict"),
            "ai_reason": vacancy.get("ai_summary"),
            "applied_via": "local",
            "contact_info": ci if ci else None,
        }
    )
    return {"application": app_rec}


@app.patch("/api/applications/{app_id}")
async def api_patch_application(app_id: int, req: ApplicationPatchRequest):
    existing = db.get_application_by_id(app_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Отклик не найден")

    payload: Dict[str, Any] = {"vacancy_id": existing["vacancy_id"]}
    if req.resume_slug is not None:
        payload["resume_slug"] = req.resume_slug
    if req.stage is not None:
        payload["stage"] = req.stage
    if req.cover_letter is not None:
        payload["cover_letter"] = req.cover_letter
    if req.notes is not None:
        payload["notes"] = req.notes
    if req.contact_info is not None:
        prev_ci = dict(existing.get("contact_info") or {})
        prev_ci.update(req.contact_info)
        payload["contact_info"] = prev_ci

    updated = db.upsert_application(payload)
    return {"application": updated}


@app.delete("/api/applications/{app_id}")
async def api_delete_application(app_id: int):
    ok = db.delete_application(app_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Отклик не найден")
    return {"ok": True}


# ---------------- Resumes ----------------

@app.get("/api/resumes")
async def api_list_resumes():
    return {"items": db.list_resumes()}


@app.post("/api/resumes")
async def api_create_resume(data: Dict[str, Any]):
    saved = db.save_resume(data)
    return saved


@app.put("/api/resumes/{slug}")
async def api_update_resume(slug: str, data: Dict[str, Any]):
    saved = db.save_resume(data, slug=slug)
    return saved


@app.delete("/api/resumes/{slug}")
async def api_delete_resume(slug: str):
    ok = db.delete_resume(slug)
    if not ok:
        raise HTTPException(status_code=404, detail="Резюме не найдено")
    return {"ok": True}


@app.post("/api/resumes/{slug}/review")
async def api_review_resume(slug: str, req: ResumeReviewRequest):
    resume = db.get_resume_by_slug(slug)
    if not resume:
        raise HTTPException(status_code=404, detail="Резюме не найдено")
    settings = db.get_all_settings(mask_secrets=False)
    vacancy = db.get_vacancy(req.vacancy_id) if req.vacancy_id else None
    result = await review_resume(resume, settings, vacancy=vacancy, use_llm=req.use_llm)
    db.save_resume_ai_review(slug, result)
    return result


@app.get("/api/resumes/{slug}/cv.html", response_class=HTMLResponse)
async def api_resume_cv_html(slug: str):
    resume = db.get_resume_by_slug(slug)
    if not resume:
        raise HTTPException(status_code=404, detail="Резюме не найдено")
    settings = db.get_all_settings(mask_secrets=False)
    html_str = render_cv_html(
        resume,
        candidate=settings.get("candidate_profile"),
        include_print_toolbar=True,
        portfolio_doc_url=settings.get("portfolio_doc_url"),
    )
    return HTMLResponse(content=html_str)


@app.get("/api/resumes/{slug}/cv.pdf")
async def api_resume_cv_pdf(slug: str):
    resume = db.get_resume_by_slug(slug)
    if not resume:
        raise HTTPException(status_code=404, detail="Резюме не найдено")
    settings = db.get_all_settings(mask_secrets=False)
    pdf_bytes = render_cv_pdf_bytes(
        resume,
        candidate=settings.get("candidate_profile"),
        portfolio_doc_url=settings.get("portfolio_doc_url"),
    )
    cand = settings.get("candidate_profile")
    filename = build_safe_filename(cand, f"CV_{slug}", "pdf")
    encoded = quote(filename)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{encoded}'
        },
    )


@app.post("/api/resumes/export-all")
async def api_export_all_cvs():
    settings = db.get_all_settings(mask_secrets=False)
    paths = export_all_cvs(
        db.list_resumes(),
        candidate=settings.get("candidate_profile"),
        portfolio_doc_url=settings.get("portfolio_doc_url"),
    )
    return {"ok": True, "files": [str(p) for p in paths]}


# ---------------- Search Presets ----------------

@app.get("/api/presets")
async def api_list_presets():
    return {"items": db.list_search_presets()}


@app.post("/api/presets")
async def api_create_preset(data: Dict[str, Any]):
    return db.create_search_preset(data)


@app.put("/api/presets/{preset_id}")
async def api_update_preset(preset_id: int, data: Dict[str, Any]):
    updated = db.update_search_preset(preset_id, data)
    if not updated:
        raise HTTPException(status_code=404, detail="Пресет не найден")
    return updated


@app.delete("/api/presets/{preset_id}")
async def api_delete_preset(preset_id: int):
    ok = db.delete_search_preset(preset_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Пресет не найден")
    return {"ok": True}


# ---------------- Auto-Hunt Worker ----------------

@app.get("/api/hunt/status")
async def api_hunt_status():
    return {
        "status": hunt_worker.get_status(),
        "stats": db.get_dashboard_stats(),
        "recent_runs": db.list_hunt_runs(limit=6),
    }


@app.post("/api/hunt/start")
async def api_hunt_start(req: HuntStartRequest):
    return await hunt_worker.start(
        source_filter=req.source_filter,
        preset_ids=req.preset_ids,
        use_llm=req.use_llm,
        limit_per_preset=req.limit_per_preset,
        max_vacancies=req.max_vacancies,
        include_hh=req.include_hh,
        include_global=req.include_global,
        grade_filter=req.grade_filter,
        work_format_filter=req.work_format_filter,
        city_filter=req.city_filter,
    )


@app.post("/api/hunt/stop")
async def api_hunt_stop():
    return hunt_worker.stop()


# ---------------- Own Open-Sources Database Registry & Sync ----------------

@app.get("/api/sources")
async def api_list_sources(
    kind: str = Query(default="all"),
    category: str = Query(default="all"),
    q: str = Query(default=""),
):
    return {
        "items": db.list_open_sources(kind=kind, category=category, q=q),
        "stats": db.get_open_sources_stats(),
        "sync_status": open_source_sync_worker.get_status(),
    }


@app.post("/api/sources")
async def api_add_source(req: OpenSourceCreateRequest):
    try:
        created = db.add_open_source(
            kind=req.kind,
            identifier=req.identifier,
            name=req.name,
            category=req.category,
            region=req.region,
            url=req.url,
        )
        return {"ok": True, "source": created, "stats": db.get_open_sources_stats()}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/sources/bulk")
async def api_bulk_add_sources(req: OpenSourceBulkImportRequest):
    """
    Массовый импорт источников (по одному на строку или через запятую).
    Поддерживает форматы:
      @channel или https://t.me/channel  → telegram_web
      greenhouse:slug или boards.greenhouse.io/slug → ats_greenhouse
      ashby:slug или jobs.ashbyhq.com/slug → ats_ashby
      lever:slug или jobs.lever.co/slug → ats_lever
      smartrecruiters:slug → ats_smartrecruiters
      https://.../rss.xml → rss_feed
    """
    raw_tokens = [x.strip() for x in re.split(r"[\n,;]+", req.text or "") if x.strip()]
    added = 0
    errors: List[str] = []
    for tok in raw_tokens[:500]:
        kind = req.default_kind
        ident = tok
        low = tok.lower()
        if low.startswith("greenhouse:"):
            kind, ident = "ats_greenhouse", tok.split(":", 1)[1].strip()
        elif "greenhouse.io/" in low:
            kind, ident = "ats_greenhouse", tok.rstrip("/").split("/")[-1]
        elif low.startswith("ashby:"):
            kind, ident = "ats_ashby", tok.split(":", 1)[1].strip()
        elif "ashbyhq.com/" in low:
            kind, ident = "ats_ashby", tok.rstrip("/").split("/")[-1]
        elif low.startswith("lever:"):
            kind, ident = "ats_lever", tok.split(":", 1)[1].strip()
        elif "lever.co/" in low:
            kind, ident = "ats_lever", tok.rstrip("/").split("/")[-1]
        elif low.startswith("smartrecruiters:"):
            kind, ident = "ats_smartrecruiters", tok.split(":", 1)[1].strip()
        elif "smartrecruiters.com/" in low:
            kind, ident = "ats_smartrecruiters", tok.rstrip("/").split("/")[-1]
        elif low.startswith("workable:"):
            kind, ident = "ats_workable", tok.split(":", 1)[1].strip()
        elif "workable.com/" in low:
            kind, ident = "ats_workable", tok.rstrip("/").split("/")[-1]
        elif low.startswith("recruitee:"):
            kind, ident = "ats_recruitee", tok.split(":", 1)[1].strip()
        elif ".recruitee.com" in low:
            kind, ident = "ats_recruitee", low.replace("https://", "").replace("http://", "").split(".recruitee.com")[0].strip("/")
        elif low.startswith("rss:"):
            kind, ident = "rss_feed", tok.split(":", 1)[1].strip()
        elif low.startswith(("http://", "https://")) and "t.me/" not in low and "telegram.me/" not in low:
            kind, ident = "rss_feed", tok
        elif tok.startswith("@") or "t.me/" in low:
            kind = "telegram_web"
        try:
            db.add_open_source(kind=kind, identifier=ident)
            added += 1
        except Exception as e:
            errors.append(f"{tok}: {e}")
    return {"ok": True, "added": added, "errors": errors[:15], "stats": db.get_open_sources_stats()}


@app.patch("/api/sources/{source_id}")
async def api_patch_source(source_id: int, req: OpenSourcePatchRequest):
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    updated = db.update_open_source(source_id, patch)
    if not updated:
        raise HTTPException(status_code=404, detail="Источник не найден")
    return {"ok": True, "source": updated, "stats": db.get_open_sources_stats()}


@app.delete("/api/sources/{source_id}")
async def api_delete_source(source_id: int):
    ok = db.delete_open_source(source_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Источник не найден")
    return {"ok": True, "stats": db.get_open_sources_stats()}


@app.post("/api/sources/sync")
async def api_start_sources_sync(req: OpenSourceSyncRequest):
    return await open_source_sync_worker.start(scope=req.scope, auto_prepare=req.auto_prepare)


@app.get("/api/sources/sync/status")
async def api_sources_sync_status():
    return {
        "status": open_source_sync_worker.get_status(),
        "open_sources_stats": db.get_open_sources_stats(),
        "stats": db.get_dashboard_stats(),
    }


@app.post("/api/sources/sync/stop")
async def api_sources_sync_stop():
    return open_source_sync_worker.stop()


# ---------------- Batch Actions (Find Emails / Send Letters / Auto-Apply) ----------------

@app.get("/api/batch/status")
async def api_batch_status():
    return {
        "status": batch_worker.get_status(),
        "stats": db.get_dashboard_stats(),
    }


@app.post("/api/batch/find-emails")
async def api_batch_find_emails(req: BatchFindEmailsRequest):
    return await batch_worker.start_find_emails(force_refresh=req.force_refresh)


@app.post("/api/batch/send-letters")
async def api_batch_send_letters(req: BatchSendLettersRequest):
    return await batch_worker.start_send_letters(
        attach_pdf=req.attach_pdf,
        tailored_cv=req.tailored_cv,
        attach_portfolio=req.attach_portfolio,
        delay_seconds=req.delay_seconds,
    )


@app.post("/api/batch/send-telegrams")
async def api_batch_send_telegrams(req: BatchSendTelegramsRequest):
    return await batch_worker.start_send_telegrams(
        attach_pdf=req.attach_pdf,
        tailored_cv=req.tailored_cv,
        attach_portfolio=req.attach_portfolio,
        delay_seconds=req.delay_seconds,
    )


# ---------------- Telegram Direct Send & Channel Scanner ----------------

@app.get("/api/telegram/status")
async def api_telegram_status():
    settings = db.get_all_settings(mask_secrets=False)
    return await get_telegram_status(settings)


@app.post("/api/telegram/bot/connect")
async def api_telegram_bot_connect(req: TelegramBotConnectRequest):
    settings = db.get_all_settings(mask_secrets=False)
    return await connect_telegram_bot(req.bot_token, proxy_url=settings.get("proxy_url"))


@app.post("/api/telegram/bot/detect-chat")
async def api_telegram_bot_detect_chat():
    settings = db.get_all_settings(mask_secrets=False)
    return await detect_bot_chat_id(settings)


@app.post("/api/telegram/bot/disconnect")
async def api_telegram_bot_disconnect():
    return disconnect_telegram_bot()


@app.post("/api/vacancies/{vacancy_id}/prepare-tg-dispatch")
async def api_prepare_tg_dispatch(vacancy_id: int, req: TelegramDesktopDispatchRequest):
    vacancy, resume = _resolve_vacancy_and_resume(vacancy_id, req.resume_slug)
    settings = db.get_all_settings(mask_secrets=False)
    msg_text = append_portfolio_link_if_missing(
        req.message_text,
        settings.get("portfolio_doc_url"),
        lang=str(vacancy.get("vacancy_language") or "ru"),
    )
    pdf_bytes = render_cv_pdf_bytes(
        resume,
        candidate=settings.get("candidate_profile"),
        tailor_vacancy=vacancy if req.tailored_cv else None,
        portfolio_doc_url=settings.get("portfolio_doc_url"),
    )
    port_bytes = (
        render_portfolio_pdf_bytes(candidate=settings.get("candidate_profile"), custom_data=settings.get("portfolio_data"))
        if req.attach_portfolio
        else None
    )
    return prepare_tg_desktop_dispatch(
        vacancy=vacancy,
        resume=resume,
        to_username=req.to_username,
        message_text=msg_text,
        pdf_bytes=pdf_bytes,
        portfolio_bytes=port_bytes,
    )


@app.post("/api/vacancies/{vacancy_id}/send-telegram-bot")
async def api_send_telegram_bot(vacancy_id: int, req: SendTelegramRequest):
    vacancy, resume = _resolve_vacancy_and_resume(vacancy_id, req.resume_slug)
    settings = db.get_all_settings(mask_secrets=False)
    cand = settings.get("candidate_profile")
    msg_text = append_portfolio_link_if_missing(
        req.message_text,
        settings.get("portfolio_doc_url"),
        lang=str(vacancy.get("vacancy_language") or "ru"),
    )
    pdf_bytes = None
    pdf_filename = build_safe_filename(cand, f"CV_{resume['slug']}", "pdf")
    if req.attach_pdf:
        pdf_bytes = render_cv_pdf_bytes(
            resume,
            candidate=cand,
            tailor_vacancy=vacancy if req.tailored_cv else None,
            portfolio_doc_url=settings.get("portfolio_doc_url"),
        )
    extra_files = None
    if req.attach_portfolio:
        port_bytes = render_portfolio_pdf_bytes(candidate=cand, custom_data=settings.get("portfolio_data"))
        extra_files = [(port_bytes, build_safe_filename(cand, "Portfolio", "pdf"))]

    res = await send_application_via_bot(
        settings=settings,
        vacancy=vacancy,
        resume=resume,
        to_username=req.to_username,
        message_text=msg_text,
        pdf_bytes=pdf_bytes,
        pdf_filename=pdf_filename,
        extra_files=extra_files,
    )
    if res.get("ok"):
        handle = normalize_tg_username(req.to_username)
        existing_app = db.get_application_by_vacancy(vacancy_id)
        prev_ci = dict((existing_app or {}).get("contact_info") or {})
        if handle:
            prev_ci["telegram"] = handle
        prev_ci["sent_via"] = "telegram_bot"
        db.upsert_application(
            {
                "vacancy_id": vacancy_id,
                "hirify_slug": vacancy["slug"],
                "resume_slug": resume["slug"],
                "stage": (existing_app or {}).get("stage") or "prepared",
                "cover_letter": req.message_text,
                "contact_info": prev_ci,
            }
        )
    return res


@app.post("/api/telegram/send-code")
async def api_telegram_send_code(req: TelegramCodeRequest):
    settings = db.get_all_settings(mask_secrets=False)
    return await send_login_code(settings, phone=req.phone)


@app.post("/api/telegram/verify-code")
async def api_telegram_verify_code(req: TelegramVerifyRequest):
    settings = db.get_all_settings(mask_secrets=False)
    return await verify_login_code(settings, code=req.code, password_2fa=req.password_2fa, phone=req.phone)


@app.post("/api/telegram/logout")
async def api_telegram_logout():
    settings = db.get_all_settings(mask_secrets=False)
    return await logout_telegram(settings)


@app.post("/api/vacancies/{vacancy_id}/send-telegram")
async def api_send_telegram(vacancy_id: int, req: SendTelegramRequest):
    vacancy, resume = _resolve_vacancy_and_resume(vacancy_id, req.resume_slug)
    settings = db.get_all_settings(mask_secrets=False)

    daily_limit = int(settings.get("tg_daily_limit") or 12)
    sent_today = db.count_telegrams_sent_today()
    if sent_today >= daily_limit:
        return {
            "ok": False,
            "error": f"Достигнут безопасный дневной лимит Telegram ({sent_today}/{daily_limit} за 24 ч) для защиты от спамблока.",
        }

    handle = normalize_tg_username(req.to_username)
    if not handle:
        return {"ok": False, "error": "Некорректный Telegram @username (пример: @hr_manager)."}

    msg_text = append_portfolio_link_if_missing(
        req.message_text,
        settings.get("portfolio_doc_url"),
        lang=str(vacancy.get("vacancy_language") or "ru"),
    )
    cand = settings.get("candidate_profile")
    pdf_bytes = None
    pdf_filename = build_safe_filename(cand, f"CV_{resume['slug']}", "pdf")
    if req.attach_pdf:
        pdf_bytes = render_cv_pdf_bytes(
            resume,
            candidate=cand,
            tailor_vacancy=vacancy if req.tailored_cv else None,
            portfolio_doc_url=settings.get("portfolio_doc_url"),
        )
    extra_files = None
    if req.attach_portfolio:
        port_bytes = render_portfolio_pdf_bytes(candidate=cand, custom_data=settings.get("portfolio_data"))
        extra_files = [(port_bytes, build_safe_filename(cand, "Portfolio", "pdf"))]

    res = await send_telegram_application(
        settings=settings,
        to_username=handle,
        message_text=msg_text,
        pdf_bytes=pdf_bytes,
        pdf_filename=pdf_filename,
        extra_files=extra_files,
        vacancy=vacancy,
        resume=resume,
    )
    db.log_sent_telegram(
        vacancy_id=vacancy_id,
        to_username=handle,
        resume_slug=resume["slug"],
        tailored=req.tailored_cv,
        status="sent" if res.get("ok") else "error",
        error_message=res.get("error"),
    )

    if res.get("ok"):
        via_mode = res.get("via", "mtproto")
        existing_app = db.get_application_by_vacancy(vacancy_id)
        prev_ci = dict((existing_app or {}).get("contact_info") or {})
        prev_ci.update({"telegram": handle, "sent_via": f"telegram_{via_mode}"})
        app_rec = db.upsert_application(
            {
                "vacancy_id": vacancy_id,
                "hirify_slug": vacancy["slug"],
                "resume_slug": resume["slug"],
                "stage": "applied" if via_mode == "mtproto" else ((existing_app or {}).get("stage") or "prepared"),
                "cover_letter": req.message_text,
                "ai_match_score": vacancy.get("ai_score"),
                "ai_verdict": vacancy.get("ai_verdict"),
                "ai_reason": vacancy.get("ai_summary"),
                "applied_via": "telegram" if via_mode == "mtproto" else "telegram_bot_queued",
                "contact_info": prev_ci,
            }
        )
        res["application"] = app_rec
        res["sent_today"] = sent_today + 1
        res["daily_limit"] = daily_limit

    return res


@app.post("/api/telegram/scan-channels")
async def api_scan_telegram_channels(req: ScanTelegramChannelsRequest):
    settings = db.get_all_settings(mask_secrets=False)
    resumes = db.list_resumes(active_only=True) or db.list_resumes()
    resumes_by_slug = {r["slug"]: r for r in resumes}

    scan = await scan_telegram_channels(
        settings,
        channels=req.channels,
        limit_per_channel=min(max(req.limit_per_channel, 5), 40),
    )
    if not scan.get("ok"):
        return scan

    prepared_added = 0
    matched_count = 0
    total_found = len(scan.get("items") or [])

    for item in scan.get("items") or []:
        tgs = item.pop("direct_telegrams", []) or []
        ems = item.pop("direct_emails", []) or []
        ev = heuristic_evaluate(item, resumes, settings)
        item.update(ev)
        saved = db.upsert_vacancy(item)

        if saved.get("ai_verdict") == "apply":
            matched_count += 1
            best_slug = saved.get("ai_best_resume_slug") or resumes[0]["slug"]
            best_resume = resumes_by_slug.get(best_slug) or resumes[0]
            existing_app = db.get_application_by_vacancy(saved["id"])
            if not existing_app or existing_app["stage"] == "prepared":
                letter = (existing_app or {}).get("cover_letter") or ""
                if not letter:
                    gen = await generate_cover_letter(
                        vacancy=saved,
                        resume=best_resume,
                        settings=settings,
                        tone="telegram_short",
                        use_llm=False,
                    )
                    letter = gen["cover_letter"]
                ci = dict((existing_app or {}).get("contact_info") or {})
                if tgs and not ci.get("telegram"):
                    ci["telegram"] = tgs[0]
                if tgs:
                    ci["telegrams"] = tgs
                if ems and not ci.get("email"):
                    ci["email"] = ems[0]
                db.upsert_application(
                    {
                        "vacancy_id": saved["id"],
                        "hirify_slug": saved["slug"],
                        "resume_slug": best_slug,
                        "stage": "prepared",
                        "cover_letter": letter,
                        "ai_match_score": saved.get("ai_score"),
                        "ai_verdict": saved.get("ai_verdict"),
                        "ai_reason": saved.get("ai_summary"),
                        "contact_info": ci,
                    }
                )
                prepared_added += 1

    return {
        "ok": True,
        "channels_scanned": scan.get("channels_scanned", 0),
        "posts_parsed": total_found,
        "matched": matched_count,
        "prepared_added": prepared_added,
        "warnings": scan.get("warnings") or [],
    }


@app.post("/api/batch/auto-apply")
async def api_batch_auto_apply(req: BatchAutoApplyRequest):
    return await batch_worker.start_auto_apply(
        attach_pdf=req.attach_pdf,
        tailored_cv=req.tailored_cv,
        attach_portfolio=req.attach_portfolio,
        auto_find_missing_emails=req.auto_find_missing_emails,
        delay_seconds=req.delay_seconds,
    )


@app.post("/api/batch/stop")
async def api_batch_stop():
    return batch_worker.stop()


# ---------------- Portfolio Dashboard & Presentation PDF ----------------

@app.get("/api/portfolio/data")
async def api_portfolio_data():
    settings = db.get_all_settings(mask_secrets=True)
    return get_portfolio_data(
        candidate=settings.get("candidate_profile"),
        custom_data=settings.get("portfolio_data"),
    )


@app.put("/api/portfolio/data")
async def api_update_portfolio_data(payload: Dict[str, Any]):
    db.update_settings({"portfolio_data": payload})
    settings = db.get_all_settings(mask_secrets=True)
    return get_portfolio_data(
        candidate=settings.get("candidate_profile"),
        custom_data=settings.get("portfolio_data"),
    )


@app.get("/api/portfolio/presentation.html", response_class=HTMLResponse)
async def api_portfolio_html():
    settings = db.get_all_settings(mask_secrets=True)
    return HTMLResponse(
        content=render_portfolio_html(
            candidate=settings.get("candidate_profile"),
            custom_data=settings.get("portfolio_data"),
        )
    )


@app.get("/api/portfolio/pdf")
async def api_portfolio_pdf(rebuild: bool = False):
    settings = db.get_all_settings(mask_secrets=True)
    cand = settings.get("candidate_profile")
    pdf_bytes = await asyncio.to_thread(
        render_portfolio_pdf_bytes,
        candidate=cand,
        custom_data=settings.get("portfolio_data"),
    )
    filename = build_safe_filename(cand, "Portfolio", "pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{quote(filename)}'
        },
    )


@app.post("/api/portfolio/export")
async def api_portfolio_export():
    settings = db.get_all_settings(mask_secrets=True)
    return await asyncio.to_thread(
        export_portfolio_pdf,
        candidate=settings.get("candidate_profile"),
        custom_data=settings.get("portfolio_data"),
    )


# ---------------- Settings & Integrations ----------------

@app.get("/api/settings")
async def api_get_settings():
    return db.get_all_settings(mask_secrets=True)


@app.put("/api/settings")
async def api_update_settings(patch: Dict[str, Any]):
    return db.update_settings(patch)


@app.get("/api/integrations/ollama-status")
async def api_ollama_status():
    settings = db.get_all_settings(mask_secrets=False)
    return await check_ollama_status(settings.get("ollama_url") or "http://127.0.0.1:11434")


@app.get("/api/integrations/linkedin-status")
async def api_linkedin_status(proxy_url: Optional[str] = Query(default=None)):
    settings = db.get_all_settings(mask_secrets=False)
    effective_proxy = proxy_url.strip() if (proxy_url is not None and proxy_url.strip()) else (settings.get("proxy_url") or None)
    return await check_linkedin_connectivity(proxy_url=effective_proxy)


# ---------------- Browser Form Autofiller (Google Forms / Playrix / ATS) ----------------

@app.get("/api/autofill/status")
async def api_autofill_status():
    return autofill_worker.get_status()


@app.post("/api/autofill/start")
async def api_autofill_start(req: AutofillStartRequest):
    return await autofill_worker.start(
        url=req.url,
        vacancy_id=req.vacancy_id,
        resume_slug=req.resume_slug,
        cover_letter=req.cover_letter,
        tailored_cv=req.tailored_cv,
        attach_portfolio=req.attach_portfolio,
        use_llm=req.use_llm,
    )


@app.post("/api/autofill/open-profile")
async def api_autofill_open_profile(req: AutofillOpenProfileRequest):
    return await autofill_worker.open_profile_browser(url=req.url)


@app.post("/api/autofill/stop")
async def api_autofill_stop(req: AutofillStopRequest):
    return await autofill_worker.stop(close_browser=req.close_browser)


# ---------------- Frontend SPA Serving ----------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"status": "WorkHunter API running", "hint": "Frontend files not found"}
