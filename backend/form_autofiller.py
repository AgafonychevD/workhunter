"""
ИИ-автозаполнитель форм отклика в видимом браузере (Playwright, Human-in-the-Loop):
- Google Forms (docs.google.com/forms, forms.gle — включая многостраничные анкеты, radio, checkbox, dropdown)
- Playrix (playrix.com/careers, job.playrix.com) и кастомные карьерные порталы
- Прямые ATS-формы (Greenhouse + grnhse_iframe, Ashby, Lever, SmartRecruiters, Workable, InGameJob и др.)

Принцип работы:
1. Использует постоянный профиль браузера (data/browser_profile/) — 1 раз логинитесь в Google/сайты, сессия сохраняется.
2. Заранее экспортирует адаптированный PDF-CV и PDF-Портфолио в cv_exports/form_ready/ и автоматически загружает их в <input type="file">.
3. Стандартные поля (ФИО, Email, Телефон, Telegram, Город, Портфолио, Сопроводительное, GDPR/152-ФЗ) заполняет мгновенно из профиля.
4. Нестандартные/открытые вопросы анкеты отвечает через локальную Ollama / OpenAI (с честным fallback без выдумок).
5. НИКОГДА не обходит CAPTCHA и останавливается перед финальной кнопкой «Отправить», чтобы вы проверили ответы за 5 секунд и нажали Submit.
"""

import asyncio
import importlib.util
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from backend import db
from backend.ai_engine import _call_llm, _parse_json_safe, generate_cover_letter
from backend.cv_builder import render_cv_pdf_bytes
from backend.portfolio_builder import get_portfolio_data, render_portfolio_pdf_bytes
from backend.seed_resumes import CANDIDATE_PROFILE, build_safe_filename, format_work_formats_badge

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
BROWSER_PROFILE_DIR = DATA_DIR / "browser_profile"
FORM_READY_DIR = BASE_DIR / "cv_exports" / "form_ready"


def is_playwright_available() -> bool:
    return bool(importlib.util.find_spec("playwright"))


def _detect_form_kind(url: str) -> str:
    low = (url or "").lower()
    if "docs.google.com/forms" in low or "forms.gle/" in low:
        return "google_forms"
    if "playrix.com" in low:
        return "playrix"
    if "greenhouse.io" in low:
        return "greenhouse"
    if "ashbyhq.com" in low:
        return "ashby"
    if "lever.co" in low:
        return "lever"
    if "smartrecruiters.com" in low:
        return "smartrecruiters"
    if "workable.com" in low:
        return "workable"
    if "ingamejob.com" in low:
        return "ingamejob"
    return "generic_form"


def _detect_form_lang(texts: List[str]) -> str:
    blob = " ".join(texts or [])
    cyr = len(re.findall(r"[а-яёА-ЯЁ]", blob))
    lat = len(re.findall(r"[a-zA-Z]", blob))
    return "ru" if cyr >= max(8, int(lat * 0.35)) else "en"


def _build_profile_facts(
    settings: Dict[str, Any],
    resume: Dict[str, Any],
    cover_letter: str,
    lang: str,
) -> Dict[str, str]:
    cand = dict(CANDIDATE_PROFILE)
    if isinstance(settings.get("candidate_profile"), dict):
        cand.update(settings["candidate_profile"])

    links = [str(u).strip() for u in (cand.get("portfolio_links") or []) if str(u).strip()]
    doc_url = str(settings.get("portfolio_doc_url") or cand.get("portfolio_doc_url") or "").strip()
    if doc_url and not re.match(r"^https?://", doc_url, re.I):
        doc_url = "https://" + doc_url
    github_url = str(cand.get("github_url") or "").strip()
    linkedin_url = str(cand.get("linkedin_url") or "").strip()
    primary_portfolio = doc_url or (links[0] if links else "") or github_url
    email = str(cand.get("email") or "").strip()
    phone = str(cand.get("phone") or "").strip()
    tg = str(cand.get("telegram") or "").strip()
    tg_handle = (tg if tg.startswith("@") else f"@{tg.lstrip('@')}") if tg else ""
    tg_url = f"https://t.me/{tg_handle.lstrip('@')}" if tg_handle else ""

    ru_full = str(cand.get("full_name") or "Кандидат").strip()
    en_full = str(cand.get("full_name_en") or ru_full).strip()
    ru_parts = ru_full.split()
    en_parts = en_full.split()
    city = str(cand.get("city") or "Москва").split(",")[0].split("(")[0].strip()
    country = str(cand.get("country") or "Россия").strip()
    eng_lvl = str(cand.get("english_level") or "B2").strip()
    exp_yrs = str(cand.get("experience_years") or "2").strip()
    cur_comp = str(cand.get("current_company") or "").strip()
    salary = str(cand.get("salary_expectation") or "Обсуждается по итогам интервью").strip()
    fmts = cand.get("preferred_work_formats") or ["remote", "hybrid", "office"]
    wf_ru = " / ".join({"remote": "Удалённо", "hybrid": "Гибрид", "office": "Офис", "onsite": "Офис"}.get(str(f).lower(), str(f)) for f in fmts)
    wf_en = " / ".join({"remote": "Remote", "hybrid": "Hybrid", "office": "Office", "onsite": "Office"}.get(str(f).lower(), str(f)) for f in fmts)

    if lang == "ru":
        return {
            "first_name": ru_parts[0] if ru_parts else ru_full,
            "last_name": " ".join(ru_parts[1:]) if len(ru_parts) > 1 else "",
            "full_name": ru_full,
            "email": email,
            "phone": phone,
            "telegram": tg_handle,
            "telegram_url": tg_url,
            "city": city,
            "country": country,
            "location": format_work_formats_badge(cand),
            "current_company": cur_comp,
            "current_title": str(resume.get("short_label") or resume.get("title") or "Специалист"),
            "portfolio_url": primary_portfolio,
            "game_url": primary_portfolio,
            "github_url": github_url or primary_portfolio,
            "linkedin_url": linkedin_url,
            "education": str(cand.get("education") or ""),
            "english": f"{eng_lvl} ({cand.get('languages') or eng_lvl})",
            "experience_years": exp_yrs,
            "experience_text": f"{exp_yrs} года(лет) профильного опыта",
            "salary": salary,
            "work_format": wf_ru or "Удалённо / Гибрид / Офис",
            "cover_letter": (cover_letter or "").strip(),
        }
    return {
        "first_name": en_parts[0] if en_parts else en_full,
        "last_name": " ".join(en_parts[1:]) if len(en_parts) > 1 else "",
        "full_name": en_full,
        "email": email,
        "phone": phone,
        "telegram": tg_handle,
        "telegram_url": tg_url,
        "city": city,
        "country": country,
        "location": f"{city}, {country} ({wf_en})" if city else wf_en,
        "current_company": cur_comp,
        "current_title": str(resume.get("short_label") or resume.get("title") or "Specialist"),
        "portfolio_url": primary_portfolio,
        "game_url": primary_portfolio,
        "github_url": github_url or primary_portfolio,
        "linkedin_url": linkedin_url,
        "education": str(cand.get("education") or ""),
        "english": eng_lvl,
        "experience_years": exp_yrs,
        "experience_text": f"{exp_yrs}+ years of relevant experience",
        "salary": salary,
        "work_format": wf_en or "Remote / Hybrid / Office",
        "cover_letter": (cover_letter or "").strip(),
    }


def _match_standard_text_field(meta: str, input_type: str, facts: Dict[str, str]) -> Optional[str]:
    """Детерминированное сопоставление стандартных полей анкет (RU + EN)."""
    m = (meta or "").lower().strip()
    it = (input_type or "text").lower()

    if it == "email" or re.search(r"(\be-?mail\b|почт[ауеы]|электронн\w*\s+адрес)", m):
        return facts["email"]
    if it == "tel" or re.search(r"(\bphone\b|\bmobile\b|телефон|моб\.|номер\s+телефона|whatsapp)", m):
        return facts["phone"]
    if re.search(r"(\btelegram\b|телеграм|тг\b|\btg\b|мессенджер|messenger)", m):
        if it == "url" or any(k in m for k in ("ссылк", "link", "url", "http")):
            return facts["telegram_url"]
        return facts["telegram"]

    # Имя / Фамилия / ФИО (осторожно, чтобы не перепутать с названием компании!)
    if not any(k in m for k in ("company", "компан", "organization", "employer", "работодател", "project", "проект", "university", "вуз")):
        if re.search(r"(\bfirst[\s_-]?name\b|\bgiven[\s_-]?name\b|ваше\s+имя|^имя\b|имя\s*\*?$)", m) and not re.search(r"(фамили|last[\s_-]?name|full[\s_-]?name|отчеств)", m):
            return facts["first_name"]
        if re.search(r"(\blast[\s_-]?name\b|\bsurname\b|\bfamily[\s_-]?name\b|фамили[яюей])", m) and not re.search(r"(имя|first[\s_-]?name)", m):
            return facts["last_name"]
        if re.search(r"(\bfull[\s_-]?name\b|\bфио\b|ф\.и\.о|имя\s+и\s+фамили\w*|фамили\w*\s+и\s+имя|\byour\s+name\b|^name\s*\*?$|как\s+вас\s+зовут|представьтесь)", m):
            return facts["full_name"]

    # Ссылки: Портфолио / Сайт / YouTube / LinkedIn / GitHub
    if re.search(r"\blinkedin\b", m):
        return facts["linkedin_url"] or facts["portfolio_url"]
    if re.search(r"(\bportfolio\b|портфолио|\bwebsite\b|личный\s+сайт|ссылк\w*\s+на\s+проект|ссылк\w*\s+на\s+работ|\bgithub\b|\bbehance\b|\byoutube\b|ссылк\w*\s+на\s+резюме|resume\s+link)", m):
        return facts["portfolio_url"]

    # Локация / Город / Страна
    if re.search(r"(\bcountry\b|стран[аеуы]|страна\s+проживания)", m) and "city" not in m and "город" not in m:
        return facts["country"]
    if re.search(r"(\bcity\b|город\w*)", m) and "country" not in m and "стран" not in m:
        return facts["city"]
    if re.search(r"(\blocation\b|локаци\w*|местоположен\w*|откуда\s+вы|где\s+вы\s+находитесь|часов\w*\s+пояс|time\s*zone)", m):
        if "time" in m or "часов" in m:
            return "UTC+3 (Moscow)" if facts["city"] == "Moscow" else "UTC+3 (Москва)"
        return facts["location"]

    # Текущее место работы / должность / образование / опыт
    if re.search(r"(current\s+company|текущ\w*\s+компани|место\s+работы|последн\w*\s+место\s+работы)", m):
        return facts["current_company"]
    if re.search(r"(current\s+(title|role|position)|текущ\w*\s+должност|желаем\w*\s+должност)", m):
        return facts["current_title"]
    if re.search(r"(\beducation\b|образовани\w*|\bвуз\b|университет|\buniversity\b)", m):
        return facts["education"]
    if re.search(r"(\benglish\b|уровень\s+английск|английск\w*\s+язык)", m):
        return facts["english"]
    if re.search(r"(years?\s+of\s+experience|лет\s+опыта|сколько\s+лет\s+опыта|\bстаж\b)", m):
        return facts["experience_years"] if it == "number" else facts["experience_text"]
    if re.search(r"(\bsalary\b|зарплат\w*|ожидани\w*\s+по\s+(доходу|зарплат)|вилк[аеу]|compensation|оплат[аеу])", m):
        return "150000" if it == "number" else facts["salary"]

    # Сопроводительное письмо / О себе / Комментарий
    if re.search(r"(cover[\s_-]?letter|сопроводител\w*|о\s+себе|about\s+you|additional\s+information|дополнительн\w*\s+информац\w*|комментари\w*|почему\s+вы|why\s+do\s+you\s+want|motivation)", m):
        if facts["cover_letter"]:
            return facts["cover_letter"]

    return None


def _match_standard_choice(meta: str, options: List[str], facts: Dict[str, str]) -> Optional[List[str]]:
    """Детерминированный подбор варианта для radio / checkbox / select / listbox."""
    if not options:
        return None
    m = (meta or "").lower()

    def _pick_first_matching(patterns: List[str]) -> Optional[str]:
        for pat in patterns:
            for opt in options:
                if re.search(pat, opt, re.I):
                    return opt
        return None

    # Согласие на обработку ПДн / GDPR / 18+
    if re.search(r"(персональн\w*\s+данн|политик\w*\s+конфиденц|согласие|privacy|gdpr|consent|terms|18\s*(лет|\+|years))", m):
        hit = _pick_first_matching([r"\bда\b", r"\byes\b", r"соглас", r"agree", r"accept", r"confirm"])
        if hit:
            return [hit]

    # Уровень английского
    if re.search(r"(english|английск)", m):
        hit = _pick_first_matching([r"\bb2\b", r"upper[\s-]?intermediate", r"\bb1\b", r"intermediate"])
        if hit:
            return [hit]

    # Формат работы
    if re.search(r"(формат\s+работ|work\s*format|work\s*mode|remote|удалён|удален|офис|гибрид)", m):
        hit = _pick_first_matching([r"удалён|удален|remote", r"гибрид|hybrid", r"любой|any"])
        if hit:
            return [hit]

    # Откуда узнали о вакансии
    if re.search(r"(откуда\s+вы\s+узнали|источник|как\s+вы\s+узнали|how\s+did\s+you\s+hear|where\s+did\s+you\s+find|source)", m):
        hit = _pick_first_matching([
            r"telegram|телеграм",
            r"ingamejob|gamejobs|job\s*board|джоб",
            r"linkedin",
            r"сайт|career|website|компани",
            r"другое|other",
        ])
        if hit:
            return [hit]

    # Гражданство / Локация
    if re.search(r"(стран[аеу]|country|регион|region|где\s+вы\s+находитесь)", m):
        hit = _pick_first_matching([r"россия|russia", r"снг|cis", r"европа|europe|emea", r"другая|other"])
        if hit:
            return [hit]

    # Опыт в годах
    if re.search(r"(опыт|experience|стаж)", m) and any(re.search(r"\d", o) for o in options):
        hit = _pick_first_matching([r"2[\s–-]+[345]", r"1[\s–-]+3", r"\b2\b|\b3\b"])
        if hit:
            return [hit]

    return None


async def _answer_questions_with_ai(
    *,
    questions: List[Dict[str, Any]],
    vacancy: Optional[Dict[str, Any]],
    resume: Dict[str, Any],
    settings: Dict[str, Any],
    facts: Dict[str, str],
    lang: str,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """
    Отправляет оставшиеся открытые/кастомные вопросы анкеты одним компактным батч-запросом в Ollama/OpenAI.
    Возвращает dict: {str(qid): str | list[str]}.
    """
    if not questions:
        return {}

    answers: Dict[str, Any] = {}
    if use_llm and settings.get("ai_provider") != "heuristic":
        q_payload = [
            {
                "id": str(q["qid"]),
                "question": q["label"][:260],
                "kind": q["kind"],
                "required": bool(q.get("required")),
                "options": (q.get("options") or [])[:25],
            }
            for q in questions[:25]
        ]
        vac_title = (vacancy or {}).get("title") or resume.get("short_label") or "Product / Project Manager"
        vac_company = (vacancy or {}).get("company_title") or "Компания"
        lang_hint = "на русском языке" if lang == "ru" else "in clear professional English"

        port_data = get_portfolio_data(
            candidate=settings.get("candidate_profile"),
            custom_data=settings.get("portfolio_data"),
        )
        proj_summary = "; ".join(
            f"{p.get('name')} ({p.get('category')})" for p in (port_data.get("projects") or [])[:5]
        )

        system_prompt = (
            f"Ты заполняешь анкету отклика на вакансию от имени реального кандидата {facts['full_name']}. "
            "Отвечай СТРОГО валидным JSON-объектом вида {\"answers\": {\"<id>\": \"текст или точный вариант из options\"}}. "
            "Правила: 1) НИКОГДА не выдумывай несуществующие компании, дипломы или опыт. "
            "2) Для вопросов с options (radio/select/listbox) выбирай ТОЧНУЮ строку из options. "
            "3) Для checkbox с options верни массив из 1–3 точных строк из options. "
            "4) Открытые текстовые ответы пиши живо, конкретно, с цифрами из резюме (2–4 предложения), "
            f"{lang_hint}. 5) Если вопрос явно личный/неизвестный (например паспорт/ИНН/виза), верни пустую строку \"\"."
        )
        user_prompt = (
            f"ВАКАНСИЯ: {vac_title} @ {vac_company}\n"
            f"РЕЗЮМЕ КАНДИДАТА:\n{(resume.get('full_text') or '')[:2600]}\n\n"
            f"ПРОЕКТЫ ПОРТФОЛИО: {proj_summary or 'см. резюме'}\n"
            f"КОНТАКТЫ: {facts['full_name']}, {facts['city']}, {facts['email']}, {facts['phone']}, {facts['telegram']}, {facts['portfolio_url']}\n\n"
            f"ВОПРОСЫ АНКЕТЫ:\n{json.dumps(q_payload, ensure_ascii=False)}"
        )
        try:
            raw = await _call_llm(
                system_prompt,
                user_prompt,
                settings,
                json_mode=True,
                timeout=45.0,
            )
            parsed = _parse_json_safe(raw)
            if isinstance(parsed, dict):
                raw_ans = parsed.get("answers") if isinstance(parsed.get("answers"), dict) else parsed
                for k, v in raw_ans.items():
                    if v not in (None, "", []):
                        answers[str(k)] = v
        except Exception:
            pass

    # Аккуратный эвристический fallback для незаполненных открытых вопросов (без выдумок)
    for q in questions:
        qid = str(q["qid"])
        if qid in answers:
            continue
        lbl = (q.get("label") or "").lower()
        kind = q.get("kind") or "text"
        if kind in ("textarea", "text"):
            if any(k in lbl for k in ("игр", "game", "gamedev", "проект", "project", "кейс", "case", "достижен")):
                summary_txt = str(resume.get("summary") or "").strip()
                if summary_txt:
                    answers[qid] = summary_txt
            elif any(k in lbl for k in ("почему", "why", "мотивац", "интерес", "ожида", "расскажите", "tell us", "about", "комментар")):
                if facts["cover_letter"]:
                    answers[qid] = facts["cover_letter"]
    return answers


def _prepare_form_pdfs(
    *,
    settings: Dict[str, Any],
    resume: Dict[str, Any],
    vacancy: Optional[Dict[str, Any]],
    tailored_cv: bool = True,
    attach_portfolio: bool = False,
) -> Tuple[Path, Optional[Path]]:
    FORM_READY_DIR.mkdir(parents=True, exist_ok=True)
    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(resume.get("slug") or "cv"))
    comp_raw = str((vacancy or {}).get("company_title") or "form")
    safe_comp = re.sub(r"[^a-zA-Zа-яА-ЯёЁ0-9_-]+", "_", comp_raw)[:24].strip("_") or "form"
    cand = settings.get("candidate_profile")

    cv_bytes = render_cv_pdf_bytes(
        resume,
        candidate=cand,
        tailor_vacancy=(vacancy if (tailored_cv and vacancy) else None),
        portfolio_doc_url=settings.get("portfolio_doc_url"),
    )
    cv_path = FORM_READY_DIR / build_safe_filename(cand, f"CV_{safe_slug}_{safe_comp}", ext="pdf")
    cv_path.write_bytes(cv_bytes)

    port_path: Optional[Path] = None
    if attach_portfolio:
        port_bytes = render_portfolio_pdf_bytes(candidate=cand, custom_data=settings.get("portfolio_data"))
        port_path = FORM_READY_DIR / build_safe_filename(cand, "Portfolio", ext="pdf")
        port_path.write_bytes(port_bytes)

    return cv_path, port_path


async def _inject_review_banner(page, *, filled_count: int, files_uploaded: int, manual_notes: List[str], kind: str) -> None:
    """Показывает аккуратную плашку в правом верхнем углу браузера (исчезает по клику), не мешая форме."""
    notes_html = "".join(f"<li style='margin:2px 0;'>{n}</li>" for n in manual_notes[:4])
    payload = {
        "filled": filled_count,
        "files": files_uploaded,
        "kind": kind,
        "notesHtml": notes_html,
    }
    try:
        await page.evaluate(
            """(info) => {
              const old = document.getElementById('wh-autofill-banner');
              if (old) old.remove();
              const box = document.createElement('div');
              box.id = 'wh-autofill-banner';
              box.style.cssText = [
                'position:fixed', 'top:14px', 'right:14px', 'z-index:2147483647',
                'max-width:360px', 'padding:12px 14px', 'border-radius:14px',
                'background:#1D1D1F', 'color:#F5F5F7', 'font-family:Inter,system-ui,sans-serif',
                'font-size:12.5px', 'line-height:1.45', 'box-shadow:0 12px 32px rgba(0,0,0,0.28)',
                'border:1px solid rgba(255,255,255,0.14)'
              ].join(';');
              box.innerHTML = `
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
                  <strong style="color:#34D399;font-size:13px;">✓ WorkHunter заполнил форму</strong>
                  <button id="wh-banner-close" style="background:none;border:none;color:#A1A1A6;cursor:pointer;font-size:15px;padding:0 4px;">✕</button>
                </div>
                <div>Заполнено полей: <b>${info.filled}</b> · Файлов загружено: <b>${info.files}</b></div>
                ${info.notesHtml ? `<ul style="margin:6px 0 4px 16px;padding:0;color:#FCD34D;">${info.notesHtml}</ul>` : ''}
                <div style="margin-top:6px;color:#D1D5DB;font-size:11.5px;">Проверьте ответы (и капчу, если есть) и нажмите кнопку <b>«Отправить / Submit»</b>.</div>
              `;
              document.body.appendChild(box);
              const btn = document.getElementById('wh-banner-close');
              if (btn) btn.onclick = () => box.remove();
            }""",
            payload,
        )
    except Exception:
        pass


async def _detect_captcha(frame) -> Optional[str]:
    try:
        hit = await frame.evaluate(
            """() => {
              const html = document.documentElement ? document.documentElement.innerHTML.toLowerCase() : '';
              if (document.querySelector('iframe[src*="recaptcha"], .g-recaptcha, #recaptcha')) return 'reCAPTCHA';
              if (document.querySelector('iframe[src*="hcaptcha"], .h-captcha')) return 'hCaptcha';
              if (document.querySelector('iframe[src*="challenges.cloudflare.com"], .cf-turnstile, input[name="cf-turnstile-response"]')) return 'Cloudflare Turnstile';
              if (html.includes('g-recaptcha') || html.includes('recaptcha/api')) return 'reCAPTCHA';
              return null;
            }"""
        )
        return hit
    except Exception:
        return None


# ==================== ОСНОВНОЙ ВОРКЕР АВТОЗАПОЛНЕНИЯ ====================

class FormAutofillWorker:
    def __init__(self) -> None:
        self._pw = None
        self._context = None
        self._task: Optional[asyncio.Task] = None
        self._stop_requested = False
        self._lock = asyncio.Lock()
        self.state: Dict[str, Any] = {
            "is_running": False,
            "url": "",
            "vacancy_id": None,
            "detected_kind": "",
            "step": "",
            "filled_count": 0,
            "files_uploaded": 0,
            "pages_processed": 0,
            "cv_path": "",
            "portfolio_path": "",
            "manual_fields": [],
            "events": [],
            "last_error": None,
            "last_finished_at": None,
        }

    def _log(self, kind: str, title: str, detail: str) -> None:
        ev = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "kind": kind,  # info | ok | warn | error
            "title": title,
            "detail": detail,
        }
        self.state["events"] = ([ev] + self.state["events"])[:35]

    def get_status(self) -> Dict[str, Any]:
        return {
            **self.state,
            "playwright_available": is_playwright_available(),
            "browser_open": self._context is not None,
            "display_available": bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
            "profile_dir": str(BROWSER_PROFILE_DIR),
        }

    async def _ensure_browser_context(self):
        if self._context is not None:
            try:
                _ = self._context.pages
                return self._context
            except Exception:
                self._context = None

        if not is_playwright_available():
            raise RuntimeError("Playwright не установлен в .venv. Установите: .venv/bin/pip install playwright && .venv/bin/playwright install chromium")

        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise RuntimeError("Не найден графический экран (DISPLAY/WAYLAND_DISPLAY). Запускайте сервер из десктоп-сессии Linux.")

        from playwright.async_api import async_playwright

        BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        if self._pw is None:
            self._pw = await async_playwright().start()

        ctx = await self._pw.chromium.launch_persistent_context(
            user_data_dir=str(BROWSER_PROFILE_DIR),
            headless=False,
            viewport=None,
            accept_downloads=True,
            args=[
                "--start-maximized",
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )

        def _on_close():
            self._context = None

        ctx.on("close", _on_close)
        self._context = ctx
        return ctx

    async def open_profile_browser(self, url: str = "https://accounts.google.com/") -> Dict[str, Any]:
        """Открывает постоянный профиль Chromium, чтобы 1 раз войти в Google/сайты."""
        try:
            async with self._lock:
                ctx = await self._ensure_browser_context()
                page = await ctx.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=25000)
                try:
                    await page.bring_to_front()
                except Exception:
                    pass
            return {
                "ok": True,
                "message": "Открыто окно браузера с постоянным профилем WorkHunter. Войдите в Google один раз — сессия сохранится для всех форм!",
                "status": self.get_status(),
            }
        except Exception as e:
            return {"ok": False, "error": str(e), "status": self.get_status()}

    async def start(
        self,
        *,
        url: str,
        vacancy_id: Optional[int] = None,
        resume_slug: Optional[str] = None,
        cover_letter: Optional[str] = None,
        tailored_cv: bool = True,
        attach_portfolio: bool = False,
        use_llm: bool = True,
    ) -> Dict[str, Any]:
        clean_url = (url or "").strip()
        if not clean_url or not clean_url.startswith(("http://", "https://")):
            return {"started": False, "error": "Укажите корректную ссылку на форму (https://...)", "status": self.get_status()}
        if self.state["is_running"]:
            return {"started": False, "error": "Автозаполнение другой формы ещё выполняется — дождитесь завершения", "status": self.get_status()}

        self._stop_requested = False
        self.state.update(
            {
                "is_running": True,
                "url": clean_url,
                "vacancy_id": vacancy_id,
                "detected_kind": _detect_form_kind(clean_url),
                "step": "Подготовка PDF-резюме и запуск браузера…",
                "filled_count": 0,
                "files_uploaded": 0,
                "pages_processed": 0,
                "cv_path": "",
                "portfolio_path": "",
                "manual_fields": [],
                "events": [],
                "last_error": None,
            }
        )
        self._task = asyncio.create_task(
            self._run(
                url=clean_url,
                vacancy_id=vacancy_id,
                resume_slug=resume_slug,
                cover_letter=cover_letter,
                tailored_cv=tailored_cv,
                attach_portfolio=attach_portfolio,
                use_llm=use_llm,
            )
        )
        return {"started": True, "status": self.get_status()}

    async def stop(self, close_browser: bool = False) -> Dict[str, Any]:
        self._stop_requested = True
        if self._task and not self._task.done():
            self._task.cancel()
        if close_browser and self._context is not None:
            try:
                await self._context.close()
            except Exception:
                pass
            self._context = None
        return {"ok": True, "message": "Остановлено", "status": self.get_status()}

    async def shutdown(self) -> None:
        self._stop_requested = True
        if self._task and not self._task.done():
            self._task.cancel()
        if self._context is not None:
            try:
                await self._context.close()
            except Exception:
                pass
            self._context = None
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
            self._pw = None

    async def _run(
        self,
        *,
        url: str,
        vacancy_id: Optional[int],
        resume_slug: Optional[str],
        cover_letter: Optional[str],
        tailored_cv: bool,
        attach_portfolio: bool,
        use_llm: bool,
    ) -> None:
        try:
            settings = db.get_all_settings(mask_secrets=False)
            resumes = db.list_resumes(active_only=True) or db.list_resumes()
            vacancy = db.get_vacancy(vacancy_id) if vacancy_id else None
            app_rec = db.get_application_by_vacancy(vacancy_id) if vacancy_id else None

            slug = resume_slug or (app_rec or {}).get("resume_slug") or (vacancy or {}).get("ai_best_resume_slug")
            resume = next((r for r in resumes if r["slug"] == slug), resumes[0])

            letter = (cover_letter or (app_rec or {}).get("cover_letter") or "").strip()
            if not letter and vacancy:
                gen = await generate_cover_letter(
                    vacancy=vacancy,
                    resume=resume,
                    settings=settings,
                    tone=settings.get("default_tone", "balanced"),
                    use_llm=False,
                )
                letter = gen["cover_letter"]

            self.state["step"] = "Генерация PDF-CV и Портфолио…"
            cv_path, port_path = await asyncio.to_thread(
                _prepare_form_pdfs,
                settings=settings,
                resume=resume,
                vacancy=vacancy,
                tailored_cv=tailored_cv,
                attach_portfolio=attach_portfolio,
            )
            self.state["cv_path"] = str(cv_path)
            self.state["portfolio_path"] = str(port_path) if port_path else ""
            self._log("ok", "PDF готовы", f"CV: {cv_path.name}" + (f" · Портфолио: {port_path.name}" if port_path else ""))

            self.state["step"] = "Открываем форму в видимом браузере Chromium…"
            async with self._lock:
                ctx = await self._ensure_browser_context()
                page = await ctx.new_page()

            try:
                await page.bring_to_front()
            except Exception:
                pass

            await page.goto(url, wait_until="domcontentloaded", timeout=35000)
            await asyncio.sleep(1.5)

            final_url = page.url or url
            kind = _detect_form_kind(final_url)
            self.state["detected_kind"] = kind
            self._log("info", f"Страница открыта ({kind})", final_url[:110])

            # Проверка редиректа на Google Login (для Google Forms с загрузкой файлов)
            if "accounts.google.com" in final_url.lower():
                msg = "Форма требует вход в Google-аккаунт. Войдите в открывшемся окне браузера и нажмите «Автозаполнить» ещё раз (сессия сохранится навсегда)."
                self.state["manual_fields"].append(msg)
                self._log("warn", "Нужен вход в Google", msg)
                self.state["step"] = "Ожидание входа в Google в открытом браузере"
                return

            if kind == "google_forms":
                await self._fill_google_form(
                    page=page,
                    settings=settings,
                    resume=resume,
                    vacancy=vacancy,
                    cover_letter=letter,
                    cv_path=cv_path,
                    port_path=port_path,
                    use_llm=use_llm,
                )
            else:
                await self._fill_generic_or_ats_form(
                    page=page,
                    kind=kind,
                    settings=settings,
                    resume=resume,
                    vacancy=vacancy,
                    cover_letter=letter,
                    cv_path=cv_path,
                    port_path=port_path,
                    use_llm=use_llm,
                )

            # Проверяем CAPTCHA (никогда не обходим — честно предупреждаем пользователя)
            captcha_type = await _detect_captcha(page.main_frame)
            if not captcha_type:
                for fr in page.frames:
                    if fr != page.main_frame:
                        captcha_type = await _detect_captcha(fr)
                        if captcha_type:
                            break
            if captcha_type:
                note = f"Обнаружена {captcha_type} — пройдите проверку вручную перед отправкой"
                if note not in self.state["manual_fields"]:
                    self.state["manual_fields"].append(note)
                self._log("warn", f"Обнаружена {captcha_type}", "Пройдите капчу в окне браузера и нажмите «Отправить»")

            await _inject_review_banner(
                page,
                filled_count=self.state["filled_count"],
                files_uploaded=self.state["files_uploaded"],
                manual_notes=self.state["manual_fields"],
                kind=kind,
            )
            self.state["step"] = (
                f"Готово! Заполнено полей: {self.state['filled_count']}, файлов: {self.state['files_uploaded']}. "
                "Проверьте форму в открытом браузере и нажмите «Отправить»."
            )
            self._log("ok", "Автозаполнение завершено", self.state["step"])
        except asyncio.CancelledError:
            self._log("info", "Остановлено", "Автозаполнение прервано пользователем")
        except Exception as e:
            self.state["last_error"] = str(e)
            self.state["step"] = f"Ошибка: {str(e)[:150]}"
            self._log("error", "Ошибка автозаполнения", str(e)[:180])
        finally:
            self.state["is_running"] = False
            self.state["last_finished_at"] = datetime.now(timezone.utc).isoformat()

    # ---------------- ENGINE A: GOOGLE FORMS (SINGLE & MULTI-PAGE) ----------------

    async def _fill_google_form(
        self,
        *,
        page,
        settings: Dict[str, Any],
        resume: Dict[str, Any],
        vacancy: Optional[Dict[str, Any]],
        cover_letter: str,
        cv_path: Path,
        port_path: Optional[Path],
        use_llm: bool,
    ) -> None:
        for sec_idx in range(1, 9):
            if self._stop_requested:
                break
            self.state["pages_processed"] = sec_idx
            self.state["step"] = f"Google Forms · Анализ страницы {sec_idx}…"
            await asyncio.sleep(0.8)

            # Извлекаем все блоки вопросов на текущей странице Google Form
            extracted = await page.evaluate(
                """() => {
                  const items = Array.from(document.querySelectorAll('div[role="listitem"]'));
                  return items.map((el, idx) => {
                    const heading = el.querySelector('[role="heading"], .M7eMe, .HoXoMd');
                    const rawTitle = (heading ? heading.innerText : el.innerText.split('\\n')[0] || '').trim();
                    const title = rawTitle.replace(/\\s*\\*\\s*$/, '').trim();
                    const required = rawTitle.includes('*') || Boolean(el.querySelector('[aria-label*="Required"], [aria-label*="Обязательный"]'));

                    const textarea = el.querySelector('textarea:not([disabled])');
                    const textInp = el.querySelector('input[type="text"]:not([disabled]), input[type="email"]:not([disabled]), input[type="url"]:not([disabled]), input[type="tel"]:not([disabled]), input[type="number"]:not([disabled]), input[type="date"]:not([disabled])');
                    const radios = Array.from(el.querySelectorAll('div[role="radio"]'));
                    const checks = Array.from(el.querySelectorAll('div[role="checkbox"]'));
                    const listbox = el.querySelector('div[role="listbox"]');
                    const hasFileBtn = Boolean(
                      el.querySelector('[aria-label*="Add file"], [aria-label*="Добавить файл"]') ||
                      /добавить файл|add file|upload/i.test(el.innerText || '')
                    );

                    let kind = 'unknown';
                    let inputType = 'text';
                    let alreadyFilled = false;
                    let options = [];

                    if (radios.length) {
                      kind = 'radio';
                      options = radios.map(r => (r.getAttribute('data-value') || r.getAttribute('aria-label') || r.innerText || '').trim()).filter(Boolean);
                      alreadyFilled = radios.some(r => r.getAttribute('aria-checked') === 'true');
                    } else if (checks.length) {
                      kind = 'checkbox';
                      options = checks.map(c => (c.getAttribute('data-value') || c.getAttribute('aria-label') || c.innerText || '').trim()).filter(Boolean);
                      alreadyFilled = checks.some(c => c.getAttribute('aria-checked') === 'true');
                    } else if (listbox) {
                      kind = 'listbox';
                      const sel = listbox.querySelector('[aria-selected="true"]');
                      const selTxt = sel ? (sel.innerText || '').trim() : '';
                      alreadyFilled = Boolean(selTxt && !/^(выбрать|choose|select)$/i.test(selTxt));
                    } else if (textarea) {
                      kind = 'textarea';
                      alreadyFilled = Boolean((textarea.value || '').trim());
                    } else if (textInp) {
                      kind = 'text';
                      inputType = (textInp.getAttribute('type') || 'text').toLowerCase();
                      alreadyFilled = Boolean((textInp.value || '').trim());
                    } else if (hasFileBtn) {
                      kind = 'file';
                    }

                    return { idx, title, required, kind, inputType, alreadyFilled, options };
                  });
                }"""
            )

            # Читаем опции выпадающих списков (listbox) аккуратно, открывая каждый
            list_locators = page.locator('div[role="listitem"]')
            for q in extracted:
                if q["kind"] == "listbox" and not q["alreadyFilled"]:
                    try:
                        lb = list_locators.nth(q["idx"]).locator('div[role="listbox"]').first
                        await lb.click(timeout=2500)
                        await asyncio.sleep(0.35)
                        opts = await page.evaluate(
                            """() => Array.from(document.querySelectorAll('div[role="option"]'))
                              .map(o => (o.getAttribute('data-value') || o.innerText || '').trim())
                              .filter(t => t && !/^(выбрать|choose|select)$/i.test(t))"""
                        )
                        q["options"] = list(dict.fromkeys(opts))
                        await page.keyboard.press("Escape")
                        await asyncio.sleep(0.15)
                    except Exception:
                        pass

            lang = _detect_form_lang([q["title"] for q in extracted] + [await page.title()])
            facts = _build_profile_facts(settings, resume, cover_letter, lang)

            planned: Dict[int, Any] = {}
            ai_queue: List[Dict[str, Any]] = []

            for q in extracted:
                if q["alreadyFilled"] or not q["title"]:
                    continue
                if q["kind"] == "file":
                    note = f"Google Drive файл («{q['title'][:45]}»): прикрепите вручную из {cv_path.parent}"
                    if note not in self.state["manual_fields"]:
                        self.state["manual_fields"].append(note)
                    self._log("warn", "Загрузка файла (Google Drive)", note)
                    continue
                if q["kind"] in ("text", "textarea"):
                    val = _match_standard_text_field(q["title"], q["inputType"], facts)
                    if val:
                        planned[q["idx"]] = val
                    else:
                        ai_queue.append({"qid": q["idx"], "label": q["title"], "kind": q["kind"], "required": q["required"], "options": []})
                elif q["kind"] in ("radio", "checkbox", "listbox"):
                    choice = _match_standard_choice(q["title"], q["options"], facts)
                    if choice:
                        planned[q["idx"]] = choice if q["kind"] == "checkbox" else choice[0]
                    elif q["options"]:
                        ai_queue.append({"qid": q["idx"], "label": q["title"], "kind": q["kind"], "required": q["required"], "options": q["options"]})

            if ai_queue:
                self.state["step"] = f"Google Forms (стр. {sec_idx}): ИИ отвечает на {len(ai_queue)} вопросов…"
                ai_ans = await _answer_questions_with_ai(
                    questions=ai_queue,
                    vacancy=vacancy,
                    resume=resume,
                    settings=settings,
                    facts=facts,
                    lang=lang,
                    use_llm=use_llm,
                )
                for qid_str, val in ai_ans.items():
                    try:
                        planned[int(qid_str)] = val
                    except ValueError:
                        pass

            # Заполняем поля на текущей странице Google Form
            for q in extracted:
                idx = q["idx"]
                if idx not in planned:
                    continue
                ans = planned[idx]
                item_loc = list_locators.nth(idx)
                try:
                    if q["kind"] == "textarea":
                        await item_loc.locator("textarea").first.fill(str(ans), timeout=3000)
                        self.state["filled_count"] += 1
                    elif q["kind"] == "text":
                        await item_loc.locator("input").first.fill(str(ans), timeout=3000)
                        self.state["filled_count"] += 1
                    elif q["kind"] == "radio":
                        target_txt = str(ans[0] if isinstance(ans, list) and ans else ans).strip().lower()
                        clicked = False
                        radios = item_loc.locator('div[role="radio"]')
                        rcnt = await radios.count()
                        for ri in range(rcnt):
                            r_el = radios.nth(ri)
                            r_lbl = ((await r_el.get_attribute("data-value")) or (await r_el.get_attribute("aria-label")) or (await r_el.inner_text()) or "").strip().lower()
                            if r_lbl == target_txt or (target_txt and (target_txt in r_lbl or r_lbl in target_txt)):
                                await r_el.click(timeout=2500)
                                clicked = True
                                self.state["filled_count"] += 1
                                break
                        if not clicked:
                            self._log("warn", q["title"][:40], f"Не нашли radio-вариант: {target_txt[:50]}")
                    elif q["kind"] == "checkbox":
                        targets = ans if isinstance(ans, list) else [str(ans)]
                        targets_l = [str(t).strip().lower() for t in targets if str(t).strip()]
                        checks = item_loc.locator('div[role="checkbox"]')
                        ccnt = await checks.count()
                        hit_any = False
                        for ci in range(ccnt):
                            c_el = checks.nth(ci)
                            c_lbl = ((await c_el.get_attribute("data-value")) or (await c_el.get_attribute("aria-label")) or (await c_el.inner_text()) or "").strip().lower()
                            if any(t == c_lbl or (t and (t in c_lbl or c_lbl in t)) for t in targets_l):
                                if (await c_el.get_attribute("aria-checked")) != "true":
                                    await c_el.click(timeout=2500)
                                    hit_any = True
                        if hit_any:
                            self.state["filled_count"] += 1
                    elif q["kind"] == "listbox":
                        target_txt = str(ans[0] if isinstance(ans, list) and ans else ans).strip().lower()
                        lb = item_loc.locator('div[role="listbox"]').first
                        await lb.click(timeout=2500)
                        await asyncio.sleep(0.35)
                        opts_loc = page.locator('div[role="option"]')
                        ocnt = await opts_loc.count()
                        picked = False
                        for oi in range(ocnt):
                            o_el = opts_loc.nth(oi)
                            o_lbl = ((await o_el.get_attribute("data-value")) or (await o_el.inner_text()) or "").strip().lower()
                            if not o_lbl or re.match(r"^(выбрать|choose|select)$", o_lbl):
                                continue
                            if o_lbl == target_txt or (target_txt and (target_txt in o_lbl or o_lbl in target_txt)):
                                await o_el.click(timeout=2500)
                                picked = True
                                self.state["filled_count"] += 1
                                break
                        if not picked:
                            await page.keyboard.press("Escape")
                except Exception as fe:
                    self._log("warn", q["title"][:36], f"Пропущено поле: {str(fe)[:80]}")

            self._log("ok", f"Google Forms · стр. {sec_idx}", f"Заполнено полей (всего): {self.state['filled_count']}")

            # Проверяем: есть ли кнопка «Далее / Next» (и нет ли финальной «Отправить / Submit»)
            nav_info = await page.evaluate(
                """() => {
                  const btns = Array.from(document.querySelectorAll('div[role="button"], button'));
                  let hasSubmit = false;
                  let hasNext = false;
                  for (const b of btns) {
                    const st = window.getComputedStyle(b);
                    if (st.display === 'none' || st.visibility === 'hidden' || b.offsetParent === null) continue;
                    const txt = (b.innerText || b.getAttribute('aria-label') || '').trim().toLowerCase();
                    if (/^(отправить|submit|send)$/i.test(txt)) hasSubmit = true;
                    if (/^(далее|next|продолжить|continue)$/i.test(txt)) hasNext = true;
                  }
                  return { hasSubmit, hasNext };
                }"""
            )
            if nav_info.get("hasSubmit"):
                self._log("info", "Финальная страница формы", "Остановились перед кнопкой «Отправить» — проверьте ответы и отправьте!")
                break
            if nav_info.get("hasNext"):
                # Если на текущей странице есть незаполненные обязательные поля — не зацикливаемся
                next_btn = page.locator('div[role="button"], button').filter(has_text=re.compile(r"^(Далее|Next|Продолжить|Continue)$", re.I)).first
                try:
                    before_sig = await page.evaluate("() => document.body.innerText.slice(0, 400)")
                    await next_btn.click(timeout=3000)
                    await asyncio.sleep(1.3)
                    after_sig = await page.evaluate("() => document.body.innerText.slice(0, 400)")
                    if after_sig == before_sig:
                        note = f"На стр. {sec_idx} остались обязательные поля — заполните их и нажмите «Далее»"
                        self.state["manual_fields"].append(note)
                        self._log("warn", "Нужна проверка на стр. " + str(sec_idx), note)
                        break
                except Exception:
                    break
            else:
                break

    # ---------------- ENGINE B: PLAYRIX / ATS (GREENHOUSE, ASHBY, LEVER, SR, WORKABLE) / GENERIC ----------------

    async def _click_apply_trigger_if_needed(self, page) -> None:
        """Если открылась страница описания вакансии (Playrix / Ashby / Lever / Workable / Greenhouse), нажимает кнопку перехода к форме отклика."""
        try:
            has_inputs = await page.evaluate(
                """() => {
                  const visible = Array.from(document.querySelectorAll('input:not([type="hidden"]):not([type="search"]), textarea, input[type="file"]'))
                    .filter(el => el.type === 'file' || el.offsetParent !== null);
                  return visible.length >= 2;
                }"""
            )
            if has_inputs:
                return
            # Также проверяем наличие встроенного ATS-iframe (например Greenhouse)
            if any(fr != page.main_frame and any(k in (fr.url or "").lower() for k in ("greenhouse", "lever", "ashby", "workable", "huntflow", "playrix")) for fr in page.frames):
                return

            trigger_rx = re.compile(
                r"^(откликнуться|отправить\s+резюме|подать\s+заявку|заполнить\s+анкету|apply(\s+now|\s+for\s+this\s+job)?|application)$",
                re.I,
            )
            for sel in ('a, button, [role="tab"], [role="button"]',):
                cand = page.locator(sel).filter(has_text=trigger_rx)
                cnt = await cand.count()
                for i in range(min(cnt, 5)):
                    el = cand.nth(i)
                    if await el.is_visible():
                        await el.click(timeout=3500)
                        await asyncio.sleep(2.0)
                        self._log("info", "Переход к форме", "Нажали кнопку «Откликнуться / Apply»")
                        return
        except Exception:
            pass

    async def _pick_form_frame(self, page):
        """Выбирает фрейм с максимальным числом полей формы (учитывает Greenhouse grnhse_iframe и др.)."""
        best_frame = page.main_frame
        best_score = -1
        for fr in page.frames:
            try:
                sc = await fr.evaluate(
                    """() => {
                      const inps = document.querySelectorAll('input:not([type="hidden"]):not([type="search"]), textarea, select, input[type="file"]');
                      return inps.length;
                    }"""
                )
                if sc > best_score:
                    best_score = sc
                    best_frame = fr
            except Exception:
                continue
        return best_frame

    async def _fill_generic_or_ats_form(
        self,
        *,
        page,
        kind: str,
        settings: Dict[str, Any],
        resume: Dict[str, Any],
        vacancy: Optional[Dict[str, Any]],
        cover_letter: str,
        cv_path: Path,
        port_path: Optional[Path],
        use_llm: bool,
    ) -> None:
        self.state["pages_processed"] = 1
        self.state["step"] = f"Анализ формы ({kind})…"
        await self._click_apply_trigger_if_needed(page)

        frame = await self._pick_form_frame(page)

        # 1. Автозагрузка PDF-CV и PDF-Портфолио во все <input type="file">
        file_inputs = frame.locator('input[type="file"]')
        fcnt = await file_inputs.count()
        for fi in range(fcnt):
            finp = file_inputs.nth(fi)
            try:
                f_meta = await finp.evaluate(
                    """(el) => {
                      const lbl = el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null;
                      const wrap = el.closest('label, .field, .form-group, [class*="upload"], [class*="file"], [class*="field"], div');
                      return [
                        el.name || '', el.id || '', el.getAttribute('aria-label') || '',
                        el.getAttribute('accept') || '',
                        lbl ? lbl.innerText : '',
                        wrap ? (wrap.innerText || '').slice(0, 140) : ''
                      ].join(' ').toLowerCase();
                    }"""
                )
                if any(k in f_meta for k in ("photo", "avatar", "фото", "image")) and "pdf" not in f_meta:
                    continue
                is_port = bool(port_path and any(k in f_meta for k in ("portfolio", "портфолио", "cover", "сопроводит", "additional", "дополнит")) and not any(k in f_meta for k in ("resume", "резюме", "cv")))
                chosen_file = port_path if is_port else cv_path
                if chosen_file and chosen_file.exists():
                    await finp.set_input_files(str(chosen_file))
                    self.state["files_uploaded"] += 1
                    self._log("ok", "PDF загружен в форму", f"{chosen_file.name}")
                    await asyncio.sleep(0.5)
            except Exception as e:
                self._log("warn", "Загрузка файла", f"Не удалось загрузить файл автоматически: {str(e)[:90]}")

        if fcnt == 0:
            self.state["manual_fields"].append(f"Поле загрузки файла не найдено на странице — готовый CV: {cv_path.name}")

        # 2. Извлекаем все видимые текстовые поля, textarea, select и чекбоксы согласия
        fields = await frame.evaluate(
            """() => {
              const out = [];
              const seen = new Set();
              const els = Array.from(document.querySelectorAll('input, textarea, select'));

              function findLabel(el) {
                const parts = [];
                if (el.id) {
                  const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                  if (l && l.innerText) parts.push(l.innerText.trim());
                }
                const wrapLabel = el.closest('label');
                if (wrapLabel && wrapLabel.innerText) parts.push(wrapLabel.innerText.trim());
                const aria = el.getAttribute('aria-label');
                if (aria) parts.push(aria.trim());
                const labelledBy = el.getAttribute('aria-labelledby');
                if (labelledBy) {
                  labelledBy.split(/\\s+/).forEach(id => {
                    const t = document.getElementById(id);
                    if (t && t.innerText) parts.push(t.innerText.trim());
                  });
                }
                const ph = el.getAttribute('placeholder');
                if (ph) parts.push(ph.trim());
                // Ближайший контейнер вопроса (Playrix / Greenhouse / Ashby / Lever)
                const group = el.closest('.field, .form-group, .application-question, [class*="field"], [class*="question"], [class*="input"], li, tr');
                if (group) {
                  const lblNode = group.querySelector('label, legend, .label, [class*="label"], [class*="title"], h3, h4, p');
                  if (lblNode && lblNode.innerText) parts.push(lblNode.innerText.trim());
                }
                if (el.name) parts.push(el.name);
                if (el.id) parts.push(el.id);
                return [...new Set(parts.filter(Boolean))].join(' · ').slice(0, 260);
              }

              els.forEach((el, domIdx) => {
                const tag = el.tagName.toLowerCase();
                const type = (el.getAttribute('type') || (tag === 'textarea' ? 'textarea' : tag === 'select' ? 'select' : 'text')).toLowerCase();
                if (['hidden', 'submit', 'button', 'reset', 'image', 'file', 'search', 'password'].includes(type)) return;
                if (el.disabled || el.readOnly) return;
                const st = window.getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden') return;
                if (type !== 'checkbox' && type !== 'radio' && el.offsetParent === null) return;

                // Маркируем элемент временным атрибутом для точного локатора
                const whId = `whf_${domIdx}`;
                el.setAttribute('data-wh-fid', whId);
                if (seen.has(whId)) return;
                seen.add(whId);

                const label = findLabel(el);
                const required = Boolean(el.required || el.getAttribute('aria-required') === 'true' || label.includes('*'));
                let kind = 'text';
                let options = [];
                let alreadyFilled = false;

                if (tag === 'textarea') {
                  kind = 'textarea';
                  alreadyFilled = Boolean((el.value || '').trim());
                } else if (tag === 'select') {
                  kind = 'select';
                  options = Array.from(el.options).map(o => (o.textContent || '').trim()).filter(t => t && !/^(select|выбер|choose|--)/i.test(t));
                  alreadyFilled = el.selectedIndex > 0 && Boolean(el.value);
                } else if (type === 'checkbox') {
                  kind = 'checkbox';
                  alreadyFilled = Boolean(el.checked);
                } else if (type === 'radio') {
                  return; // Радиогруппы собираем отдельно ниже
                } else {
                  kind = 'text';
                  alreadyFilled = Boolean((el.value || '').trim());
                }

                out.push({ whId, label, kind, inputType: type, required, alreadyFilled, options });
              });

              // Собираем радиогруппы (input[type="radio"] с общим name)
              const radioGroups = new Map();
              Array.from(document.querySelectorAll('input[type="radio"]:not([disabled])')).forEach((r, rIdx) => {
                const name = r.name || `rg_${rIdx}`;
                if (!radioGroups.has(name)) radioGroups.set(name, []);
                radioGroups.get(name).push(r);
              });
              let rgNum = 0;
              radioGroups.forEach((radios, gName) => {
                if (!radios.length) return;
                const first = radios[0];
                const group = first.closest('fieldset, .field, .form-group, .application-question, [class*="question"], [class*="field"], div');
                let qLabel = '';
                if (group) {
                  const head = group.querySelector('legend, label, .label, [class*="label"], [class*="title"], h3, h4, p');
                  if (head && head.innerText) qLabel = head.innerText.trim();
                }
                if (!qLabel) qLabel = gName;
                const opts = [];
                let alreadyFilled = false;
                radios.forEach((r, oi) => {
                  const oid = `whr_${rgNum}_${oi}`;
                  r.setAttribute('data-wh-rid', oid);
                  if (r.checked) alreadyFilled = true;
                  let optTxt = '';
                  if (r.id) {
                    const l = document.querySelector(`label[for="${CSS.escape(r.id)}"]`);
                    if (l && l.innerText) optTxt = l.innerText.trim();
                  }
                  if (!optTxt) {
                    const wl = r.closest('label');
                    if (wl && wl.innerText) optTxt = wl.innerText.trim();
                  }
                  if (!optTxt) optTxt = (r.value || '').trim();
                  if (optTxt) opts.push({ oid, text: optTxt });
                });
                if (opts.length >= 2) {
                  out.push({
                    whId: `whrg_${rgNum}`,
                    label: qLabel.slice(0, 260),
                    kind: 'radio_group',
                    inputType: 'radio',
                    required: radios.some(r => r.required),
                    alreadyFilled,
                    options: opts.map(o => o.text),
                    radioOpts: opts,
                  });
                }
                rgNum += 1;
              });
              return out;
            }"""
        )

        lang = _detect_form_lang([f["label"] for f in fields] + [await page.title()])
        facts = _build_profile_facts(settings, resume, cover_letter, lang)

        planned: Dict[str, Any] = {}
        ai_queue: List[Dict[str, Any]] = []
        consent_checks: List[str] = []

        for f in fields:
            if f["alreadyFilled"]:
                continue
            wh_id = f["whId"]
            lbl = f["label"]
            lbl_l = lbl.lower()

            if f["kind"] == "checkbox":
                # Автоматически ставим только галочки согласия на обработку ПДн / GDPR / политики
                if re.search(r"(персональн\w*\s+данн|конфиденц|соглас|privacy|gdpr|consent|terms|policy|обработк)", lbl_l):
                    consent_checks.append(wh_id)
                continue

            if f["kind"] == "radio_group":
                choice = _match_standard_choice(lbl, f["options"], facts)
                if choice:
                    planned[wh_id] = choice[0]
                elif f["options"]:
                    ai_queue.append({"qid": wh_id, "label": lbl, "kind": "radio", "required": f["required"], "options": f["options"]})
                continue

            if f["kind"] in ("text", "textarea"):
                std = _match_standard_text_field(lbl, f["inputType"], facts)
                if std:
                    planned[wh_id] = std
                elif lbl and len(lbl) >= 4:
                    ai_queue.append({"qid": wh_id, "label": lbl, "kind": f["kind"], "required": f["required"], "options": []})
            elif f["kind"] == "select":
                choice = _match_standard_choice(lbl, f["options"], facts)
                if choice:
                    planned[wh_id] = choice[0]
                elif f["options"]:
                    ai_queue.append({"qid": wh_id, "label": lbl, "kind": "select", "required": f["required"], "options": f["options"]})

        if ai_queue:
            self.state["step"] = f"ИИ генерирует ответы на {len(ai_queue)} кастомных вопросов…"
            ai_ans = await _answer_questions_with_ai(
                questions=ai_queue,
                vacancy=vacancy,
                resume=resume,
                settings=settings,
                facts=facts,
                lang=lang,
                use_llm=use_llm,
            )
            for qid, val in ai_ans.items():
                planned[qid] = val

        # 3. Заполняем все подобранные поля
        for f in fields:
            wh_id = f["whId"]
            if wh_id not in planned:
                continue
            ans = planned[wh_id]
            loc = frame.locator(f'[data-wh-fid="{wh_id}"]').first
            try:
                if f["kind"] in ("text", "textarea"):
                    val_str = str(ans[0] if isinstance(ans, list) and ans else ans).strip()
                    if not val_str:
                        continue
                    await loc.scroll_into_view_if_needed(timeout=2000)
                    await loc.fill(val_str, timeout=3000)
                    self.state["filled_count"] += 1
                elif f["kind"] == "select":
                    target = str(ans[0] if isinstance(ans, list) and ans else ans).strip()
                    if not target:
                        continue
                    # Ищем точное или частичное совпадение option label
                    matched_opt = next((o for o in f["options"] if o.lower() == target.lower()), None)
                    if not matched_opt:
                        matched_opt = next((o for o in f["options"] if target.lower() in o.lower() or o.lower() in target.lower()), None)
                    if matched_opt:
                        await loc.select_option(label=matched_opt, timeout=3000)
                        self.state["filled_count"] += 1
                elif f["kind"] == "radio_group":
                    target = str(ans[0] if isinstance(ans, list) and ans else ans).strip().lower()
                    if not target:
                        continue
                    r_opts = f.get("radioOpts") or []
                    hit_opt = next((o for o in r_opts if o["text"].lower() == target), None)
                    if not hit_opt:
                        hit_opt = next((o for o in r_opts if target in o["text"].lower() or o["text"].lower() in target), None)
                    if hit_opt:
                        rloc = frame.locator(f'[data-wh-rid="{hit_opt["oid"]}"]').first
                        try:
                            await rloc.check(force=True, timeout=2500)
                        except Exception:
                            await rloc.click(force=True, timeout=2500)
                        self.state["filled_count"] += 1
            except Exception as e:
                self._log("warn", f["label"][:36] or wh_id, f"Не удалось заполнить: {str(e)[:80]}")

        # 4. Отмечаем галочки согласия на обработку ПДн / Privacy Policy
        for wh_id in consent_checks:
            try:
                loc = frame.locator(f'[data-wh-fid="{wh_id}"]').first
                await loc.check(force=True, timeout=2500)
                self.state["filled_count"] += 1
            except Exception:
                try:
                    await frame.locator(f'[data-wh-fid="{wh_id}"]').first.click(force=True, timeout=2000)
                    self.state["filled_count"] += 1
                except Exception:
                    pass

        self._log("ok", f"Форма ({kind})", f"Заполнено полей: {self.state['filled_count']} · PDF загружено: {self.state['files_uploaded']}")


autofill_worker = FormAutofillWorker()
