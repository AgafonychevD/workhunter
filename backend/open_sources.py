"""
Собственная открытая база источников вакансий WorkHunter (100% бесплатно, без hirify.me и скрытых работодателей):
1. Публичные Telegram-каналы напрямую через веб-превью https://t.me/s/<channel>
   — работает БЕЗ api_id / api_hash / my.telegram.org и БЕЗ авторизации!
   — извлекает реальное описание, @username рекрутеров, email и прямые ссылки на посты/сайты.
2. Прямые JSON API карьерных порталов крупных РФ тех-компаний:
   — Яндекс Карьера (yandex.ru/jobs/api/publications)
   — Ozon / Ozon Tech (job-api.ozon.ru/v2/vacancy)
   — Сбер / СберТех / Мегамаркет (rabota.sber.ru public API)
3. Прямые открытые ATS-борды компаний (полные названия работодателей + прямые ссылки на отклик):
   — Greenhouse (boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true)
   — Ashby (api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true)
   — Lever (api.lever.co/v0/postings/{slug}?mode=json)
   — SmartRecruiters (api.smartrecruiters.com/v1/companies/{slug}/postings)
4. Прямые международные удалённые площадки (JSON / RSS):
   — WorkingNomads (workingnomads.com/api/exposed_jobs/)
   — WeWorkRemotely RSS (Product, Sales/Marketing, Management/Finance)
   — Произвольные RSS-ленты, добавленные пользователем.
5. Фоновый индексатор `open_source_sync_worker` для наполнения собственной локальной SQLite-базы.
"""

import asyncio
import hashlib
import html
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urlparse

import httpx
from lxml import etree as lxml_etree
from lxml import html as lxml_html

from backend import db
from backend.ai_engine import generate_cover_letter, heuristic_evaluate
from backend.hr_mailer import _extract_emails_from_text, _extract_telegrams

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"

# Непересекающиеся диапазоны числовых ID
REMOCATE_ID_BASE = 1_100_000_000
VSETI_ID_BASE = 1_150_000_000
BUDU_ID_BASE = 1_200_000_000
JOBSGE_ID_BASE = 1_250_000_000
RABOTABY_ID_BASE = 1_300_000_000
STARTUPJOBS_ID_BASE = 1_400_000_000
HN_ID_BASE = 1_450_000_000
RWFA_ID_BASE = 1_500_000_000
RFJ_ID_BASE = 1_550_000_000
WEB3_ID_BASE = 1_600_000_000
CRYPTOJOBS_ID_BASE = 1_650_000_000
JOBSPRESSO_ID_BASE = 1_700_000_000
YANDEX_ID_BASE = 2_100_000_000
OZON_ID_BASE = 2_200_000_000
SBER_ID_BASE = 2_300_000_000
INGAMEJOB_ID_BASE = 2_400_000_000
REMOTEGAMEJOBS_ID_BASE = 2_500_000_000
GAMEJOBS_ID_BASE = 2_600_000_000
DEVBY_ID_BASE = 2_700_000_000
DJINNI_ID_BASE = 2_800_000_000
WORKINGNOMADS_ID_BASE = 3_100_000_000
WWR_ID_BASE = 3_200_000_000
GREENHOUSE_ID_BASE = 4_100_000_000
ASHBY_ID_BASE = 4_400_000_000
LEVER_ID_BASE = 4_700_000_000
SMARTRECRUITERS_ID_BASE = 5_100_000_000
WORKABLE_ID_BASE = 5_300_000_000
RSS_ID_BASE = 5_500_000_000
RECRUITEE_ID_BASE = 5_750_000_000
TG_WEB_ID_BASE = 6_000_000_000

# Кэш лент (10 минут) для мгновенного поиска без лишней нагрузки на внешние серверы
_tg_channel_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_yandex_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_ozon_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_sber_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_ingamejob_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_remotegamejobs_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_gamejobs_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_devby_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_djinni_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_remocate_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_vseti_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_budu_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_jobsge_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_rabotaby_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_startupjobs_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_hn_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_rwfa_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_rfj_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_web3_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_cryptojobs_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_jobspresso_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_workingnomads_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_wwr_cache: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_ats_board_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}

# Игнорируемые системные/сервисные Telegram-хэндлы при поиске контакта рекрутера
_TG_SKIP_HANDLES = {
    "share", "addstickers", "joinchat", "iv", "s", "proxy", "socks", "setlanguage",
    "botfather", "telegram", "durov", "username", "channel", "your_username",
    "context", "keyframes", "media", "import", "charset", "font", "supports",
}


# ==================== ПРЕДЗАПОЛНЕННЫЙ КАТАЛОГ 100+ ПРОВЕРЕННЫХ ОТКРЫТЫХ ИСТОЧНИКОВ ====================

DEFAULT_OPEN_SOURCES: List[Dict[str, Any]] = [
    # --- 1. Прямые площадки РФ / СНГ / GameDev (офис, гибрид, удалёнка) ---
    {"kind": "ru_board", "identifier": "hh_public", "name": "hh.ru (Открытый API · офис, гибрид, удалёнка, любые города и профессии)", "category": "ru_board", "region": "ru", "url": "https://hh.ru", "priority": 1},
    {"kind": "ru_board", "identifier": "getmatch", "name": "GetMatch (690+ IT/Product/Marketing вакансий)", "category": "ru_board", "region": "ru", "url": "https://getmatch.ru", "priority": 2},
    {"kind": "ru_board", "identifier": "habr", "name": "Хабр Карьера (прямой RSS + детали · офис / гибрид / удалёнка)", "category": "ru_board", "region": "ru", "url": "https://career.habr.com", "priority": 3},
    {"kind": "ru_board", "identifier": "geekjob", "name": "GeekJob (прямой JSON API · офис / гибрид / удалёнка)", "category": "ru_board", "region": "ru", "url": "https://geekjob.ru", "priority": 4},
    {"kind": "gamedev_board", "identifier": "ingamejob", "name": "InGameJob (удалённый GameDev · РФ / СНГ / Мир)", "category": "gamedev", "region": "cis", "url": "https://ingamejob.com/ru/jobs?remote=1", "priority": 4},
    {"kind": "gamedev_board", "identifier": "remotegamejobs", "name": "RemoteGameJobs (удалённый GameDev · Global / СНГ)", "category": "gamedev", "region": "global", "url": "https://remotegamejobs.com", "priority": 5},
    {"kind": "gamedev_board", "identifier": "gamejobs", "name": "GameJobs.co (100+ удалённых GameDev вакансий)", "category": "gamedev", "region": "global", "url": "https://gamejobs.co/?w=remote", "priority": 6},
    {"kind": "cis_board", "identifier": "devby", "name": "Dev.by Jobs (Беларусь / СНГ / Удалёнка · USD вилки)", "category": "cis_remote", "region": "cis", "url": "https://jobs.devby.io", "priority": 5},
    {"kind": "cis_board", "identifier": "djinni", "name": "Djinni.co RSS (СНГ / Восточная Европа / Worldwide Remote)", "category": "cis_remote", "region": "cis", "url": "https://djinni.co/jobs/", "priority": 6},
    {"kind": "cis_board", "identifier": "remocate_app", "name": "Remocate.app (Удалёнка и стартапы для СНГ / Мир)", "category": "cis_remote", "region": "cis", "url": "https://remocate.app", "priority": 5},
    {"kind": "cis_board", "identifier": "vseti_app", "name": "ВСЕТИ / Vseti.app (IT и Digital стартапы РФ / СНГ)", "category": "cis_remote", "region": "cis", "url": "https://vseti.app", "priority": 5},
    {"kind": "cis_board", "identifier": "budu_jobs", "name": "Budu.jobs (IT, Product, Marketing, Стартапы РФ / СНГ)", "category": "cis_remote", "region": "cis", "url": "https://budu.jobs/vacancies", "priority": 6},
    {"kind": "cis_board", "identifier": "rabota_by", "name": "Rabota.by Remote (Беларусь / СНГ удалёнка · живой поиск)", "category": "cis_remote", "region": "cis", "url": "https://rabota.by/search/vacancy?schedule=remote", "priority": 6},
    {"kind": "cis_board", "identifier": "jobs_ge", "name": "Jobs.ge IT (Грузия / СНГ / Тбилиси & Remote)", "category": "cis_remote", "region": "cis", "url": "https://jobs.ge/en/?cid=6", "priority": 7},

    # --- 1.5. Прямые площадки удалённых стартапов (7 проверенных RSS/JSON-потоков!) ---
    {"kind": "startup_board", "identifier": "startup_jobs", "name": "Startup.jobs Remote (удалённые стартапы RSS)", "category": "startups", "region": "global", "url": "https://startup.jobs/?w=remote", "priority": 5},
    {"kind": "startup_board", "identifier": "hn_whoishiring", "name": "Hacker News · Who is Hiring? (YC/стартапы напрямую от фаундеров)", "category": "startups", "region": "global", "url": "https://news.ycombinator.com/submitted?id=whoishiring", "priority": 5},
    {"kind": "startup_board", "identifier": "realworkfromanywhere", "name": "RealWorkFromAnywhere (138+ строго Worldwide Remote стартапов)", "category": "startups", "region": "global", "url": "https://www.realworkfromanywhere.com", "priority": 5},
    {"kind": "startup_board", "identifier": "remotefirstjobs", "name": "RemoteFirstJobs (100+ Remote-First IT стартапов)", "category": "startups", "region": "global", "url": "https://remotefirstjobs.com", "priority": 6},
    {"kind": "startup_board", "identifier": "hashtagweb3", "name": "HashtagWeb3 (1600+ Web3/TON/Crypto Remote стартапов без гео-банов)", "category": "startups", "region": "global", "url": "https://hashtagweb3.com", "priority": 6},
    {"kind": "startup_board", "identifier": "cryptocurrencyjobs", "name": "CryptocurrencyJobs (Crypto/Web3 стартапы Remote RSS)", "category": "startups", "region": "global", "url": "https://cryptocurrencyjobs.co", "priority": 7},
    {"kind": "startup_board", "identifier": "jobspresso", "name": "Jobspresso (курируемые удалённые стартапы: PM, Marketing, Ops)", "category": "startups", "region": "global", "url": "https://jobspresso.co", "priority": 7},

    # --- 2. Прямые карьерные API крупнейших компаний РФ (3) ---
    {"kind": "ru_company", "identifier": "yandex", "name": "Яндекс Карьера (yandex.ru/jobs JSON API)", "category": "ru_bigtech", "region": "ru", "url": "https://yandex.ru/jobs/vacancies", "priority": 4},
    {"kind": "ru_company", "identifier": "ozon", "name": "Ozon & Ozon Tech (job-api.ozon.ru JSON API)", "category": "ru_bigtech", "region": "ru", "url": "https://job.ozon.ru", "priority": 5},
    {"kind": "ru_company", "identifier": "sber", "name": "Сбер / СберТех / Мегамаркет (rabota.sber.ru API)", "category": "ru_bigtech", "region": "ru", "url": "https://rabota.sber.ru", "priority": 6},

    # --- 3. Проверенные открытые Telegram-каналы через t.me/s/ (38 каналов — без API-ключа!) ---
    # Product / Project Management
    {"kind": "telegram_web", "identifier": "forproducts", "name": "@forproducts · Job for Products & Projects (71K)", "category": "product_pm", "region": "ru", "url": "https://t.me/forproducts", "priority": 10},
    {"kind": "telegram_web", "identifier": "product_jobs", "name": "@product_jobs · Вакансии для продактов и проджектов (37K)", "category": "product_pm", "region": "ru", "url": "https://t.me/product_jobs", "priority": 10},
    {"kind": "telegram_web", "identifier": "hireproproduct", "name": "@hireproproduct · Hire ProProduct (25K)", "category": "product_pm", "region": "ru", "url": "https://t.me/hireproproduct", "priority": 10},
    {"kind": "telegram_web", "identifier": "product_and_project", "name": "@product_and_project · Проекты и продукты в IT (16K)", "category": "product_pm", "region": "ru", "url": "https://t.me/product_and_project", "priority": 10},
    {"kind": "telegram_web", "identifier": "jobs_pm", "name": "@jobs_pm · PM Jobs (Project & Product)", "category": "product_pm", "region": "ru", "url": "https://t.me/jobs_pm", "priority": 11},
    {"kind": "telegram_web", "identifier": "project_vacancies", "name": "@project_vacancies · Проджект / Маркетолог вакансии", "category": "product_pm", "region": "ru", "url": "https://t.me/project_vacancies", "priority": 12},

    # Analytics / Data / BI / AI
    {"kind": "telegram_web", "identifier": "foranalysts", "name": "@foranalysts · Job for Analysts & DS (38K)", "category": "analytics", "region": "ru", "url": "https://t.me/foranalysts", "priority": 10},
    {"kind": "telegram_web", "identifier": "datasciencejobs", "name": "@datasciencejobs · Data Science & Analytics Jobs (23K)", "category": "analytics", "region": "ru", "url": "https://t.me/datasciencejobs", "priority": 11},
    {"kind": "telegram_web", "identifier": "datajob", "name": "@datajob · Data Jobs (аналитика и DS, 15K)", "category": "analytics", "region": "ru", "url": "https://t.me/datajob", "priority": 10},
    {"kind": "telegram_web", "identifier": "data_hr", "name": "@data_hr · Data Analytics Jobs (11K)", "category": "analytics", "region": "ru", "url": "https://t.me/data_hr", "priority": 11},
    {"kind": "telegram_web", "identifier": "analytics_jobs", "name": "@analytics_jobs · BA & SA & Product Analytics Jobs", "category": "analytics", "region": "ru", "url": "https://t.me/analytics_jobs", "priority": 12},
    {"kind": "telegram_web", "identifier": "job_for_analysts", "name": "@job_for_analysts · Вакансии для аналитиков", "category": "analytics", "region": "ru", "url": "https://t.me/job_for_analysts", "priority": 12},
    {"kind": "telegram_web", "identifier": "analytics_vacancies", "name": "@analytics_vacancies · Аналитика Вакансии", "category": "analytics", "region": "ru", "url": "https://t.me/analytics_vacancies", "priority": 12},
    {"kind": "telegram_web", "identifier": "llm_jobs", "name": "@llm_jobs · LLM & AI Jobs", "category": "analytics", "region": "ru", "url": "https://t.me/llm_jobs", "priority": 12},

    # Marketing / Digital / Growth / E-commerce
    {"kind": "telegram_web", "identifier": "dnative_job", "name": "@dnative_job · Вакансии SMM & Digital (107K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/dnative_job", "priority": 11},
    {"kind": "telegram_web", "identifier": "marketing_jobs", "name": "@marketing_jobs · Вакансии для маркетологов (63K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/marketing_jobs", "priority": 10},
    {"kind": "telegram_web", "identifier": "digital_jobster", "name": "@digital_jobster · Джобстер Digital & Маркетинг (50K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/digital_jobster", "priority": 10},
    {"kind": "telegram_web", "identifier": "digital_rabota", "name": "@digital_rabota · Я работаю в digital (34K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/digital_rabota", "priority": 11},
    {"kind": "telegram_web", "identifier": "digital_hr", "name": "@digital_hr · DigitalHR (32K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/digital_hr", "priority": 10},
    {"kind": "telegram_web", "identifier": "rabota_go", "name": "@rabota_go · Маркетинг, Медиа, Продажи (23K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/rabota_go", "priority": 11},
    {"kind": "telegram_web", "identifier": "partnerkin_job", "name": "@partnerkin_job · Трафик, SEO, Affiliate (12K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/partnerkin_job", "priority": 13},
    {"kind": "telegram_web", "identifier": "traffic_jobs", "name": "@traffic_jobs · Таргет и трафик вакансии (10K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/traffic_jobs", "priority": 13},
    {"kind": "telegram_web", "identifier": "seo_jobs", "name": "@seo_jobs · SEO Vacancies & Jobs", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/seo_jobs", "priority": 12},
    {"kind": "telegram_web", "identifier": "marketing_vacancies", "name": "@marketing_vacancies · Маркетинг вакансии без воды", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/marketing_vacancies", "priority": 12},
    {"kind": "telegram_web", "identifier": "wb_jobs", "name": "@wb_jobs · Wildberries / Маркетплейсы вакансии", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/wb_jobs", "priority": 12},

    # General IT / Remote / Junior / GameDev / BigTech
    {"kind": "telegram_web", "identifier": "theyseeku", "name": "@theyseeku · Finder.work Удалёнка (273K)", "category": "it_general", "region": "ru", "url": "https://t.me/theyseeku", "priority": 10},
    {"kind": "telegram_web", "identifier": "careerspace", "name": "@careerspace · Careerspace IT & Digital (165K)", "category": "it_general", "region": "ru", "url": "https://t.me/careerspace", "priority": 10},
    {"kind": "telegram_web", "identifier": "normrabota", "name": "@normrabota · Норм работа (144K)", "category": "it_general", "region": "ru", "url": "https://t.me/normrabota", "priority": 10},
    {"kind": "telegram_web", "identifier": "remocate", "name": "@remocate · Remocate Удалёнка и релокация (142K)", "category": "it_general", "region": "global", "url": "https://t.me/remocate", "priority": 10},
    {"kind": "telegram_web", "identifier": "budujobs", "name": "@budujobs · БУДУ IT & Digital (134K)", "category": "it_general", "region": "ru", "url": "https://t.me/budujobs", "priority": 11},
    {"kind": "telegram_web", "identifier": "young_and_yandex", "name": "@young_and_yandex · Young&&Yandex Стажировки и Junior (112K)", "category": "it_general", "region": "ru", "url": "https://t.me/young_and_yandex", "priority": 11},
    {"kind": "telegram_web", "identifier": "noexperience", "name": "@noexperience · Удалёнка Junior / старт (55K)", "category": "it_general", "region": "ru", "url": "https://t.me/noexperience", "priority": 11},
    {"kind": "telegram_web", "identifier": "geekjobs", "name": "@geekjobs · Job in IT & Digital (52K)", "category": "it_general", "region": "ru", "url": "https://t.me/geekjobs", "priority": 10},
    {"kind": "telegram_web", "identifier": "gamedevjob", "name": "@gamedevjob · Работа в геймдеве (46K)", "category": "it_general", "region": "ru", "url": "https://t.me/gamedevjob", "priority": 11},
    {"kind": "telegram_web", "identifier": "relocats", "name": "@relocats · IT Relocation & Remote (34K)", "category": "it_general", "region": "global", "url": "https://t.me/relocats", "priority": 12},
    {"kind": "telegram_web", "identifier": "habr_career", "name": "@habr_career · Хабр Карьера канал (34K)", "category": "it_general", "region": "ru", "url": "https://t.me/habr_career", "priority": 11},
    {"kind": "telegram_web", "identifier": "ingamejob", "name": "@ingamejob · InGameJob GameDev & Analytics (14K)", "category": "gamedev", "region": "cis", "url": "https://t.me/ingamejob", "priority": 9},
    {"kind": "telegram_web", "identifier": "remote_jobs_ru", "name": "@remote_jobs_ru · Remote вакансии", "category": "it_general", "region": "global", "url": "https://t.me/remote_jobs_ru", "priority": 12},
    # СНГ (Казахстан, Беларусь, Релокация/Удалёнка) и профильный GameDev в Telegram (9 новых проверенных каналов!)
    {"kind": "telegram_web", "identifier": "it_vakansii_jobs", "name": "@it_vakansii_jobs · СЕТИ — IT & Digital вакансии (103K)", "category": "cis_remote", "region": "cis", "url": "https://t.me/it_vakansii_jobs", "priority": 9},
    {"kind": "telegram_web", "identifier": "jobforjunior", "name": "@jobforjunior · Job for Junior IT (86K)", "category": "cis_remote", "region": "cis", "url": "https://t.me/jobforjunior", "priority": 10},
    {"kind": "telegram_web", "identifier": "young_june", "name": "@young_june · Young & Junior IT вакансии (80K)", "category": "cis_remote", "region": "cis", "url": "https://t.me/young_june", "priority": 10},
    {"kind": "telegram_web", "identifier": "relocateme", "name": "@relocateme · Relocate.Me Jobs & Remote (35K)", "category": "cis_remote", "region": "cis", "url": "https://t.me/relocateme", "priority": 10},
    {"kind": "telegram_web", "identifier": "it_jobs_kz", "name": "@it_jobs_kz · IT Jobs Казахстан / DSML.KZ (10K)", "category": "cis_remote", "region": "cis", "url": "https://t.me/it_jobs_kz", "priority": 9},
    {"kind": "telegram_web", "identifier": "job_gamedev", "name": "@job_gamedev · Работа в Геймдеве (3.6K)", "category": "gamedev", "region": "cis", "url": "https://t.me/job_gamedev", "priority": 9},
    {"kind": "telegram_web", "identifier": "game_dev_jobs", "name": "@game_dev_jobs · Game Dev Jobs", "category": "gamedev", "region": "cis", "url": "https://t.me/game_dev_jobs", "priority": 9},
    {"kind": "telegram_web", "identifier": "gamedev_remote", "name": "@gamedev_remote · Геймдев вакансии удалённо", "category": "gamedev", "region": "cis", "url": "https://t.me/gamedev_remote", "priority": 9},
    {"kind": "telegram_web", "identifier": "gamedev_vacancy", "name": "@gamedev_vacancy · Работа в геймдеве [Gamedev Job]", "category": "gamedev", "region": "cis", "url": "https://t.me/gamedev_vacancy", "priority": 9},
    # Новые проверенные СНГ, Стартапы, Кипр, Маркетплейсы, Web3/TON и Junior каналы (17 живых каналов!)
    {"kind": "telegram_web", "identifier": "morejobs", "name": "@morejobs · Больше джобсов (84K · Digital, стартапы, PM, маркетинг)", "category": "startups", "region": "cis", "url": "https://t.me/morejobs", "priority": 8},
    {"kind": "telegram_web", "identifier": "remoteit", "name": "@remoteit · Remote IT Inflow (52K · СНГ / Удалёнка)", "category": "cis_remote", "region": "cis", "url": "https://t.me/remoteit", "priority": 8},
    {"kind": "telegram_web", "identifier": "startup_job_russia", "name": "@startup_job_russia · Работа и вакансии в стартапах РФ / СНГ", "category": "startups", "region": "cis", "url": "https://t.me/startup_job_russia", "priority": 8},
    {"kind": "telegram_web", "identifier": "cyithr", "name": "@cyithr · CY IT HR Vacancy (22K · Кипр СНГ-хаб / GameDev / IT)", "category": "cis_remote", "region": "cis", "url": "https://t.me/cyithr", "priority": 8},
    {"kind": "telegram_web", "identifier": "juno_jobs", "name": "@juno_jobs · Junojobs Стажировки и Junior в IT (32K)", "category": "cis_remote", "region": "cis", "url": "https://t.me/juno_jobs", "priority": 9},
    {"kind": "telegram_web", "identifier": "myresume_ru", "name": "@myresume_ru · Вакансии и стажировки MyResume (20K)", "category": "it_general", "region": "ru", "url": "https://t.me/myresume_ru", "priority": 10},
    {"kind": "telegram_web", "identifier": "seohr", "name": "@seohr · SEO HR · Digital & Удалёнка (25K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/seohr", "priority": 10},
    {"kind": "telegram_web", "identifier": "MPmanagers", "name": "@MPmanagers · Менеджеры маркетплейсов WB / Ozon (23K)", "category": "marketing_ecom", "region": "ru", "url": "https://t.me/MPmanagers", "priority": 9},
    {"kind": "telegram_web", "identifier": "productvacancy", "name": "@productvacancy · Продуктовая лавка с вакансиями (PM / Product)", "category": "product_pm", "region": "cis", "url": "https://t.me/productvacancy", "priority": 9},
    {"kind": "telegram_web", "identifier": "cryptoheadhunter", "name": "@cryptoheadhunter · Крипто HeadHunter · Web3/TON стартапы (21K)", "category": "startups", "region": "cis", "url": "https://t.me/cryptoheadhunter", "priority": 9},
    {"kind": "telegram_web", "identifier": "job_web3", "name": "@job_web3 · Web 3.0 Job · Крипто стартапы Remote (11K)", "category": "startups", "region": "cis", "url": "https://t.me/job_web3", "priority": 9},
    {"kind": "telegram_web", "identifier": "holder_job_devs", "name": "@holder_job_devs · Builders x Devs (Web3/TON стартапы)", "category": "startups", "region": "cis", "url": "https://t.me/holder_job_devs", "priority": 10},
    {"kind": "telegram_web", "identifier": "gamedevjobs", "name": "@gamedevjobs · Gamedev Jobs Inflow (22K · СНГ/Мир)", "category": "gamedev", "region": "cis", "url": "https://t.me/gamedevjobs", "priority": 9},
    {"kind": "telegram_web", "identifier": "young_gamedev", "name": "@young_gamedev · GameDev Junior/Middle вакансии (19K)", "category": "gamedev", "region": "cis", "url": "https://t.me/young_gamedev", "priority": 9},
    {"kind": "telegram_web", "identifier": "works_gamedev", "name": "@works_gamedev · Работа Вакансии GameDev (5.4K)", "category": "gamedev", "region": "cis", "url": "https://t.me/works_gamedev", "priority": 10},
    {"kind": "telegram_web", "identifier": "ingamejob_marketing", "name": "@ingamejob_marketing · InGameJob Marketing, UA & PR", "category": "gamedev", "region": "cis", "url": "https://t.me/ingamejob_marketing", "priority": 9},
    {"kind": "telegram_web", "identifier": "it_jobs_uz", "name": "@it_jobs_uz · IT Jobs Узбекистан / Центральная Азия / СНГ", "category": "cis_remote", "region": "cis", "url": "https://t.me/it_jobs_uz", "priority": 10},

    # --- 4. Прямые глобальные удалённые площадки (8) ---
    {"kind": "global_board", "identifier": "linkedin", "name": "LinkedIn Public Jobs (через VPN/прокси)", "category": "global_remote", "region": "global", "url": "https://www.linkedin.com/jobs", "priority": 15},
    {"kind": "global_board", "identifier": "workingnomads", "name": "WorkingNomads (открытый JSON API)", "category": "global_remote", "region": "global", "url": "https://www.workingnomads.com", "priority": 16},
    {"kind": "global_board", "identifier": "wwr", "name": "WeWorkRemotely (Product, Marketing, Management RSS)", "category": "global_remote", "region": "global", "url": "https://weworkremotely.com", "priority": 16},
    {"kind": "global_board", "identifier": "jobicy", "name": "Jobicy (открытый JSON API)", "category": "global_remote", "region": "global", "url": "https://jobicy.com", "priority": 17},
    {"kind": "global_board", "identifier": "himalayas", "name": "Himalayas (открытый JSON API)", "category": "global_remote", "region": "global", "url": "https://himalayas.app", "priority": 17},
    {"kind": "global_board", "identifier": "remotive", "name": "Remotive (открытый JSON API)", "category": "global_remote", "region": "global", "url": "https://remotive.com", "priority": 17},
    {"kind": "global_board", "identifier": "remoteok", "name": "RemoteOK (открытый JSON API)", "category": "global_remote", "region": "global", "url": "https://remoteok.com", "priority": 18},
    {"kind": "global_board", "identifier": "arbeitnow", "name": "Arbeitnow (Европа и удалёнка JSON API)", "category": "global_remote", "region": "global", "url": "https://www.arbeitnow.com", "priority": 18},

    # --- 5. Прямые ATS-борды компаний (47 проверенных компаний: Greenhouse, Ashby, Lever, SmartRecruiters) ---
    # Greenhouse (26)
    {"kind": "ats_greenhouse", "identifier": "gitlab", "name": "GitLab (Greenhouse · Remote-First)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/gitlab", "priority": 20},
    {"kind": "ats_greenhouse", "identifier": "canonical", "name": "Canonical / Ubuntu (Greenhouse · Worldwide Remote)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/canonical", "priority": 20},
    {"kind": "ats_greenhouse", "identifier": "cloudflare", "name": "Cloudflare (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/cloudflare", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "figma", "name": "Figma (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/figma", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "databricks", "name": "Databricks (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/databricks", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "stripe", "name": "Stripe (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/stripe", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "mongodb", "name": "MongoDB (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/mongodb", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "okx", "name": "OKX (Greenhouse · Global Remote)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/okx", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "bybit", "name": "Bybit (Greenhouse · Global Remote)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/bybit", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "binance", "name": "Binance (Greenhouse · Global Remote)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/binance", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "coinbase", "name": "Coinbase (Greenhouse · Remote)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/coinbase", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "wolt", "name": "Wolt (Greenhouse · EU/Remote)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/wolt", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "jetbrains", "name": "JetBrains (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/jetbrains", "priority": 20},
    {"kind": "ats_greenhouse", "identifier": "wrike", "name": "Wrike (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/wrike", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "pandadoc", "name": "PandaDoc (Greenhouse · Remote)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/pandadoc", "priority": 20},
    {"kind": "ats_greenhouse", "identifier": "intercom", "name": "Intercom (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/intercom", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "asana", "name": "Asana (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/asana", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "dropbox", "name": "Dropbox (Greenhouse · Virtual First)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/dropbox", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "duolingo", "name": "Duolingo (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/duolingo", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "epicgames", "name": "Epic Games (Greenhouse · GameDev)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/epicgames", "priority": 21},
    {"kind": "ats_greenhouse", "identifier": "twitch", "name": "Twitch (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/twitch", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "discord", "name": "Discord (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/discord", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "reddit", "name": "Reddit (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/reddit", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "airbnb", "name": "Airbnb (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/airbnb", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "airtable", "name": "Airtable (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/airtable", "priority": 22},
    {"kind": "ats_greenhouse", "identifier": "wise", "name": "Wise (Greenhouse)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/wise", "priority": 21},

    # Ashby (14)
    {"kind": "ats_ashby", "identifier": "miro", "name": "Miro (Ashby)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/miro", "priority": 20},
    {"kind": "ats_ashby", "identifier": "notion", "name": "Notion (Ashby)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/notion", "priority": 21},
    {"kind": "ats_ashby", "identifier": "supabase", "name": "Supabase (Ashby · Worldwide Remote)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/supabase", "priority": 20},
    {"kind": "ats_ashby", "identifier": "posthog", "name": "PostHog (Ashby · Worldwide Remote)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/posthog", "priority": 20},
    {"kind": "ats_ashby", "identifier": "linear", "name": "Linear (Ashby · Remote)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/linear", "priority": 21},
    {"kind": "ats_ashby", "identifier": "webflow", "name": "Webflow (Ashby · Remote)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/webflow", "priority": 21},
    {"kind": "ats_ashby", "identifier": "elevenlabs", "name": "ElevenLabs (Ashby · Remote AI)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/elevenlabs", "priority": 20},
    {"kind": "ats_ashby", "identifier": "perplexity", "name": "Perplexity AI (Ashby)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/perplexity", "priority": 22},
    {"kind": "ats_ashby", "identifier": "openai", "name": "OpenAI (Ashby)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/openai", "priority": 23},
    {"kind": "ats_ashby", "identifier": "ramp", "name": "Ramp (Ashby)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/ramp", "priority": 22},
    {"kind": "ats_ashby", "identifier": "modal", "name": "Modal (Ashby)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/modal", "priority": 22},
    {"kind": "ats_ashby", "identifier": "vanta", "name": "Vanta (Ashby · Remote)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/vanta", "priority": 22},
    {"kind": "ats_ashby", "identifier": "resend", "name": "Resend (Ashby · Worldwide Remote)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/resend", "priority": 21},
    {"kind": "ats_ashby", "identifier": "runway", "name": "Runway AI (Ashby)", "category": "ats_company", "region": "global", "url": "https://jobs.ashbyhq.com/runway", "priority": 22},

    # Lever (4)
    {"kind": "ats_lever", "identifier": "spotify", "name": "Spotify (Lever)", "category": "ats_company", "region": "global", "url": "https://jobs.lever.co/spotify", "priority": 22},
    {"kind": "ats_lever", "identifier": "matchgroup", "name": "Match Group (Lever)", "category": "ats_company", "region": "global", "url": "https://jobs.lever.co/matchgroup", "priority": 22},
    {"kind": "ats_lever", "identifier": "mistplay", "name": "Mistplay (Lever · Gaming/Growth)", "category": "ats_company", "region": "global", "url": "https://jobs.lever.co/mistplay", "priority": 21},
    {"kind": "ats_lever", "identifier": "palantir", "name": "Palantir (Lever)", "category": "ats_company", "region": "global", "url": "https://jobs.lever.co/palantir", "priority": 23},

    # SmartRecruiters (6)
    {"kind": "ats_smartrecruiters", "identifier": "Wise", "name": "Wise (SmartRecruiters · Global)", "category": "ats_company", "region": "global", "url": "https://jobs.smartrecruiters.com/Wise", "priority": 21},
    {"kind": "ats_smartrecruiters", "identifier": "Devexperts", "name": "Devexperts (SmartRecruiters · FinTech)", "category": "ats_company", "region": "cis", "url": "https://jobs.smartrecruiters.com/Devexperts", "priority": 20},
    {"kind": "ats_smartrecruiters", "identifier": "Joom", "name": "Joom (SmartRecruiters · E-commerce)", "category": "ats_company", "region": "cis", "url": "https://jobs.smartrecruiters.com/Joom", "priority": 20},
    {"kind": "ats_smartrecruiters", "identifier": "Ubisoft2", "name": "Ubisoft (SmartRecruiters · GameDev)", "category": "gamedev", "region": "global", "url": "https://jobs.smartrecruiters.com/Ubisoft2", "priority": 19},
    {"kind": "ats_smartrecruiters", "identifier": "CDPROJEKTRED", "name": "CD PROJEKT RED (SmartRecruiters · GameDev)", "category": "gamedev", "region": "global", "url": "https://jobs.smartrecruiters.com/CDPROJEKTRED", "priority": 19},
    {"kind": "ats_smartrecruiters", "identifier": "Gameloft", "name": "Gameloft (SmartRecruiters · Mobile GameDev)", "category": "gamedev", "region": "global", "url": "https://jobs.smartrecruiters.com/Gameloft", "priority": 19},

    # Проверенные GameDev & СНГ-ориентированные ATS-студии (20 компаний!)
    {"kind": "ats_ashby", "identifier": "voodoo", "name": "Voodoo (Ashby · Mobile GameDev, 100+ вакансий)", "category": "gamedev", "region": "global", "url": "https://jobs.ashbyhq.com/voodoo", "priority": 18},
    {"kind": "ats_ashby", "identifier": "supercell", "name": "Supercell (Ashby · Mobile GameDev)", "category": "gamedev", "region": "global", "url": "https://jobs.ashbyhq.com/supercell", "priority": 19},
    {"kind": "ats_ashby", "identifier": "moonactive", "name": "Moon Active (Ashby · Mobile GameDev)", "category": "gamedev", "region": "global", "url": "https://jobs.ashbyhq.com/moonactive", "priority": 19},
    {"kind": "ats_ashby", "identifier": "gismart", "name": "Gismart (Ashby · Mobile GameDev · СНГ/Кипр)", "category": "gamedev", "region": "cis", "url": "https://jobs.ashbyhq.com/gismart", "priority": 18},
    {"kind": "ats_ashby", "identifier": "manychat", "name": "ManyChat (Ashby · SaaS · СНГ/Global Remote)", "category": "cis_remote", "region": "cis", "url": "https://jobs.ashbyhq.com/manychat", "priority": 18},
    {"kind": "ats_ashby", "identifier": "poki", "name": "Poki (Ashby · Web Gaming Platform)", "category": "gamedev", "region": "global", "url": "https://jobs.ashbyhq.com/poki", "priority": 19},
    {"kind": "ats_lever", "identifier": "easybrain", "name": "Easybrain (Lever · Mobile GameDev · СНГ/Кипр)", "category": "gamedev", "region": "cis", "url": "https://jobs.lever.co/easybrain", "priority": 18},
    {"kind": "ats_lever", "identifier": "dreamgames", "name": "Dream Games (Lever · Mobile GameDev)", "category": "gamedev", "region": "global", "url": "https://jobs.lever.co/dreamgames", "priority": 19},
    {"kind": "ats_greenhouse", "identifier": "roblox", "name": "Roblox (Greenhouse · GameDev, 260+ вакансий)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/roblox", "priority": 19},
    {"kind": "ats_greenhouse", "identifier": "riotgames", "name": "Riot Games (Greenhouse · GameDev, 190+ вакансий)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/riotgames", "priority": 19},
    {"kind": "ats_greenhouse", "identifier": "scopely", "name": "Scopely (Greenhouse · Mobile GameDev, 160+ вакансий)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/scopely", "priority": 18},
    {"kind": "ats_greenhouse", "identifier": "2k", "name": "2K Games (Greenhouse · GameDev)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/2k", "priority": 20},
    {"kind": "ats_greenhouse", "identifier": "krafton", "name": "KRAFTON / PUBG (Greenhouse · GameDev)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/krafton", "priority": 19},
    {"kind": "ats_greenhouse", "identifier": "taketwo", "name": "Take-Two Interactive (Greenhouse · GameDev)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/taketwo", "priority": 20},
    {"kind": "ats_greenhouse", "identifier": "rockstargames", "name": "Rockstar Games (Greenhouse · GameDev)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/rockstargames", "priority": 20},
    {"kind": "ats_greenhouse", "identifier": "applovin", "name": "AppLovin (Greenhouse · Mobile Gaming UA & Analytics)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/applovin", "priority": 18},
    {"kind": "ats_greenhouse", "identifier": "appsflyer", "name": "AppsFlyer (Greenhouse · Mobile Attribution & Analytics)", "category": "ats_company", "region": "global", "url": "https://boards.greenhouse.io/appsflyer", "priority": 18},
    {"kind": "ats_greenhouse", "identifier": "liftoff", "name": "Liftoff Mobile (Greenhouse · Mobile Gaming Growth)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/liftoff", "priority": 19},
    {"kind": "ats_greenhouse", "identifier": "flohealth", "name": "Flo Health (Greenhouse · СНГ/Европа Mobile App)", "category": "cis_remote", "region": "cis", "url": "https://boards.greenhouse.io/flohealth", "priority": 18},
    {"kind": "ats_workable", "identifier": "zeptolab", "name": "ZeptoLab (Workable · Mobile GameDev · СНГ/Испания)", "category": "gamedev", "region": "cis", "url": "https://apply.workable.com/zeptolab", "priority": 18},

    # Проверенные СНГ-корни & Remote-First AI/SaaS/Web3 стартапы (38 ATS-бордов, 2500+ живых вакансий!)
    {"kind": "ats_greenhouse", "identifier": "nebius", "name": "Nebius AI (Greenhouse · ex-Yandex AI Cloud, 340+ вакансий)", "category": "cis_remote", "region": "cis", "url": "https://boards.greenhouse.io/nebius", "priority": 15},
    {"kind": "ats_ashby", "identifier": "clickhouse", "name": "ClickHouse (Ashby · CIS-founded Remote-First, 215+ вакансий)", "category": "cis_remote", "region": "cis", "url": "https://jobs.ashbyhq.com/clickhouse", "priority": 15},
    {"kind": "ats_ashby", "identifier": "preply", "name": "Preply (Ashby · EdTech Remote / Восточная Европа, 125+ вакансий)", "category": "cis_remote", "region": "cis", "url": "https://jobs.ashbyhq.com/preply", "priority": 16},
    {"kind": "ats_greenhouse", "identifier": "toloka", "name": "Toloka AI (Greenhouse · ex-Yandex AI Data · Remote)", "category": "cis_remote", "region": "cis", "url": "https://boards.greenhouse.io/toloka", "priority": 16},
    {"kind": "ats_greenhouse", "identifier": "tripledotstudios", "name": "Tripledot Studios (Greenhouse · Mobile GameDev, 115+ вакансий)", "category": "gamedev", "region": "global", "url": "https://boards.greenhouse.io/tripledotstudios", "priority": 17},
    {"kind": "ats_greenhouse", "identifier": "payoneer", "name": "Payoneer (Greenhouse · FinTech Global / EMEA)", "category": "cis_remote", "region": "cis", "url": "https://boards.greenhouse.io/payoneer", "priority": 17},
    {"kind": "ats_ashby", "identifier": "n8n", "name": "n8n (Ashby · AI Automation Startup · Remote-First, 80+ вакансий)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/n8n", "priority": 16},
    {"kind": "ats_ashby", "identifier": "lovable", "name": "Lovable (Ashby · AI Startup, 75+ вакансий)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/lovable", "priority": 16},
    {"kind": "ats_ashby", "identifier": "langchain", "name": "LangChain (Ashby · AI Startup, 100+ вакансий)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/langchain", "priority": 17},
    {"kind": "ats_ashby", "identifier": "cohere", "name": "Cohere (Ashby · AI Startup · Remote-Friendly, 110+ вакансий)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/cohere", "priority": 17},
    {"kind": "ats_ashby", "identifier": "mercor", "name": "Mercor (Ashby · AI Hiring Startup · Remote, 100+ вакансий)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/mercor", "priority": 17},
    {"kind": "ats_ashby", "identifier": "temporal", "name": "Temporal (Ashby · DevTools Startup · Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/temporal", "priority": 18},
    {"kind": "ats_ashby", "identifier": "amplitude", "name": "Amplitude (Ashby · Product Analytics SaaS)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/amplitude", "priority": 17},
    {"kind": "ats_ashby", "identifier": "replit", "name": "Replit (Ashby · AI Dev Startup)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/replit", "priority": 18},
    {"kind": "ats_ashby", "identifier": "synthesia", "name": "Synthesia (Ashby · AI Video Startup · EU/Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/synthesia", "priority": 17},
    {"kind": "ats_ashby", "identifier": "gamma", "name": "Gamma (Ashby · AI Presentations Startup · Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/gamma", "priority": 17},
    {"kind": "ats_ashby", "identifier": "render", "name": "Render (Ashby · Cloud Startup · Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/render", "priority": 18},
    {"kind": "ats_ashby", "identifier": "sentry", "name": "Sentry (Ashby · DevTools Startup · EMEA/Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/sentry", "priority": 18},
    {"kind": "ats_ashby", "identifier": "phantom", "name": "Phantom (Ashby · Web3 Wallet Startup · Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/phantom", "priority": 17},
    {"kind": "ats_ashby", "identifier": "alchemy", "name": "Alchemy (Ashby · Web3 Infra Startup · Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/alchemy", "priority": 18},
    {"kind": "ats_ashby", "identifier": "oyster", "name": "Oyster HR (Ashby · Worldwide Remote Startup)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/oyster", "priority": 16},
    {"kind": "ats_ashby", "identifier": "airbyte", "name": "Airbyte (Ashby · Data Startup · Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/airbyte", "priority": 18},
    {"kind": "ats_ashby", "identifier": "zapier", "name": "Zapier (Ashby · Remote-First Automation)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/zapier", "priority": 16},
    {"kind": "ats_ashby", "identifier": "prefect", "name": "Prefect (Ashby · Data Ops Startup · Remote)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/prefect", "priority": 18},
    {"kind": "ats_ashby", "identifier": "consensys", "name": "Consensys (Ashby · Web3 Remote-First)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/consensys", "priority": 17},
    {"kind": "ats_ashby", "identifier": "ghost", "name": "Ghost (Ashby · Worldwide Remote Startup)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/ghost", "priority": 16},
    {"kind": "ats_ashby", "identifier": "buffer", "name": "Buffer (Ashby · Worldwide Remote SaaS)", "category": "startups", "region": "global", "url": "https://jobs.ashbyhq.com/buffer", "priority": 16},
    {"kind": "ats_greenhouse", "identifier": "grafanalabs", "name": "Grafana Labs (Greenhouse · Remote-First, 140+ вакансий)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/grafanalabs", "priority": 17},
    {"kind": "ats_greenhouse", "identifier": "tailscale", "name": "Tailscale (Greenhouse · Remote-First Startup)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/tailscale", "priority": 17},
    {"kind": "ats_greenhouse", "identifier": "vercel", "name": "Vercel (Greenhouse · Remote-First Dev Startup)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/vercel", "priority": 17},
    {"kind": "ats_greenhouse", "identifier": "proton", "name": "Proton (Greenhouse · EU/Remote Privacy Tech)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/proton", "priority": 17},
    {"kind": "ats_greenhouse", "identifier": "mixpanel", "name": "Mixpanel (Greenhouse · Product Analytics SaaS)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/mixpanel", "priority": 17},
    {"kind": "ats_greenhouse", "identifier": "heygen", "name": "HeyGen (Greenhouse · AI Video Startup)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/heygen", "priority": 17},
    {"kind": "ats_greenhouse", "identifier": "make", "name": "Make.com (Greenhouse · Automation Startup · EU/Remote)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/make", "priority": 16},
    {"kind": "ats_greenhouse", "identifier": "descript", "name": "Descript (Greenhouse · AI Video/Audio Startup · Remote)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/descript", "priority": 18},
    {"kind": "ats_greenhouse", "identifier": "braze", "name": "Braze (Greenhouse · Growth & Marketing SaaS)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/braze", "priority": 18},
    {"kind": "ats_greenhouse", "identifier": "fivetran", "name": "Fivetran (Greenhouse · Data Analytics SaaS)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/fivetran", "priority": 18},
    {"kind": "ats_greenhouse", "identifier": "scaleai", "name": "Scale AI (Greenhouse · AI Data Startup)", "category": "startups", "region": "global", "url": "https://boards.greenhouse.io/scaleai", "priority": 19},
    {"kind": "ats_lever", "identifier": "metabase", "name": "Metabase (Lever · BI & Analytics · Worldwide Remote)", "category": "startups", "region": "global", "url": "https://jobs.lever.co/metabase", "priority": 16},
    {"kind": "ats_lever", "identifier": "toptal", "name": "Toptal (Lever · Worldwide Remote Core Team)", "category": "startups", "region": "global", "url": "https://jobs.lever.co/toptal", "priority": 16},
    {"kind": "ats_lever", "identifier": "neon", "name": "Neon (Lever · Postgres Cloud Startup · Remote)", "category": "startups", "region": "global", "url": "https://jobs.lever.co/neon", "priority": 17},
]


# ==================== ОБЩИЕ УТИЛИТЫ ====================

def strip_html_clean(raw: Optional[str]) -> str:
    if not raw:
        return ""
    text = re.sub(r"<(br|p|li|h[1-6]|div)[^>]*>", "\n", raw, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _stable_id(base: int, raw_key: Any) -> int:
    try:
        num = int(re.sub(r"\D+", "", str(raw_key)))
        if 0 < num < 300_000_000:
            return base + num
    except Exception:
        pass
    h = int(hashlib.md5(str(raw_key).encode("utf-8")).hexdigest()[:8], 16)
    return base + (h % 300_000_000)


def _stable_id_bucket(base: int, raw_key: Any, bucket: int = 45_000_000) -> int:
    """Компактный стабильный ID внутри 45M-диапазона без коллизий с соседними площадками."""
    h = int(hashlib.md5(str(raw_key).encode("utf-8")).hexdigest()[:8], 16)
    return base + (h % bucket)


def _parse_rss_safe(content: bytes):
    """Устойчивый разбор RSS/Atom (восстанавливает кривые XML-символы через lxml recover=True)."""
    try:
        return ET.fromstring(content)
    except Exception:
        parser = lxml_etree.XMLParser(recover=True)
        return lxml_etree.fromstring(content, parser=parser)


def _rss_text(el, tag: str) -> str:
    node = el.find(tag)
    if node is not None and node.text:
        return node.text.strip()
    for ch in el:
        if str(ch.tag).split("}")[-1].lower() == tag.lower() and ch.text:
            return ch.text.strip()
    return ""


def _http_client(timeout: float = 12.0, proxy_url: Optional[str] = None) -> httpx.AsyncClient:
    kwargs: Dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": True,
        "headers": {
            "User-Agent": UA,
            "Accept": "application/json, text/html, application/xml, */*",
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    }
    if proxy_url and proxy_url.strip():
        p = proxy_url.strip()
        if p.lower().startswith("socks://"):
            p = "socks5://" + p[len("socks://"):]
        kwargs["proxy"] = p
    return httpx.AsyncClient(**kwargs)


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


def _match_tokens_score(tokens: List[str], title: str, blob: str) -> int:
    if not tokens:
        return 1
    tl = title.lower()
    bl = blob.lower()
    return sum(3 for t in tokens if t in tl) + sum(1 for t in tokens if t in bl)


def _detect_grades(text: str) -> List[str]:
    tl = text.lower()
    grades = []
    if any(k in tl for k in ("стажёр", "стажер", "intern", "trainee", "стажировк")):
        grades.append("trainee")
    if any(k in tl for k in ("junior", "младш", "начинающ", "entry-level", "entry level")):
        grades.append("junior")
    if any(k in tl for k in ("middle", "мидл", "mid-level")):
        grades.append("middle")
    if any(k in tl for k in ("senior", "старш", "ведущ", "lead", "principal")):
        grades.append("senior")
    return grades


def _guess_company_from_tg_post(text: str, channel_title: str, channel_slug: str) -> str:
    """Пробуем аккуратно вытащить реальное название компании из текста Telegram-поста."""
    patterns = [
        r"(?:компания|company|работодатель|команда|бренд)\s*[:—–-]\s*([^\n|•]{2,60})",
        r"(?:^|\n)\s*(?:🏢|💼|🏛)\s*([^\n]{2,60})",
        r"(?:в\s+компанию|в\s+команду)\s+[«\"']?([A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9 .&+-]{1,42})[»\"']?",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            cand = m.group(1).strip(" .,:;—–-•#*🔥⚡💼🚀«»\"'")
            cand = re.sub(r"\s*\(https?://[^)]+\)", "", cand).strip()
            if 2 <= len(cand) <= 55 and not any(bad in cand.lower() for bad in ("удален", "удалён", "москва", "офис", "гибрид", "http", "t.me")):
                return cand
    # Иначе используем чистое имя канала с указанием @slug
    clean_ch = re.sub(r"\s+", " ", (channel_title or channel_slug)).strip()
    return f"TG @{channel_slug}" if not clean_ch else f"{clean_ch[:42]} (@{channel_slug})"


def _extract_tg_links_and_handles(msg_el, text: str, channel_slug: str) -> Tuple[List[str], List[str], Optional[str]]:
    """Извлекает реальные @username рекрутеров, email и внешнюю ссылку на вакансию из HTML и текста поста."""
    ch_low = channel_slug.lower()
    handles: List[str] = []
    seen_h = set()

    def add_handle(raw_h: str) -> None:
        h = raw_h.strip().lstrip("@").split("?")[0].split("/")[0]
        hl = h.lower()
        if not h or hl == ch_low or hl in _TG_SKIP_HANDLES or hl in seen_h:
            return
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9_]{3,31}$", h):
            return
        seen_h.add(hl)
        handles.append(f"@{h}")

    # 1. Из текста поста
    for t in _extract_telegrams(text):
        add_handle(t)

    emails = _extract_emails_from_text(text)
    seen_e = {e.lower() for e in emails}
    external_url: Optional[str] = None

    # 2. Из ссылок <a href="..."> внутри HTML сообщения
    if msg_el is not None:
        for a in msg_el.xpath(".//a[@href]"):
            href = (a.get("href") or "").strip()
            if not href:
                continue
            if href.lower().startswith("mailto:"):
                em = href[7:].split("?")[0].strip()
                if "@" in em and em.lower() not in seen_e:
                    seen_e.add(em.lower())
                    emails.append(em)
                continue
            m_tg = re.match(r"^https?://(?:www\.)?(?:t\.me|telegram\.me)/([a-zA-Z][a-zA-Z0-9_]{3,31})(?:[/?]|$)", href, re.I)
            if m_tg:
                cand = m_tg.group(1)
                if cand.lower() != ch_low and cand.lower() not in _TG_SKIP_HANDLES and not href.rstrip("/").endswith(f"/{ch_low}"):
                    # Игнорируем ссылки на конкретный пост какого-то канала вида t.me/other_ch/1234
                    if not re.search(r"/\d+$", href.split("?")[0]):
                        add_handle(cand)
                continue
            if href.startswith("http") and "t.me/" not in href.lower() and "telegram.me/" not in href.lower():
                if not external_url and not any(skip in href.lower() for skip in ("telegra.ph", "youtube.com", "youtu.be", "vk.com/share")):
                    external_url = href

    # Приоритизируем реальные личные контакты рекрутеров (рядом со словами «писать/отклик/hr/контакт/тг/резюме»),
    # опуская вниз промо-каналы вида @*_lib / @*_news / @*_channel / @*_jobs
    def _handle_rank(h: str) -> int:
        hl = h.lower().lstrip("@")
        score = 0
        if any(bad in hl for bad in ("_lib", "_news", "_channel", "_jobs", "_bot", "bot", "vakans", "rabota", "career", "proglib")):
            score -= 20
        m_ctx = re.search(rf"(.{{0,65}}){re.escape(h)}", text, re.I)
        if m_ctx:
            ctx = m_ctx.group(1).lower()
            if any(good in ctx for good in ("отклик", "писать", "пишите", "контакт", "резюме", "связ", "hr", "рекрут", "тг", "tg", "telegram", "dm", "contact", "apply", "cv")):
                score += 15
        if any(good in hl for good in ("hr", "recr", "talent", "hire")):
            score += 6
        return score

    handles.sort(key=_handle_rank, reverse=True)
    return handles[:4], emails[:4], external_url


# ==================== 1. ПУБЛИЧНЫЙ ПАРСЕР TELEGRAM-КАНАЛОВ (t.me/s/, БЕЗ API-КЛЮЧЕЙ!) ====================

async def fetch_telegram_web_channel(
    channel: str,
    *,
    limit: int = 20,
    pages: int = 1,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """
    Парсит публичный Telegram-канал через https://t.me/s/<channel>.
    НЕ требует my.telegram.org, api_id, api_hash или авторизации!
    """
    ch = re.sub(r"^https?://(?:www\.)?(?:t\.me|telegram\.me)/(?:s/)?", "", str(channel or "").strip(), flags=re.I)
    ch = ch.lstrip("@").split("/")[0].split("?")[0].strip()
    if not ch:
        return {"items": [], "channel": "", "warning": "Пустое имя канала"}

    now = time.time()
    cache_key = ch.lower()
    if use_cache and cache_key in _tg_channel_cache and (now - _tg_channel_cache[cache_key][0]) < 600:
        cached_items = _tg_channel_cache[cache_key][1]
        return {"items": cached_items[:limit], "channel": ch, "warning": None}

    items: List[Dict[str, Any]] = []
    seen_posts = set()
    before_id: Optional[int] = None
    ch_title = ch

    async with _http_client(timeout=10.0) as client:
        for _ in range(max(1, min(pages, 3))):
            url = f"https://t.me/s/{ch}" + (f"?before={before_id}" if before_id else "")
            try:
                resp = await client.get(url)
                if resp.status_code != 200:
                    return {"items": items, "channel": ch, "warning": f"@{ch}: HTTP {resp.status_code}"}
                body = resp.text
            except Exception as e:
                return {"items": items, "channel": ch, "warning": f"@{ch}: {type(e).__name__}"}

            if "tgme_widget_message" not in body:
                break

            try:
                doc = lxml_html.fromstring(body)
            except Exception as e:
                return {"items": items, "channel": ch, "warning": f"@{ch}: parse error {e}"}

            title_nodes = doc.xpath("//div[contains(@class,'tgme_channel_info_header_title')]//span")
            if title_nodes:
                ch_title = (title_nodes[0].text_content() or ch).strip()

            msg_nodes = doc.xpath("//div[contains(@class,'tgme_widget_message') and @data-post]")
            if not msg_nodes:
                break

            min_id_on_page: Optional[int] = None
            # Идём от самых свежих постов (снизу страницы) к более старым
            for msg_el in reversed(msg_nodes):
                data_post = (msg_el.get("data-post") or "").strip()
                if not data_post or data_post in seen_posts:
                    continue
                seen_posts.add(data_post)
                m_mid = re.search(r"/(\d+)$", data_post)
                mid = int(m_mid.group(1)) if m_mid else 0
                if mid and (min_id_on_page is None or mid < min_id_on_page):
                    min_id_on_page = mid

                text_els = msg_el.xpath(".//div[contains(@class,'tgme_widget_message_text')]")
                if not text_els:
                    continue
                text_el = text_els[0]
                raw_html = lxml_html.tostring(text_el, encoding="unicode")
                txt = strip_html_clean(raw_html)
                if len(txt) < 75:
                    continue

                txt_l = txt.lower()
                # Отсеиваем маркированную рекламу курсов (erid:) и посты без признаков вакансии
                if any(ad in txt_l for ad in ("erid:", "реклама.", "реклама ооо", "реклама ип", "бесплатный вебинар", "записаться на курс", "обучение с нуля")):
                    continue
                if not any(
                    kw in txt_l
                    for kw in (
                        "ваканс", "ищем", "требуется", "зарплат", "вилка", "удален", "удалён",
                        "remote", "резюме", "отклик", "manager", "analyst", "маркетолог", "аналитик",
                        "менеджер", "product", "project", "operations", "hiring", "salary",
                        "junior", "middle", "senior", "стажер", "стажёр", "intern", "cv",
                        "обязанност", "требован", "задачи", "условия", "формат работы",
                    )
                ):
                    continue

                time_els = msg_el.xpath(".//time[@datetime]")
                pub_iso = time_els[0].get("datetime") if time_els else None

                # Заголовок — первая осмысленная не-хэштеговая строка
                lines = []
                for ln in txt.splitlines():
                    c = ln.strip(" #*•—–-🔥⚡💼🚀🎯💎📌✨👉❗️📍")
                    if len(c) >= 5 and not c.startswith("#") and not c.lower().startswith(("http://", "https://", "t.me/")):
                        lines.append(c)
                title = (lines[0] if lines else f"Вакансия из @{ch}")[:115]

                tgs, emails, ext_url = _extract_tg_links_and_handles(text_el, txt, ch)
                company = _guess_company_from_tg_post(txt, ch_title, ch)

                sal_disp = None
                sal_usd = None
                m_sal = re.search(
                    r"((?:от|до)?\s*\d[\d\s.,]{1,10}(?:\s*[–-]\s*\d[\d\s.,]{1,10})?\s*(?:₽|руб\.?|р\.|k\s*₽|\$|€|usd|eur|usdt|тыс\.?))",
                    txt,
                    re.I,
                )
                if m_sal:
                    sal_disp = re.sub(r"\s+", " ", m_sal.group(1)).strip()
                    m_num = re.search(r"(\d[\d\s]{1,8})", sal_disp)
                    if m_num:
                        try:
                            n = int(re.sub(r"\s+", "", m_num.group(1)))
                            sl = sal_disp.lower()
                            if "$" in sl or "usd" in sl or "usdt" in sl:
                                sal_usd = n if n < 25000 else n // 12
                            elif "€" in sl or "eur" in sl:
                                sal_usd = int(n * 1.08) if n < 25000 else int((n * 1.08) // 12)
                            elif n >= 30000:
                                sal_usd = int(n / 95)
                            elif "тыс" in sl or "k" in sl:
                                sal_usd = int((n * 1000) / 95)
                        except Exception:
                            pass

                wf = []
                if any(k in txt_l for k in ("удален", "удалён", "remote", "удалёнка", "удаленка")):
                    wf.append("remote")
                if "гибрид" in txt_l or "hybrid" in txt_l:
                    wf.append("hybrid")
                if not wf and ("офис" in txt_l or "onsite" in txt_l or "on-site" in txt_l):
                    wf.append("onsite")
                if not wf:
                    wf.append("remote")

                cities = []
                for cname, cpat in (("Москва", "москв"), ("Санкт-Петербург", "петербург"), ("Казань", "казан"), ("Екатеринбург", "екатеринбург")):
                    if cpat in txt_l:
                        cities.append(cname)

                hashtags = [t.strip() for t in re.findall(r"#([A-Za-zА-Яа-яЁё0-9_+-]{2,28})", txt)][:6]
                tags = [f"@{ch}"]
                if tgs:
                    tags.append(f"HR: {tgs[0]}")
                if emails:
                    tags.append(f"Email: {emails[0]}")
                tags.extend(hashtags[:4])

                post_url = f"https://t.me/{ch}/{mid}" if mid else f"https://t.me/{ch}"
                h = int(hashlib.md5(f"{ch}:{mid or title}".encode("utf-8")).hexdigest()[:8], 16)
                vid = TG_WEB_ID_BASE + (h % 400_000_000)

                revealed = {}
                if tgs:
                    revealed["telegrams"] = tgs
                if emails:
                    revealed["emails"] = emails
                if ext_url:
                    revealed["external_url"] = ext_url

                items.append(
                    {
                        "id": vid,
                        "slug": f"tg-{ch}-{mid or vid}",
                        "title": title,
                        "company_title": company,
                        "source": "telegram_web",
                        "source_secondary": "telegram_web",
                        "source_label": f"TG @{ch}",
                        "work_format": wf,
                        "work_type": "fulltime",
                        "grades": _detect_grades(title + " " + txt[:600]),
                        "tags": tags[:8],
                        "main_stack": hashtags[:4],
                        "salary": None,
                        "salary_usd": sal_usd,
                        "salary_display": sal_disp,
                        "english_level": "b2" if any(k in txt_l for k in ("b2", "upper-intermediate", "english")) else None,
                        "vacancy_language": "en" if len(re.findall(r"[а-яё]", txt_l)) < 20 else "ru",
                        "regions": ["Россия"] if len(re.findall(r"[а-яё]", txt_l)) >= 20 else ["Worldwide"],
                        "cities": cities,
                        "remote_type": "worldwide" if ("worldwide" in txt_l or "из любой точки" in txt_l) else ("russia" if "remote" in wf else None),
                        "remote_restrictions": [],
                        "tldr": txt[:280],
                        "description_html": raw_html,
                        "description_text": txt,
                        "hirify_url": post_url,
                        "apply_url": ext_url or post_url,
                        "can_apply_directly": False,
                        "hirify_score": None,
                        "published_at": pub_iso,
                        "is_scam": False,
                        "revealed_contacts": revealed or None,
                        "direct_telegrams": tgs,
                        "direct_emails": emails,
                    }
                )

            if not min_id_on_page or min_id_on_page == before_id:
                break
            before_id = min_id_on_page

    if items:
        _tg_channel_cache[cache_key] = (now, items)
    return {"items": items[:limit], "channel": ch, "channel_title": ch_title, "warning": None}


async def search_telegram_web_channels(
    search: str = "",
    *,
    channels: Optional[List[str]] = None,
    work_format: Optional[List[str]] = None,
    limit: int = 20,
    max_channels: int = 24,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    """Параллельно ищет свежие вакансии сразу по множеству открытых Telegram-каналов (без API-ключей!)."""
    q_low = (search or "").lower()
    if channels is None:
        db_srcs = db.list_open_sources(kind="telegram_web", active_only=True)
        if not db_srcs:
            db_srcs = [s for s in DEFAULT_OPEN_SOURCES if s["kind"] == "telegram_web"]

        # Умная приоритизация категорий каналов под запрос, чтобы охватывать СНГ, стартапы и нужный профиль
        preferred_cats: List[str] = ["startups", "cis_remote"]
        if any(k in q_low for k in ("аналит", "analyst", "data", "sql", "bi", "python", "ai")):
            preferred_cats = ["analytics", "startups", "cis_remote", "it_general"]
        elif any(k in q_low for k in ("маркет", "market", "growth", "seo", "smm", "ecom", "e-com", "wb", "ozon", "wildberries", "account", "аккаунт")):
            preferred_cats = ["marketing_ecom", "startups", "cis_remote", "product_pm"]
        elif any(k in q_low for k in ("game", "гейм", "игр", "unity", "gamedev")):
            preferred_cats = ["gamedev", "cis_remote", "startups", "product_pm"]
        elif any(k in q_low for k in ("project", "product", "проект", "продакт", "pm", "операц", "operations", "delivery")):
            preferred_cats = ["product_pm", "startups", "cis_remote", "it_general"]

        def _src_rank(s: Dict[str, Any]) -> Tuple[int, int]:
            cat = str(s.get("category") or "it_general")
            cat_idx = preferred_cats.index(cat) if cat in preferred_cats else len(preferred_cats)
            return (cat_idx, int(s.get("priority") or 20))

        ordered = sorted(db_srcs, key=_src_rank)
        channels = [s["identifier"] for s in ordered]

    selected = list(dict.fromkeys(c.strip().lstrip("@") for c in channels if c and c.strip()))[:max_channels]
    sem = asyncio.Semaphore(10)

    async def _fetch(ch: str):
        async with sem:
            return await fetch_telegram_web_channel(ch, limit=18, pages=1, use_cache=True)

    results = await asyncio.gather(*(_fetch(ch) for ch in selected), return_exceptions=True)

    all_items: List[Dict[str, Any]] = []
    for res in results:
        if isinstance(res, dict):
            all_items.extend(res.get("items") or [])

    tokens = expand_tokens_fn(search) if expand_tokens_fn else [t.lower() for t in re.split(r"[\s,/|]+", search or "") if len(t) >= 2]
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)

    scored: List[Tuple[int, str, Dict[str, Any]]] = []
    seen_ids = set()
    for it in all_items:
        vid = it["id"]
        if vid in seen_ids:
            continue
        seen_ids.add(vid)
        if want_remote_only and "remote" not in (it.get("work_format") or []):
            continue
        blob = f"{it.get('title', '')} {it.get('company_title', '')} {it.get('description_text', '')[:900]}"
        sc = _match_tokens_score(tokens, it.get("title") or "", blob)
        if tokens and sc == 0:
            continue
        # Небольшой бонус за наличие прямого @telegram или email рекрутера в посте!
        if it.get("direct_telegrams") or it.get("direct_emails"):
            sc += 2
        scored.append((sc, it.get("published_at") or "", it))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    out = [x[2] for x in scored[:limit]]
    return {"items": out, "total": len(scored), "warning": None}


# ==================== 2. ПРЯМЫЕ API КРУПНЫХ РФ КОМПАНИЙ (ЯНДЕКС, OZON, СБЕР) ====================

async def search_yandex_jobs(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 15,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    global _yandex_cache
    q = (search or "").strip()
    raw_items: List[Dict[str, Any]] = []

    if q:
        try:
            async with _http_client(timeout=10.0) as client:
                resp = await client.get(
                    "https://yandex.ru/jobs/api/publications",
                    params={"page_size": min(max(limit * 2, 25), 50), "text": q},
                )
                if resp.status_code == 200:
                    raw_items = (resp.json() or {}).get("results") or []
        except Exception:
            raw_items = []

    if not raw_items:
        now = time.time()
        if now - _yandex_cache[0] < 600 and _yandex_cache[1]:
            raw_items = _yandex_cache[1]
        else:
            async with _http_client(timeout=10.0) as client:
                resp = await client.get("https://yandex.ru/jobs/api/publications", params={"page_size": 100})
                resp.raise_for_status()
                raw_items = (resp.json() or {}).get("results") or []
            if raw_items:
                _yandex_cache = (now, raw_items)

    tokens = expand_tokens_fn(q) if (q and expand_tokens_fn) else [t.lower() for t in re.split(r"[\s,/|]+", q) if len(t) >= 2]
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for r in raw_items:
        vac = r.get("vacancy") or {}
        modes = [str(m.get("slug") or m.get("name") or "").lower() for m in (vac.get("work_modes") or []) if isinstance(m, dict)]
        wf = []
        for m in modes:
            if "remote" in m or "удал" in m:
                wf.append("remote")
            elif "hybrid" in m or "гибрид" in m:
                wf.append("hybrid")
            elif "office" in m or "офис" in m:
                wf.append("onsite")
        wf = list(dict.fromkeys(wf)) or ["hybrid"]
        if want_remote_only and "remote" not in wf:
            continue

        title = str(r.get("title") or "Вакансия Яндекс")
        service = (r.get("public_service") or {}).get("name") or "Яндекс"
        summary = str(r.get("short_summary") or "")
        skills = [str(s.get("name") or s) for s in (vac.get("skills") or []) if s]
        sc = _match_tokens_score(tokens, title, f"{title} {service} {summary} {' '.join(skills)}")
        if tokens and sc == 0 and not q:
            continue
        scored.append((max(sc, 1), r))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, r in scored[:limit]:
        pub_id = r.get("id")
        slug_url = r.get("publication_slug_url") or str(pub_id)
        vac = r.get("vacancy") or {}
        service = (r.get("public_service") or {}).get("name") or "Яндекс"
        company = service if "яндекс" in service.lower() else f"Яндекс · {service}"
        cities = [str(c.get("name") or "") for c in (vac.get("cities") or []) if isinstance(c, dict) and c.get("name")]
        modes = [str(m.get("slug") or m.get("name") or "").lower() for m in (vac.get("work_modes") or []) if isinstance(m, dict)]
        wf = []
        for m in modes:
            if "remote" in m or "удал" in m:
                wf.append("remote")
            elif "hybrid" in m or "гибрид" in m:
                wf.append("hybrid")
            elif "office" in m or "офис" in m:
                wf.append("onsite")
        wf = list(dict.fromkeys(wf)) or ["hybrid"]

        summary = str(r.get("short_summary") or "")
        url = f"https://yandex.ru/jobs/vacancies/{slug_url}"
        vid = _stable_id(YANDEX_ID_BASE, pub_id or slug_url)
        skills = [str(s.get("name") or s) for s in (vac.get("skills") or []) if s][:8]

        items.append(
            {
                "id": vid,
                "slug": f"yandex-{pub_id}",
                "title": r.get("title") or "Вакансия Яндекс",
                "company_title": company,
                "source": "ru_companies",
                "source_secondary": "ru_companies",
                "source_label": "Яндекс Карьера",
                "work_format": wf,
                "work_type": "fulltime",
                "grades": _detect_grades((r.get("title") or "") + " " + summary),
                "tags": ["Яндекс", service] + skills[:5],
                "main_stack": skills[:4],
                "salary": None,
                "salary_usd": None,
                "salary_display": None,
                "english_level": None,
                "vacancy_language": r.get("lang") or "ru",
                "regions": ["Россия"] + cities[:2],
                "cities": cities[:4],
                "remote_type": "russia" if "remote" in wf else None,
                "remote_restrictions": [],
                "tldr": summary[:280],
                "description_html": f"<p>{html.escape(summary)}</p>",
                "description_text": summary,
                "hirify_url": url,
                "apply_url": url,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": r.get("modified"),
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


async def search_ozon_jobs(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 15,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    global _ozon_cache
    now = time.time()
    if now - _ozon_cache[0] < 600 and _ozon_cache[1]:
        raw_items = _ozon_cache[1]
    else:
        raw_items = []
        async with _http_client(timeout=10.0) as client:
            for page in (1, 2):
                try:
                    resp = await client.get("https://job-api.ozon.ru/v2/vacancy", params={"limit": 100, "page": page})
                    if resp.status_code == 200:
                        batch = (resp.json() or {}).get("items") or []
                        raw_items.extend(batch)
                        if len(batch) < 90:
                            break
                except Exception:
                    break
        if raw_items:
            _ozon_cache = (now, raw_items)

    tokens = expand_tokens_fn(search) if (search and expand_tokens_fn) else [t.lower() for t in re.split(r"[\s,/|]+", search or "") if len(t) >= 2]
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for o in raw_items:
        wf_raw = " ".join(str(x) for x in (o.get("workFormat") or [])).lower()
        wf = []
        if "удал" in wf_raw or "remote" in wf_raw:
            wf.append("remote")
        if "гибрид" in wf_raw or "hybrid" in wf_raw:
            wf.append("hybrid")
        if not wf or "офис" in wf_raw:
            if not wf:
                wf.append("onsite")
        if want_remote_only and "remote" not in wf:
            continue
        title = str(o.get("title") or "")
        dept = str(o.get("department") or "Ozon")
        roles = " ".join(str(r.get("title") or "") for r in (o.get("professionalRoles") or []) if isinstance(r, dict))
        sc = _match_tokens_score(tokens, title, f"{title} {dept} {roles} {o.get('description') or ''}")
        if tokens and sc == 0:
            continue
        scored.append((sc, o))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, o in scored[:limit]:
        oid = o.get("hhId") or o.get("internalUuid") or o.get("title")
        vid = _stable_id(OZON_ID_BASE, oid)
        dept = str(o.get("department") or "Ozon").strip()
        company = dept if "ozon" in dept.lower() else f"Ozon · {dept}"
        wf_raw = " ".join(str(x) for x in (o.get("workFormat") or [])).lower()
        wf = []
        if "удал" in wf_raw or "remote" in wf_raw:
            wf.append("remote")
        if "гибрид" in wf_raw or "hybrid" in wf_raw:
            wf.append("hybrid")
        if not wf:
            wf = ["onsite"]
        city = str(o.get("city") or "").strip()
        exp = str(o.get("experience") or "").strip()
        url = (o.get("externalLink") or "").strip() or (f"https://job.ozon.ru/vacancy/{o.get('hhId')}/" if o.get("hhId") else "https://job.ozon.ru/vacancy/")
        desc = strip_html_clean(o.get("description") or "") or f"{company}. Формат: {', '.join(o.get('workFormat') or [])}. Опыт: {exp or 'уточняется'}. Город: {city or 'Россия'}."

        items.append(
            {
                "id": vid,
                "slug": f"ozon-{oid}",
                "title": o.get("title") or "Вакансия Ozon",
                "company_title": company,
                "source": "ru_companies",
                "source_secondary": "ru_companies",
                "source_label": "Ozon Job",
                "work_format": wf,
                "work_type": "fulltime",
                "grades": _detect_grades(f"{o.get('title') or ''} {o.get('grade') or ''} {exp}"),
                "tags": ["Ozon", dept] + ([exp] if exp else []),
                "main_stack": [],
                "salary": None,
                "salary_usd": None,
                "salary_display": None,
                "english_level": None,
                "vacancy_language": "ru",
                "regions": ["Россия"] + ([city] if city else []),
                "cities": [city] if city else [],
                "remote_type": "russia" if "remote" in wf else None,
                "remote_restrictions": [],
                "tldr": desc[:280],
                "description_html": f"<p>{html.escape(desc)}</p>",
                "description_text": desc,
                "hirify_url": url,
                "apply_url": url,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": None,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


async def search_sber_jobs(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 15,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    global _sber_cache
    now = time.time()
    if now - _sber_cache[0] < 600 and _sber_cache[1]:
        raw_items = _sber_cache[1]
    else:
        raw_items = []
        async with _http_client(timeout=12.0) as client:
            for skip in (0, 100):
                try:
                    resp = await client.get(
                        "https://rabota.sber.ru/public/app-candidate-public-api-gateway/api/v1/publications",
                        params={"skip": skip, "take": 100},
                    )
                    if resp.status_code == 200:
                        batch = ((resp.json() or {}).get("data") or {}).get("vacancies") or []
                        raw_items.extend(batch)
                        if len(batch) < 90:
                            break
                except Exception:
                    break
        if raw_items:
            _sber_cache = (now, raw_items)

    tokens = expand_tokens_fn(search) if (search and expand_tokens_fn) else [t.lower() for t in re.split(r"[\s,/|]+", search or "") if len(t) >= 2]
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for v in raw_items:
        title = str(v.get("title") or "")
        spec = str(v.get("specialization") or "")
        intro = str(v.get("introduction") or "")
        duties = str(v.get("duties") or "")
        reqs = str(v.get("requirements") or "")
        conds = str(v.get("conditions") or "")
        full_txt = "\n\n".join(x for x in (intro, duties, reqs, conds) if x)
        fl = full_txt.lower()
        wf = []
        if any(k in fl for k in ("удален", "удалён", "remote")):
            wf.append("remote")
        if "гибрид" in fl or "hybrid" in fl:
            wf.append("hybrid")
        if not wf:
            wf = ["hybrid"]
        if want_remote_only and "remote" not in wf:
            continue
        sc = _match_tokens_score(tokens, title, f"{title} {spec} {full_txt[:800]}")
        if tokens and sc == 0:
            continue
        scored.append((sc, v))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, v in scored[:limit]:
        iid = v.get("internalId") or v.get("requisitionId") or v.get("title")
        vid = _stable_id(SBER_ID_BASE, iid)
        comp = str(v.get("company") or "Сбер").strip()
        full_txt = "\n\n".join(
            str(v.get(k) or "").strip()
            for k in ("introduction", "duties", "requirements", "conditions")
            if v.get(k)
        )
        fl = full_txt.lower()
        wf = []
        if any(k in fl for k in ("удален", "удалён", "remote")):
            wf.append("remote")
        if "гибрид" in fl or "hybrid" in fl:
            wf.append("hybrid")
        if not wf:
            wf = ["hybrid"]
        city = str(v.get("city") or "").strip()
        url = f"https://rabota.sber.ru/search/{v.get('internalId')}" if v.get("internalId") else "https://rabota.sber.ru/search"

        sal_disp = None
        sal_usd = None
        smin = v.get("salary_min") or v.get("salaryMin")
        smax = v.get("salary_max") or v.get("salaryMax")
        if smin and smax:
            sal_disp = f"{int(smin):,} – {int(smax):,} ₽".replace(",", " ")
            sal_usd = int(int(smin) / 95)
        elif smin:
            sal_disp = f"от {int(smin):,} ₽".replace(",", " ")
            sal_usd = int(int(smin) / 95)

        items.append(
            {
                "id": vid,
                "slug": f"sber-{iid}",
                "title": v.get("title") or "Вакансия Сбер",
                "company_title": comp,
                "source": "ru_companies",
                "source_secondary": "ru_companies",
                "source_label": "Сбер Карьера",
                "work_format": wf,
                "work_type": "fulltime",
                "grades": _detect_grades(f"{v.get('title') or ''} {reqs_preview(full_txt)}"),
                "tags": ["Сбер", str(v.get("specialization") or "").split(":")[0].strip()][:4],
                "main_stack": [],
                "salary": None,
                "salary_usd": sal_usd,
                "salary_display": sal_disp,
                "english_level": None,
                "vacancy_language": "ru",
                "regions": ["Россия"] + ([city] if city else []),
                "cities": [city] if city else [],
                "remote_type": "russia" if "remote" in wf else None,
                "remote_restrictions": [],
                "tldr": full_txt[:280],
                "description_html": f"<p>{html.escape(full_txt).replace(chr(10), '<br>')}</p>",
                "description_text": full_txt,
                "hirify_url": url,
                "apply_url": url,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": v.get("publicationDate"),
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


def reqs_preview(txt: str) -> str:
    return (txt or "")[:500]


async def search_ru_companies(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 18,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    """Объединённый прямой поиск по карьерным API российских тех-компаний (Яндекс, Ozon, Сбер)."""
    per_co = max(4, (limit // 3) + 2)
    results = await asyncio.gather(
        search_yandex_jobs(search=search, work_format=work_format, limit=per_co, expand_tokens_fn=expand_tokens_fn),
        search_ozon_jobs(search=search, work_format=work_format, limit=per_co, expand_tokens_fn=expand_tokens_fn),
        search_sber_jobs(search=search, work_format=work_format, limit=per_co, expand_tokens_fn=expand_tokens_fn),
        return_exceptions=True,
    )
    buckets: List[List[Dict[str, Any]]] = []
    total = 0
    for r in results:
        if isinstance(r, dict):
            its = r.get("items") or []
            if its:
                buckets.append(its)
            total += int(r.get("total") or 0)
    # Round-robin интерливинг, чтобы в топ попадали лучшие вакансии с КАЖДОЙ СНГ-площадки
    items: List[Dict[str, Any]] = []
    idx = 0
    while len(items) < limit and buckets:
        progressed = False
        for b in buckets:
            if idx < len(b):
                items.append(b[idx])
                progressed = True
                if len(items) >= limit:
                    break
        if not progressed:
            break
        idx += 1
    return {"items": items[:limit], "total": total, "warning": None}


# ==================== 2.5. ПРЯМЫЕ GAMEDEV И СНГ (CIS) УДАЛЁННЫЕ ПЛОЩАДКИ ====================

async def search_ingamejob(
    search: str = "",
    limit: int = 20,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    """Прямой парсинг InGameJob (https://ingamejob.com/ru/jobs?remote=1) — главная РФ/СНГ/Global GameDev-площадка."""
    global _ingamejob_cache
    now = time.time()
    if now - _ingamejob_cache[0] < 600 and _ingamejob_cache[1]:
        raw_jobs = _ingamejob_cache[1]
    else:
        raw_jobs = []
        seen_urls = set()
        async with _http_client(timeout=12.0) as client:
            for page in (1, 2):
                try:
                    resp = await client.get(
                        "https://ingamejob.com/ru/jobs",
                        params={"remote": "1", "page": str(page)},
                    )
                    if resp.status_code != 200:
                        break
                    doc = lxml_html.fromstring(resp.text)
                    links = doc.xpath("//a[contains(@href, '/ru/job/') or contains(@href, '/en/job/')]")
                    for a in links:
                        href = (a.get("href") or "").strip()
                        if not href:
                            continue
                        full_url = f"https://ingamejob.com{href}" if href.startswith("/") else href
                        full_url = full_url.split("?")[0].rstrip("/")
                        if full_url in seen_urls:
                            continue
                        card = a.getparent()
                        for _ in range(4):
                            if card is not None and len(card.text_content().strip()) < 45:
                                card = card.getparent()
                        raw_parts = [
                            ln.strip()
                            for ln in (card.text_content() if card is not None else a.text_content()).splitlines()
                            if ln.strip()
                        ]
                        parts = [p for p in raw_parts if p.lower() not in ("premium", "hot", "top", "new", "featured")]
                        if not parts:
                            continue
                        title = parts[0][:120]
                        if len(title) < 3:
                            continue
                        seen_urls.add(full_url)
                        company = parts[1][:70] if len(parts) > 1 else "GameDev Studio (InGameJob)"
                        location = parts[2][:90] if len(parts) > 2 else "Удалённая работа"
                        meta = " · ".join(parts[2:6])
                        raw_jobs.append(
                            {
                                "url": full_url,
                                "title": title,
                                "company": company,
                                "location": location,
                                "meta": meta,
                            }
                        )
                except Exception:
                    break
        if raw_jobs:
            _ingamejob_cache = (now, raw_jobs)

    tokens = expand_tokens_fn(search) if (search and expand_tokens_fn) else [t.lower() for t in re.split(r"[\s,/|]+", search or "") if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['meta']}")
        if tokens and sc == 0:
            continue
        scored.append((sc, j))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id(INGAMEJOB_ID_BASE, j["url"])
        tldr = f"InGameJob (GameDev) · {j['company']} · {j['meta']}"
        items.append(
            {
                "id": vid,
                "slug": f"ingamejob-{vid - INGAMEJOB_ID_BASE}",
                "title": j["title"],
                "company_title": j["company"],
                "source": "gamedev",
                "source_secondary": "gamedev",
                "source_label": "InGameJob (GameDev)",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": _detect_grades(j["title"] + " " + j["meta"]),
                "tags": ["GameDev", "InGameJob", "Удалёнка"],
                "main_stack": ["GameDev"],
                "salary": None,
                "salary_usd": None,
                "salary_display": None,
                "english_level": "b2" if not re.search(r"[а-яё]", j["title"], re.I) else None,
                "vacancy_language": "ru" if re.search(r"[а-яё]", j["title"] + " " + j["meta"], re.I) else "en",
                "regions": [j["location"] or "Удалённо / СНГ"],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": [],
                "tldr": tldr[:280],
                "description_html": f"<p>{html.escape(tldr)}</p>",
                "description_text": tldr,
                "hirify_url": j["url"],
                "apply_url": j["url"],
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": None,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


async def fetch_ingamejob_detail(url: str) -> Dict[str, Any]:
    """Подгружает полное описание вакансии со страницы InGameJob."""
    async with _http_client(timeout=10.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        doc = lxml_html.fromstring(resp.text)
    nodes = doc.xpath("//div[contains(@class,'job-description') or contains(@class,'vacancy-description') or @itemprop='description']")
    desc_html = lxml_html.tostring(nodes[0], encoding="unicode") if nodes else ""
    desc_text = strip_html_clean(desc_html)
    return {"description_html": desc_html, "description_text": desc_text}


async def search_remotegamejobs(
    search: str = "",
    limit: int = 20,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Прямой парсинг RemoteGameJobs (https://remotegamejobs.com/) — удалённый GameDev."""
    global _remotegamejobs_cache
    now = time.time()
    if now - _remotegamejobs_cache[0] < 600 and _remotegamejobs_cache[1]:
        raw_jobs = _remotegamejobs_cache[1]
    else:
        raw_jobs = []
        seen = set()
        async with _http_client(timeout=12.0) as client:
            resp = await client.get("https://remotegamejobs.com/")
            resp.raise_for_status()
            doc = lxml_html.fromstring(resp.text)
        for a in doc.xpath("//a[contains(@href, '/jobs/')]"):
            href = (a.get("href") or "").strip()
            if not href or href in seen:
                continue
            full_url = f"https://remotegamejobs.com{href}" if href.startswith("/") else href
            parts = [
                ln.strip()
                for ln in a.text_content().splitlines()
                if ln.strip() and ln.strip().lower() not in ("new", "featured", "hot")
            ]
            if len(parts) < 2:
                continue
            seen.add(href)
            title = parts[0][:120]
            company = parts[1][:70]
            loc = parts[2][:80] if len(parts) > 2 else "Remote"
            cat = parts[3][:45] if len(parts) > 3 else "GameDev"
            sal = next((p for p in parts if ("$" in p or "€" in p or "£" in p) and "not listed" not in p.lower()), None)
            raw_jobs.append({"url": full_url, "title": title, "company": company, "location": loc, "category": cat, "salary": sal, "meta": " · ".join(parts[2:])})
        if raw_jobs:
            _remotegamejobs_cache = (now, raw_jobs)

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['category']} {j['meta']}")
        if tokens and sc == 0:
            continue
        scored.append((sc, j))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id(REMOTEGAMEJOBS_ID_BASE, j["url"])
        loc = j["location"] or "Remote"
        restrictions = [] if any(k in loc.lower() for k in ("worldwide", "anywhere", "remote", "europe", "cis", "uzbekistan", "kazakhstan", "georgia", "armenia", "cyprus")) and "united states" not in loc.lower() else [loc]
        tldr = f"RemoteGameJobs · {j['company']} · {j['meta']}"
        items.append(
            {
                "id": vid,
                "slug": f"rgj-{vid - REMOTEGAMEJOBS_ID_BASE}",
                "title": j["title"],
                "company_title": j["company"],
                "source": "gamedev",
                "source_secondary": "gamedev",
                "source_label": "RemoteGameJobs",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": _detect_grades(j["title"] + " " + j["meta"]),
                "tags": ["GameDev", j["category"], "Remote"],
                "main_stack": ["GameDev", j["category"]],
                "salary": None,
                "salary_usd": None,
                "salary_display": j["salary"],
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": [loc],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": restrictions,
                "tldr": tldr[:280],
                "description_html": f"<p>{html.escape(tldr)}</p>",
                "description_text": tldr,
                "hirify_url": j["url"],
                "apply_url": j["url"],
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": None,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


async def search_gamejobs(
    search: str = "",
    limit: int = 20,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Прямой парсинг GameJobs.co (https://gamejobs.co/?w=remote) — 100+ свежих удалённых GameDev вакансий."""
    global _gamejobs_cache
    now = time.time()
    if now - _gamejobs_cache[0] < 600 and _gamejobs_cache[1]:
        raw_jobs = _gamejobs_cache[1]
    else:
        raw_jobs = []
        seen = set()
        async with _http_client(timeout=12.0) as client:
            resp = await client.get("https://gamejobs.co/", params={"w": "remote"})
            resp.raise_for_status()
            doc = lxml_html.fromstring(resp.text)
        for row in doc.xpath("//div[contains(@class,'job')]"):
            a_els = row.xpath(".//a[@href]")
            if not a_els:
                continue
            href = (a_els[0].get("href") or "").strip()
            if not href or href in seen or href.startswith("#") or "login" in href:
                continue
            full_url = f"https://gamejobs.co{href}" if href.startswith("/") else href
            title = (a_els[0].text_content() or "").strip()
            if len(title) < 3:
                continue
            seen.add(href)
            # Компания обычно во второй ссылке или в slug "-at-<Company>"
            company = ""
            if len(a_els) > 1:
                c_txt = (a_els[1].text_content() or "").strip()
                if c_txt and c_txt.lower() not in ("save", "☆ save", "remote"):
                    company = c_txt
            if not company and "-at-" in href:
                company = href.split("-at-", 1)[1].replace("-", " ").strip().title()
            if not company:
                company = "GameDev Studio (GameJobs.co)"
            full_txt = " ".join(row.text_content().split()).replace("☆ Save", "").strip()
            raw_jobs.append({"url": full_url, "title": title[:120], "company": company[:70], "meta": full_txt[:220]})
        if raw_jobs:
            _gamejobs_cache = (now, raw_jobs)

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['meta']}")
        if tokens and sc == 0:
            continue
        scored.append((sc, j))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id(GAMEJOBS_ID_BASE, j["url"])
        items.append(
            {
                "id": vid,
                "slug": f"gamejobs-{vid - GAMEJOBS_ID_BASE}",
                "title": j["title"],
                "company_title": j["company"],
                "source": "gamedev",
                "source_secondary": "gamedev",
                "source_label": "GameJobs.co",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": _detect_grades(j["title"]),
                "tags": ["GameDev", "GameJobs.co", "Remote"],
                "main_stack": ["GameDev"],
                "salary": None,
                "salary_usd": None,
                "salary_display": None,
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": ["Remote · GameDev"],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": [],
                "tldr": j["meta"],
                "description_html": f"<p>{html.escape(j['meta'])}</p>",
                "description_text": j["meta"],
                "hirify_url": j["url"],
                "apply_url": j["url"],
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": None,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


async def search_gamedev_boards(
    search: str = "",
    limit: int = 20,
    expand_tokens_fn=None,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Объединённый поиск по профильным удалённым GameDev-площадкам (InGameJob + RemoteGameJobs + GameJobs.co)."""
    per = max(6, (limit // 3) + 3)
    results = await asyncio.gather(
        search_ingamejob(search=search, limit=per, expand_tokens_fn=expand_tokens_fn),
        search_remotegamejobs(search=search, limit=per, translate_en_fn=translate_en_fn),
        search_gamejobs(search=search, limit=per, translate_en_fn=translate_en_fn),
        return_exceptions=True,
    )
    buckets: List[List[Dict[str, Any]]] = []
    total = 0
    for r in results:
        if isinstance(r, dict):
            its = r.get("items") or []
            if its:
                buckets.append(its)
            total += int(r.get("total") or 0)
    # Round-robin интерливинг, чтобы в топ попадали лучшие вакансии с КАЖДОЙ СНГ-площадки
    items: List[Dict[str, Any]] = []
    idx = 0
    while len(items) < limit and buckets:
        progressed = False
        for b in buckets:
            if idx < len(b):
                items.append(b[idx])
                progressed = True
                if len(items) >= limit:
                    break
        if not progressed:
            break
        idx += 1
    return {"items": items[:limit], "total": total, "warning": None}


async def search_devby_jobs(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 20,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    """Прямой парсинг jobs.devby.io — главная IT-площадка Беларуси / СНГ с USD-вилками и удалёнкой."""
    global _devby_cache
    now = time.time()
    if now - _devby_cache[0] < 600 and _devby_cache[1]:
        raw_jobs = _devby_cache[1]
    else:
        raw_jobs = []
        seen = set()
        async with _http_client(timeout=12.0) as client:
            resp = await client.get("https://jobs.devby.io/")
            resp.raise_for_status()
            doc = lxml_html.fromstring(resp.text)
        for card in doc.xpath("//div[contains(@class,'vacancies-list-item')]"):
            a_els = card.xpath(".//a[contains(@href,'/vacancies/')]")
            if not a_els:
                continue
            href = (a_els[0].get("href") or "").strip()
            if not href or href in seen:
                continue
            seen.add(href)
            full_url = f"https://jobs.devby.io{href}" if href.startswith("/") else href
            title_el = card.xpath(".//*[contains(@class,'vacancies-list-item__position')]")
            title = (title_el[0].text_content() if title_el else a_els[0].text_content()).strip()
            title = re.sub(r"\s+", " ", title)
            if len(title) < 3:
                continue
            comp_el = card.xpath(".//*[contains(@class,'vacancies-list-item__company')]")
            company = (comp_el[0].text_content().strip() if comp_el else "IT Компания (Dev.by)")
            sal_el = card.xpath(".//*[contains(@class,'vacancies-list-item__salary')]")
            salary = re.sub(r"\s+", " ", sal_el[0].text_content()).strip() if sal_el else None
            full_txt = re.sub(r"\s+", " ", card.text_content()).strip()
            raw_jobs.append({"url": full_url, "title": title[:120], "company": company[:70], "salary": salary, "meta": full_txt[:260]})
        if raw_jobs:
            _devby_cache = (now, raw_jobs)

    tokens = expand_tokens_fn(search) if (search and expand_tokens_fn) else [t.lower() for t in re.split(r"[\s,/|]+", search or "") if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['meta']}")
        if tokens and sc == 0:
            continue
        scored.append((sc, j))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id(DEVBY_ID_BASE, j["url"])
        ml = j["meta"].lower()
        wf = ["remote"] if any(k in ml for k in ("удален", "удалён", "remote", "дистанц")) else ["remote", "hybrid"]
        sal_usd = None
        if j["salary"]:
            m_n = re.search(r"(\d[\d\s]{2,6})", j["salary"])
            if m_n and ("$" in j["salary"] or "usd" in j["salary"].lower()):
                try:
                    sal_usd = int(re.sub(r"\s+", "", m_n.group(1)))
                except Exception:
                    pass
        items.append(
            {
                "id": vid,
                "slug": f"devby-{vid - DEVBY_ID_BASE}",
                "title": j["title"],
                "company_title": j["company"],
                "source": "cis",
                "source_secondary": "cis",
                "source_label": "Dev.by (СНГ)",
                "work_format": wf,
                "work_type": "fulltime",
                "grades": _detect_grades(j["title"] + " " + j["meta"]),
                "tags": ["СНГ", "Dev.by", "Беларусь/Remote"],
                "main_stack": [],
                "salary": None,
                "salary_usd": sal_usd,
                "salary_display": j["salary"],
                "english_level": None,
                "vacancy_language": "ru" if re.search(r"[а-яё]", j["title"] + " " + j["meta"], re.I) else "en",
                "regions": ["СНГ / Беларусь / Удалёнка"],
                "cities": ["Минск"] if "минск" in ml else [],
                "remote_type": "worldwide",
                "remote_restrictions": [],
                "tldr": j["meta"],
                "description_html": f"<p>{html.escape(j['meta'])}</p>",
                "description_text": j["meta"],
                "hirify_url": j["url"],
                "apply_url": j["url"],
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": None,
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


async def search_djinni_jobs(
    search: str = "",
    limit: int = 20,
    expand_tokens_fn=None,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Прямой RSS-поток Djinni.co (https://djinni.co/jobs/rss/) — 100 свежих СНГ/Европа/Worldwide Remote вакансий."""
    global _djinni_cache
    now = time.time()
    if now - _djinni_cache[0] < 600 and _djinni_cache[1]:
        raw_jobs = _djinni_cache[1]
    else:
        raw_jobs = []
        async with _http_client(timeout=12.0) as client:
            resp = await client.get("https://djinni.co/jobs/rss/")
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
        for it in root.findall(".//item")[:100]:
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or it.findtext("guid") or "").strip()
            desc_html = it.findtext("description") or ""
            desc_text = strip_html_clean(desc_html)
            cat = (it.findtext("category") or "IT / Product").strip()
            pub_iso = _parse_rfc822_iso(it.findtext("pubDate"))
            if title and link:
                raw_jobs.append({"title": title, "url": link, "desc_html": desc_html, "desc_text": desc_text, "category": cat, "published_at": pub_iso})
        if raw_jobs:
            _djinni_cache = (now, raw_jobs)

    tokens = set()
    if search.strip():
        if expand_tokens_fn:
            tokens.update(expand_tokens_fn(search))
        if translate_en_fn:
            en_q = translate_en_fn(search)
            tokens.update(t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2)
        else:
            tokens.update(t.lower() for t in re.split(r"[\s,/]+", search) if len(t) >= 2)
    tok_list = list(tokens)

    scored = []
    for j in raw_jobs:
        sc = _match_tokens_score(tok_list, j["title"], f"{j['title']} {j['category']} {j['desc_text'][:600]}")
        if tok_list and sc == 0:
            continue
        scored.append((sc, j))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id(DJINNI_ID_BASE, j["url"])
        sal_disp = None
        sal_usd = None
        m_sal = re.search(r"(\$\s*\d[\d\s,]*(?:\s*[–-]\s*\$?\s*\d[\d\s,]*)?)", j["title"] + " " + j["desc_text"][:300])
        if m_sal:
            sal_disp = m_sal.group(1).strip()
            m_n = re.search(r"(\d[\d,]{2,6})", sal_disp)
            if m_n:
                try:
                    sal_usd = int(m_n.group(1).replace(",", ""))
                except Exception:
                    pass
        items.append(
            {
                "id": vid,
                "slug": f"djinni-{vid - DJINNI_ID_BASE}",
                "title": j["title"][:120],
                "company_title": "Djinni (СНГ / Европа Remote)",
                "source": "cis",
                "source_secondary": "cis",
                "source_label": "Djinni (СНГ/EU)",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": _detect_grades(j["title"] + " " + j["desc_text"][:500]),
                "tags": ["СНГ/EU", "Djinni", j["category"]],
                "main_stack": [j["category"]],
                "salary": None,
                "salary_usd": sal_usd,
                "salary_display": sal_disp,
                "english_level": "b2",
                "vacancy_language": "en" if len(re.findall(r"[а-яё]", j["desc_text"][:400], re.I)) < 15 else "ru",
                "regions": ["СНГ / Восточная Европа / Remote"],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": [],
                "tldr": j["desc_text"][:280],
                "description_html": j["desc_html"],
                "description_text": j["desc_text"],
                "hirify_url": j["url"],
                "apply_url": j["url"],
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": j["published_at"],
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


async def search_remocate_app(
    search: str = "",
    limit: int = 20,
    expand_tokens_fn=None,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Прямой парсинг Remocate.app (https://remocate.app/) — удалёнка и стартапы для СНГ / Мир."""
    global _remocate_cache
    now = time.time()
    if now - _remocate_cache[0] < 600 and _remocate_cache[1]:
        raw_jobs = _remocate_cache[1]
    else:
        raw_jobs = []
        seen = set()
        async with _http_client(timeout=12.0) as client:
            resp = await client.get("https://remocate.app/")
            resp.raise_for_status()
            doc = lxml_html.fromstring(resp.text)
        for a in doc.xpath("//a[starts-with(@href, '/jobs/')]"):
            href = (a.get("href") or "").strip().split("?")[0]
            if not href or href in seen or len(href) < 8:
                continue
            parts = [p.strip() for p in a.itertext() if p and p.strip()]
            clean_parts = [p for p in parts if not any(bad in p.lower() for bad in ("featured", "ago")) and len(p) >= 2]
            if not clean_parts:
                continue
            seen.add(href)
            title = clean_parts[0][:120]
            company = clean_parts[1][:70] if len(clean_parts) > 1 else "Remocate Company"
            meta = " · ".join(clean_parts[2:6])
            raw_jobs.append({
                "url": f"https://remocate.app{href}",
                "title": title,
                "company": company,
                "meta": meta,
            })
        if raw_jobs:
            _remocate_cache = (now, raw_jobs)

    tokens = set()
    if search.strip():
        if expand_tokens_fn:
            tokens.update(expand_tokens_fn(search))
        if translate_en_fn:
            tokens.update(t.lower() for t in re.split(r"[\s,/]+", translate_en_fn(search)) if len(t) >= 2)
    tok_list = list(tokens)
    scored = []
    for j in raw_jobs:
        sc = _match_tokens_score(tok_list, j["title"], f"{j['title']} {j['company']} {j['meta']}")
        if tok_list and sc == 0:
            continue
        scored.append((sc, j))
    scored.sort(key=lambda x: x[0], reverse=True)

    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id_bucket(REMOCATE_ID_BASE, j["url"])
        tldr = f"Remocate · {j['company']} · {j['meta']}"
        items.append({
            "id": vid,
            "slug": f"remocate-{vid - REMOCATE_ID_BASE}",
            "title": j["title"],
            "company_title": j["company"],
            "source": "cis",
            "source_secondary": "cis",
            "source_label": "Remocate.app",
            "work_format": ["remote"],
            "work_type": "fulltime",
            "grades": _detect_grades(j["title"] + " " + j["meta"]),
            "tags": ["СНГ/Remote", "Remocate", "Стартапы"],
            "main_stack": [],
            "salary": None,
            "salary_usd": None,
            "salary_display": None,
            "english_level": "b2",
            "vacancy_language": "ru" if re.search(r"[а-яё]", j["title"] + " " + j["meta"], re.I) else "en",
            "regions": ["СНГ / Worldwide Remote"],
            "cities": [],
            "remote_type": "worldwide",
            "remote_restrictions": [],
            "tldr": tldr[:280],
            "description_html": f"<p>{html.escape(tldr)}</p>",
            "description_text": tldr,
            "hirify_url": j["url"],
            "apply_url": j["url"],
            "can_apply_directly": False,
            "hirify_score": None,
            "published_at": None,
            "is_scam": False,
        })
    return {"items": items, "total": len(scored), "warning": None}


async def search_vseti_app(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 20,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    """Прямой парсинг Vseti.app (https://vseti.app/) — IT/Digital стартапы и компании РФ / СНГ."""
    global _vseti_cache
    now = time.time()
    if now - _vseti_cache[0] < 600 and _vseti_cache[1]:
        raw_jobs = _vseti_cache[1]
    else:
        raw_jobs = []
        seen = set()
        async with _http_client(timeout=12.0) as client:
            resp = await client.get("https://vseti.app/")
            resp.raise_for_status()
            doc = lxml_html.fromstring(resp.text)
        for a in doc.xpath("//a[starts-with(@href, '/jobs/') and not(contains(@href, '#'))]"):
            href = (a.get("href") or "").strip().split("?")[0]
            if not href or href in seen or len(href) < 12:
                continue
            card = a.getparent()
            for _ in range(4):
                if card is not None and len(card.text_content().strip()) < 65:
                    card = card.getparent()
            if card is None:
                continue
            seen.add(href)
            chunks = [c.strip() for c in card.itertext() if c and c.strip()]
            chunks = [c for c in chunks if c.lower() not in ("поделиться", "пожаловаться", "недавно", "сегодня", "вчера")]
            if len(chunks) < 2:
                continue
            company = chunks[0][:70]
            title = chunks[1][:120]
            if len(title) < 4 and len(chunks) > 2:
                title = chunks[2][:120]
            desc = " ".join(chunks[2:8])[:600]
            full_blob = " ".join(chunks)[:700]
            raw_jobs.append({
                "url": f"https://vseti.app{href}",
                "title": title,
                "company": company,
                "desc": desc or full_blob,
                "blob": full_blob,
            })
        if raw_jobs:
            _vseti_cache = (now, raw_jobs)

    tokens = expand_tokens_fn(search) if (search and expand_tokens_fn) else [t.lower() for t in re.split(r"[\s,/|]+", search or "") if len(t) >= 2]
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)
    scored = []
    for j in raw_jobs:
        bl = j["blob"].lower()
        wf = []
        if any(k in bl for k in ("удален", "удалён", "remote")):
            wf.append("remote")
        if "гибрид" in bl or "hybrid" in bl:
            wf.append("hybrid")
        if not wf:
            wf = ["remote"]
        if want_remote_only and "remote" not in wf:
            continue
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['desc']}")
        if tokens and sc == 0:
            continue
        scored.append((sc, wf, j))
    scored.sort(key=lambda x: x[0], reverse=True)

    items: List[Dict[str, Any]] = []
    for _, wf, j in scored[:limit]:
        vid = _stable_id_bucket(VSETI_ID_BASE, j["url"])
        tgs = _extract_telegrams(j["blob"])
        ems = _extract_emails_from_text(j["blob"])
        items.append({
            "id": vid,
            "slug": f"vseti-{vid - VSETI_ID_BASE}",
            "title": j["title"],
            "company_title": j["company"],
            "source": "cis",
            "source_secondary": "cis",
            "source_label": "ВСЕТИ (СНГ)",
            "work_format": wf,
            "work_type": "fulltime",
            "grades": _detect_grades(j["title"] + " " + j["desc"]),
            "tags": ["ВСЕТИ", "СНГ/РФ", "IT/Digital"],
            "main_stack": [],
            "salary": None,
            "salary_usd": None,
            "salary_display": None,
            "english_level": None,
            "vacancy_language": "ru",
            "regions": ["РФ / СНГ"],
            "cities": ["Москва"] if "москв" in j["blob"].lower() else [],
            "remote_type": "russia" if "remote" in wf else None,
            "remote_restrictions": [],
            "tldr": j["desc"][:280],
            "description_html": f"<p>{html.escape(j['desc'])}</p>",
            "description_text": j["desc"],
            "hirify_url": j["url"],
            "apply_url": j["url"],
            "can_apply_directly": False,
            "hirify_score": None,
            "published_at": None,
            "is_scam": False,
            "direct_telegrams": tgs,
            "direct_emails": ems,
        })
    return {"items": items, "total": len(scored), "warning": None}


async def search_budu_jobs(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 20,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    """Прямой парсинг Budu.jobs (https://budu.jobs/vacancies) — стартапы и digital РФ / СНГ."""
    global _budu_cache
    now = time.time()
    if now - _budu_cache[0] < 600 and _budu_cache[1]:
        raw_jobs = _budu_cache[1]
    else:
        raw_jobs = []
        seen = set()
        async with _http_client(timeout=12.0) as client:
            resp = await client.get("https://budu.jobs/vacancies")
            resp.raise_for_status()
            doc = lxml_html.fromstring(resp.text)
        for a in doc.xpath("//a[contains(@href, '/vacancy/')]"):
            href = (a.get("href") or "").strip().split("?")[0]
            if not href:
                continue
            full_url = f"https://budu.jobs{href}" if href.startswith("/") else href
            if full_url in seen:
                continue
            chunks = [c.strip() for c in a.itertext() if c and c.strip()]
            if len(chunks) < 2:
                continue
            seen.add(full_url)
            company = chunks[0][:70]
            title = chunks[1][:120]
            desc = " ".join(chunks[2:6])[:600]
            full_blob = " ".join(chunks)[:700]
            sal = next((c for c in chunks if ("₽" in c or "$" in c or "€" in c) and "на собеседовании" not in c.lower()), None)
            raw_jobs.append({"url": full_url, "title": title, "company": company, "desc": desc, "salary": sal, "blob": full_blob})
        if raw_jobs:
            _budu_cache = (now, raw_jobs)

    tokens = expand_tokens_fn(search) if (search and expand_tokens_fn) else [t.lower() for t in re.split(r"[\s,/|]+", search or "") if len(t) >= 2]
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)
    scored = []
    for j in raw_jobs:
        bl = j["blob"].lower()
        wf = []
        if any(k in bl for k in ("удален", "удалён", "remote")):
            wf.append("remote")
        if "гибрид" in bl:
            wf.append("hybrid")
        if not wf:
            wf = ["hybrid"]
        if want_remote_only and "remote" not in wf:
            continue
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['desc']}")
        if tokens and sc == 0:
            continue
        scored.append((sc, wf, j))
    scored.sort(key=lambda x: x[0], reverse=True)

    items: List[Dict[str, Any]] = []
    for _, wf, j in scored[:limit]:
        vid = _stable_id_bucket(BUDU_ID_BASE, j["url"])
        items.append({
            "id": vid,
            "slug": f"budu-{vid - BUDU_ID_BASE}",
            "title": j["title"],
            "company_title": j["company"],
            "source": "cis",
            "source_secondary": "cis",
            "source_label": "Budu.jobs",
            "work_format": wf,
            "work_type": "fulltime",
            "grades": _detect_grades(j["title"] + " " + j["desc"]),
            "tags": ["Budu.jobs", "СНГ/РФ", "Digital"],
            "main_stack": [],
            "salary": None,
            "salary_usd": None,
            "salary_display": j["salary"],
            "english_level": None,
            "vacancy_language": "ru",
            "regions": ["РФ / СНГ"],
            "cities": ["Москва"] if "москв" in j["blob"].lower() else [],
            "remote_type": "russia" if "remote" in wf else None,
            "remote_restrictions": [],
            "tldr": j["desc"][:280],
            "description_html": f"<p>{html.escape(j['desc'])}</p>",
            "description_text": j["desc"],
            "hirify_url": j["url"],
            "apply_url": j["url"],
            "can_apply_directly": False,
            "hirify_score": None,
            "published_at": None,
            "is_scam": False,
        })
    return {"items": items, "total": len(scored), "warning": None}


async def search_jobs_ge(
    search: str = "",
    limit: int = 20,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Прямой парсинг Jobs.ge IT (https://jobs.ge/en/?cid=6) — IT и Digital вакансии в Грузии / СНГ."""
    global _jobsge_cache
    now = time.time()
    if now - _jobsge_cache[0] < 600 and _jobsge_cache[1]:
        raw_jobs = _jobsge_cache[1]
    else:
        raw_jobs = []
        seen = set()
        async with _http_client(timeout=12.0) as client:
            resp = await client.get("https://jobs.ge/en/", params={"page": "1", "q": "", "cid": "6"})
            resp.raise_for_status()
            doc = lxml_html.fromstring(resp.text)
        for tr in doc.xpath("//tr[.//a[contains(@href, 'view=jobs&id=')]]"):
            job_as = tr.xpath(".//a[contains(@href, 'view=jobs&id=')]")
            comp_as = tr.xpath(".//a[contains(@href, 'view=client')]")
            if not job_as:
                continue
            href = (job_as[0].get("href") or "").strip()
            if not href or href in seen:
                continue
            title = " ".join(job_as[0].text_content().split()).strip()
            if len(title) < 3:
                continue
            seen.add(href)
            full_url = f"https://jobs.ge{href}" if href.startswith("/") else f"https://jobs.ge/en/{href.lstrip('/')}"
            company = " ".join(comp_as[0].text_content().split()).strip() if comp_as else "Georgia Tech Company"
            row_txt = " ".join(tr.text_content().split())[:220]
            raw_jobs.append({"url": full_url, "title": title[:120], "company": company[:70], "meta": row_txt})
        if raw_jobs:
            _jobsge_cache = (now, raw_jobs)

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['meta']}")
        if tokens and sc == 0:
            continue
        scored.append((sc, j))
    scored.sort(key=lambda x: x[0], reverse=True)

    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id_bucket(JOBSGE_ID_BASE, j["url"])
        tldr = f"Jobs.ge (Грузия / СНГ) · {j['company']} · {j['title']}"
        items.append({
            "id": vid,
            "slug": f"jobsge-{vid - JOBSGE_ID_BASE}",
            "title": j["title"],
            "company_title": j["company"],
            "source": "cis",
            "source_secondary": "cis",
            "source_label": "Jobs.ge (Грузия)",
            "work_format": ["remote", "hybrid"],
            "work_type": "fulltime",
            "grades": _detect_grades(j["title"]),
            "tags": ["Грузия", "СНГ", "Jobs.ge"],
            "main_stack": [],
            "salary": None,
            "salary_usd": None,
            "salary_display": None,
            "english_level": "b2",
            "vacancy_language": "en",
            "regions": ["Грузия / СНГ / Remote"],
            "cities": ["Тбилиси"],
            "remote_type": "worldwide",
            "remote_restrictions": [],
            "tldr": tldr[:280],
            "description_html": f"<p>{html.escape(tldr)}</p>",
            "description_text": tldr,
            "hirify_url": j["url"],
            "apply_url": j["url"],
            "can_apply_directly": False,
            "hirify_score": None,
            "published_at": None,
            "is_scam": False,
        })
    return {"items": items, "total": len(scored), "warning": None}


async def search_rabota_by(
    search: str = "",
    limit: int = 20,
    expand_tokens_fn=None,
) -> Dict[str, Any]:
    """Прямой живой поиск удалённых вакансий на Rabota.by (Беларусь / СНГ, без API-ключа)."""
    q = (search or "").strip() or "manager"
    cache_key = q.lower()
    now = time.time()
    if cache_key in _rabotaby_cache and (now - _rabotaby_cache[cache_key][0]) < 600:
        raw_jobs = _rabotaby_cache[cache_key][1]
    else:
        raw_jobs = []
        seen = set()
        async with _http_client(timeout=12.0) as client:
            resp = await client.get(
                "https://rabota.by/search/vacancy",
                params={"schedule": "remote", "text": q},
            )
            resp.raise_for_status()
            doc = lxml_html.fromstring(resp.text)
        for a in doc.xpath("//a[contains(@href, '/vacancy/') and not(contains(@href, 'vacancy_response'))]"):
            href = (a.get("href") or "").strip().split("?")[0]
            if not href or href in seen or not re.search(r"/vacancy/\d+", href):
                continue
            title = " ".join(a.text_content().split()).strip()
            if len(title) < 4:
                continue
            seen.add(href)
            card = a.getparent()
            for _ in range(5):
                if card is not None and len(card.text_content().strip()) < 70:
                    card = card.getparent()
            chunks = [c.strip() for c in (card.itertext() if card is not None else []) if c and c.strip()]
            full_txt = " ".join(chunks)[:400]
            sal = next((c for c in chunks if any(sym in c for sym in ("$", "USD", "EUR", "€", "₽", "BYN")) and re.search(r"\d", c)), None)
            comp_nodes = card.xpath(".//a[contains(@href, '/employer/')]") if card is not None else []
            company = " ".join(comp_nodes[0].text_content().split()).strip() if comp_nodes else "Компания (Rabota.by)"
            full_url = f"https://rabota.by{href}" if href.startswith("/") else href
            raw_jobs.append({"url": full_url, "title": title[:120], "company": company[:70], "salary": sal, "meta": full_txt})
        if raw_jobs:
            _rabotaby_cache[cache_key] = (now, raw_jobs)

    items: List[Dict[str, Any]] = []
    for j in raw_jobs[:limit]:
        vid = _stable_id_bucket(RABOTABY_ID_BASE, j["url"])
        tldr = f"Rabota.by (СНГ Remote) · {j['company']} · {j['meta'][:210]}"
        items.append({
            "id": vid,
            "slug": f"rabotaby-{vid - RABOTABY_ID_BASE}",
            "title": j["title"],
            "company_title": j["company"],
            "source": "cis",
            "source_secondary": "cis",
            "source_label": "Rabota.by (СНГ)",
            "work_format": ["remote"],
            "work_type": "fulltime",
            "grades": _detect_grades(j["title"] + " " + j["meta"]),
            "tags": ["СНГ", "Беларусь", "Удалёнка", "Rabota.by"],
            "main_stack": [],
            "salary": None,
            "salary_usd": None,
            "salary_display": j["salary"],
            "english_level": None,
            "vacancy_language": "ru",
            "regions": ["Беларусь / СНГ / Удалёнка"],
            "cities": [],
            "remote_type": "worldwide",
            "remote_restrictions": [],
            "tldr": tldr[:280],
            "description_html": f"<p>{html.escape(tldr)}</p>",
            "description_text": tldr,
            "hirify_url": j["url"],
            "apply_url": j["url"],
            "can_apply_directly": False,
            "hirify_score": None,
            "published_at": None,
            "is_scam": False,
        })
    return {"items": items, "total": len(raw_jobs), "warning": None}


async def search_cis_boards(
    search: str = "",
    work_format: Optional[List[str]] = None,
    limit: int = 24,
    expand_tokens_fn=None,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Объединённый поиск по 7 СНГ-площадкам (Dev.by, Djinni, Remocate.app, Vseti.app, Budu.jobs, Rabota.by, Jobs.ge)."""
    per = max(5, (limit // 4) + 2)
    results = await asyncio.gather(
        search_devby_jobs(search=search, work_format=work_format, limit=per, expand_tokens_fn=expand_tokens_fn),
        search_djinni_jobs(search=search, limit=per, expand_tokens_fn=expand_tokens_fn, translate_en_fn=translate_en_fn),
        search_remocate_app(search=search, limit=per, expand_tokens_fn=expand_tokens_fn, translate_en_fn=translate_en_fn),
        search_vseti_app(search=search, work_format=work_format, limit=per, expand_tokens_fn=expand_tokens_fn),
        search_budu_jobs(search=search, work_format=work_format, limit=per, expand_tokens_fn=expand_tokens_fn),
        search_rabota_by(search=search, limit=per, expand_tokens_fn=expand_tokens_fn),
        search_jobs_ge(search=search, limit=max(3, per // 2), translate_en_fn=translate_en_fn),
        return_exceptions=True,
    )
    buckets: List[List[Dict[str, Any]]] = []
    total = 0
    for r in results:
        if isinstance(r, dict):
            its = r.get("items") or []
            if its:
                buckets.append(its)
            total += int(r.get("total") or 0)
    # Round-robin интерливинг, чтобы в топ попадали лучшие вакансии с КАЖДОЙ СНГ-площадки
    items: List[Dict[str, Any]] = []
    idx = 0
    while len(items) < limit and buckets:
        progressed = False
        for b in buckets:
            if idx < len(b):
                items.append(b[idx])
                progressed = True
                if len(items) >= limit:
                    break
        if not progressed:
            break
        idx += 1
    return {"items": items[:limit], "total": total, "warning": None}


# ==================== 2.8. ПРЯМЫЕ ПЛОЩАДКИ УДАЛЁННЫХ СТАРТАПОВ (STARTUP.JOBS, HN, RWFA, RFJ, WEB3, JOBSPRESSO) ====================

def _split_at_title_company(raw_title: str, default_company: str) -> Tuple[str, str]:
    """Разбирает заголовки вида 'Role at Company' или 'Company: Role'."""
    t = html.unescape(raw_title or "").strip()
    if " at " in t:
        parts = t.rsplit(" at ", 1)
        if 2 <= len(parts[1].strip()) <= 65:
            return parts[0].strip()[:120], parts[1].strip()[:70]
    if ": " in t:
        c_part, r_part = t.split(": ", 1)
        if 2 <= len(c_part.strip()) <= 50:
            return r_part.strip()[:120], c_part.strip()[:70]
    return t[:120], default_company


async def _fetch_startup_rss_board(
    *,
    feed_url: str,
    cache_name: str,
    id_base: int,
    slug_prefix: str,
    source_label: str,
    default_company: str,
    search: str = "",
    limit: int = 20,
    translate_en_fn=None,
    strict_worldwide: bool = False,
) -> Dict[str, Any]:
    cache_map = {
        "startupjobs": "_startupjobs_cache",
        "rwfa": "_rwfa_cache",
        "rfj": "_rfj_cache",
        "cryptojobs": "_cryptojobs_cache",
        "jobspresso": "_jobspresso_cache",
    }
    g_key = cache_map[cache_name]
    now = time.time()
    cached_ts, cached_rows = globals()[g_key]
    if now - cached_ts < 600 and cached_rows:
        raw_jobs = cached_rows
    else:
        raw_jobs = []
        async with _http_client(timeout=14.0) as client:
            resp = await client.get(feed_url)
            resp.raise_for_status()
            root = _parse_rss_safe(resp.content)
        for it in root.findall(".//item")[:160]:
            raw_t = _rss_text(it, "title")
            link = _rss_text(it, "link") or _rss_text(it, "guid")
            if not raw_t or not link:
                continue
            desc_html = _rss_text(it, "encoded") or _rss_text(it, "description")
            desc_text = strip_html_clean(desc_html)
            author = _rss_text(it, "author") or _rss_text(it, "creator")
            author_clean = strip_html_clean(author).splitlines()[0].strip() if author else ""
            role_t, comp = _split_at_title_company(raw_t, author_clean or default_company)
            cat = _rss_text(it, "category") or "Startup Remote"
            pub_iso = _parse_rfc822_iso(_rss_text(it, "pubDate"))
            raw_jobs.append({
                "title": role_t,
                "company": comp,
                "url": link.split("?utm_")[0],
                "desc_html": desc_html,
                "desc_text": desc_text,
                "category": cat,
                "published_at": pub_iso,
            })
        if raw_jobs:
            globals()[g_key] = (now, raw_jobs)

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['category']} {j['desc_text'][:500]}")
        if tokens and sc == 0:
            continue
        scored.append((sc, j))
    scored.sort(key=lambda x: x[0], reverse=True)

    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id_bucket(id_base, j["url"])
        tgs = _extract_telegrams(j["desc_text"])
        ems = _extract_emails_from_text(j["desc_text"])
        items.append({
            "id": vid,
            "slug": f"{slug_prefix}-{vid - id_base}",
            "title": j["title"],
            "company_title": j["company"],
            "source": "startups",
            "source_secondary": "startups",
            "source_label": source_label,
            "work_format": ["remote"],
            "work_type": "fulltime",
            "grades": _detect_grades(j["title"] + " " + j["desc_text"][:400]),
            "tags": ["Startup", "Remote", j["category"][:26]],
            "main_stack": [j["category"][:24]],
            "salary": None,
            "salary_usd": None,
            "salary_display": None,
            "english_level": "b2",
            "vacancy_language": "en",
            "regions": ["Worldwide Remote" if strict_worldwide else "Remote · Startup"],
            "cities": [],
            "remote_type": "worldwide",
            "remote_restrictions": [],
            "tldr": j["desc_text"][:280],
            "description_html": j["desc_html"] or f"<p>{html.escape(j['desc_text'])}</p>",
            "description_text": j["desc_text"],
            "hirify_url": j["url"],
            "apply_url": j["url"],
            "can_apply_directly": False,
            "hirify_score": None,
            "published_at": j["published_at"],
            "is_scam": False,
            "direct_telegrams": tgs,
            "direct_emails": ems,
        })
    return {"items": items, "total": len(scored), "warning": None}


async def search_startup_jobs_rss(search: str = "", limit: int = 20, translate_en_fn=None) -> Dict[str, Any]:
    return await _fetch_startup_rss_board(
        feed_url="https://startup.jobs/feeds/jobs?workplace=remote",
        cache_name="startupjobs",
        id_base=STARTUPJOBS_ID_BASE,
        slug_prefix="sj",
        source_label="Startup.jobs",
        default_company="Remote Startup",
        search=search,
        limit=limit,
        translate_en_fn=translate_en_fn,
    )


async def search_realworkfromanywhere(search: str = "", limit: int = 20, translate_en_fn=None) -> Dict[str, Any]:
    return await _fetch_startup_rss_board(
        feed_url="https://realworkfromanywhere.com/rss.xml",
        cache_name="rwfa",
        id_base=RWFA_ID_BASE,
        slug_prefix="rwfa",
        source_label="RealWorkFromAnywhere",
        default_company="Worldwide Startup",
        search=search,
        limit=limit,
        translate_en_fn=translate_en_fn,
        strict_worldwide=True,
    )


async def search_remotefirstjobs(search: str = "", limit: int = 20, translate_en_fn=None) -> Dict[str, Any]:
    return await _fetch_startup_rss_board(
        feed_url="https://remotefirstjobs.com/remote-jobs.rss",
        cache_name="rfj",
        id_base=RFJ_ID_BASE,
        slug_prefix="rfj",
        source_label="RemoteFirstJobs",
        default_company="Remote-First Startup",
        search=search,
        limit=limit,
        translate_en_fn=translate_en_fn,
    )


async def search_cryptocurrencyjobs(search: str = "", limit: int = 20, translate_en_fn=None) -> Dict[str, Any]:
    return await _fetch_startup_rss_board(
        feed_url="https://cryptocurrencyjobs.co/index.xml",
        cache_name="cryptojobs",
        id_base=CRYPTOJOBS_ID_BASE,
        slug_prefix="cryptojobs",
        source_label="CryptoJobs (Web3)",
        default_company="Web3 Startup",
        search=search,
        limit=limit,
        translate_en_fn=translate_en_fn,
    )


async def search_jobspresso(search: str = "", limit: int = 20, translate_en_fn=None) -> Dict[str, Any]:
    return await _fetch_startup_rss_board(
        feed_url="https://jobspresso.co/feed/?post_type=job_listing",
        cache_name="jobspresso",
        id_base=JOBSPRESSO_ID_BASE,
        slug_prefix="jobspresso",
        source_label="Jobspresso",
        default_company="Remote Startup",
        search=search,
        limit=limit,
        translate_en_fn=translate_en_fn,
    )


async def search_hn_whoishiring(
    search: str = "",
    limit: int = 20,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Прямой API Hacker News 'Ask HN: Who is hiring?' (YC и early-stage стартапы напрямую от фаундеров + email!)."""
    global _hn_cache
    now = time.time()
    if now - _hn_cache[0] < 900 and _hn_cache[1]:
        raw_jobs = _hn_cache[1]
    else:
        raw_jobs = []
        async with _http_client(timeout=14.0) as client:
            r = await client.get(
                "https://hn.algolia.com/api/v1/search_by_date",
                params={"query": '"Ask HN: Who is hiring"', "tags": "story", "hitsPerPage": 5},
            )
            r.raise_for_status()
            hits = [h for h in (r.json().get("hits") or []) if "who is hiring" in str(h.get("title") or "").lower() and (h.get("num_comments") or 0) > 20]
            if hits:
                sid = hits[0]["objectID"]
                r2 = await client.get(f"https://hn.algolia.com/api/v1/items/{sid}")
                r2.raise_for_status()
                children = (r2.json() or {}).get("children") or []
                for ch in children[:180]:
                    raw_html = ch.get("text") or ""
                    if not raw_html or len(raw_html) < 80:
                        continue
                    txt = strip_html_clean(raw_html)
                    tl = txt.lower()
                    # Берём только удалённые посты стартапов
                    if "remote" not in tl:
                        continue
                    first_line = txt.splitlines()[0].strip() if txt.splitlines() else ""
                    parts = [p.strip() for p in first_line.split("|") if p.strip()]
                    company = parts[0][:65] if parts else "HN Startup"
                    role = parts[1][:110] if len(parts) > 1 else first_line[:110]
                    cid = ch.get("id")
                    hn_url = f"https://news.ycombinator.com/item?id={cid}" if cid else f"https://news.ycombinator.com/item?id={sid}"
                    ext_urls = re.findall(r"https?://[^\s<>\"')]+", txt)
                    apply_url = next((u for u in ext_urls if "ycombinator.com" not in u.lower()), hn_url)
                    ems = _extract_emails_from_text(txt)
                    tgs = _extract_telegrams(txt)
                    # Отсекаем строго US-only если указано
                    us_only = bool(re.search(r"\b(us[- ]only|usa only|us citizens? only|us work auth)\b", tl))
                    raw_jobs.append({
                        "cid": cid,
                        "company": company,
                        "title": role,
                        "txt": txt,
                        "html": raw_html,
                        "hn_url": hn_url,
                        "apply_url": apply_url,
                        "emails": ems,
                        "telegrams": tgs,
                        "us_only": us_only,
                        "published_at": ch.get("created_at"),
                    })
        if raw_jobs:
            _hn_cache = (now, raw_jobs)

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        if j.get("us_only"):
            continue
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['txt'][:700]}")
        if tokens and sc == 0:
            continue
        if j["emails"]:
            sc += 2
        scored.append((sc, j))
    scored.sort(key=lambda x: x[0], reverse=True)

    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        vid = _stable_id_bucket(HN_ID_BASE, j["cid"] or j["hn_url"])
        revealed = {}
        if j["emails"]:
            revealed["emails"] = j["emails"]
        if j["telegrams"]:
            revealed["telegrams"] = j["telegrams"]
        items.append({
            "id": vid,
            "slug": f"hn-{j['cid'] or (vid - HN_ID_BASE)}",
            "title": j["title"],
            "company_title": j["company"],
            "source": "startups",
            "source_secondary": "startups",
            "source_label": "HN Who's Hiring",
            "work_format": ["remote"],
            "work_type": "fulltime",
            "grades": _detect_grades(j["title"] + " " + j["txt"][:400]),
            "tags": ["YC / HN Startup", "Remote"] + ([f"Email: {j['emails'][0]}"] if j["emails"] else []),
            "main_stack": ["Startup"],
            "salary": None,
            "salary_usd": None,
            "salary_display": None,
            "english_level": "b2",
            "vacancy_language": "en",
            "regions": ["Remote · Startup (HN)"],
            "cities": [],
            "remote_type": "worldwide",
            "remote_restrictions": [],
            "tldr": j["txt"][:280],
            "description_html": j["html"],
            "description_text": j["txt"],
            "hirify_url": j["hn_url"],
            "apply_url": j["apply_url"],
            "can_apply_directly": False,
            "hirify_score": None,
            "published_at": j["published_at"],
            "is_scam": False,
            "revealed_contacts": revealed or None,
            "direct_emails": j["emails"],
            "direct_telegrams": j["telegrams"],
        })
    return {"items": items, "total": len(scored), "warning": None}


async def search_hashtagweb3(
    search: str = "",
    limit: int = 20,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Прямой JSON-поток HashtagWeb3 (1600+ активных Web3/Crypto/TON стартап-вакансий без гео-банов на СНГ)."""
    global _web3_cache
    now = time.time()
    if now - _web3_cache[0] < 600 and _web3_cache[1]:
        raw_jobs = _web3_cache[1]
    else:
        async with _http_client(timeout=15.0) as client:
            resp = await client.get("https://hashtagweb3.com/data/jobs-runtime.json")
            resp.raise_for_status()
            data = resp.json()
        raw_jobs = [x for x in (data if isinstance(data, list) else []) if isinstance(x, dict) and x.get("active", True) and x.get("title")]
        if raw_jobs:
            _web3_cache = (now, raw_jobs)

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        loc = str(j.get("location") or "")
        title = str(j.get("title") or "")
        comp = str(j.get("company") or "")
        sc = _match_tokens_score(tokens, title, f"{title} {comp} {loc}")
        if tokens and sc == 0:
            continue
        if "remote" in loc.lower() or "worldwide" in loc.lower() or "global" in loc.lower():
            sc += 2
        scored.append((sc, j))
    scored.sort(key=lambda x: (x[0], str(x[1].get("date") or "")), reverse=True)

    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        link = str(j.get("link") or "https://hashtagweb3.com")
        vid = _stable_id_bucket(WEB3_ID_BASE, j.get("id") or link)
        loc = str(j.get("location") or "Remote").strip()
        is_rem = any(k in loc.lower() for k in ("remote", "worldwide", "anywhere", "global", "distributed"))
        tldr = f"Web3 Startup · {j.get('company') or 'Web3'} · {j.get('title')} · {loc}"
        items.append({
            "id": vid,
            "slug": f"web3-{vid - WEB3_ID_BASE}",
            "title": str(j.get("title") or "Web3 Vacancy")[:120],
            "company_title": str(j.get("company") or "Web3 Startup")[:70],
            "source": "startups",
            "source_secondary": "startups",
            "source_label": "HashtagWeb3",
            "work_format": ["remote"] if is_rem else ["remote", "hybrid"],
            "work_type": "fulltime",
            "grades": _detect_grades(str(j.get("title") or "")),
            "tags": ["Web3", "Startup", "Remote"],
            "main_stack": ["Web3"],
            "salary": None,
            "salary_usd": None,
            "salary_display": None,
            "english_level": "b2",
            "vacancy_language": "en",
            "regions": [loc or "Worldwide Remote"],
            "cities": [],
            "remote_type": "worldwide",
            "remote_restrictions": [],
            "tldr": tldr[:280],
            "description_html": f"<p>{html.escape(tldr)}</p>",
            "description_text": tldr,
            "hirify_url": link,
            "apply_url": link,
            "can_apply_directly": False,
            "hirify_score": None,
            "published_at": j.get("date"),
            "is_scam": False,
        })
    return {"items": items, "total": len(scored), "warning": None}


async def search_startup_boards(
    search: str = "",
    limit: int = 24,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Объединённый поиск по 7 прямым площадкам удалённых стартапов (Startup.jobs, HN Who's Hiring, RealWorkFromAnywhere, RemoteFirstJobs, HashtagWeb3, CryptoJobs, Jobspresso)."""
    per = max(4, (limit // 4) + 2)
    results = await asyncio.gather(
        search_startup_jobs_rss(search=search, limit=per, translate_en_fn=translate_en_fn),
        search_hn_whoishiring(search=search, limit=per, translate_en_fn=translate_en_fn),
        search_realworkfromanywhere(search=search, limit=per, translate_en_fn=translate_en_fn),
        search_remotefirstjobs(search=search, limit=per, translate_en_fn=translate_en_fn),
        search_hashtagweb3(search=search, limit=per, translate_en_fn=translate_en_fn),
        search_cryptocurrencyjobs(search=search, limit=max(3, per // 2), translate_en_fn=translate_en_fn),
        search_jobspresso(search=search, limit=max(3, per // 2), translate_en_fn=translate_en_fn),
        return_exceptions=True,
    )
    buckets: List[List[Dict[str, Any]]] = []
    total = 0
    for r in results:
        if isinstance(r, dict):
            its = r.get("items") or []
            if its:
                buckets.append(its)
            total += int(r.get("total") or 0)
    # Round-robin интерливинг, чтобы в топ попадали лучшие вакансии с КАЖДОЙ СНГ-площадки
    items: List[Dict[str, Any]] = []
    idx = 0
    while len(items) < limit and buckets:
        progressed = False
        for b in buckets:
            if idx < len(b):
                items.append(b[idx])
                progressed = True
                if len(items) >= limit:
                    break
        if not progressed:
            break
        idx += 1
    return {"items": items[:limit], "total": total, "warning": None}


# ==================== 3. GLOBAL REMOTE BOARDS (WORKINGNOMADS & WEWORKREMOTELY) ====================

async def search_workingnomads(
    search: str = "",
    limit: int = 15,
    translate_en_fn=None,
) -> Dict[str, Any]:
    global _workingnomads_cache
    now = time.time()
    if now - _workingnomads_cache[0] < 600 and _workingnomads_cache[1]:
        raw_jobs = _workingnomads_cache[1]
    else:
        async with _http_client(timeout=14.0) as client:
            resp = await client.get("https://www.workingnomads.com/api/exposed_jobs/")
            resp.raise_for_status()
            data = resp.json()
        raw_jobs = data if isinstance(data, list) else []
        if raw_jobs:
            _workingnomads_cache = (now, raw_jobs)

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    scored = []
    for j in raw_jobs:
        title = str(j.get("title") or "")
        blob = f"{title} {j.get('company_name') or ''} {j.get('category_name') or ''} {j.get('tags') or ''} {str(j.get('description') or '')[:400]}"
        sc = _match_tokens_score(tokens, title, blob)
        if tokens and sc == 0:
            continue
        scored.append((sc, j))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, j in scored[:limit]:
        url = str(j.get("url") or "https://www.workingnomads.com")
        vid = _stable_id(WORKINGNOMADS_ID_BASE, url)
        desc_html = str(j.get("description") or "")
        desc_text = strip_html_clean(desc_html)
        loc = str(j.get("location") or "Worldwide").strip()
        restrictions = [] if any(k in loc.lower() for k in ("worldwide", "anywhere", "remote", "global", "europe")) else [loc]
        tags = [t.strip() for t in str(j.get("tags") or "").split(",") if t.strip()][:8]
        items.append(
            {
                "id": vid,
                "slug": f"wn-{vid - WORKINGNOMADS_ID_BASE}",
                "title": j.get("title") or "Remote Vacancy",
                "company_title": j.get("company_name") or "WorkingNomads Company",
                "source": "workingnomads",
                "source_secondary": "workingnomads",
                "source_label": "WorkingNomads",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": _detect_grades(str(j.get("title") or "")),
                "tags": tags or [str(j.get("category_name") or "WorkingNomads")],
                "main_stack": tags[:4],
                "salary": None,
                "salary_usd": None,
                "salary_display": None,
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
                "apply_url": url,
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": j.get("pub_date"),
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


async def search_weworkremotely(
    search: str = "",
    limit: int = 15,
    translate_en_fn=None,
) -> Dict[str, Any]:
    global _wwr_cache
    now = time.time()
    if now - _wwr_cache[0] < 600 and _wwr_cache[1]:
        raw_jobs = _wwr_cache[1]
    else:
        feeds = [
            "https://weworkremotely.com/categories/remote-product-jobs.rss",
            "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss",
            "https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss",
            "https://weworkremotely.com/categories/remote-customer-support-jobs.rss",
        ]
        raw_jobs = []
        async with _http_client(timeout=12.0) as client:
            resps = await asyncio.gather(*(client.get(u) for u in feeds), return_exceptions=True)
            for resp in resps:
                if isinstance(resp, Exception) or resp.status_code != 200:
                    continue
                try:
                    root = _parse_rss_safe(resp.content)
                    for it in root.findall(".//item")[:40]:
                        full_title = (it.findtext("title") or "").strip()
                        company = "WeWorkRemotely Company"
                        role_title = full_title
                        if ":" in full_title:
                            c_part, r_part = full_title.split(":", 1)
                            if 2 <= len(c_part.strip()) <= 50:
                                company = c_part.strip()
                                role_title = r_part.strip()
                        raw_jobs.append(
                            {
                                "title": role_title,
                                "company": company,
                                "region": (it.findtext("region") or "Worldwide").strip(),
                                "category": (it.findtext("category") or "Remote").strip(),
                                "description_html": it.findtext("description") or "",
                                "pub_date": _parse_rfc822_iso(it.findtext("pubDate")),
                                "link": (it.findtext("link") or it.findtext("guid") or "").strip(),
                            }
                        )
                except Exception:
                    continue
        if raw_jobs:
            _wwr_cache = (now, raw_jobs)

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    scored = []
    seen = set()
    for j in raw_jobs:
        lnk = j["link"]
        if not lnk or lnk in seen:
            continue
        seen.add(lnk)
        desc_text = strip_html_clean(j["description_html"])
        sc = _match_tokens_score(tokens, j["title"], f"{j['title']} {j['company']} {j['category']} {desc_text[:450]}")
        if tokens and sc == 0:
            continue
        scored.append((sc, j, desc_text))

    scored.sort(key=lambda x: x[0], reverse=True)
    items: List[Dict[str, Any]] = []
    for _, j, desc_text in scored[:limit]:
        vid = _stable_id(WWR_ID_BASE, j["link"])
        reg = j["region"] or "Worldwide"
        restrictions = [] if any(k in reg.lower() for k in ("anywhere", "worldwide", "global", "europe")) else [reg]
        items.append(
            {
                "id": vid,
                "slug": f"wwr-{vid - WWR_ID_BASE}",
                "title": j["title"],
                "company_title": j["company"],
                "source": "wwr",
                "source_secondary": "wwr",
                "source_label": "WeWorkRemotely",
                "work_format": ["remote"],
                "work_type": "fulltime",
                "grades": _detect_grades(j["title"]),
                "tags": [j["category"], "WeWorkRemotely"],
                "main_stack": [j["category"]],
                "salary": None,
                "salary_usd": None,
                "salary_display": None,
                "english_level": "b2",
                "vacancy_language": "en",
                "regions": [reg],
                "cities": [],
                "remote_type": "worldwide",
                "remote_restrictions": restrictions,
                "tldr": desc_text[:280],
                "description_html": j["description_html"],
                "description_text": desc_text,
                "hirify_url": j["link"],
                "apply_url": j["link"],
                "can_apply_directly": False,
                "hirify_score": None,
                "published_at": j["pub_date"],
                "is_scam": False,
            }
        )
    return {"items": items, "total": len(scored), "warning": None}


# ==================== 4. ПРЯМЫЕ ATS-БОРДЫ КОМПАНИЙ (GREENHOUSE, ASHBY, LEVER, SMARTRECRUITERS) ====================

def _clean_company_label(name: str, slug: str) -> str:
    if name:
        c = re.sub(r"\s*\((Greenhouse|Ashby|Lever|SmartRecruiters|Workable|Recruitee)[^)]*\)", "", name, flags=re.I).strip()
        if c:
            return c
    return slug.replace("-", " ").title()


async def fetch_ats_board(
    kind: str,
    slug: str,
    company_name: str = "",
    *,
    limit: int = 35,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """Загружает вакансии напрямую с официального публичного ATS JSON API компании."""
    cache_key = f"{kind}:{slug.lower()}"
    now = time.time()
    if use_cache and cache_key in _ats_board_cache and (now - _ats_board_cache[cache_key][0]) < 1200:
        return {"items": _ats_board_cache[cache_key][1][:limit], "warning": None}

    comp_label = _clean_company_label(company_name, slug)
    items: List[Dict[str, Any]] = []

    try:
        async with _http_client(timeout=16.0) as client:
            if kind == "ats_greenhouse":
                resp = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "true"})
                resp.raise_for_status()
                jobs = (resp.json() or {}).get("jobs") or []
                for j in jobs[:180]:
                    jid = j.get("id") or j.get("absolute_url")
                    title = str(j.get("title") or "Vacancy")
                    loc = str((j.get("location") or {}).get("name") or "Remote").strip()
                    loc_l = loc.lower()
                    wf = ["remote"] if any(k in loc_l for k in ("remote", "anywhere", "worldwide", "distributed", "global")) else ["hybrid"]
                    desc_html = html.unescape(str(j.get("content") or ""))
                    desc_text = strip_html_clean(desc_html)
                    depts = [str(d.get("name") or "") for d in (j.get("departments") or []) if isinstance(d, dict) and d.get("name")]
                    url = j.get("absolute_url") or f"https://boards.greenhouse.io/{slug}"
                    vid = _stable_id(GREENHOUSE_ID_BASE, f"{slug}:{jid}")
                    items.append(
                        {
                            "id": vid,
                            "slug": f"gh-{slug}-{jid}",
                            "title": title,
                            "company_title": comp_label,
                            "source": "ats",
                            "source_secondary": "ats",
                            "source_label": f"ATS · {comp_label}",
                            "work_format": wf,
                            "work_type": "fulltime",
                            "grades": _detect_grades(title),
                            "tags": [comp_label] + depts[:4],
                            "main_stack": depts[:3],
                            "salary": None,
                            "salary_usd": None,
                            "salary_display": None,
                            "english_level": "b2",
                            "vacancy_language": "en",
                            "regions": [loc],
                            "cities": [],
                            "remote_type": "worldwide" if "remote" in wf else None,
                            "remote_restrictions": [] if any(k in loc_l for k in ("worldwide", "anywhere", "global", "emea", "europe", "remote")) else [loc],
                            "tldr": desc_text[:280],
                            "description_html": desc_html,
                            "description_text": desc_text,
                            "hirify_url": url,
                            "apply_url": url,
                            "can_apply_directly": False,
                            "hirify_score": None,
                            "published_at": j.get("updated_at"),
                            "is_scam": False,
                        }
                    )

            elif kind == "ats_ashby":
                resp = await client.get(
                    f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
                    params={"includeCompensation": "true"},
                )
                resp.raise_for_status()
                jobs = (resp.json() or {}).get("jobs") or []
                for j in jobs[:150]:
                    if j.get("isListed") is False:
                        continue
                    jid = j.get("id") or j.get("jobUrl")
                    title = str(j.get("title") or "Vacancy")
                    loc = str(j.get("location") or "Remote").strip()
                    wp = str(j.get("workplaceType") or "").lower()
                    is_rem = bool(j.get("isRemote")) or "remote" in wp or "remote" in loc.lower()
                    wf = ["remote"] if is_rem else (["hybrid"] if "hybrid" in wp else ["onsite"])
                    desc_html = str(j.get("descriptionHtml") or "")
                    desc_text = str(j.get("descriptionPlain") or "") or strip_html_clean(desc_html)
                    dept = str(j.get("department") or j.get("team") or "").strip()
                    url = j.get("jobUrl") or j.get("applyUrl") or f"https://jobs.ashbyhq.com/{slug}"
                    sal_disp = (j.get("compensation") or {}).get("compensationTierSummary") if isinstance(j.get("compensation"), dict) else None
                    vid = _stable_id(ASHBY_ID_BASE, f"{slug}:{jid}")
                    items.append(
                        {
                            "id": vid,
                            "slug": f"ashby-{slug}-{vid - ASHBY_ID_BASE}",
                            "title": title,
                            "company_title": comp_label,
                            "source": "ats",
                            "source_secondary": "ats",
                            "source_label": f"ATS · {comp_label}",
                            "work_format": wf,
                            "work_type": "fulltime",
                            "grades": _detect_grades(title),
                            "tags": [comp_label] + ([dept] if dept else []),
                            "main_stack": [dept] if dept else [],
                            "salary": None,
                            "salary_usd": None,
                            "salary_display": sal_disp,
                            "english_level": "b2",
                            "vacancy_language": "en",
                            "regions": [loc],
                            "cities": [],
                            "remote_type": "worldwide" if is_rem else None,
                            "remote_restrictions": [] if is_rem else [loc],
                            "tldr": desc_text[:280],
                            "description_html": desc_html,
                            "description_text": desc_text,
                            "hirify_url": url,
                            "apply_url": j.get("applyUrl") or url,
                            "can_apply_directly": False,
                            "hirify_score": None,
                            "published_at": j.get("publishedAt"),
                            "is_scam": False,
                        }
                    )

            elif kind == "ats_lever":
                resp = await client.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"})
                resp.raise_for_status()
                jobs = resp.json() if isinstance(resp.json(), list) else []
                for j in jobs[:150]:
                    jid = j.get("id") or j.get("hostedUrl")
                    title = str(j.get("text") or "Vacancy")
                    cats = j.get("categories") or {}
                    loc = str(cats.get("location") or "Remote").strip()
                    dept = str(cats.get("department") or cats.get("team") or "").strip()
                    is_rem = "remote" in loc.lower() or "remote" in str(j.get("workplaceType") or "").lower()
                    wf = ["remote"] if is_rem else ["hybrid"]
                    desc_text = str(j.get("descriptionPlain") or "")
                    for lst in (j.get("lists") or []):
                        if isinstance(lst, dict) and lst.get("content"):
                            desc_text += "\n\n" + str(lst.get("text") or "") + "\n" + strip_html_clean(lst.get("content"))
                    desc_html = str(j.get("description") or "")
                    url = j.get("hostedUrl") or j.get("applyUrl") or f"https://jobs.lever.co/{slug}"
                    ts_ms = j.get("createdAt")
                    pub_iso = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat() if isinstance(ts_ms, (int, float)) else None
                    vid = _stable_id(LEVER_ID_BASE, f"{slug}:{jid}")
                    items.append(
                        {
                            "id": vid,
                            "slug": f"lever-{slug}-{vid - LEVER_ID_BASE}",
                            "title": title,
                            "company_title": comp_label,
                            "source": "ats",
                            "source_secondary": "ats",
                            "source_label": f"ATS · {comp_label}",
                            "work_format": wf,
                            "work_type": "fulltime",
                            "grades": _detect_grades(title),
                            "tags": [comp_label] + ([dept] if dept else []),
                            "main_stack": [dept] if dept else [],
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
                            "hirify_url": url,
                            "apply_url": j.get("applyUrl") or url,
                            "can_apply_directly": False,
                            "hirify_score": None,
                            "published_at": pub_iso,
                            "is_scam": False,
                        }
                    )

            elif kind == "ats_smartrecruiters":
                resp = await client.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 100})
                resp.raise_for_status()
                jobs = (resp.json() or {}).get("content") or []
                for j in jobs[:120]:
                    jid = j.get("id") or j.get("uuid")
                    title = str(j.get("name") or "Vacancy")
                    loc_obj = j.get("location") or {}
                    loc = str(loc_obj.get("fullLocation") or loc_obj.get("city") or "Remote").strip()
                    is_rem = bool(loc_obj.get("remote"))
                    is_hyb = bool(loc_obj.get("hybrid"))
                    wf = ["remote"] if is_rem else (["hybrid"] if is_hyb else ["onsite"])
                    comp = str((j.get("company") or {}).get("name") or comp_label)
                    func = str((j.get("function") or {}).get("label") or "").strip()
                    url = f"https://jobs.smartrecruiters.com/{slug}/{jid}"
                    vid = _stable_id(SMARTRECRUITERS_ID_BASE, f"{slug}:{jid}")
                    tldr = f"{comp} · {title} · {loc}" + (f" · {func}" if func else "")
                    items.append(
                        {
                            "id": vid,
                            "slug": f"sr-{slug.lower()}-{jid}",
                            "title": title,
                            "company_title": comp,
                            "source": "ats",
                            "source_secondary": "ats",
                            "source_label": f"ATS · {comp}",
                            "work_format": wf,
                            "work_type": "fulltime",
                            "grades": _detect_grades(title),
                            "tags": [comp] + ([func] if func else []),
                            "main_stack": [func] if func else [],
                            "salary": None,
                            "salary_usd": None,
                            "salary_display": None,
                            "english_level": "b2",
                            "vacancy_language": "en",
                            "regions": [loc],
                            "cities": [loc_obj.get("city")] if loc_obj.get("city") else [],
                            "remote_type": "worldwide" if is_rem else None,
                            "remote_restrictions": [] if is_rem else [loc],
                            "tldr": tldr,
                            "description_html": f"<p>{html.escape(tldr)}</p>",
                            "description_text": tldr,
                            "hirify_url": url,
                            "apply_url": url,
                            "can_apply_directly": False,
                            "hirify_score": None,
                            "published_at": j.get("releasedDate"),
                            "is_scam": False,
                        }
                    )

            elif kind == "ats_workable":
                resp = await client.get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}", params={"details": "true"})
                resp.raise_for_status()
                jobs = (resp.json() or {}).get("jobs") or []
                for j in jobs[:120]:
                    jid = j.get("shortcode") or j.get("url") or j.get("title")
                    title = str(j.get("title") or "Vacancy")
                    loc = ", ".join(x for x in (j.get("city"), j.get("country")) if x) or "Remote"
                    is_rem = bool(j.get("telecommuting")) or "remote" in loc.lower()
                    wf = ["remote"] if is_rem else ["hybrid"]
                    desc_html = str(j.get("description") or "")
                    desc_text = strip_html_clean(desc_html)
                    dept = str(j.get("department") or "").strip()
                    url = j.get("url") or f"https://apply.workable.com/{slug}"
                    vid = _stable_id(WORKABLE_ID_BASE, f"{slug}:{jid}")
                    items.append(
                        {
                            "id": vid,
                            "slug": f"wk-{slug}-{vid - WORKABLE_ID_BASE}",
                            "title": title,
                            "company_title": comp_label,
                            "source": "ats",
                            "source_secondary": "ats",
                            "source_label": f"ATS · {comp_label}",
                            "work_format": wf,
                            "work_type": "fulltime",
                            "grades": _detect_grades(title),
                            "tags": [comp_label] + ([dept] if dept else []),
                            "main_stack": [dept] if dept else [],
                            "salary": None,
                            "salary_usd": None,
                            "salary_display": None,
                            "english_level": "b2",
                            "vacancy_language": "en",
                            "regions": [loc],
                            "cities": [j.get("city")] if j.get("city") else [],
                            "remote_type": "worldwide" if is_rem else None,
                            "remote_restrictions": [] if is_rem else [loc],
                            "tldr": desc_text[:280],
                            "description_html": desc_html,
                            "description_text": desc_text,
                            "hirify_url": url,
                            "apply_url": url,
                            "can_apply_directly": False,
                            "hirify_score": None,
                            "published_at": j.get("published_on"),
                            "is_scam": False,
                        }
                    )

            elif kind == "ats_recruitee":
                resp = await client.get(f"https://{slug}.recruitee.com/api/offers/")
                resp.raise_for_status()
                jobs = (resp.json() or {}).get("offers") or []
                for j in jobs[:120]:
                    if j.get("status") and j.get("status") != "published":
                        continue
                    jid = j.get("id") or j.get("slug") or j.get("title")
                    title = str(j.get("title") or "Vacancy")
                    loc = str(j.get("location") or j.get("city") or "Remote").strip()
                    is_rem = bool(j.get("remote")) or "remote" in loc.lower()
                    is_hyb = bool(j.get("hybrid"))
                    wf = ["remote"] if is_rem else (["hybrid"] if is_hyb else ["onsite"])
                    desc_html = str(j.get("description") or "") + "\n" + str(j.get("requirements") or "")
                    desc_text = strip_html_clean(desc_html)
                    dept = str(j.get("department") or "").strip()
                    url = j.get("careers_url") or j.get("careers_apply_url") or f"https://{slug}.recruitee.com"
                    vid = _stable_id_bucket(RECRUITEE_ID_BASE, f"{slug}:{jid}", bucket=200_000_000)
                    items.append(
                        {
                            "id": vid,
                            "slug": f"rec-{slug}-{vid - RECRUITEE_ID_BASE}",
                            "title": title,
                            "company_title": comp_label,
                            "source": "ats",
                            "source_secondary": "ats",
                            "source_label": f"ATS · {comp_label}",
                            "work_format": wf,
                            "work_type": "fulltime",
                            "grades": _detect_grades(title),
                            "tags": [comp_label] + ([dept] if dept else []),
                            "main_stack": [dept] if dept else [],
                            "salary": None,
                            "salary_usd": None,
                            "salary_display": None,
                            "english_level": "b2",
                            "vacancy_language": "en",
                            "regions": [loc],
                            "cities": [j.get("city")] if j.get("city") else [],
                            "remote_type": "worldwide" if is_rem else None,
                            "remote_restrictions": [] if is_rem else [loc],
                            "tldr": desc_text[:280],
                            "description_html": desc_html,
                            "description_text": desc_text,
                            "hirify_url": url,
                            "apply_url": j.get("careers_apply_url") or url,
                            "can_apply_directly": False,
                            "hirify_score": None,
                            "published_at": j.get("published_at") or j.get("created_at"),
                            "is_scam": False,
                        }
                    )

            elif kind == "rss_feed":
                resp = await client.get(slug)
                resp.raise_for_status()
                root = _parse_rss_safe(resp.content)
                for it in root.findall(".//item")[:50]:
                    title = (it.findtext("title") or "Vacancy").strip()
                    link = (it.findtext("link") or it.findtext("guid") or slug).strip()
                    desc_html = it.findtext("description") or ""
                    desc_text = strip_html_clean(desc_html)
                    vid = _stable_id(RSS_ID_BASE, link or title)
                    items.append(
                        {
                            "id": vid,
                            "slug": f"rss-{vid - RSS_ID_BASE}",
                            "title": title,
                            "company_title": comp_label,
                            "source": "ats",
                            "source_secondary": "ats",
                            "source_label": f"RSS · {comp_label[:20]}",
                            "work_format": ["remote"] if ("remote" in (title + desc_text).lower() or "удал" in (title + desc_text).lower()) else ["hybrid"],
                            "work_type": "fulltime",
                            "grades": _detect_grades(title),
                            "tags": [comp_label[:24]],
                            "main_stack": [],
                            "salary": None,
                            "salary_usd": None,
                            "salary_display": None,
                            "english_level": None,
                            "vacancy_language": "ru" if re.search(r"[а-яё]", title, re.I) else "en",
                            "regions": ["Remote"],
                            "cities": [],
                            "remote_type": "worldwide",
                            "remote_restrictions": [],
                            "tldr": desc_text[:280],
                            "description_html": desc_html,
                            "description_text": desc_text,
                            "hirify_url": link,
                            "apply_url": link,
                            "can_apply_directly": False,
                            "hirify_score": None,
                            "published_at": _parse_rfc822_iso(it.findtext("pubDate")),
                            "is_scam": False,
                        }
                    )
    except Exception as e:
        return {"items": [], "warning": f"{comp_label}: {type(e).__name__}"}

    if items:
        _ats_board_cache[cache_key] = (now, items)
    return {"items": items[:limit], "warning": None}


async def search_ats_boards(
    search: str = "",
    *,
    work_format: Optional[List[str]] = None,
    limit: int = 20,
    max_boards: int = 24,
    translate_en_fn=None,
) -> Dict[str, Any]:
    """Ищет релевантные вакансии напрямую на открытых ATS-бордах компаний (Greenhouse, Ashby, Lever, SmartRecruiters, Workable, Recruitee)."""
    ats_kinds = ("ats_greenhouse", "ats_ashby", "ats_lever", "ats_smartrecruiters", "ats_workable", "ats_recruitee", "rss_feed")
    all_srcs = [s for s in db.list_open_sources(active_only=True) if s["kind"] in ats_kinds]
    if not all_srcs:
        all_srcs = [s for s in DEFAULT_OPEN_SOURCES if s["kind"] in ats_kinds]

    q_low = (search or "").lower()
    if any(k in q_low for k in ("game", "гейм", "play")):
        pref_cats = ["gamedev", "cis_remote", "startups", "ats_company"]
    else:
        pref_cats = ["cis_remote", "startups", "gamedev", "ats_company"]
    all_srcs.sort(
        key=lambda s: (
            pref_cats.index(str(s.get("category") or "ats_company")) if str(s.get("category") or "ats_company") in pref_cats else len(pref_cats),
            int(s.get("priority") or 20),
        )
    )

    picked = all_srcs[:max_boards]
    sem = asyncio.Semaphore(10)

    async def _one(s: Dict[str, Any]):
        async with sem:
            return await fetch_ats_board(s["kind"], s["identifier"], s.get("name") or s["identifier"], limit=120, use_cache=True)

    results = await asyncio.gather(*(_one(s) for s in picked), return_exceptions=True)
    all_jobs: List[Dict[str, Any]] = []
    for r in results:
        if isinstance(r, dict):
            all_jobs.extend(r.get("items") or [])

    en_q = translate_en_fn(search) if (search and translate_en_fn) else (search or "")
    tokens = [t.lower() for t in re.split(r"[\s,/]+", en_q) if len(t) >= 2]
    want_remote_only = bool(work_format and "remote" in work_format and len(work_format) == 1)

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for j in all_jobs:
        if want_remote_only and "remote" not in (j.get("work_format") or []):
            continue
        sc = _match_tokens_score(tokens, j.get("title") or "", f"{j.get('title') or ''} {j.get('company_title') or ''} {' '.join(j.get('tags') or [])}")
        if tokens and sc == 0:
            continue
        scored.append((sc, j))

    scored.sort(key=lambda x: x[0], reverse=True)
    return {"items": [x[1] for x in scored[:limit]], "total": len(scored), "warning": None}


# ==================== 5. ФОНОВЫЙ СИНХРОНИЗАТОР СВОЕЙ БАЗЫ ИСТОЧНИКОВ ====================

class OpenSourceSyncWorker:
    """
    Синхронизирует все (или выбранную категорию) открытые источники из таблицы `open_sources`
    прямо в собственную локальную SQLite-базу вакансий, сразу оценивая их ИИ-движком
    и извлекая реальные контакты рекрутеров (@telegram, email).
    """

    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._stop_requested = False
        self.state: Dict[str, Any] = {
            "is_running": False,
            "scope": "fast",
            "current": 0,
            "total": 0,
            "current_source": "",
            "fetched": 0,
            "saved": 0,
            "matched": 0,
            "prepared_added": 0,
            "errors": 0,
            "last_finished_at": None,
            "events": [],
        }

    def get_status(self) -> Dict[str, Any]:
        return dict(self.state)

    def _log(self, kind: str, title: str, detail: str) -> None:
        ev = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "kind": kind,
            "title": title,
            "detail": detail,
        }
        self.state["events"] = ([ev] + self.state["events"])[:50]

    def stop(self) -> Dict[str, Any]:
        if not self.state["is_running"]:
            return {"stopped": False, "message": "Синхронизация сейчас не запущена"}
        self._stop_requested = True
        if self._task and not self._task.done():
            self._task.cancel()
        self._log("info", "Остановка", "Синхронизация остановлена пользователем.")
        return {"stopped": True, "message": "Останавливаем синхронизацию…"}

    async def start(self, scope: str = "fast", auto_prepare: bool = True) -> Dict[str, Any]:
        if self.state["is_running"]:
            return {"started": False, "message": "Синхронизация базы уже выполняется", "status": self.get_status()}

        all_active = db.list_open_sources(active_only=True)
        if scope == "telegram_web":
            targets = [s for s in all_active if s["kind"] == "telegram_web"]
        elif scope == "ru_company":
            targets = [s for s in all_active if s["kind"] == "ru_company"]
        elif scope == "ru_board":
            targets = [s for s in all_active if s["kind"] == "ru_board"]
        elif scope == "gamedev":
            targets = [s for s in all_active if s["kind"] == "gamedev_board" or s.get("category") == "gamedev"]
        elif scope == "cis":
            targets = [s for s in all_active if s["kind"] == "cis_board" or s.get("region") == "cis" or s.get("category") == "cis_remote"]
        elif scope == "startups":
            targets = [s for s in all_active if s["kind"] == "startup_board" or s.get("category") == "startups"]
        elif scope == "global_board":
            targets = [s for s in all_active if s["kind"] == "global_board"]
        elif scope == "ats":
            targets = [s for s in all_active if s["kind"].startswith("ats_") or s["kind"] == "rss_feed"]
        elif scope == "fast":
            # Быстрая синхронизация: РФ + СНГ (7) + Стартапы (7) + GameDev + Яндекс/Ozon/Сбер + 36 главных TG-каналов + Global
            core_boards = [s for s in all_active if s["kind"] in ("ru_board", "ru_company", "gamedev_board", "cis_board", "startup_board", "global_board") and s["identifier"] != "linkedin"]
            tg_top = [s for s in all_active if s["kind"] == "telegram_web"][:36]
            targets = core_boards + tg_top
        else:
            targets = all_active

        if not targets:
            return {"started": False, "message": "Нет активных источников в выбранной категории", "status": self.get_status()}

        self._stop_requested = False
        self.state.update(
            {
                "is_running": True,
                "scope": scope,
                "current": 0,
                "total": len(targets),
                "current_source": "",
                "fetched": 0,
                "saved": 0,
                "matched": 0,
                "prepared_added": 0,
                "errors": 0,
                "events": [],
            }
        )
        self._task = asyncio.create_task(self._run(targets, auto_prepare=auto_prepare))
        return {"started": True, "total": len(targets), "status": self.get_status()}

    async def _run(self, targets: List[Dict[str, Any]], auto_prepare: bool) -> None:
        from backend.extra_sources import search_extra_source

        try:
            settings = db.get_all_settings(mask_secrets=False)
            resumes = db.list_resumes(active_only=True) or db.list_resumes()
            resumes_by_slug = {r["slug"]: r for r in resumes}
            proxy_url = settings.get("proxy_url") or None

            self._log("info", "Старт синхронизации базы", f"Источников к обходу: {len(targets)}")
            sem = asyncio.Semaphore(4)

            async def sync_one(src: Dict[str, Any]) -> None:
                if self._stop_requested:
                    return
                async with sem:
                    if self._stop_requested:
                        return
                    kind = src["kind"]
                    ident = src["identifier"]
                    name = src["name"]
                    self.state["current_source"] = name
                    items: List[Dict[str, Any]] = []
                    err_msg: Optional[str] = None
                    try:
                        if kind == "telegram_web":
                            res = await fetch_telegram_web_channel(ident, limit=25, pages=1, use_cache=False)
                            items = res.get("items") or []
                            err_msg = res.get("warning")
                        elif kind == "ru_company":
                            if ident == "yandex":
                                res = await search_yandex_jobs(search="", limit=60)
                            elif ident == "ozon":
                                res = await search_ozon_jobs(search="", limit=60)
                            elif ident == "sber":
                                res = await search_sber_jobs(search="", limit=60)
                            else:
                                res = {"items": []}
                            items = res.get("items") or []
                        elif kind == "ru_board":
                            res = await search_extra_source(ident, search="", limit=60, proxy_url=proxy_url)
                            items = res.get("items") or []
                            err_msg = res.get("warning")
                        elif kind == "gamedev_board":
                            if ident == "ingamejob":
                                res = await search_ingamejob(search="", limit=50)
                            elif ident == "remotegamejobs":
                                res = await search_remotegamejobs(search="", limit=40)
                            elif ident == "gamejobs":
                                res = await search_gamejobs(search="", limit=60)
                            else:
                                res = {"items": []}
                            items = res.get("items") or []
                        elif kind == "cis_board":
                            if ident == "devby":
                                res = await search_devby_jobs(search="", limit=40)
                            elif ident == "djinni":
                                res = await search_djinni_jobs(search="", limit=60)
                            elif ident == "remocate_app":
                                res = await search_remocate_app(search="", limit=40)
                            elif ident == "vseti_app":
                                res = await search_vseti_app(search="", limit=40)
                            elif ident == "budu_jobs":
                                res = await search_budu_jobs(search="", limit=40)
                            elif ident == "rabota_by":
                                res = await search_rabota_by(search="manager", limit=40)
                            elif ident == "jobs_ge":
                                res = await search_jobs_ge(search="", limit=40)
                            else:
                                res = {"items": []}
                            items = res.get("items") or []
                        elif kind == "startup_board":
                            if ident == "startup_jobs":
                                res = await search_startup_jobs_rss(search="", limit=45)
                            elif ident == "hn_whoishiring":
                                res = await search_hn_whoishiring(search="", limit=45)
                            elif ident == "realworkfromanywhere":
                                res = await search_realworkfromanywhere(search="", limit=50)
                            elif ident == "remotefirstjobs":
                                res = await search_remotefirstjobs(search="", limit=45)
                            elif ident == "hashtagweb3":
                                res = await search_hashtagweb3(search="", limit=50)
                            elif ident == "cryptocurrencyjobs":
                                res = await search_cryptocurrencyjobs(search="", limit=35)
                            elif ident == "jobspresso":
                                res = await search_jobspresso(search="", limit=25)
                            else:
                                res = {"items": []}
                            items = res.get("items") or []
                        elif kind == "global_board":
                            if ident == "workingnomads":
                                res = await search_workingnomads(search="", limit=40)
                            elif ident == "wwr":
                                res = await search_weworkremotely(search="", limit=40)
                            else:
                                res = await search_extra_source(ident, search="", limit=35, proxy_url=proxy_url)
                            items = res.get("items") or []
                            err_msg = res.get("warning")
                        elif kind.startswith("ats_") or kind == "rss_feed":
                            res = await fetch_ats_board(kind, ident, name, limit=45, use_cache=False)
                            items = res.get("items") or []
                            err_msg = res.get("warning")
                    except Exception as e:
                        err_msg = f"{type(e).__name__}: {e}"[:120]

                    saved_here = 0
                    matched_here = 0
                    for raw_it in items:
                        it = dict(raw_it)
                        tgs = it.pop("direct_telegrams", []) or []
                        ems = it.pop("direct_emails", []) or []
                        ev = heuristic_evaluate(it, resumes, settings)
                        it.update(ev)
                        saved_v = db.upsert_vacancy(it)
                        saved_here += 1
                        if saved_v.get("ai_verdict") == "apply":
                            matched_here += 1
                            if auto_prepare:
                                existing_app = db.get_application_by_vacancy(saved_v["id"])
                                if not existing_app:
                                    best_slug = saved_v.get("ai_best_resume_slug") or resumes[0]["slug"]
                                    best_resume = resumes_by_slug.get(best_slug) or resumes[0]
                                    tone = "telegram_short" if tgs else settings.get("default_tone", "balanced")
                                    gen = await generate_cover_letter(
                                        vacancy=saved_v,
                                        resume=best_resume,
                                        settings=settings,
                                        tone=tone,
                                        use_llm=False,
                                    )
                                    ci: Dict[str, Any] = {}
                                    if tgs:
                                        ci["telegram"] = tgs[0]
                                        ci["telegrams"] = tgs
                                    if ems:
                                        ci["email"] = ems[0]
                                        ci["emails"] = [{"email": e, "kind": "hr", "source_label": "Из текста вакансии"} for e in ems]
                                    db.upsert_application(
                                        {
                                            "vacancy_id": saved_v["id"],
                                            "hirify_slug": saved_v["slug"],
                                            "resume_slug": best_slug,
                                            "stage": "prepared",
                                            "cover_letter": gen["cover_letter"],
                                            "ai_match_score": saved_v.get("ai_score"),
                                            "ai_verdict": saved_v.get("ai_verdict"),
                                            "ai_reason": saved_v.get("ai_summary"),
                                            "contact_info": ci if ci else None,
                                        }
                                    )
                                    self.state["prepared_added"] += 1

                    self.state["current"] += 1
                    self.state["fetched"] += len(items)
                    self.state["saved"] += saved_here
                    self.state["matched"] += matched_here

                    if err_msg and not items:
                        self.state["errors"] += 1
                        db.mark_open_source_sync(src["id"], status="error", vacancies_count=0, error=err_msg)
                        self._log("warn", name[:40], err_msg[:110])
                    else:
                        db.mark_open_source_sync(src["id"], status="ok", vacancies_count=saved_here, error=None)
                        if saved_here > 0:
                            self._log("ok", name[:42], f"Загружено: {saved_here} · подходит: {matched_here}")

            await asyncio.gather(*(sync_one(s) for s in targets))
            self._log(
                "info",
                "Синхронизация базы завершена" if not self._stop_requested else "Синхронизация остановлена",
                f"Источников: {self.state['current']}/{len(targets)} · Вакансий: {self.state['saved']} · Подходит: {self.state['matched']} · В «Подготовлено»: +{self.state['prepared_added']}",
            )
        except asyncio.CancelledError:
            self._log("info", "Синхронизация остановлена", f"Сохранено вакансий: {self.state['saved']}")
        except Exception as e:
            self._log("error", "Ошибка синхронизации", str(e)[:150])
        finally:
            self.state["is_running"] = False
            self.state["last_finished_at"] = datetime.now(timezone.utc).isoformat()
            self.state["current_source"] = ""


open_source_sync_worker = OpenSourceSyncWorker()
