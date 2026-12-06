"""
Модуль поиска корпоративной почты HR на официальных сайтах компаний,
определения официальных карьерных порталов (VK Team, Яндекс Работа, Авито, Т-Банк и др.)
и безопасной прямой отправки откликов с прикреплённым PDF-CV через Gmail / SMTP.
"""

import asyncio
import html
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import quote, urljoin, urlparse

import httpx

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"

JOB_BOARD_DOMAINS = {
    "hirify.me", "hh.ru", "career.habr.com", "habr.com", "linkedin.com",
    "remoteok.com", "remotive.com", "jobicy.com", "arbeitnow.com", "himalayas.app",
    "t.me", "telegram.me", "google.com", "docs.google.com", "forms.gle",
    "notion.site", "notion.so", "greenhouse.io", "lever.co", "workable.com",
    "ashbyhq.com", "bamboohr.com", "2gis.ru", "2gis.kz", "yandex.ru",
    "yandex.kz", "yandex.com", "ya.ru", "vk.com", "ok.ru",
    "dzen.ru", "vc.ru", "youtube.com", "youtu.be", "wikipedia.org", "facebook.com",
    "instagram.com", "avito.ru", "profi.ru", "superjob.ru", "rabota.ru",
    "trud.com", "zarplata.ru", "gorodrabot.ru", "dreamjob.ru", "otzyvru.com",
    "otzovik.com", "flamp.ru", "zoon.ru", "rusprofile.ru", "checko.ru",
    "list-org.com", "sbis.ru", "saby.ru", "spark-interfax.ru", "whoiswho.dp.ru",
    "nahjob.top", "otrude.net", "pravda-sotrudnikov.ru", "glassdoor.com",
    "crunchbase.com", "tadviser.ru", "rb.ru", "forbes.ru", "kommersant.ru",
    "joblum.com", "hirehi.ru", "getmatch.ru", "budu.jobs", "geekjob.ru",
    "vseti.app", "careerist.ru", "work.ua", "jobs.dou.ua", "djinni.co",
    # Бизнес-каталоги и справочники ЕГРЮЛ (часто отдают чужие email)
    "audit-it.ru", "companium.ru", "zachestnyibiznes.ru", "orgpage.ru",
    "cataloxy.ru", "yell.ru", "spravker.ru", "b2b.house", "find-org.com",
    "synapsenet.ru", "vbankcenter.ru", "egrul.nalog.ru", "bo.nalog.ru",
    "companies.rbc.ru", "pb.nalog.ru", "klerk.ru", "glavbukh.ru",
}

# Реестр крупных компаний и их официальных сервисов найма.
# Если no_open_hr_email=True, мы НЕ подбираем случайные домены (например vkusvill.ru вместо VK
# или yandex.com вместо yandex.ru), а сразу даём официальный портал найма (при этом всё равно
# берём прямой email рекрутера, если он явно указан в тексте самой вакансии).
KNOWN_COMPANY_PROFILES: List[Dict[str, Any]] = [
    {
        "patterns": [r"\bvk\b", r"\bвк\b", r"\bвконтакте\b", r"\bvk\s*(?:tech|видео|музыка|клипы|работа|team|мессенджер|почта|облако|cloud)\b", r"\bmail\.ru\b"],
        "canonical_domain": "vk.company",
        "allowed_domains": {"vk.company", "vk.team", "vk.com"},
        "career_portal_url": "https://team.vk.company/vacancy/",
        "portal_name": "VK Team (team.vk.company)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bяндекс\b", r"\byandex\b", r"\bкинопоиск\b", r"\bkinopoisk\b"],
        "canonical_domain": "yandex.ru",
        "allowed_domains": {"yandex.ru", "yandex-team.ru", "ya.ru"},
        "career_portal_url": "https://yandex.ru/jobs/vacancies/",
        "portal_name": "Яндекс Работа (yandex.ru/jobs)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bсбер\b", r"\bсбербанк\b", r"\bсбертех\b", r"\bsber\b", r"\bsbertech\b", r"\bмегамаркет\b", r"\bкупер\b"],
        "canonical_domain": "sber.ru",
        "allowed_domains": {"sber.ru", "sberbank.ru", "sbertech.ru"},
        "career_portal_url": "https://rabota.sber.ru/search",
        "portal_name": "Сбер Карьера (rabota.sber.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bт-?банк\b", r"\bтинькофф\b", r"\bt-?bank\b", r"\btinkoff\b"],
        "canonical_domain": "tbank.ru",
        "allowed_domains": {"tbank.ru", "tinkoff.ru"},
        "career_portal_url": "https://www.tbank.ru/career/vacancies/",
        "portal_name": "Т-Банк Карьера (tbank.ru/career)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bавито\b", r"\bavito\b"],
        "canonical_domain": "avito.ru",
        "allowed_domains": {"avito.ru", "avito.com", "avito.tech"},
        "career_portal_url": "https://career.avito.com/vacancies/",
        "portal_name": "Авито Карьера (career.avito.com)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bozon\b", r"\bозон\b"],
        "canonical_domain": "ozon.ru",
        "allowed_domains": {"ozon.ru", "ozon.tech"},
        "career_portal_url": "https://job.ozon.ru/vacancy/",
        "portal_name": "Ozon Job (job.ozon.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bwildberries\b", r"\bвайлдберриз\b", r"\bрвб\b"],
        "canonical_domain": "wildberries.ru",
        "allowed_domains": {"wildberries.ru", "wb.ru"},
        "career_portal_url": "https://career.wildberries.ru/",
        "portal_name": "Wildberries Карьера",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bальфа-?банк\b", r"\balfa-?bank\b"],
        "canonical_domain": "alfabank.ru",
        "allowed_domains": {"alfabank.ru"},
        "career_portal_url": "https://job.alfabank.ru/vacancies",
        "portal_name": "Альфа-Банк Работа (job.alfabank.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bмтс\b", r"\bmts\b"],
        "canonical_domain": "mts.ru",
        "allowed_domains": {"mts.ru"},
        "career_portal_url": "https://job.mts.ru/vacancies",
        "portal_name": "МТС Карьера (job.mts.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bвтб\b", r"\bvtb\b"],
        "canonical_domain": "vtb.ru",
        "allowed_domains": {"vtb.ru"},
        "career_portal_url": "https://rabota.vtb.ru/",
        "portal_name": "ВТБ Карьера (rabota.vtb.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bгазпромбанк\b", r"\bgazprombank\b", r"\bгпб\b"],
        "canonical_domain": "gazprombank.ru",
        "allowed_domains": {"gazprombank.ru", "gazprombank.jobs"},
        "career_portal_url": "https://gazprombank.jobs/",
        "portal_name": "Газпромбанк Карьера (gazprombank.jobs)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bгпм\b", r"\bгазпром-?медиа\b", r"\bgazprom-?media\b"],
        "canonical_domain": "gazprom-media.com",
        "allowed_domains": {"gazprom-media.com", "gpm.ru", "gpm-tech.ru", "gpm-partner.ru", "rutube.ru"},
        "career_portal_url": "https://www.gazprom-media.com/ru/career",
        "portal_name": "Газпром-Медиа Карьера",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\b2гис\b", r"\b2gis\b"],
        "canonical_domain": "2gis.ru",
        "allowed_domains": {"2gis.ru"},
        "career_portal_url": "https://job.2gis.ru/",
        "portal_name": "2ГИС Карьера (job.2gis.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bмегафон\b", r"\bmegafon\b"],
        "canonical_domain": "megafon.ru",
        "allowed_domains": {"megafon.ru"},
        "career_portal_url": "https://job.megafon.ru/",
        "portal_name": "МегаФон Карьера (job.megafon.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bбилайн\b", r"\bbeeline\b", r"\bвымпелком\b"],
        "canonical_domain": "beeline.ru",
        "allowed_domains": {"beeline.ru"},
        "career_portal_url": "https://job.beeline.ru/",
        "portal_name": "Билайн Карьера (job.beeline.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bростелеком\b", r"\bртк\s+ит\b"],
        "canonical_domain": "rt.ru",
        "allowed_domains": {"rt.ru", "rt-labs.ru"},
        "career_portal_url": "https://company.rt.ru/career/",
        "portal_name": "Ростелеком Карьера",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bx5\b", r"\bпят[её]рочка\b", r"\bперекр[её]сток\b"],
        "canonical_domain": "x5.ru",
        "allowed_domains": {"x5.ru", "x5.tech"},
        "career_portal_url": "https://rabota.x5.ru/",
        "portal_name": "X5 Tech / X5 Карьера (rabota.x5.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bлаборатория\s+касперского\b", r"\bkaspersky\b"],
        "canonical_domain": "kaspersky.ru",
        "allowed_domains": {"kaspersky.ru", "kaspersky.com"},
        "career_portal_url": "https://careers.kaspersky.ru/",
        "portal_name": "Kaspersky Careers (careers.kaspersky.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bскб\s+контур\b", r"\bконтур\b", r"\bkontur\b"],
        "canonical_domain": "kontur.ru",
        "allowed_domains": {"kontur.ru"},
        "career_portal_url": "https://kontur.ru/career/vacancies",
        "portal_name": "Контур Карьера (kontur.ru/career)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\blamoda\b", r"\bламода\b"],
        "canonical_domain": "lamoda.ru",
        "allowed_domains": {"lamoda.ru"},
        "career_portal_url": "https://job.lamoda.ru/",
        "portal_name": "Lamoda Job (job.lamoda.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bвкусвилл\b", r"\bvkusvill\b"],
        "canonical_domain": "vkusvill.ru",
        "allowed_domains": {"vkusvill.ru"},
        "career_portal_url": "https://rabota.vkusvill.ru/",
        "portal_name": "ВкусВилл Работа (rabota.vkusvill.ru)",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bs7\b"],
        "canonical_domain": "s7.ru",
        "allowed_domains": {"s7.ru"},
        "career_portal_url": "https://www.s7.ru/ru/about/vacancies/",
        "portal_name": "S7 Group Карьера (s7.ru)",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\brambler\b", r"\bрамблер\b"],
        "canonical_domain": "rambler-co.ru",
        "allowed_domains": {"rambler-co.ru", "rambler.ru"},
        "career_portal_url": "https://rambler-co.ru/career",
        "portal_name": "Rambler&Co Карьера",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bхабр\b", r"\bhabr\b"],
        "canonical_domain": "habr.com",
        "allowed_domains": {"habr.com"},
        "career_portal_url": "https://career.habr.com/companies/habr/vacancies",
        "portal_name": "Хабр Карьера",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bheadhunter\b", r"\bhh\.ru\b"],
        "canonical_domain": "hh.ru",
        "allowed_domains": {"hh.ru"},
        "career_portal_url": "https://career.hh.ru/",
        "portal_name": "HeadHunter Карьера (career.hh.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bавиасейлс\b", r"\baviasales\b"],
        "canonical_domain": "aviasales.ru",
        "allowed_domains": {"aviasales.ru", "aviasales.com"},
        "career_portal_url": "https://www.aviasales.ru/about/jobs",
        "portal_name": "Aviasales Jobs",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bциан\b", r"\bcian\b"],
        "canonical_domain": "cian.ru",
        "allowed_domains": {"cian.ru"},
        "career_portal_url": "https://team.cian.ru/",
        "portal_name": "ЦИАН Команда (team.cian.ru)",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bсовкомбанк\b", r"\bsovcombank\b"],
        "canonical_domain": "sovcombank.ru",
        "allowed_domains": {"sovcombank.ru"},
        "career_portal_url": "https://people.sovcombank.ru/",
        "portal_name": "Совкомбанк Карьера",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bselectel\b", r"\bселектел\b"],
        "canonical_domain": "selectel.ru",
        "allowed_domains": {"selectel.ru"},
        "career_portal_url": "https://selectel.ru/careers/",
        "portal_name": "Selectel Careers",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bpositive\s+technologies\b"],
        "canonical_domain": "ptsecurity.com",
        "allowed_domains": {"ptsecurity.com"},
        "career_portal_url": "https://www.ptsecurity.com/ru-ru/about/careers/",
        "portal_name": "Positive Technologies Careers",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bskyeng\b", r"\bскайенг\b"],
        "canonical_domain": "skyeng.ru",
        "allowed_domains": {"skyeng.ru"},
        "career_portal_url": "https://skyeng.ru/jobs",
        "portal_name": "Skyeng Jobs",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bвсеинструменты\b", r"\bvseinstrumenti\b"],
        "canonical_domain": "vseinstrumenti.ru",
        "allowed_domains": {"vseinstrumenti.ru"},
        "career_portal_url": "https://vseinstrumenti.ru/about/vacancies/",
        "portal_name": "ВсеИнструменты.ру Карьера",
        "no_open_hr_email": False,
    },
    {
        "patterns": [r"\bphilips\b", r"\bфилипс\b"],
        "canonical_domain": "philips.com",
        "allowed_domains": {"philips.com", "philips.ru"},
        "career_portal_url": "https://www.careers.philips.com/",
        "portal_name": "Philips Careers",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bмарс\b", r"\bmars\b"],
        "canonical_domain": "mars.com",
        "allowed_domains": {"mars.com", "mars-careers.ru", "effem.com"},
        "career_portal_url": "https://mars-careers.ru/",
        "portal_name": "Mars Careers (mars-careers.ru)",
        "no_open_hr_email": True,
    },
    {
        "patterns": [r"\bдодо\b", r"\bdodo\b"],
        "canonical_domain": "dodobrands.io",
        "allowed_domains": {"dodobrands.io", "dodopizza.com", "dodopizza.ru"},
        "career_portal_url": "https://dodobrands.io/careers",
        "portal_name": "Dodo Brands Careers",
        "no_open_hr_email": False,
    },
]

# Общие слова, которые сами по себе НЕ доказывают совпадение бренда с доменом
GENERIC_BRAND_WORDS = {
    "group", "tech", "technologies", "technology", "digital", "studio", "media",
    "partner", "partners", "lab", "labs", "soft", "software", "data", "cloud",
    "online", "rus", "russia", "moscow", "global", "international", "solutions",
    "systems", "system", "consulting", "agency", "company", "corp", "corporation",
    "center", "centre", "service", "services", "holding", "invest", "finance",
    "bank", "trade", "market", "store", "shop", "pro", "plus", "smart", "new",
    "recruitment", "recruiting", "staff", "team", "work", "jobs", "career",
    "группа", "тех", "технологии", "диджитал", "студия", "медиа", "партнер",
    "партнеры", "партнёры", "лаб", "софт", "онлайн", "рус", "россия", "центр",
    "сервис", "холдинг", "инвест", "финанс", "банк", "трейд", "маркет",
}

SHORT_BRAND_SUFFIXES = (
    "team", "company", "group", "tech", "bank", "digital", "media",
    "partner", "careers", "career", "jobs", "job", "ru", "pro", "it", "lab", "labs",
)

HR_PREFIXES = (
    "hr", "job", "jobs", "career", "careers", "talent", "recruit",
    "recruiting", "recruitment", "people", "hiring", "cv", "resume",
    "rabota", "work", "team", "join", "staff", "personal", "kadry",
)

GENERAL_PREFIXES = (
    "hello", "hi", "info", "contact", "contacts", "office", "mail", "welcome",
)

IGNORE_EMAIL_SUBSTRINGS = (
    "example@", "test@", "noreply", "no-reply", "donotreply", "sentry",
    "wixpress", "cloudflare", "schema.org", "w3.org", "github.com",
    ".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif", ".css", ".js",
    "privacy@", "legal@", "abuse@", "dmca@", "postmaster@", "taxcom",
    "security@", "dpo@", "gdpr@", "unsubscribe",
    "your_email", "youremail", "your-email", "name@domain", "user@",
    "press@", "presse@", "media@", "pr@", "sales@", "billing@", "accounting@",
    "support@", "support.", "@support.", "help@", "helpdesk@", "orders@", "order@",
    "feedback@", "client@", "clients@", "service@", "zakaz@", "audit-it.ru",
    "buh@", "buhgalter@", "dogovor@", "tender@",
)

CYR_TO_LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def _translit(text: str) -> str:
    return "".join(CYR_TO_LAT.get(ch, ch) for ch in text.lower())


def _clean_company_name(name: str) -> str:
    s = re.sub(r"\([^)]*\)", " ", name or "")
    s = re.sub(r"[«»\"'!]", " ", s)
    s = re.sub(r"\.(?:ру|рф|ru|com|io|org|net|tech|ai)\b", " ", s, flags=re.I)
    s = re.sub(r"\b(ооо|ао|пао|зао|оао|ип|ано|нко|группа компаний|гк|агентство|компания|llc|inc|ltd|gmbh)\b", " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s


ANONYMOUS_COMPANY_MARKERS = (
    "компания скрыта", "скрытая компания", "скрыта", "не указана", "не указан",
    "hirify plus", "confidential", "anonymous", "анонимн", "инкогнито",
    "incognito", "hidden company", "undisclosed", "getmatch agency",
    "прямой работодатель", "direct employer", "кадровое агентство",
)


def _is_anonymous_company(company_name: str) -> bool:
    low = (company_name or "").strip().lower()
    if not low:
        return True
    return any(m in low for m in ANONYMOUS_COMPANY_MARKERS)


def _looks_like_person_name(company_name: str) -> bool:
    """Определяет ИП / ФИО физлица (например, «Шестаков Сергей Борисович»), чтобы не искать по каталогам ЕГРЮЛ."""
    raw = (company_name or "").strip()
    if re.match(r"^ип\s+", raw, re.I):
        return True
    parts = re.findall(r"[А-ЯЁ][а-яё]+", raw)
    if len(parts) == 3 and re.search(r"(ович|евич|ич|овна|евна|ична)$", parts[2].lower()):
        return True
    return False


def _match_known_company(company_name: str) -> Optional[Dict[str, Any]]:
    raw = (company_name or "").strip().lower()
    if not raw:
        return None
    for prof in KNOWN_COMPANY_PROFILES:
        for pat in prof["patterns"]:
            if re.search(pat, raw, re.I):
                return prof
    return None


def _extract_emails_from_text(text: str) -> List[str]:
    if not text:
        return []
    found = re.findall(r"[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]{2,120}\.[a-zA-Z]{2,10}", text)
    out: List[str] = []
    seen = set()
    for em in found:
        low = em.lower().strip(".")
        if low in seen:
            continue
        if any(bad in low for bad in IGNORE_EMAIL_SUBSTRINGS):
            continue
        seen.add(low)
        out.append(low)
    return out


def _extract_telegrams(text: str) -> List[str]:
    if not text:
        return []
    found = re.findall(r"(?:https?://)?t\.me/([a-zA-Z0-9_]{4,32})|(?<![a-zA-Z0-9._%+-])@([a-zA-Z][a-zA-Z0-9_]{4,31})", text)
    out: List[str] = []
    seen = set()
    for g1, g2 in found:
        handle = (g1 or g2 or "").strip()
        low = handle.lower()
        if not handle or low in seen or low in ("gmail", "yandex", "mail", "outlook", "hirify", "support"):
            continue
        seen.add(low)
        out.append(f"@{handle}")
    return out[:6]


def _classify_email(email: str, target_domain: Optional[str] = None, allowed_domains: Optional[Set[str]] = None) -> Tuple[str, int]:
    local, _, dom = email.partition("@")
    local_l = local.lower()
    dom_l = dom.lower()
    allowed = set(allowed_domains or ())
    if target_domain:
        allowed.add(target_domain.lower())
    same_domain = any(dom_l == ad or dom_l.endswith("." + ad) for ad in allowed)
    same_domain_bonus = 25 if same_domain else 0

    for pref in HR_PREFIXES:
        if local_l == pref or local_l.startswith(pref + ".") or local_l.startswith(pref + "_") or local_l.startswith(pref + "-") or pref in local_l:
            return "hr", 100 + same_domain_bonus
    for pref in GENERAL_PREFIXES:
        if local_l == pref or local_l.startswith(pref + "."):
            return "general", 60 + same_domain_bonus
    return "other", 30 + same_domain_bonus


def _root_domain(host: str) -> str:
    h = (host or "").lower().removeprefix("www.").strip(".")
    parts = h.split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "spb", "msk"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else h


def _is_blocked_domain(host: str, allowed_domains: Optional[Set[str]] = None) -> bool:
    h = (host or "").lower().removeprefix("www.")
    if not h or "." not in h:
        return True
    if allowed_domains:
        for ad in allowed_domains:
            if h == ad or h.endswith("." + ad):
                return False
    return any(h == jb or h.endswith("." + jb) for jb in JOB_BOARD_DOMAINS)


def _company_brand_tokens(company_name: str) -> Tuple[List[str], str, List[str]]:
    """
    Возвращает (значимые токены, склеенное лат. имя, все слова) с поддержкой коротких брендов (VK, S7, X5).
    """
    clean = _clean_company_name(company_name)
    raw_words = re.findall(r"[a-zа-яё0-9]{2,}", clean.lower())
    significant: List[str] = []
    for w in raw_words:
        tr = re.sub(r"[^a-z0-9]", "", _translit(w))
        if w in GENERIC_BRAND_WORDS or tr in GENERIC_BRAND_WORDS:
            continue
        if len(w) >= 2:
            significant.append(w)
        if tr and tr != w and len(tr) >= 2:
            significant.append(tr)
    joined_all = re.sub(r"[^a-z0-9]", "", _translit(clean))
    joined_sig = "".join(
        re.sub(r"[^a-z0-9]", "", _translit(w))
        for w in raw_words
        if w not in GENERIC_BRAND_WORDS and re.sub(r"[^a-z0-9]", "", _translit(w)) not in GENERIC_BRAND_WORDS
    )
    return list(dict.fromkeys(significant)), (joined_sig or joined_all), raw_words


def _phonetic_norm(s: str) -> str:
    """Нормализует типичные различия транслитерации RU↔EN (ks↔x, ph↔f, y↔i, double letters)."""
    x = re.sub(r"[^a-z0-9]", "", (s or "").lower())
    x = x.replace("ks", "x").replace("cs", "x").replace("ph", "f").replace("ck", "k").replace("qu", "kv")
    x = x.replace("y", "i")
    x = re.sub(r"([a-z])\1+", r"\1", x)
    return x


def _domain_matches_company(domain_host: str, company_name: str) -> Tuple[bool, int]:
    """
    Строго проверяет, принадлежит ли домен именно указанной компании.
    Исключает ложные совпадения: VK -> vkusvill.ru, АИМОР -> a2im.org, ГПМ Партнер -> embit.ru.
    """
    rdom = _root_domain(domain_host)
    if not rdom or "." not in rdom:
        return False, 0
    dom_raw = rdom.split(".")[0].lower()
    dom_base = re.sub(r"[^a-z0-9]", "", dom_raw)
    dom_phon = _phonetic_norm(dom_base)
    dom_parts = [p for p in re.split(r"[-_]", dom_raw) if p]
    dom_parts_phon = [_phonetic_norm(p) for p in dom_parts]

    sig_tokens, joined, raw_words = _company_brand_tokens(company_name)
    if not joined and not sig_tokens:
        return False, 0
    joined_phon = _phonetic_norm(joined)

    # Короткие бренды (<= 3 символов, напр. VK, S7, X5, МТС, ГПМ):
    # принимаем ТОЛЬКО точное совпадение либо brand + стандартный суффикс (vkteam, s7group, gpmtech)
    if len(joined) <= 3:
        if dom_base == joined or joined in dom_parts:
            return True, 10
        for suf in SHORT_BRAND_SUFFIXES:
            if dom_base == joined + suf or dom_base == suf + joined:
                return True, 8
        return False, 0

    # Точное совпадение склеенного бренда (ostrovok.ru, vseinstrumenti.ru, yandex.ru)
    if dom_base == joined or (len(joined_phon) >= 4 and dom_phon == joined_phon):
        return True, 10

    # Совпадение по значимым латинским токенам (длиной >= 4 или точным сегментом через дефис)
    lat_tokens = [re.sub(r"[^a-z0-9]", "", _translit(t)) for t in sig_tokens]
    lat_tokens = [t for t in dict.fromkeys(lat_tokens) if t and t not in GENERIC_BRAND_WORDS]

    best = 0
    for tok in lat_tokens:
        tok_phon = _phonetic_norm(tok)
        if len(tok) <= 3:
            if dom_base == tok or tok in dom_parts:
                best = max(best, 7)
            continue
        if dom_base == tok or (len(tok_phon) >= 4 and dom_phon == tok_phon):
            best = max(best, 10)
        elif tok in dom_parts or (len(tok_phon) >= 4 and tok_phon in dom_parts_phon):
            best = max(best, 8)
        elif tok in dom_base or (len(tok_phon) >= 4 and tok_phon in dom_phon):
            ratio = len(tok_phon) / max(len(dom_phon), 1)
            if ratio >= 0.45:
                best = max(best, 7 if ratio >= 0.65 else 5)
        elif len(dom_base) >= 4 and (dom_base in joined or (len(dom_phon) >= 4 and dom_phon in joined_phon)):
            ratio = len(dom_phon) / max(len(joined_phon), 1)
            if ratio >= 0.5:
                best = max(best, 6)

    # Полное название (включая склеенное) внутри домена (напр. okna-vinchelli.ru для Винчелли)
    if (joined in dom_base or (len(joined_phon) >= 4 and joined_phon in dom_phon)) and (len(joined_phon) / max(len(dom_phon), 1)) >= 0.45:
        best = max(best, 8)

    return (best >= 5), best


def _word_boundary_in(token: str, text: str) -> bool:
    if not token or not text:
        return False
    return bool(re.search(rf"(?<![a-zа-яё0-9]){re.escape(token)}(?![a-zа-яё0-9])", text, re.I))


async def _resolve_company_domain(
    company_name: str,
    apply_url: Optional[str] = None,
    custom_domain: Optional[str] = None,
    allowed_domains: Optional[Set[str]] = None,
) -> Tuple[Optional[str], bool]:
    """Возвращает (domain, is_verified)."""
    if custom_domain and custom_domain.strip():
        d = custom_domain.strip().lower()
        d = re.sub(r"^https?://", "", d).split("/")[0].removeprefix("www.")
        if "." in d:
            return d, True

    # 1. Если apply_url ведёт прямо на сайт компании (не джоб-борд)
    if apply_url:
        try:
            host = (urlparse(apply_url).hostname or "").lower().removeprefix("www.")
            if host and not _is_blocked_domain(host, allowed_domains=allowed_domains):
                rdom = _root_domain(host)
                ok, _ = _domain_matches_company(rdom, company_name)
                if ok:
                    return rdom, True
        except Exception:
            pass

    # 2. Если само название компании содержит домен (например Aviasales.ru, ВсеИнструменты.ру)
    m_dom = re.search(r"\b([a-zA-Z0-9-]+\.(?:ru|com|io|org|net|tech|dev|ai|co|kz|by))\b", company_name or "", re.I)
    if m_dom:
        return m_dom.group(1).lower(), True

    clean = _clean_company_name(company_name)
    if not clean or _is_anonymous_company(company_name) or _looks_like_person_name(company_name):
        return None, False

    # 3. Clearbit Company Autocomplete — принимаем ТОЛЬКО если домен строго прошёл _domain_matches_company!
    tr = _translit(clean)
    queries = [tr, clean] if tr != clean.lower() else [clean]
    is_cyr = bool(re.search(r"[а-яё]", company_name or "", re.I))

    best_dom: Optional[str] = None
    best_score = -1

    async with httpx.AsyncClient(timeout=6.0, headers={"User-Agent": UA}) as client:
        for q in queries:
            try:
                resp = await client.get(
                    f"https://autocomplete.clearbit.com/v1/companies/suggest?query={quote(q)}"
                )
                if resp.status_code == 200:
                    arr = resp.json()
                    if isinstance(arr, list):
                        for item in arr[:6]:
                            dom = _root_domain((item.get("domain") or "").lower())
                            if not dom or _is_blocked_domain(dom, allowed_domains=allowed_domains):
                                continue
                            ok, sc = _domain_matches_company(dom, company_name)
                            if not ok:
                                continue
                            # Для русскоязычных компаний .ru имеет сильный приоритет над .com
                            total_sc = sc * 10 + (20 if (is_cyr and dom.endswith(".ru")) else (6 if dom.endswith(".ru") else 0))
                            if total_sc > best_score:
                                best_score = total_sc
                                best_dom = dom
            except Exception:
                continue

    return best_dom, bool(best_dom)


def _ddgs_search_sync(query: str, max_results: int = 6) -> Tuple[List[Dict[str, Any]], str]:
    """Ищет в Google Search (основной) с резервным переходом на Bing / Yahoo при лимите."""
    try:
        from ddgs import DDGS
    except Exception:
        return [], ""

    for backend in ("google", "bing", "yahoo"):
        try:
            res = DDGS(timeout=6).text(query, region="ru-ru", max_results=max_results, backend=backend)
            if res:
                return list(res), backend
        except Exception:
            continue
    return [], ""


async def _search_engine_hr_lookup(
    company_name: str,
    allowed_domains: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    Обращается в Google Search по запросам:
    1) «{компания} почта корпоративная hr»
    2) «{компания} официальный сайт контакты»
    Строго верифицирует, что найденный домен и email принадлежат именно целевой компании.
    """
    clean = _clean_company_name(company_name)
    if not clean or _is_anonymous_company(company_name) or _looks_like_person_name(company_name):
        return {"domain": None, "urls": [], "emails": [], "telegrams": [], "engine": "", "queries": []}

    sig_tokens, joined, _ = _company_brand_tokens(company_name)
    is_cyr = bool(re.search(r"[а-яё]", company_name or "", re.I))
    queries_used: List[str] = []
    all_results: List[Tuple[Dict[str, Any], str]] = []

    q1 = f"{clean} почта корпоративная hr"
    queries_used.append(q1)
    res1, eng1 = await asyncio.to_thread(_ddgs_search_sync, q1, 6)
    for r in res1:
        all_results.append((r, eng1))

    has_verified_site = any(
        _domain_matches_company(urlparse(r.get("href") or "").hostname or "", company_name)[0]
        and not _is_blocked_domain(urlparse(r.get("href") or "").hostname or "", allowed_domains=allowed_domains)
        for r, _ in all_results
    )
    if not res1 or not has_verified_site:
        q2 = f"{clean} официальный сайт контакты"
        queries_used.append(q2)
        res2, eng2 = await asyncio.to_thread(_ddgs_search_sync, q2, 6)
        for r in res2:
            all_results.append((r, eng2))

    domain_scores: Dict[str, int] = {}
    candidate_urls: List[Tuple[int, str]] = []
    snippet_emails: List[Tuple[str, str, str]] = []
    snippet_tgs: List[str] = []
    used_engine = eng1 or (all_results[0][1] if all_results else "")

    for r, eng in all_results:
        href = (r.get("href") or "").strip()
        title = (r.get("title") or "").strip()
        body = (r.get("body") or "").strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        rdom = _root_domain(host) if host else ""

        dom_ok, dom_sc = _domain_matches_company(rdom, company_name) if rdom else (False, 0)
        title_hits = sum(1 for tok in sig_tokens if _word_boundary_in(tok, title))
        body_hits = sum(1 for tok in sig_tokens if len(tok) >= 3 and _word_boundary_in(tok, body))

        # Официальный сайт компании — принимаем ТОЛЬКО если домен прошёл строгую проверку бренда!
        if host and not _is_blocked_domain(host, allowed_domains=allowed_domains) and dom_ok:
            score = dom_sc * 12 + title_hits * 8 + body_hits * 2
            # Для русскоязычных компаний отдаём приоритет .ru над .com
            if rdom.endswith(".ru"):
                score += 22 if is_cyr else 8
            elif rdom.endswith(".рф") or rdom.endswith(".company"):
                score += 10
            if any(k in href.lower() for k in ("contact", "kontak", "career", "job", "vacanc", "hr", "rabot")):
                score += 6
            if score > domain_scores.get(rdom, -1):
                domain_scores[rdom] = score
            candidate_urls.append((score, href))

        # Email из сниппета берём ТОЛЬКО если домен самого email строго соответствует нашей компании!
        if title_hits > 0 or dom_ok:
            for em in _extract_emails_from_text(f"{title} {body}"):
                em_dom_root = _root_domain(em.partition("@")[2].lower())
                em_ok, _ = _domain_matches_company(em_dom_root, company_name)
                if em_ok and not _is_blocked_domain(em_dom_root, allowed_domains=allowed_domains):
                    snippet_emails.append((em, href or f"search:{eng}", f"Google/Поиск ({eng})"))
            if dom_ok:
                snippet_tgs.extend(_extract_telegrams(f"{title} {body}"))

    best_domain = None
    if domain_scores:
        best_domain, best_sc = max(domain_scores.items(), key=lambda kv: kv[1])
        if best_sc < 50:
            best_domain = None

    filtered_urls: List[str] = []
    if best_domain:
        for _, u in sorted(candidate_urls, key=lambda x: x[0], reverse=True):
            h = (urlparse(u).hostname or "").lower().removeprefix("www.")
            if h == best_domain or h.endswith("." + best_domain):
                if u not in filtered_urls:
                    filtered_urls.append(u)

    return {
        "domain": best_domain,
        "urls": filtered_urls[:4],
        "emails": snippet_emails,
        "telegrams": snippet_tgs,
        "engine": used_engine,
        "queries": queries_used,
    }


async def find_company_hr_contacts(
    company_name: str,
    vacancy_text: str = "",
    apply_url: Optional[str] = None,
    revealed_contacts: Optional[Any] = None,
    custom_domain: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Ищет реальные опубликованные корпоративные HR-контакты и официальные карьерные порталы:
    1) Из раскрытых контактов Hirify и текста самой вакансии (высший приоритет)
    2) Проверка реестра крупных компаний (VK Team, Яндекс Работа, Авито, Т-Банк, Сбер и др.) —
       защищает от ложных совпадений (VK ≠ vkusvill.ru, Яндекс = yandex.ru ≠ yandex.com)
    3) Через Google Поиск + строгую бренд-верификацию домена + сканирование /careers и /contacts
    """
    candidates: Dict[str, Dict[str, Any]] = {}
    telegrams: List[str] = []

    known_prof = None if (custom_domain and custom_domain.strip()) else _match_known_company(company_name)
    allowed_domains: Set[str] = set(known_prof["allowed_domains"]) if known_prof else set()
    career_portal_url: Optional[str] = known_prof["career_portal_url"] if known_prof else None
    career_portal_name: Optional[str] = known_prof["portal_name"] if known_prof else None
    portal_note: Optional[str] = None

    domain: Optional[str] = None
    domain_verified = False
    search_info: Dict[str, Any] = {"domain": None, "urls": [], "emails": [], "telegrams": [], "engine": "", "queries": []}

    if known_prof:
        domain = known_prof["canonical_domain"]
        domain_verified = True
    else:
        domain, domain_verified = await _resolve_company_domain(
            company_name, apply_url=apply_url, custom_domain=custom_domain, allowed_domains=allowed_domains
        )
        if not custom_domain:
            search_info = await _search_engine_hr_lookup(company_name, allowed_domains=allowed_domains)
            if search_info.get("domain"):
                domain = search_info["domain"]
                domain_verified = True

    if domain:
        allowed_domains.add(domain)

    def add_email(em: str, source_url: str, label: str = "", strict_domain: bool = False):
        if strict_domain and allowed_domains:
            em_dom = _root_domain(em.partition("@")[2].lower())
            if not any(em_dom == ad or em_dom.endswith("." + ad) for ad in allowed_domains):
                return
        kind, prio = _classify_email(em, domain, allowed_domains=allowed_domains)
        if em not in candidates or prio > candidates[em]["priority"]:
            candidates[em] = {
                "email": em,
                "kind": kind,  # hr | general | other
                "priority": prio,
                "source_url": source_url,
                "source_label": label or source_url,
            }

    # Шаг 1: Прямые контакты из Hirify reveal и текста вакансии (доверяем напрямую)
    if revealed_contacts:
        rev_str = str(revealed_contacts)
        for em in _extract_emails_from_text(rev_str):
            add_email(em, "hirify_reveal", "Раскрыто через Hirify API", strict_domain=False)
        telegrams.extend(_extract_telegrams(rev_str))

    for em in _extract_emails_from_text(vacancy_text):
        add_email(em, "vacancy_text", "Из текста вакансии", strict_domain=False)
    telegrams.extend(_extract_telegrams(vacancy_text))

    # Если это крупная компания с закрытой HR-почтой (VK, Яндекс, Сбер, Авито, Т-Банк и т.д.)
    # и в тексте вакансии нет личной почты рекрутера — сразу возвращаем официальный карьерный портал!
    if known_prof and known_prof.get("no_open_hr_email") and not candidates:
        portal_note = (
            f"У {company_name} нет открытой общей HR-почты — отклики принимаются через "
            f"официальный сервис найма {career_portal_name}."
        )
        return {
            "company_name": company_name,
            "domain": domain,
            "domain_verified": True,
            "website_url": f"https://{domain}" if domain else None,
            "career_portal_url": career_portal_url,
            "career_portal_name": career_portal_name,
            "portal_note": portal_note,
            "career_urls": [career_portal_url] if career_portal_url else [],
            "scanned_count": 0,
            "search_engine": "career_portal",
            "search_queries": [],
            "emails": [],
            "best_email": None,
            "telegrams": list(dict.fromkeys(telegrams))[:5],
        }

    # Шаг 2: Email из сниппетов Google (строго с верифицированного домена)
    for em, src_u, src_lbl in search_info.get("emails") or []:
        add_email(em, src_u, src_lbl, strict_domain=True)
    telegrams.extend(search_info.get("telegrams") or [])

    # Шаг 3: Сканируем публичные страницы официального верифицированного сайта компании
    website_url = f"https://{domain}" if domain else None
    career_urls: List[str] = list(search_info.get("urls") or [])
    if career_portal_url and career_portal_url not in career_urls:
        career_urls.insert(0, career_portal_url)
    scanned_urls: List[str] = []

    if domain and domain_verified:
        home_url = f"https://{domain}/"
        async with httpx.AsyncClient(
            timeout=6.5,
            follow_redirects=True,
            headers={"User-Agent": UA, "Accept-Language": "ru,en;q=0.9"},
        ) as client:
            home_html = ""
            try:
                r = await client.get(home_url)
                if r.status_code < 400:
                    scanned_urls.append(str(r.url))
                    home_html = r.text[:250_000]
                    for em in _extract_emails_from_text(home_html):
                        add_email(em, str(r.url), f"Сайт {domain}", strict_domain=True)
                    telegrams.extend(_extract_telegrams(home_html))

                    hrefs = re.findall(
                        r'href=["\']([^"\']*(?:career|job|vacanc|contact|kontak|rabot|team|hr|about)[^"\']*)["\']',
                        home_html,
                        re.I,
                    )
                    for h in hrefs:
                        full = urljoin(str(r.url), h)
                        host = (urlparse(full).hostname or "").lower()
                        if any(host == ad or host.endswith("." + ad) for ad in allowed_domains):
                            if full not in career_urls and len(career_urls) < 6:
                                career_urls.append(full)
            except Exception:
                pass

            for cand_u in (
                f"https://career.{domain}/",
                f"https://jobs.{domain}/",
                f"https://{domain}/contacts",
                f"https://{domain}/kontakty",
                f"https://{domain}/contact",
                f"https://{domain}/careers",
                f"https://{domain}/career",
                f"https://{domain}/about/contacts/",
            ):
                if cand_u not in career_urls and len(career_urls) < 8:
                    career_urls.append(cand_u)

            pages_to_scan = [u for u in career_urls if u.rstrip("/") != home_url.rstrip("/")][:6]

            async def scan_page(u: str):
                try:
                    resp = await client.get(u)
                    if resp.status_code < 400:
                        txt = resp.text[:350_000]
                        scanned_urls.append(str(resp.url))
                        for em in _extract_emails_from_text(txt):
                            add_email(
                                em,
                                str(resp.url),
                                f"Страница {urlparse(str(resp.url)).netloc}{urlparse(str(resp.url)).path or '/'}",
                                strict_domain=True,
                            )
                        telegrams.extend(_extract_telegrams(txt))
                except Exception:
                    pass

            await asyncio.gather(*(scan_page(u) for u in pages_to_scan))

    # Автообнаружение ссылки на карьерный портал среди найденных страниц сайта
    if not career_portal_url:
        for u in career_urls:
            if any(k in u.lower() for k in ("career", "job", "vacanc", "rabot", "team.")):
                career_portal_url = u
                career_portal_name = urlparse(u).hostname or domain
                break

    ranked = sorted(candidates.values(), key=lambda x: x["priority"], reverse=True)
    uniq_tg = list(dict.fromkeys(telegrams))[:5]

    if not ranked and _is_anonymous_company(company_name):
        portal_note = "Работодатель скрыл название компании — откликайтесь напрямую через ссылку вакансии."
    elif not ranked and _looks_like_person_name(company_name):
        portal_note = "Вакансия опубликована от ИП/физлица — корпоративная почта не определяется автоматически, откликайтесь по ссылке вакансии."
    elif not ranked and career_portal_url:
        portal_note = f"Открытый HR-email на сайте {domain} не опубликован — используйте карьерный портал {career_portal_name or domain}."

    return {
        "company_name": company_name,
        "domain": domain,
        "domain_verified": domain_verified,
        "website_url": website_url,
        "career_portal_url": career_portal_url,
        "career_portal_name": career_portal_name,
        "portal_note": portal_note,
        "career_urls": career_urls[:6],
        "scanned_count": len(scanned_urls),
        "search_engine": search_info.get("engine") or ("career_portal" if known_prof else ""),
        "search_queries": search_info.get("queries") or [],
        "emails": ranked[:8],
        "best_email": ranked[0]["email"] if ranked else None,
        "telegrams": uniq_tg,
    }


# ==================== SMTP SENDER (GMAIL / CUSTOM) ====================

def build_email_subject(vacancy_title: str, resume_short_label: str, candidate_name: str = "") -> str:
    prefix = f"{candidate_name.strip()} — отклик" if candidate_name and candidate_name.strip() else "Отклик"
    return f"{prefix} на вакансию «{vacancy_title}» ({resume_short_label})"


def _normalize_smtp_password(host: str, password: str) -> Tuple[str, Optional[str]]:
    raw = (password or "").strip()
    compact = raw.replace(" ", "")
    if "gmail" in (host or "").lower() or "googlemail" in (host or "").lower():
        if len(compact) == 16 and compact.isalnum():
            return compact, None
        return raw, (
            "Для Gmail (smtp.gmail.com) обычный пароль от Google-аккаунта не работает — Google сразу рвёт соединение. "
            "Нужен 16-значный «Пароль приложения» (App Password): откройте myaccount.google.com/apppasswords "
            "(сначала включите Двухэтапную аутентификацию), создайте пароль для «Почты» и вставьте его в Настройки → 04 · Почта HR. "
            "Либо переключитесь на Яндекс Почту / Mail.ru (тоже с паролем приложения)."
        )
    return raw, None


def _smtp_send_sync(
    *,
    host: str,
    port: int,
    user: str,
    password: str,
    from_name: str,
    to_email: str,
    subject: str,
    body_text: str,
    pdf_bytes: Optional[bytes],
    pdf_filename: str,
    extra_attachments: Optional[List[Tuple[bytes, str]]] = None,
) -> None:
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, user)) if from_name else user
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Reply-To"] = user

    msg.set_content(body_text)
    body_html = (
        '<div style="font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, sans-serif; '
        'font-size: 14.5px; line-height: 1.6; color: #1A202C; max-width: 680px;">'
        + "".join(
            f"<p style='margin:0 0 10px;'>{html.escape(par).replace(chr(10), '<br>')}</p>"
            for par in body_text.strip().split("\n\n")
        )
        + "</div>"
    )
    msg.add_alternative(body_html, subtype="html")

    if pdf_bytes:
        msg.add_attachment(
            pdf_bytes,
            maintype="application",
            subtype="pdf",
            filename=pdf_filename,
        )
    for att_bytes, att_name in (extra_attachments or []):
        if att_bytes:
            msg.add_attachment(
                att_bytes,
                maintype="application",
                subtype="pdf",
                filename=att_name,
            )

    ctx = ssl.create_default_context()
    if int(port) == 465:
        with smtplib.SMTP_SSL(host, int(port), timeout=20, context=ctx) as srv:
            srv.ehlo()
            srv.login(user, password)
            srv.send_message(msg)
    else:
        with smtplib.SMTP(host, int(port), timeout=20) as srv:
            srv.ehlo()
            srv.starttls(context=ctx)
            srv.ehlo()
            srv.login(user, password)
            srv.send_message(msg)


async def send_hr_email(
    *,
    settings: Dict[str, Any],
    to_email: str,
    subject: str,
    body_text: str,
    pdf_bytes: Optional[bytes] = None,
    pdf_filename: str = "Candidate_CV.pdf",
    extra_attachments: Optional[List[Tuple[bytes, str]]] = None,
) -> Dict[str, Any]:
    host = (settings.get("smtp_host") or "smtp.gmail.com").strip()
    port = int(settings.get("smtp_port") or 465)
    user = (settings.get("smtp_user") or "").strip()
    password, pw_err = _normalize_smtp_password(host, str(settings.get("smtp_password") or ""))
    cand = settings.get("candidate_profile") or {}
    from_name = (settings.get("smtp_from_name") or cand.get("full_name") or "").strip()

    if not user or not password:
        return {
            "ok": False,
            "requires_smtp": True,
            "auth_error": True,
            "error": "Укажите Email и 16-значный Пароль приложения в «Настройки → 04 · Почта HR (SMTP)», либо используйте «Открыть в Gmail».",
        }
    if pw_err:
        return {"ok": False, "auth_error": True, "error": pw_err}

    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", to_email.strip()):
        return {"ok": False, "error": "Некорректный email получателя"}

    try:
        await asyncio.to_thread(
            _smtp_send_sync,
            host=host,
            port=port,
            user=user,
            password=password,
            from_name=from_name,
            to_email=to_email.strip(),
            subject=subject.strip(),
            body_text=body_text.strip(),
            pdf_bytes=pdf_bytes,
            pdf_filename=pdf_filename,
            extra_attachments=extra_attachments,
        )
        return {
            "ok": True,
            "to": to_email.strip(),
            "attached_pdf": bool(pdf_bytes),
            "attached_portfolio": bool(extra_attachments),
            "filename": pdf_filename,
        }
    except smtplib.SMTPAuthenticationError:
        return {
            "ok": False,
            "auth_error": True,
            "error": "Ошибка авторизации SMTP. Проверьте 16-значный «Пароль приложения» (Google Аккаунт → Безопасность → Пароли приложений).",
        }
    except smtplib.SMTPServerDisconnected:
        return {
            "ok": False,
            "auth_error": True,
            "error": f"Сервер {host}:{port} разорвал соединение при входе — для Gmail это почти всегда означает неверный пароль (нужен именно 16-значный App Password, не обычный пароль).",
        }
    except Exception as e:
        return {"ok": False, "error": f"Ошибка отправки SMTP: {e}"}


async def test_smtp_connection(settings: Dict[str, Any]) -> Dict[str, Any]:
    host = (settings.get("smtp_host") or "smtp.gmail.com").strip()
    port = int(settings.get("smtp_port") or 465)
    user = (settings.get("smtp_user") or "").strip()
    password, pw_err = _normalize_smtp_password(host, str(settings.get("smtp_password") or ""))
    if not user or not password:
        return {"ok": False, "error": "Заполните Email и Пароль приложения (App Password)"}
    if pw_err:
        return {"ok": False, "error": pw_err}

    def _check():
        ctx = ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=12, context=ctx) as srv:
                srv.ehlo()
                srv.login(user, password)
        else:
            with smtplib.SMTP(host, port, timeout=12) as srv:
                srv.ehlo()
                srv.starttls(context=ctx)
                srv.ehlo()
                srv.login(user, password)

    try:
        await asyncio.to_thread(_check)
        return {"ok": True, "message": f"SMTP подключён успешно ({user} через {host}:{port})"}
    except smtplib.SMTPAuthenticationError:
        return {"ok": False, "error": "Неверный логин или 16-значный Пароль приложения (App Password)"}
    except smtplib.SMTPServerDisconnected:
        return {"ok": False, "error": f"Сервер {host}:{port} сбросил соединение — убедитесь, что указан именно 16-значный Пароль приложения Gmail (myaccount.google.com/apppasswords), а не обычный пароль."}
    except Exception as e:
        return {"ok": False, "error": f"Не удалось подключиться к {host}:{port}: {e}"}
