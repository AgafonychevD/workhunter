"""
Прямые открытые источники вакансий для WorkHunter (100% без Hirify и скрытых работодателей, 136+ источников):
1. Telegram-каналы напрямую (t.me/s/ — 47+ проверенных каналов: РФ, СНГ, Казахстан, GameDev, удалёнка — без API-ключей!)
2. GameDev Remote: InGameJob (RU/СНГ/Кипр), RemoteGameJobs, GameJobs.co + 20+ ATS-бордов игровых студий
3. СНГ Remote: Dev.by (Беларусь/СНГ с USD-вилками), Djinni.co (СНГ/Восточная Европа/Worldwide RSS)
4. GetMatch (getmatch.ru/api/offers — 690+ топовых IT/Product/Marketing/PM вакансий РФ/СНГ/удалёнка)
5. Хабр Карьера (career.habr.com — живой RSS + парсинг деталей вакансии)
6. GeekJob (geekjob.ru/json/find/vacancy — прямой JSON API: IT, PM, аналитика, маркетинг)
7. Прямые API компаний РФ (Яндекс Карьера, Ozon Job, Сбер Карьера)
8. Прямые ATS-борды компаний (Greenhouse, Ashby, Lever, SmartRecruiters, Workable — 70+ компаний, в т.ч. GameDev)
9. LinkedIn Public Jobs (через системный VPN или HTTP/SOCKS5 прокси из настроек)
10. Глобальные удалённые площадки: WorkingNomads, WeWorkRemotely, Jobicy, Himalayas, Remotive, RemoteOK, Arbeitnow
"""

import hashlib
import html
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode

import httpx


def strip_html(raw: Optional[str]) -> str:
    if not raw:
        return ""
    text = re.sub(r"<(br|p|li|h[1-6]|div)[^>]*>", "\n", raw, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"

HABR_ID_BASE = 7_000_000_000
HH_PUBLIC_ID_BASE = 7_150_000_000
GETMATCH_ID_BASE = 7_400_000_000
GEEKJOB_ID_BASE = 7_700_000_000
REMOTEOK_ID_BASE = 8_000_000_000
REMOTIVE_ID_BASE = 8_500_000_000
JOBICY_ID_BASE = 8_700_000_000
HIMALAYAS_ID_BASE = 8_800_000_000
ARBEITNOW_ID_BASE = 8_900_000_000
LINKEDIN_ID_BASE = 9_000_000_000

EXTRA_SOURCE_KEYS = {
    "hh_public", "telegram_web", "gamedev", "cis", "startups", "ru_companies", "ats",
    "getmatch", "habr", "geekjob", "linkedin",
    "workingnomads", "wwr", "jobicy", "himalayas", "remotive", "remoteok", "arbeitnow",
}

# Единый порядок приоритета открытых источников (офис, гибрид и удалёнка, 100% прямые работодатели)
SOURCE_PRIORITY_ORDER = [
    "hh_public",
    "telegram_web",
    "cis",
    "startups",
    "gamedev",
    "getmatch",
    "habr",
    "geekjob",
    "ru_companies",
    "linkedin",
    "ats",
    "workingnomads",
    "wwr",
    "jobicy",
    "himalayas",
    "remotive",
    "remoteok",
    "arbeitnow",
    "local_db",
]

SOURCE_PRIORITY_RANK = {src: idx for idx, src in enumerate(SOURCE_PRIORITY_ORDER)}


def sort_sources_by_priority(sources: List[str]) -> List[str]:
    uniq = list(dict.fromkeys(s.strip().lower() for s in (sources or []) if s and s.strip()))
    return sorted(uniq, key=lambda s: SOURCE_PRIORITY_RANK.get(s, 50))


# Кэши публичных лент (10 минут), чтобы мгновенно искать по всем пресетам без лишней нагрузки
_remoteok_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_getmatch_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_himalayas_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_arbeitnow_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])

# Маппинг русских запросов на английские для LinkedIn и международных площадок
RU_TO_EN_QUERIES = [
    ("менеджер проектов", "Project Manager"),
    ("руководитель проектов", "Project Manager"),
    ("продуктовый аналитик", "Product Analyst"),
    ("маркетинговый аналитик", "Marketing Analyst"),
    ("веб-аналитик", "Web Analyst"),
    ("бизнес-аналитик", "Business Analyst"),
    ("аналитик", "Product Analyst"),
    ("операционный менеджер", "Operations Manager"),
    ("аккаунт-менеджер", "Account Manager"),
    ("аккаунт менеджер", "Account Manager"),
    ("интернет-маркетолог", "Digital Marketing"),
    ("digital-маркетолог", "Digital Marketing"),
    ("маркетолог", "Marketing Manager"),
    ("продакт", "Product Manager"),
    ("контент-менеджер", "Content Manager"),
]

# Синонимы RU↔EN для локальной фильтрации GetMatch / GeekJob
BILINGUAL_SYNONYMS = {
    "project manager": ["project", "проект", "менеджер проектов", "pm", "delivery", "scrum"],
    "менеджер проектов": ["проект", "project", "pm", "delivery", "scrum"],
    "product analyst": ["product", "аналитик", "analyst", "data", "bi", "sql", "метрик", "growth"],
    "продуктовый аналитик": ["аналитик", "analyst", "product", "data", "sql", "bi", "growth"],
    "операционный менеджер": ["операцион", "operations", "ops", "project", "менеджер"],
    "operations manager": ["operations", "ops", "операцион", "delivery", "project"],
    "account manager": ["account", "аккаунт", "ecommerce", "e-commerce", "маркетплейс", "client", "customer success"],
    "маркетолог": ["маркетолог", "marketing", "growth", "performance", "seo", "smm", "трафик", "контент", "digital"],
    "growth marketer": ["growth", "marketing", "маркетолог", "performance", "acquisition", "digital", "трафик"],
}


def _translate_query_to_en(search: str) -> str:
    q = (search or "").strip()
    if not q:
        return "Project Manager"
    if not re.search(r"[а-яё]", q, re.I):
        return q
    ql = q.lower()
    for ru_kw, en_kw in RU_TO_EN_QUERIES:
        if ru_kw in ql:
            return en_kw
    return "Product Manager"


def _expand_query_tokens(search: str) -> List[str]:
    q = (search or "").strip().lower()
    if not q:
        return []
    tokens = set(t for t in re.split(r"[\s,/|]+", q) if len(t) >= 2)
    for k, syns in BILINGUAL_SYNONYMS.items():
        if k in q or q in k:
            tokens.update(syns)
    return list(tokens)


def _stable_id(base: int, raw_key: Any) -> int:
    try:
        num = int(re.sub(r"\D+", "", str(raw_key)))
        if 0 < num < 400_000_000:
            return base + num
    except Exception:
        pass
    h = int(hashlib.md5(str(raw_key).encode("utf-8")).hexdigest()[:8], 16)
    return base + (h % 400_000_000)


def _parse_rfc822_iso(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    try:
        dt = parsedate_to_datetime(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return None


def _normalize_proxy(proxy_url: Optional[str]) -> Optional[str]:
    if not proxy_url or not proxy_url.strip():
        return None
    p = proxy_url.strip()
    if p.startswith("socks://"):
        p = "socks5://" + p[len("socks://"):]
    return p


def _http_client(timeout: float = 14.0, proxy_url: Optional[str] = None) -> httpx.AsyncClient:
    kwargs: Dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": True,
        "headers": {
            "User-Agent": UA,
            "Accept": "*/*",
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    }
    norm_proxy = _normalize_proxy(proxy_url)
    if norm_proxy:
        kwargs["proxy"] = norm_proxy
    return httpx.AsyncClient(**kwargs)


# ==================== 1. ХАБР КАРЬЕРА ====================

async def search_habr(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 15,
) -> Dict[str, Any]:
    params: Dict[str, str] = {"type": "all"}
    if search.strip():
        params["q"] = search.strip()
    if work_format and "remote" in work_format and len(work_format) == 1:
        params["remote"] = "true"
    url = f"https://career.habr.com/vacancies/rss?{urlencode(params)}"

    async with _http_client(timeout=12.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)

    raw_items = root.findall(".//item")
    items: List[Dict[str, Any]] = []
    for it in raw_items[:limit]:
        raw_title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        author = (it.findtext("author") or "Компания на Хабр Карьере").strip()
        desc = (it.findtext("description") or "").strip()
        pub_iso = _parse_rfc822_iso(it.findtext("pubDate"))

        # Извлекаем чистое название и зарплату/город из «Требуется «...» (от 150 000 ₽)»
        title = raw_title
        m_title = re.search(r"«([^»]+)»", raw_title)
        if m_title:
            title = m_title.group(1).strip()

        salary_display = None
        m_sal = re.search(r"((?:от|до)?\s*\d[\d\s]*(?:[–-]\s*\d[\d\s]*)?\s*(?:₽|руб\.?|\$|€|USD|EUR))", raw_title + " " + desc, re.I)
        if m_sal:
            salary_display = re.sub(r"\s+", " ", m_sal.group(1)).strip()

        # Извлекаем теги из #Хэштегов Хабра
        tags = [t.strip() for t in re.findall(r"#([A-Za-zА-Яа-яЁё0-9_+.-]+)", desc)]
        # Разбиваем слитные теги типа #Продуктоваяаналитика
        tags = [re.sub(r"([а-яё])([А-ЯЁ])", r"\1 \2", t) for t in tags][:10]

        desc_l = desc.lower()
        wf: List[str] = []
        if "удалённо" in desc_l or "удаленно" in desc_l or "remote" in desc_l:
            wf.append("remote")
        if "гибрид" in desc_l:
            wf.append("hybrid")
        if not wf:
            wf.append("onsite")

        cities: List[str] = []
        m_city = re.search(r"\.\s*([А-ЯЁ][а-яё-]+(?:\s+[А-ЯЁ][а-яё-]+)?)\s*\(Россия\)", desc)
        if m_city:
            cities.append(m_city.group(1))
        elif "москва" in desc_l:
            cities.append("Москва")

        grades: List[str] = []
        for g_kw, g_val in [("стажёр", "trainee"), ("junior", "junior"), ("middle", "middle"), ("senior", "senior"), ("lead", "lead")]:
            if g_kw in title.lower() or g_kw in desc_l:
                grades.append(g_val)

        m_hid = re.search(r"/vacancies/(\d+)", link)
        hid_str = m_hid.group(1) if m_hid else link
        vid = _stable_id(HABR_ID_BASE, hid_str)

        items.append(
            {
                "id": vid,
                "slug": f"habr-{hid_str}",
                "title": title,
                "company_title": author,
                "source": "habr",
                "source_secondary": "habr",
                "source_label": "Хабр Карьера",
                "work_format": wf,
                "work_type": "fulltime",
                "grades": grades,
                "tags": tags,
                "main_stack": tags[:5],
                "salary": None,
                "salary_usd": None,
                "salary_display": salary_display,
                "english_level": None,
                "vacancy_language": "ru",
                "regions": ["Россия"],
                "cities": cities,
                "remote_type": "russia" if "remote" in wf else None,
                "remote_restrictions": [],
                "tldr": desc,
                "description_html": f"<p>{html.escape(desc)}</p>",
                "description_text": desc,
                "hirify_url": link,
                "apply_url": link,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": pub_iso,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(raw_items), "warning": None}


async def fetch_habr_detail(url: str) -> Dict[str, Any]:
    """Подтягивает полное описание и ссылку на сайт компании со страницы Хабр Карьеры."""
    async with _http_client(timeout=12.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        page = resp.text

    desc_html = ""
    m = re.search(r'<div class="vacancy-description__text">(.*?)</div>\s*</div>', page, re.S)
    if not m:
        m = re.search(r'<div class="style-ugc">(.*?)</div>', page, re.S)
    if m:
        desc_html = m.group(1).strip()

    company_site = None
    m_site = re.search(r'class="company_site"[^>]*href="(https?://[^"]+)"', page)
    if m_site:
        company_site = m_site.group(1)

    return {
        "description_html": desc_html,
        "description_text": strip_html(desc_html),
        "apply_url": company_site or url,
    }


# ==================== 2. LINKEDIN PUBLIC JOBS ====================

async def search_linkedin(
    search: str = "",
    work_format: Optional[List[str]] = None,
    my_location: str = "Worldwide",
    city: str = "",
    limit: int = 15,
    proxy_url: Optional[str] = None,
) -> Dict[str, Any]:
    en_query = _translate_query_to_en(search)
    loc = "Worldwide"
    if city and city.strip():
        loc = city.strip()
    else:
        ml = (my_location or "").strip().lower()
        if ml == "cis":
            loc = "EMEA"
        elif ml and ml not in ("any", "worldwide", "russia"):
            loc = my_location
    params: Dict[str, str] = {
        "keywords": en_query,
        "location": loc,
        "start": "0",
    }
    wf_norm = {("office" if str(w).lower() in ("office", "onsite") else str(w).lower()) for w in (work_format or [])}
    if wf_norm == {"remote"}:
        params["f_WT"] = "2"  # LinkedIn Remote only
    elif wf_norm == {"office"}:
        params["f_WT"] = "1"  # LinkedIn On-site only
    elif wf_norm == {"hybrid"}:
        params["f_WT"] = "3"  # LinkedIn Hybrid only

    url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?{urlencode(params)}"
    try:
        async with _http_client(timeout=10.0, proxy_url=proxy_url) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            body = resp.text
    except Exception as e:
        return {
            "items": [],
            "total": 0,
            "warning": f"LinkedIn недоступен с текущего IP без VPN/прокси ({type(e).__name__}). Включите системный VPN или укажите socks5://127.0.0.1:10808 в Настройках → Прокси.",
        }

    # Парсим карточки из HTML-ответа LinkedIn Guest Search
    cards = re.findall(r"<li[^>]*>(.*?)</li>", body, re.S)
    items: List[Dict[str, Any]] = []
    for card in cards[:limit]:
        m_link = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"?]+)', card)
        m_title = re.search(r'base-search-card__title[^>]*>\s*(.*?)\s*<', card, re.S)
        m_comp = re.search(r'base-search-card__subtitle[^>]*>.*?<a[^>]*>\s*(.*?)\s*</a>', card, re.S)
        if not m_comp:
            m_comp = re.search(r'base-search-card__subtitle[^>]*>\s*(.*?)\s*<', card, re.S)
        m_loc = re.search(r'job-search-card__location[^>]*>\s*(.*?)\s*<', card, re.S)
        m_time = re.search(r'datetime="([^"]+)"', card)

        if not m_title or not m_link:
            continue

        title = html.unescape(re.sub(r"\s+", " ", m_title.group(1))).strip()
        company = html.unescape(re.sub(r"\s+", " ", m_comp.group(1))).strip() if m_comp else "LinkedIn Company"
        location = html.unescape(re.sub(r"\s+", " ", m_loc.group(1))).strip() if m_loc else "Remote"
        link = m_link.group(1)
        m_jid = re.search(r"(\d{6,})", link)
        jid = m_jid.group(1) if m_jid else link
        vid = _stable_id(LINKEDIN_ID_BASE, jid)

        loc_l = location.lower()
        wf = ["remote"] if ("remote" in loc_l or "worldwide" in loc_l or (work_format and "remote" in work_format)) else ["hybrid"]

        items.append(
            {
                "id": vid,
                "slug": f"linkedin-{jid}",
                "title": title,
                "company_title": company,
                "source": "linkedin",
                "source_secondary": "linkedin",
                "source_label": "LinkedIn",
                "work_format": wf,
                "work_type": "fulltime",
                "grades": [],
                "tags": ["LinkedIn"],
                "main_stack": [],
                "salary": None,
                "salary_usd": None,
                "salary_display": None,
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": [location],
                "cities": [],
                "remote_type": "worldwide" if "remote" in wf else None,
                "remote_restrictions": [],
                "tldr": f"LinkedIn · {company} · {location}",
                "description_html": "",
                "description_text": "",
                "hirify_url": link,
                "apply_url": link,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": m_time.group(1) if m_time else None,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(items), "warning": None}


async def fetch_linkedin_detail(job_id: str, proxy_url: Optional[str] = None) -> Dict[str, Any]:
    url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
    async with _http_client(timeout=10.0, proxy_url=proxy_url) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        page = resp.text

    desc_html = ""
    m = re.search(r'show-more-less-html__markup[^>]*>(.*?)</div>', page, re.S)
    if m:
        desc_html = m.group(1).strip()
    return {
        "description_html": desc_html,
        "description_text": strip_html(desc_html),
    }


async def check_linkedin_connectivity(proxy_url: Optional[str] = None) -> Dict[str, Any]:
    """Проверяет доступность LinkedIn Public Jobs API (напрямую или через указанный прокси)."""
    test_url = (
        "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
        "?keywords=Product+Manager&location=Worldwide&f_WT=2&start=0"
    )
    proxy_clean = (proxy_url or "").strip() or None
    try:
        async with _http_client(timeout=8.0, proxy_url=proxy_clean) as client:
            resp = await client.get(test_url)
            if resp.status_code != 200:
                return {
                    "ok": False,
                    "status_code": resp.status_code,
                    "count": 0,
                    "proxy_used": bool(proxy_clean),
                    "needs_vpn": resp.status_code in (403, 429, 999),
                    "message": f"LinkedIn ответил HTTP {resp.status_code}. Попробуйте другой регион VPN или прокси.",
                }
            cards = re.findall(r"<li[^>]*>(.*?)</li>", resp.text, re.S)
            return {
                "ok": True,
                "status_code": 200,
                "count": len(cards),
                "proxy_used": bool(proxy_clean),
                "needs_vpn": False,
                "message": (
                    f"LinkedIn Jobs API доступен ({'через прокси' if proxy_clean else 'напрямую / VPN'}) — "
                    f"получено {len(cards)} тестовых удалённых вакансий."
                ),
            }
    except Exception as e:
        err_name = type(e).__name__
        err_msg = str(e) or err_name
        return {
            "ok": False,
            "status_code": 0,
            "count": 0,
            "proxy_used": bool(proxy_clean),
            "needs_vpn": True,
            "error": f"{err_name}: {err_msg}"[:180],
            "message": (
                f"LinkedIn недоступен ({err_name}): провайдеры РФ блокируют www.linkedin.com на уровне DNS/TCP. "
                "Включите системный VPN или укажите локальный прокси (например socks5://127.0.0.1:10808 или http://127.0.0.1:2080) и сохраните настройки."
            ),
        }


# ==================== 3. REMOTEOK (GLOBAL REMOTE API) ====================

async def search_remoteok(search: str = "", limit: int = 15) -> Dict[str, Any]:
    global _remoteok_cache
    now = time.time()
    raw_jobs: List[Dict[str, Any]]
    if now - _remoteok_cache[0] < 600 and _remoteok_cache[1]:
        raw_jobs = _remoteok_cache[1]
    else:
        async with _http_client(timeout=14.0) as client:
            resp = await client.get("https://remoteok.com/api")
            resp.raise_for_status()
            data = resp.json()
        raw_jobs = [x for x in data if isinstance(x, dict) and x.get("position")]
        _remoteok_cache = (now, raw_jobs)

    en_q = _translate_query_to_en(search) if search.strip() else ""
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    matched: List[Dict[str, Any]] = []
    for j in raw_jobs:
        blob = " ".join(
            [
                str(j.get("position") or ""),
                str(j.get("company") or ""),
                " ".join(j.get("tags") or []),
                str(j.get("description") or "")[:600],
            ]
        ).lower()
        if not tokens or any(tok in blob for tok in tokens):
            matched.append(j)

    items: List[Dict[str, Any]] = []
    for j in matched[:limit]:
        jid = j.get("id") or j.get("slug") or j.get("url")
        vid = _stable_id(REMOTEOK_ID_BASE, jid)
        smin = j.get("salary_min") or 0
        smax = j.get("salary_max") or 0
        sal_disp = None
        sal_usd = None
        if smin and smax:
            sal_disp = f"{int(smin):,} – {int(smax):,} $/год".replace(",", " ")
            sal_usd = int(smin // 12)
        elif smin:
            sal_disp = f"от {int(smin):,} $/год".replace(",", " ")
            sal_usd = int(smin // 12)

        desc_html = j.get("description") or ""
        desc_text = strip_html(desc_html)
        loc = (j.get("location") or "Worldwide").strip()
        restrictions = []
        if loc and not any(k in loc.lower() for k in ("worldwide", "anywhere", "remote", "global", "europe")):
            restrictions = [loc]

        url = j.get("url") or f"https://remoteok.com/remote-jobs/{jid}"
        items.append(
            {
                "id": vid,
                "slug": f"remoteok-{jid}",
                "title": j.get("position") or "Remote Vacancy",
                "company_title": j.get("company") or "RemoteOK Company",
                "source": "remoteok",
                "source_secondary": "remoteok",
                "source_label": "RemoteOK",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": [],
                "tags": [str(t) for t in (j.get("tags") or [])[:8]],
                "main_stack": [str(t) for t in (j.get("tags") or [])[:4]],
                "salary": None,
                "salary_usd": sal_usd,
                "salary_display": sal_disp,
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": [loc or "Worldwide"],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": restrictions,
                "tldr": desc_text[:280],
                "description_html": desc_html,
                "description_text": desc_text,
                "hirify_url": url,
                "apply_url": j.get("apply_url") or url,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": j.get("date"),
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(matched), "warning": None}


# ==================== 4. REMOTIVE (GLOBAL REMOTE API) ====================

async def search_remotive(search: str = "", limit: int = 15) -> Dict[str, Any]:
    params: Dict[str, Any] = {"limit": min(max(limit, 10), 40)}
    if search.strip():
        params["search"] = _translate_query_to_en(search)
    url = f"https://remotive.com/api/remote-jobs?{urlencode(params)}"

    async with _http_client(timeout=14.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()

    jobs = data.get("jobs") or []
    items: List[Dict[str, Any]] = []
    for j in jobs[:limit]:
        jid = j.get("id") or j.get("url")
        vid = _stable_id(REMOTIVE_ID_BASE, jid)
        desc_html = j.get("description") or ""
        desc_text = strip_html(desc_html)
        loc = (j.get("candidate_required_location") or "Worldwide").strip()
        restrictions = []
        if loc and not any(k in loc.lower() for k in ("worldwide", "anywhere", "global", "europe")):
            restrictions = [loc]

        items.append(
            {
                "id": vid,
                "slug": f"remotive-{jid}",
                "title": j.get("title") or "Remote Vacancy",
                "company_title": j.get("company_name") or "Remotive Company",
                "source": "remotive",
                "source_secondary": "remotive",
                "source_label": "Remotive",
                "work_format": ["remote"],
                "work_type": j.get("job_type") or "fulltime",
                "grades": [],
                "tags": [str(t) for t in (j.get("tags") or [])[:8]],
                "main_stack": [str(t) for t in (j.get("tags") or [])[:4]],
                "salary": None,
                "salary_usd": None,
                "salary_display": j.get("salary") or None,
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": [loc],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": restrictions,
                "tldr": desc_text[:280],
                "description_html": desc_html,
                "description_text": desc_text,
                "hirify_url": j.get("url") or "https://remotive.com",
                "apply_url": j.get("url") or "https://remotive.com",
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": j.get("publication_date"),
                "is_scam": False,
            }
        )
    return {"items": items, "total": data.get("job-count") or len(jobs), "warning": None}


# ==================== 5. GETMATCH.RU (IT / PRODUCT / MARKETING РФ) ====================

async def search_getmatch(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 15,
) -> Dict[str, Any]:
    global _getmatch_cache
    now = time.time()
    if now - _getmatch_cache[0] < 600 and _getmatch_cache[1]:
        raw_offers = _getmatch_cache[1]
    else:
        raw_offers = []
        async with _http_client(timeout=12.0) as client:
            for offset in (0, 100, 200, 300, 400, 500):
                try:
                    resp = await client.get(
                        "https://getmatch.ru/api/offers",
                        params={"limit": 100, "offset": offset},
                    )
                    if resp.status_code == 200:
                        batch = (resp.json() or {}).get("offers") or []
                        raw_offers.extend(batch)
                        if len(batch) < 90:
                            break
                except Exception:
                    break
        if raw_offers:
            _getmatch_cache = (now, raw_offers)

    tokens = _expand_query_tokens(search)
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for o in raw_offers:
        if not o.get("is_active", True):
            continue
        title = str(o.get("position") or "")
        comp = str((o.get("company") or {}).get("name") or "")
        desc_plain = strip_html(o.get("offer_description") or o.get("description_html") or "")
        skills = [str(s.get("name") or "") for s in (o.get("skills_objects") or []) if isinstance(s, dict)]

        loc_items = o.get("location_items") or []
        wf_set = set()
        for li in loc_items:
            fmt = str(li.get("format") or "").lower()
            lbl = str(li.get("label") or "").lower()
            if fmt == "remote" or "удал" in lbl or "remote" in lbl:
                wf_set.add("remote")
            elif fmt == "hybrid" or "гибрид" in lbl:
                wf_set.add("hybrid")
            elif fmt in ("office", "onsite"):
                wf_set.add("onsite")
        if want_remote_only and "remote" not in wf_set:
            continue

        if tokens:
            title_l = title.lower()
            blob_l = f"{title_l} {comp.lower()} {' '.join(skills).lower()} {desc_plain[:500].lower()}"
            sc = sum(3 for t in tokens if t in title_l) + sum(1 for t in tokens if t in blob_l)
            if sc == 0:
                continue
        else:
            sc = 1
        scored.append((sc, o))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, o in scored[:limit]:
        oid = o.get("id")
        vid = _stable_id(GETMATCH_ID_BASE, oid)
        comp = (o.get("company") or {}).get("name") or "Компания на GetMatch"
        rel_url = o.get("url") or f"/vacancies/{oid}"
        full_url = f"https://getmatch.ru{rel_url}" if str(rel_url).startswith("/") else str(rel_url)

        loc_items = o.get("location_items") or []
        wf = []
        cities = []
        regions = []
        for li in loc_items:
            fmt = str(li.get("format") or "").lower()
            lbl = str(li.get("label") or "").strip()
            if fmt == "remote" and "remote" not in wf:
                wf.append("remote")
            elif fmt == "hybrid" and "hybrid" not in wf:
                wf.append("hybrid")
            elif fmt in ("office", "onsite") and "onsite" not in wf:
                wf.append("onsite")
            if lbl and lbl not in regions:
                regions.append(lbl)
        for lr in (o.get("location_requirements") or []):
            c = lr.get("city")
            if c and c not in cities:
                cities.append(c)
        if not wf:
            wf = ["hybrid"]

        sal_disp = o.get("salary_description") or None
        sal_usd = None
        sal_from = o.get("salary_display_from")
        sal_cur = str(o.get("salary_currency") or "").upper()
        if sal_from and sal_cur == "USD":
            sal_usd = int(sal_from)
        elif sal_from and sal_cur == "EUR":
            sal_usd = int(sal_from * 1.08)
        elif sal_from and sal_cur in ("RUB", "RUR"):
            sal_usd = int(sal_from / 95)

        desc_html = o.get("description_html") or o.get("offer_description") or ""
        desc_text = strip_html(desc_html)
        skills = [str(s.get("name") or "") for s in (o.get("skills_objects") or []) if isinstance(s, dict) and s.get("name")]

        raw_eng = o.get("english_level")
        eng_str: Optional[str] = None
        if isinstance(raw_eng, dict):
            eng_name = str(raw_eng.get("name") or raw_eng.get("code") or raw_eng.get("level") or "").strip()
            m_eng = re.search(r"\b(a1|a2|b1|b2|c1|c2)\b", eng_name, re.I)
            eng_str = m_eng.group(1).lower() if m_eng else (eng_name[:32] or None)
        elif isinstance(raw_eng, str) and raw_eng.strip():
            m_eng = re.search(r"\b(a1|a2|b1|b2|c1|c2)\b", raw_eng, re.I)
            eng_str = m_eng.group(1).lower() if m_eng else raw_eng.strip()[:32]

        items.append(
            {
                "id": vid,
                "slug": f"getmatch-{oid}",
                "title": o.get("position") or "Вакансия GetMatch",
                "company_title": comp,
                "source": "getmatch",
                "source_secondary": "getmatch",
                "source_label": "GetMatch",
                "work_format": wf,
                "work_type": "fulltime",
                "grades": [],
                "tags": skills[:8] or ["GetMatch"],
                "main_stack": skills[:4],
                "salary": None,
                "salary_usd": sal_usd,
                "salary_display": sal_disp,
                "english_level": eng_str,
                "vacancy_language": o.get("language") or "ru",
                "regions": regions[:3] or ["Россия"],
                "cities": cities[:3],
                "remote_type": "russia" if "remote" in wf else None,
                "remote_restrictions": [],
                "tldr": desc_text[:280],
                "description_html": desc_html,
                "description_text": desc_text,
                "hirify_url": full_url,
                "apply_url": full_url,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": o.get("published_at"),
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


# ==================== 6. GEEKJOB.RU (JSON API) ====================

async def search_geekjob(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 15,
) -> Dict[str, Any]:
    params: Dict[str, Any] = {"page": 1}
    if search.strip():
        params["qs"] = search.strip()
    if work_format and "remote" in work_format and len(work_format) == 1:
        params["jf"] = "1"  # remote filter on GeekJob

    async with _http_client(timeout=12.0) as client:
        resp = await client.get("https://geekjob.ru/json/find/vacancy", params=params)
        resp.raise_for_status()
        data = resp.json()

    rows = data.get("data") or []
    items: List[Dict[str, Any]] = []
    for row in rows[:limit]:
        gid = str(row.get("id") or "")
        if not gid:
            continue
        vid = _stable_id(GEEKJOB_ID_BASE, gid)
        jf = row.get("jobFormat") or {}
        wf = []
        if jf.get("remote"):
            wf.append("remote")
        if jf.get("inhouse"):
            wf.append("onsite")
        if not wf:
            wf = ["hybrid"]

        comp = (row.get("company") or {}).get("name") or "Компания на GeekJob"
        city = row.get("city")
        country = row.get("country") or "Россия"
        sal = (row.get("salary") or "").strip() or None
        url = f"https://geekjob.ru/vacancy/{gid}"

        items.append(
            {
                "id": vid,
                "slug": f"geekjob-{gid}",
                "title": row.get("position") or "Вакансия GeekJob",
                "company_title": comp,
                "source": "geekjob",
                "source_secondary": "geekjob",
                "source_label": "GeekJob",
                "work_format": wf,
                "work_type": "parttime" if jf.get("parttime") else "fulltime",
                "grades": [],
                "tags": ["GeekJob"] + (["Удалёнка"] if "remote" in wf else []),
                "main_stack": [],
                "salary": None,
                "salary_usd": None,
                "salary_display": sal,
                "english_level": None,
                "vacancy_language": "ru",
                "regions": [x for x in (country, city) if x],
                "cities": [city] if city else [],
                "remote_type": "russia" if "remote" in wf else None,
                "remote_restrictions": [],
                "tldr": f"GeekJob · {comp} · {city or country}" + (f" · {sal}" if sal else ""),
                "description_html": "",
                "description_text": "",
                "hirify_url": url,
                "apply_url": url,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": None,
                "is_scam": False,
            }
        )
    return {"items": items, "total": int(data.get("documentsCount") or len(items)), "warning": None}


async def fetch_geekjob_detail(gid: str) -> Dict[str, Any]:
    url = f"https://geekjob.ru/vacancy/{gid}"
    async with _http_client(timeout=12.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        page = resp.text

    desc_html = ""
    m = re.search(r'<div[^>]+id=["\']vacancy-description["\'][^>]*>(.*?)</div>', page, re.S)
    if m:
        desc_html = m.group(1).strip()
    return {
        "description_html": desc_html,
        "description_text": strip_html(desc_html),
    }


# ==================== 7. JOBICY (GLOBAL REMOTE JSON API) ====================

async def search_jobicy(search: str = "", limit: int = 15) -> Dict[str, Any]:
    en_q = _translate_query_to_en(search) if search.strip() else ""
    params: Dict[str, Any] = {"count": min(max(limit * 2, 15), 50)}
    if en_q:
        # Берём ключевое слово для тега Jobicy
        first_kw = next((w.lower() for w in re.findall(r"[a-zA-Z]{3,}", en_q) if w.lower() not in ("the", "and", "for")), "")
        if first_kw:
            params["tag"] = first_kw

    async with _http_client(timeout=12.0) as client:
        resp = await client.get("https://jobicy.com/api/v2/remote-jobs", params=params)
        resp.raise_for_status()
        data = resp.json()

    jobs = data.get("jobs") or []
    items: List[Dict[str, Any]] = []
    for j in jobs[:limit]:
        jid = j.get("id") or j.get("jobSlug") or j.get("url")
        vid = _stable_id(JOBICY_ID_BASE, jid)
        desc_html = j.get("jobDescription") or j.get("jobExcerpt") or ""
        desc_text = strip_html(desc_html)
        geo = (j.get("jobGeo") or "Worldwide").strip()
        restrictions = []
        if geo and not any(k in geo.lower() for k in ("anywhere", "worldwide", "global", "europe", "emea")):
            restrictions = [geo]

        smin = j.get("salaryMin")
        smax = j.get("salaryMax")
        cur = j.get("salaryCurrency") or "USD"
        sal_disp = None
        sal_usd = None
        if smin and smax:
            sal_disp = f"{int(smin):,} – {int(smax):,} {cur}/год".replace(",", " ")
            if cur == "USD":
                sal_usd = int(int(smin) // 12)
        elif smin:
            sal_disp = f"от {int(smin):,} {cur}/год".replace(",", " ")
            if cur == "USD":
                sal_usd = int(int(smin) // 12)

        ind = j.get("jobIndustry") or []
        tags = [html.unescape(str(x)) for x in (ind if isinstance(ind, list) else [ind])][:6]
        lvl = (j.get("jobLevel") or "").lower()
        grades = [lvl] if lvl in ("junior", "middle", "senior", "lead") else []

        items.append(
            {
                "id": vid,
                "slug": f"jobicy-{jid}",
                "title": html.unescape(str(j.get("jobTitle") or "Remote Vacancy")),
                "company_title": html.unescape(str(j.get("companyName") or "Jobicy Company")),
                "source": "jobicy",
                "source_secondary": "jobicy",
                "source_label": "Jobicy",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": grades,
                "tags": tags or ["Jobicy"],
                "main_stack": tags[:4],
                "salary": None,
                "salary_usd": sal_usd,
                "salary_display": sal_disp,
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": [geo],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": restrictions,
                "tldr": html.unescape(str(j.get("jobExcerpt") or desc_text[:280])),
                "description_html": desc_html,
                "description_text": desc_text,
                "hirify_url": j.get("url") or "https://jobicy.com",
                "apply_url": j.get("url") or "https://jobicy.com",
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": j.get("pubDate"),
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(jobs), "warning": None}


# ==================== 8. HIMALAYAS (GLOBAL REMOTE JSON API) ====================

async def search_himalayas(search: str = "", limit: int = 15) -> Dict[str, Any]:
    global _himalayas_cache
    now = time.time()
    if now - _himalayas_cache[0] < 600 and _himalayas_cache[1]:
        raw_jobs = _himalayas_cache[1]
    else:
        async with _http_client(timeout=14.0) as client:
            resp = await client.get("https://himalayas.app/jobs/api", params={"limit": 100})
            resp.raise_for_status()
            raw_jobs = (resp.json() or {}).get("jobs") or []
        if raw_jobs:
            _himalayas_cache = (now, raw_jobs)

    en_q = _translate_query_to_en(search) if search.strip() else ""
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    matched = []
    for j in raw_jobs:
        blob = " ".join([
            str(j.get("title") or ""),
            str(j.get("companyName") or ""),
            " ".join(j.get("categories") or []),
            str(j.get("excerpt") or ""),
        ]).lower()
        if not tokens or any(tok in blob for tok in tokens):
            matched.append(j)

    items: List[Dict[str, Any]] = []
    for j in matched[:limit]:
        jid = j.get("guid") or j.get("applicationLink") or j.get("title")
        vid = _stable_id(HIMALAYAS_ID_BASE, jid)
        desc_html = j.get("description") or ""
        desc_text = strip_html(desc_html) or str(j.get("excerpt") or "")
        locs = j.get("locationRestrictions") or []
        restrictions = [str(x) for x in locs if x and str(x).lower() not in ("worldwide", "anywhere", "global")]
        smin = j.get("minSalary")
        smax = j.get("maxSalary")
        cur = j.get("currency") or "USD"
        sal_disp = None
        sal_usd = None
        if smin and smax:
            sal_disp = f"{int(smin):,} – {int(smax):,} {cur}/год".replace(",", " ")
            if cur == "USD":
                sal_usd = int(int(smin) // 12)
        cats = [str(c).replace("-", " ") for c in (j.get("categories") or [])][:6]
        link = j.get("applicationLink") or j.get("guid") or "https://himalayas.app/jobs"

        items.append(
            {
                "id": vid,
                "slug": f"himalayas-{vid - HIMALAYAS_ID_BASE}",
                "title": j.get("title") or "Remote Vacancy",
                "company_title": j.get("companyName") or "Himalayas Company",
                "source": "himalayas",
                "source_secondary": "himalayas",
                "source_label": "Himalayas",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": [str(s).lower() for s in (j.get("seniority") or [])][:2],
                "tags": cats or ["Himalayas"],
                "main_stack": cats[:4],
                "salary": None,
                "salary_usd": sal_usd,
                "salary_display": sal_disp,
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": restrictions or ["Worldwide"],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": restrictions,
                "tldr": str(j.get("excerpt") or desc_text[:280]),
                "description_html": desc_html,
                "description_text": desc_text,
                "hirify_url": link,
                "apply_url": link,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": None,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(matched), "warning": None}


# ==================== 9. ARBEITNOW (EUROPE & REMOTE JSON API) ====================

async def search_arbeitnow(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 15,
) -> Dict[str, Any]:
    global _arbeitnow_cache
    now = time.time()
    if now - _arbeitnow_cache[0] < 600 and _arbeitnow_cache[1]:
        raw_jobs = _arbeitnow_cache[1]
    else:
        async with _http_client(timeout=14.0) as client:
            resp = await client.get("https://www.arbeitnow.com/api/job-board-api")
            resp.raise_for_status()
            raw_jobs = (resp.json() or {}).get("data") or []
        if raw_jobs:
            _arbeitnow_cache = (now, raw_jobs)

    en_q = _translate_query_to_en(search) if search.strip() else ""
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)

    matched = []
    for j in raw_jobs:
        if want_remote_only and not j.get("remote"):
            continue
        blob = " ".join([
            str(j.get("title") or ""),
            str(j.get("company_name") or ""),
            " ".join(j.get("tags") or []),
            str(j.get("description") or "")[:400],
        ]).lower()
        if not tokens or any(tok in blob for tok in tokens):
            matched.append(j)

    items: List[Dict[str, Any]] = []
    for j in matched[:limit]:
        slug = str(j.get("slug") or j.get("url") or "")
        vid = _stable_id(ARBEITNOW_ID_BASE, slug)
        desc_html = j.get("description") or ""
        desc_text = strip_html(desc_html)
        is_rem = bool(j.get("remote"))
        loc = str(j.get("location") or "Europe").strip()
        ts = j.get("created_at")
        pub_iso = datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat() if isinstance(ts, (int, float)) else None

        items.append(
            {
                "id": vid,
                "slug": f"arbeitnow-{slug[:60]}",
                "title": j.get("title") or "EU Vacancy",
                "company_title": j.get("company_name") or "Arbeitnow Company",
                "source": "arbeitnow",
                "source_secondary": "arbeitnow",
                "source_label": "Arbeitnow",
                "work_format": ["remote"] if is_rem else ["hybrid"],
                "work_type": "fulltime",
                "grades": [],
                "tags": [str(t) for t in (j.get("tags") or [])[:8]] or ["Arbeitnow"],
                "main_stack": [str(t) for t in (j.get("tags") or [])[:4]],
                "salary": None,
                "salary_usd": None,
                "salary_display": None,
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": [loc],
                "cities": [],
                "remote_type": "worldwide" if is_rem else None,
                "remote_restrictions": [] if is_rem else [loc],
                "tldr": desc_text[:280],
                "description_html": desc_html,
                "description_text": desc_text,
                "hirify_url": j.get("url") or "https://www.arbeitnow.com",
                "apply_url": j.get("url") or "https://www.arbeitnow.com",
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": pub_iso,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(matched), "warning": None}


# ==================== HH.RU ОФИЦИАЛЬНЫЙ ОТКРЫТЫЙ API (ОФИС / ГИБРИД / УДАЛЁНКА · ЛЮБОЙ ГОРОД) ====================

HH_AREA_MAP: Dict[str, str] = {
    "москва": "1",
    "moscow": "1",
    "мск": "1",
    "санкт-петербург": "2",
    "спб": "2",
    "питер": "2",
    "saint petersburg": "2",
    "екатеринбург": "3",
    "екб": "3",
    "новосибирск": "4",
    "казань": "88",
    "нижний новгород": "66",
    "краснодар": "53",
    "ростов-на-дону": "76",
    "самара": "78",
    "уфа": "99",
    "воронеж": "26",
    "челябинск": "104",
    "красноярск": "54",
    "пермь": "72",
    "омск": "68",
    "сочи": "237",
    "калининград": "41",
    "минск": "1002",
    "алматы": "160",
    "астана": "159",
    "ташкент": "2759",
    "тбилиси": "2758",
    "ереван": "2760",
    "россия": "113",
    "беларусь": "16",
    "казахстан": "40",
}


async def _resolve_hh_area(client: httpx.AsyncClient, city: str, my_location: str) -> Optional[str]:
    c = (city or "").strip().lower()
    if c:
        if c in HH_AREA_MAP:
            return HH_AREA_MAP[c]
        try:
            resp = await client.get("https://api.hh.ru/suggests/areas", params={"text": city.strip()})
            if resp.status_code == 200:
                items = (resp.json() or {}).get("items") or []
                if items and items[0].get("id"):
                    return str(items[0]["id"])
        except Exception:
            pass
    ml = (my_location or "").strip().lower()
    if ml == "russia":
        return "113"
    return None


async def search_hh_public(
    search: str = "",
    work_format: Optional[List[str]] = None,
    my_location: str = "russia",
    city: str = "",
    limit: int = 18,
) -> Dict[str, Any]:
    """
    Открытый официальный поиск hh.ru (https://api.hh.ru/vacancies — без API-ключа).
    Поддерживает любые профессии, любые города РФ/СНГ и все форматы работы: офис, гибрид, удалёнка.
    """
    params: Dict[str, Any] = {
        "per_page": min(max(int(limit), 5), 35),
        "order_by": "publication_time",
    }
    if search.strip():
        params["text"] = search.strip()

    wf_norm = {("office" if str(w).lower() in ("office", "onsite") else str(w).lower()) for w in (work_format or [])}
    if wf_norm == {"remote"}:
        params["schedule"] = "remote"
    elif wf_norm == {"office"}:
        params["schedule"] = "fullDay"

    async with httpx.AsyncClient(
        timeout=12.0,
        follow_redirects=True,
        headers={"User-Agent": "WorkHunter/2.0 (OpenSource Job Search Assistant)"},
    ) as client:
        area_id = await _resolve_hh_area(client, city, my_location)
        if area_id:
            params["area"] = area_id
        resp = await client.get("https://api.hh.ru/vacancies", params=params)
        resp.raise_for_status()
        data = resp.json()

    items: List[Dict[str, Any]] = []
    for row in (data.get("items") or [])[:limit]:
        hid = str(row.get("id") or "")
        if not hid:
            continue
        title = str(row.get("name") or "").strip()
        emp = row.get("employer") or {}
        comp = str(emp.get("name") or "Работодатель (hh.ru)").strip()
        area = row.get("area") or {}
        area_name = str(area.get("name") or "").strip()

        # Форматы работы (work_format API hh.ru + schedule fallback)
        wf: List[str] = []
        for wf_obj in (row.get("work_format") or []):
            wid = str((wf_obj or {}).get("id") or "").upper()
            if wid == "REMOTE" and "remote" not in wf:
                wf.append("remote")
            elif wid == "HYBRID" and "hybrid" not in wf:
                wf.append("hybrid")
            elif wid in ("ON_SITE", "FIELD_WORK") and "office" not in wf:
                wf.append("office")
        sched_id = str((row.get("schedule") or {}).get("id") or "").lower()
        if sched_id == "remote" and "remote" not in wf:
            wf.append("remote")
        elif not wf:
            wf.append("office")

        # Зарплата
        sal = row.get("salary") or {}
        sal_disp = None
        sal_usd = None
        if isinstance(sal, dict) and (sal.get("from") or sal.get("to")):
            cur = str(sal.get("currency") or "RUR").upper()
            sym = {"RUR": "₽", "RUB": "₽", "USD": "$", "EUR": "€", "KZT": "₸", "BYR": "BYN"}.get(cur, cur)
            sf, st = sal.get("from"), sal.get("to")
            if sf and st:
                sal_disp = f"{sf:,}–{st:,} {sym}".replace(",", " ")
            elif sf:
                sal_disp = f"от {sf:,} {sym}".replace(",", " ")
            elif st:
                sal_disp = f"до {st:,} {sym}".replace(",", " ")
            base_v = sf or st or 0
            if cur in ("RUR", "RUB"):
                sal_usd = int(base_v / 95)
            elif cur == "USD":
                sal_usd = int(base_v)
            elif cur == "EUR":
                sal_usd = int(base_v * 1.08)

        snip = row.get("snippet") or {}
        req_txt = strip_html(snip.get("requirement") or "")
        resp_txt = strip_html(snip.get("responsibility") or "")
        desc_text = "\n".join(x for x in [resp_txt, req_txt] if x)
        exp_id = str((row.get("experience") or {}).get("id") or "")
        grades: List[str] = []
        if exp_id == "noExperience":
            grades = ["trainee", "junior"]
        elif exp_id == "between1And3":
            grades = ["junior", "middle"]
        elif exp_id == "between3And6":
            grades = ["middle", "senior"]
        elif exp_id == "moreThan6":
            grades = ["senior", "lead"]

        url = str(row.get("alternate_url") or f"https://hh.ru/vacancy/{hid}")
        vid = _stable_id(HH_PUBLIC_ID_BASE, hid)
        items.append(
            {
                "id": vid,
                "slug": f"hh-{hid}",
                "title": title,
                "company_title": comp,
                "source": "hh_public",
                "source_secondary": "hh_public",
                "source_label": "hh.ru (API)",
                "work_format": wf,
                "work_type": "fulltime",
                "grades": grades,
                "tags": [x for x in [area_name, (row.get("schedule") or {}).get("name")] if x][:6],
                "main_stack": [],
                "salary": sal if sal else None,
                "salary_usd": sal_usd,
                "salary_display": sal_disp,
                "english_level": None,
                "vacancy_language": "ru",
                "regions": [area_name] if area_name else ["Россия"],
                "cities": [area_name] if area_name else [],
                "remote_type": "russia" if "remote" in wf else None,
                "remote_restrictions": [],
                "tldr": f"hh.ru · {comp}" + (f" · {area_name}" if area_name else "") + (f" · {sal_disp}" if sal_disp else ""),
                "description_html": f"<p>{html.escape(desc_text)}</p>" if desc_text else "",
                "description_text": desc_text,
                "hirify_url": url,
                "apply_url": url,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": row.get("published_at"),
                "is_scam": False,
            }
        )
    return {"items": items, "total": int(data.get("found") or len(items)), "warning": None}


async def fetch_hh_public_detail(vacancy_slug_or_url: str) -> Dict[str, Any]:
    m = re.search(r"(\d{5,})", str(vacancy_slug_or_url or ""))
    if not m:
        return {}
    hid = m.group(1)
    async with httpx.AsyncClient(
        timeout=10.0,
        headers={"User-Agent": "WorkHunter/2.0 (OpenSource Job Search Assistant)"},
    ) as client:
        resp = await client.get(f"https://api.hh.ru/vacancies/{hid}")
        resp.raise_for_status()
        d = resp.json()
    desc_html = str(d.get("description") or "")
    skills = [str(s.get("name")) for s in (d.get("key_skills") or []) if isinstance(s, dict) and s.get("name")]
    return {
        "description_html": desc_html,
        "description_text": strip_html(desc_html),
        "tags": skills[:12],
        "apply_url": d.get("alternate_url") or f"https://hh.ru/vacancy/{hid}",
    }


def _filter_items_by_format_and_city(
    items: List[Dict[str, Any]],
    work_format: Optional[List[str]],
    city: str = "",
) -> List[Dict[str, Any]]:
    """Фильтрует выдачу любой площадки по выбранному формату работы (удалёнка/гибрид/офис) и городу."""
    from backend.db import _city_matches_vacancy, _norm_wf_set

    want_wf = _norm_wf_set(work_format)
    city_q = (city or "").strip()
    if not want_wf and not city_q:
        return items

    out: List[Dict[str, Any]] = []
    for it in items:
        vwf = _norm_wf_set(it.get("work_format"))
        if want_wf and len(want_wf) < 3 and vwf and not (want_wf & vwf):
            continue
        if city_q:
            if not _city_matches_vacancy(city_q, it):
                if not ("remote" in want_wf and "remote" in vwf):
                    continue
        out.append(it)
    return out


# ==================== ЕДИНЫЙ ДИСПЕТЧЕР ПРЯМЫХ ПЛОЩАДОК ====================

async def search_extra_source(
    source_key: str,
    *,
    search: str = "",
    work_format: Optional[List[str]] = None,
    my_location: str = "Worldwide",
    city: str = "",
    limit: int = 12,
    proxy_url: Optional[str] = None,
) -> Dict[str, Any]:
    from backend.open_sources import (
        search_ats_boards,
        search_cis_boards,
        search_gamedev_boards,
        search_ru_companies,
        search_startup_boards,
        search_telegram_web_channels,
        search_weworkremotely,
        search_workingnomads,
    )

    s = (source_key or "").strip().lower()
    res: Dict[str, Any] = {"items": [], "total": 0, "warning": None}
    if s == "hh_public":
        res = await search_hh_public(search=search, work_format=work_format, my_location=my_location, city=city, limit=limit)
    elif s in ("telegram_web", "telegram"):
        res = await search_telegram_web_channels(
            search=search,
            work_format=work_format,
            limit=limit,
            expand_tokens_fn=_expand_query_tokens,
        )
    elif s == "gamedev":
        res = await search_gamedev_boards(
            search=search,
            limit=limit,
            expand_tokens_fn=_expand_query_tokens,
            translate_en_fn=_translate_query_to_en,
        )
    elif s == "cis":
        res = await search_cis_boards(
            search=search,
            work_format=work_format,
            limit=limit,
            expand_tokens_fn=_expand_query_tokens,
            translate_en_fn=_translate_query_to_en,
        )
    elif s == "startups":
        res = await search_startup_boards(
            search=search,
            limit=limit,
            translate_en_fn=_translate_query_to_en,
        )
    elif s in ("ru_companies", "ru"):
        res = await search_ru_companies(
            search=search,
            work_format=work_format,
            limit=limit,
            expand_tokens_fn=_expand_query_tokens,
        )
    elif s == "ats":
        res = await search_ats_boards(
            search=search,
            work_format=work_format,
            limit=limit,
            translate_en_fn=_translate_query_to_en,
        )
    elif s == "workingnomads":
        res = await search_workingnomads(search=search, limit=limit, translate_en_fn=_translate_query_to_en)
    elif s == "wwr":
        res = await search_weworkremotely(search=search, limit=limit, translate_en_fn=_translate_query_to_en)
    elif s == "linkedin":
        res = await search_linkedin(search=search, work_format=work_format, my_location=my_location, city=city, limit=limit, proxy_url=proxy_url)
    elif s == "getmatch":
        res = await search_getmatch(search=search, work_format=work_format, limit=limit)
    elif s == "habr":
        res = await search_habr(search=search, work_format=work_format, limit=limit)
    elif s == "geekjob":
        res = await search_geekjob(search=search, work_format=work_format, limit=limit)
    elif s == "jobicy":
        res = await search_jobicy(search=search, limit=limit)
    elif s == "himalayas":
        res = await search_himalayas(search=search, limit=limit)
    elif s == "remotive":
        res = await search_remotive(search=search, limit=limit)
    elif s == "remoteok":
        res = await search_remoteok(search=search, limit=limit)
    elif s == "arbeitnow":
        res = await search_arbeitnow(search=search, work_format=work_format, limit=limit)

    if res.get("items"):
        filtered = _filter_items_by_format_and_city(res["items"], work_format, city=city)
        res["items"] = filtered
    return res


# ==================== ФИЛЬТРАЦИЯ ПО ГРЕЙДУ (JUNIOR / TRAINEE / MIDDLE / ALL) ====================

GRADE_FILTER_MAP = {
    "all": [],
    "junior_all": ["trainee", "junior"],
    "trainee": ["trainee"],
    "junior": ["junior"],
    "middle": ["middle"],
    "senior": ["senior", "lead"],
}

_SENIOR_TITLE_RX = re.compile(
    r"(?<![a-zа-яё])(senior|sr\.?|lead|principal|staff|head|director|chief|cto|cpo|vp|тимлид|ведущ\w*|главн\w*|старш\w*|руководител\w*|директор)(?![a-zа-яё])",
    re.I,
)
_JUNIOR_RX = re.compile(
    r"(?<![a-zа-яё])(junior|jun|jr\.?|младш\w*|начинающ\w*|entry[- ]?level|associate|assistant|ассистент|помощник|без\s+опыта|от\s*1\s*года|1\+\s*year|0-2\s*year)(?![a-zа-яё])",
    re.I,
)
_TRAINEE_RX = re.compile(
    r"(?<![a-zа-яё])(trainee|intern|internship|стаж[её]р\w*|стажировк\w*|практик\w*|без\s+опыта)(?![a-zа-яё])",
    re.I,
)
_MIDDLE_RX = re.compile(
    r"(?<![a-zа-яё])(middle|mid[- ]?level|мидл|от\s*[23]\s*лет|2-4\s*year|3\+\s*year)(?![a-zа-яё])",
    re.I,
)


def grade_to_hirify_list(grade_filter: str) -> List[str]:
    return list(GRADE_FILTER_MAP.get((grade_filter or "all").lower().strip(), []))


def grade_query_hint(search: str, grade_filter: str) -> str:
    """Уточняет поисковый запрос для прямых площадок при отдельном поиске Junior / Стажёр."""
    gf = (grade_filter or "all").lower().strip()
    q = (search or "").strip()
    if not q or gf in ("all", "middle", "senior"):
        return q
    ql = q.lower()
    if gf == "trainee":
        if not any(w in ql for w in ("intern", "trainee", "стаж")):
            return f"Стажёр {q}" if re.search(r"[а-яё]", q, re.I) else f"Intern {q}"
    elif gf in ("junior", "junior_all"):
        if not any(w in ql for w in ("junior", "младш", "стаж", "intern")):
            return f"Junior {q}"
    return q


def matches_grade_filter(vacancy: Dict[str, Any], grade_filter: str) -> bool:
    """
    Проверяет соответствие вакансии выбранному грейду:
    - all: пропускает все подходящие
    - junior_all / junior / trainee: строго отсекает Senior/Lead/Head/Director и пропускает Junior/Стажёр/Entry-level
    - middle: отсекает чисто стажёрские и C-level/Director позиции
    """
    gf = (grade_filter or "all").lower().strip()
    if not gf or gf == "all":
        return True

    # Поддерживаем также CSV-списки вроде "trainee,junior" из ленты фильтров
    if "," in gf:
        parts = [p.strip() for p in gf.split(",") if p.strip()]
        return any(matches_grade_filter(vacancy, p) for p in parts)

    title = str(vacancy.get("title") or "")
    desc = str(vacancy.get("description_text") or vacancy.get("tldr") or "")[:900]
    grades_l = {str(g).lower().strip() for g in (vacancy.get("grades") or []) if g}

    has_senior_title = bool(_SENIOR_TITLE_RX.search(title))
    has_junior = ("junior" in grades_l) or bool(_JUNIOR_RX.search(title)) or bool(_JUNIOR_RX.search(desc))
    has_trainee = ("trainee" in grades_l or "intern" in grades_l) or bool(_TRAINEE_RX.search(title)) or bool(_TRAINEE_RX.search(desc))
    has_middle = ("middle" in grades_l) or bool(_MIDDLE_RX.search(title)) or bool(_MIDDLE_RX.search(desc))

    if gf == "trainee":
        if has_senior_title or ("senior" in grades_l and not has_trainee):
            return False
        return has_trainee

    if gf == "junior":
        if has_senior_title or ({"senior", "lead"} & grades_l and "junior" not in grades_l):
            return False
        return has_junior

    if gf == "junior_all":
        if has_senior_title or ({"senior", "lead"} & grades_l and not ({"junior", "trainee"} & grades_l)):
            return False
        # Пропускаем явные Junior/Стажёр, либо entry-level без Senior/Middle-маркеров
        return has_junior or has_trainee

    if gf == "middle":
        if re.search(r"(?<![a-zа-яё])(director|chief|cto|cpo|vp|head\s+of)(?![a-zа-яё])", title, re.I):
            return False
        if grades_l and not ({"middle", "junior"} & grades_l) and ({"senior", "lead", "trainee"} & grades_l):
            return False
        return has_middle or (not has_senior_title and not has_trainee)

    if gf == "senior":
        return has_senior_title or bool({"senior", "lead"} & grades_l)

    return True
