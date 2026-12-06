"""
Двухуровневый ИИ-движок WorkHunter (универсальный, адаптируется под профиль и резюме пользователя):
1. Instant Smart Scorer (<5 мс): мгновенный подбор лучшего резюме, скоринг 0–100,
   проверка стоп-слов, города, формата работы (удалёнка / гибрид / офис), грейда и английского.
2. Deep LLM Engine (локальная Ollama qwen2.5:3b / qwen2.5:7b или OpenAI-совместимый API):
   глубокий разбор вакансии по текстовым правилам ИИ-фильтра, генерация живых
   сопроводительных писем и ИИ-аудит резюме.
"""

import json
import re
from typing import Any, Dict, List, Optional

import httpx

from backend.seed_resumes import CANDIDATE_PROFILE

HIGH_SIGNAL_SKILLS: Dict[str, str] = {
    "sql": "SQL",
    "postgresql": "PostgreSQL",
    "clickhouse": "ClickHouse",
    "mysql": "MySQL",
    "python": "Python",
    "fastapi": "FastAPI",
    "django": "Django",
    "typescript": "TypeScript",
    "javascript": "JavaScript",
    "react": "React",
    "vue": "Vue",
    "node.js": "Node.js",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "git": "Git",
    "rest api": "REST API",
    "excel": "Excel",
    "google sheets": "Google Sheets",
    "power bi": "Power BI",
    "tableau": "Tableau",
    "metabase": "Metabase",
    "superset": "Superset",
    "a/b": "A/B-тестирование",
    "retention": "Retention",
    "когорт": "Когортный анализ",
    "воронк": "Воронки",
    "юнит-экономик": "Юнит-экономика",
    "p&l": "P&L",
    "agile": "Agile",
    "scrum": "Scrum",
    "kanban": "Kanban",
    "bpmn": "BPMN",
    "jira": "Jira",
    "confluence": "Confluence",
    "notion": "Notion",
    "figma": "Figma",
    "wildberries": "Wildberries",
    "ozon": "Ozon",
    "e-commerce": "E-commerce",
    "seo": "SEO",
    "crm": "CRM",
    "telegram": "Telegram",
    "ollama": "Ollama",
    "llm": "LLM",
    "ai": "AI",
    "ии": "AI / ИИ",
    "яндекс метрик": "Яндекс Метрика",
    "amplitude": "Amplitude",
    "sla": "SLA",
    "qa": "QA",
}

ENG_RANK = {"none": 0, "a1": 1, "a2": 2, "b1": 3, "b2": 4, "c1": 5, "c2": 6, "fluent": 6, "native": 7}
GRADE_ORDER = {"intern": 0, "trainee": 0, "junior": 1, "junior+": 1, "middle": 2, "middle+": 2, "senior": 3, "lead": 4, "head": 5, "director": 6, "c-level": 6, "c_level": 6, "vp": 6}


def _norm(s: Any) -> str:
    if s is None:
        return ""
    if isinstance(s, dict):
        s = s.get("name") or s.get("title") or s.get("label") or s.get("code") or ""
    elif isinstance(s, (list, tuple)):
        s = " ".join(_norm(x) for x in s if x)
    return str(s).lower().strip()


def _token_in_text(token: str, text: str) -> bool:
    """Точный поиск ключевого слова с границами слова для коротких токенов."""
    t = token.lower().strip()
    if not t:
        return False
    if len(t) <= 4 or t in ("agile", "scrum", "excel", "figma", "python", "react", "ozon"):
        return bool(re.search(rf"(?<![а-яёa-z0-9]){re.escape(t)}(?![а-яёa-z0-9])", text))
    return t in text


def _extract_vacancy_blob(v: Dict[str, Any]) -> str:
    parts = [
        _norm(v.get("title")),
        _norm(v.get("company_title")),
        _norm(v.get("tldr")),
        _norm(v.get("description_text")),
        " ".join(_norm(x) for x in (v.get("tags") or [])),
        " ".join(_norm(x) for x in (v.get("main_stack") or [])),
    ]
    return " ".join(p for p in parts if p)


def _norm_wf(wf_list: List[str]) -> set:
    out = set()
    for w in wf_list or []:
        wl = _norm(w)
        if wl in ("onsite", "on-site", "in-office", "office", "офис"):
            out.add("office")
        elif wl in ("hybrid", "гибрид"):
            out.add("hybrid")
        elif wl in ("remote", "удалёнка", "удаленка", "удаленно"):
            out.add("remote")
    return out


def _city_matches_any(vacancy_cities: List[str], target_cities: List[str], blob: str = "") -> Optional[str]:
    """Проверяет, совпадает ли город вакансии с одним из целевых городов кандидата."""
    if not target_cities:
        return None
    city_text = (" ".join(_norm(c) for c in vacancy_cities) + " " + blob[:500]).lower()
    aliases = {
        "москва": ("москв", "moscow", "мск"),
        "moscow": ("москв", "moscow", "мск"),
        "санкт-петербург": ("петербург", "питер", "спб", "saint petersburg", "st. petersburg"),
        "спб": ("петербург", "питер", "спб", "saint petersburg"),
        "екатеринбург": ("екатеринбург", "екб", "ekaterinburg", "yekaterinburg"),
        "казань": ("казан", "kazan"),
        "новосибирск": ("новосибирск", "novosibirsk"),
        "минск": ("минск", "minsk"),
        "алматы": ("алмат", "almaty"),
        "астана": ("астан", "astana"),
        "ташкент": ("ташкент", "tashkent"),
        "тбилиси": ("тбилис", "tbilisi"),
    }
    for tc in target_cities:
        tcl = _norm(tc)
        if not tcl:
            continue
        needles = aliases.get(tcl, (tcl[:5] if len(tcl) >= 6 else tcl,))
        if any(n in city_text for n in needles):
            return tc
    return None


def heuristic_evaluate(
    vacancy: Dict[str, Any],
    resumes: List[Dict[str, Any]],
    settings: Dict[str, Any],
) -> Dict[str, Any]:
    """Мгновенная оценка вакансии по активным резюме и настройкам профиля кандидата (удалёнка, гибрид, офис, города)."""
    active_resumes = [r for r in resumes if r.get("is_active", True)] or resumes
    cand = settings.get("candidate_profile") or CANDIDATE_PROFILE
    title_l = _norm(vacancy.get("title"))
    blob = _extract_vacancy_blob(vacancy)
    tags_l = [_norm(t) for t in (vacancy.get("tags") or []) + (vacancy.get("main_stack") or [])]
    grades_l = [_norm(g) for g in (vacancy.get("grades") or [])]
    work_fmt_set = _norm_wf(vacancy.get("work_format") or [])
    eng_l = _norm(vacancy.get("english_level"))
    restrictions_l = [_norm(x) for x in (vacancy.get("remote_restrictions") or [])]
    cities_raw = [str(c) for c in (vacancy.get("cities") or []) if str(c).strip()]

    pref_formats = _norm_wf(cand.get("preferred_work_formats") or ["remote", "hybrid", "office"])
    if not pref_formats:
        pref_formats = {"remote", "hybrid", "office"}
    target_cities = [str(c).strip() for c in (cand.get("target_cities") or []) if str(c).strip()]
    if not target_cities and cand.get("city"):
        base_city = str(cand.get("city")).split(",")[0].split("(")[0].strip()
        if base_city:
            target_cities = [base_city]

    cand_eng = _norm(cand.get("english_level") or "b2")
    cand_eng_rank = ENG_RANK.get(cand_eng, 4)
    cand_grades = [_norm(g) for g in (cand.get("target_grades") or ["intern", "junior", "middle"])]
    max_cand_grade = max((GRADE_ORDER.get(g, 2) for g in cand_grades), default=2)

    stop_keywords = [k.lower().strip() for k in (settings.get("stop_keywords") or []) if str(k).strip()]
    min_score = int(settings.get("min_match_score") or 60)

    # 1. Выбираем лучшее резюме динамически по ролям, поисковым запросам, заголовку и навыкам
    best_resume = active_resumes[0] if active_resumes else None
    best_resume_raw = -1
    best_matched_skills: List[str] = []
    best_role_hits: List[str] = []

    all_role_words: List[str] = []
    for r in active_resumes:
        r_score = 0
        role_hits: List[str] = []
        role_candidates = list(dict.fromkeys(
            (r.get("target_roles") or [])
            + (r.get("search_queries") or [])
            + ([r.get("short_label")] if r.get("short_label") else [])
        ))
        for role in role_candidates:
            rl = _norm(role)
            if not rl:
                continue
            for w in re.split(r"[\s/,|()-]+", rl):
                if len(w) >= 4 and w not in all_role_words:
                    all_role_words.append(w)
            if _token_in_text(rl, title_l):
                r_score += 24
                role_hits.append(str(role))
            elif _token_in_text(rl, blob):
                r_score += 5

        matched_sk: List[str] = []
        for sk in r.get("skills") or []:
            skl = _norm(sk)
            if len(skl) < 2:
                continue
            if skl in tags_l or _token_in_text(skl, blob):
                r_score += 4
                if sk not in matched_sk:
                    matched_sk.append(sk)

        if r_score > best_resume_raw:
            best_resume_raw = r_score
            best_resume = r
            best_matched_skills = matched_sk[:10]
            best_role_hits = list(dict.fromkeys(role_hits))[:4]

    # Добираем общие высокосигнальные навыки из вакансии
    for hs, hs_label in HIGH_SIGNAL_SKILLS.items():
        if _token_in_text(hs, blob) and not any(
            hs_label.lower() == m.lower() or hs == m.lower() for m in best_matched_skills
        ):
            if len(best_matched_skills) < 10:
                best_matched_skills.append(hs_label)

    # 2. Калибруем итоговый балл (0..100)
    score = 38
    pros: List[str] = []
    cons: List[str] = []
    hard_reject_reasons: List[str] = []

    if best_role_hits:
        score += min(28, 16 + len(best_role_hits) * 5)
        pros.append(
            f"Точное совпадение с профилем «{best_resume['short_label']}»"
            if best_resume
            else "Совпадение по целевой роли"
        )
    else:
        soft_hits = [w for w in all_role_words if _token_in_text(w, title_l)]
        if soft_hits:
            score += 12
            pros.append("Релевантное направление в названии вакансии")
        else:
            score -= 12
            cons.append("Название вакансии не напрямую совпадает с целевыми ролями ваших резюме")

    if best_matched_skills:
        score += min(22, len(best_matched_skills) * 4)
        pros.append("Совпадают навыки: " + ", ".join(best_matched_skills[:5]))
    else:
        cons.append("Мало пересечений по ключевым навыкам в описании")

    # 3. Формат работы (Удалёнка / Гибрид / Офис) и город — строго по предпочтениям кандидата!
    matched_city = _city_matches_any(cities_raw, target_cities, blob=vacancy.get("tldr") or "")
    if work_fmt_set:
        overlap = work_fmt_set & pref_formats
        if "remote" in overlap:
            score += 10
            pros.append("Удалённый формат работы")
        elif "hybrid" in overlap:
            if matched_city:
                score += 10
                pros.append(f"Гибрид в вашем городе ({matched_city})")
            elif not cities_raw or not target_cities:
                score += 7
                pros.append("Гибридный формат работы")
            else:
                score += 2
                cons.append(f"Гибрид в другом городе ({cities_raw[0]})")
        elif "office" in overlap:
            if matched_city:
                score += 10
                pros.append(f"Офис в вашем городе ({matched_city})")
            elif not cities_raw or not target_cities:
                score += 6
                pros.append("Офисный формат работы")
            else:
                score -= 6
                cons.append(f"Офис в другом городе ({cities_raw[0]})")
        else:
            # Формат вакансии явно отключён в настройках кандидата
            if work_fmt_set == {"office"} and "office" not in pref_formats:
                city_note = f" ({cities_raw[0]})" if cities_raw else ""
                score -= 22
                cons.append(f"Только офис{city_note} — отключён в вашем профиле")
                hard_reject_reasons.append(f"Офисный формат{city_note} не выбран в настройках профиля")
            elif work_fmt_set == {"hybrid"} and "hybrid" not in pref_formats:
                score -= 14
                cons.append("Гибридный формат — не выбран в настройках профиля")
            elif work_fmt_set == {"remote"} and "remote" not in pref_formats:
                score -= 12
                cons.append("Удалённый формат — не выбран в настройках профиля")

    # 4. Грейд — учитывает target_grades из профиля кандидата
    if grades_l:
        vac_ranks = [GRADE_ORDER[g] for g in grades_l if g in GRADE_ORDER]
        if vac_ranks:
            min_vr = min(vac_ranks)
            if any(g in cand_grades for g in grades_l) or min_vr <= max_cand_grade:
                score += 6
                pros.append(f"Подходящий грейд ({', '.join(grades_l)})")
            elif min_vr >= max_cand_grade + 3:
                score -= 20
                cons.append(f"Слишком высокий грейд ({', '.join(grades_l)})")
                hard_reject_reasons.append(f"Высокий грейд ({', '.join(grades_l)})")
            elif min_vr > max_cand_grade:
                score -= 8
                cons.append(f"Грейд выше целевого ({', '.join(grades_l)})")

    # 5. Английский — сравнивается с english_level кандидата
    if eng_l and eng_l in ENG_RANK:
        req_rank = ENG_RANK[eng_l]
        if req_rank <= cand_eng_rank:
            score += 3
            pros.append(f"Английский {eng_l.upper()} соответствует профилю")
        elif req_rank >= cand_eng_rank + 2:
            score -= 18
            cons.append(f"Требуется английский {eng_l.upper()} (в профиле {cand_eng.upper()})")
            hard_reject_reasons.append(f"Требуется английский уровня {eng_l.upper()}")
        else:
            score -= 7
            cons.append(f"Желателен английский {eng_l.upper()}")

    # 6. Гео-ограничения зарубежной удалёнки (если кандидат указал страну)
    cand_country = _norm(cand.get("country") or "")
    if restrictions_l and cand_country in ("россия", "russia", "рф"):
        ru_ok = any(r in {"russia", "россия", "cis", "снг", "worldwide", "world", "global", "any"} for r in restrictions_l)
        if not ru_ok:
            score -= 22
            restr_str = ", ".join(restrictions_l[:3])
            cons.append(f"Ограничение локации: {restr_str}")
            hard_reject_reasons.append(f"Удалёнка ограничена странами: {restr_str}")

    if vacancy.get("salary_display"):
        score += 3
        pros.append(f"Указана зарплата: {vacancy['salary_display']}")

    if vacancy.get("is_scam"):
        score = 5
        hard_reject_reasons.append("Помечена как подозрительная вакансия")

    # 7. Стоп-слова пользователя
    triggered_stops: List[str] = []
    for kw in stop_keywords:
        if len(kw) <= 3:
            if re.search(rf"(?<![а-яa-z0-9]){re.escape(kw)}(?![а-яa-z0-9])", title_l) or (
                re.search(rf"(?<![а-яa-z0-9]){re.escape(kw)}(?![а-яa-z0-9])", blob) and kw in ("1с", "1c")
            ):
                triggered_stops.append(kw)
        else:
            if kw in title_l or kw in blob:
                triggered_stops.append(kw)

    if triggered_stops:
        score = min(score, 25)
        reason = "Стоп-слова ИИ-фильтра: " + ", ".join(triggered_stops[:3])
        cons.insert(0, reason)
        hard_reject_reasons.append(reason)

    score = max(0, min(100, int(round(score))))

    if hard_reject_reasons or score < max(35, min_score - 20):
        verdict = "reject"
    elif score >= min_score:
        verdict = "apply"
    else:
        verdict = "maybe"

    reject_reason = "; ".join(hard_reject_reasons) if hard_reject_reasons else (
        f"Оценка {score}% ниже порога {min_score}%" if verdict == "reject" else None
    )

    resume_label = best_resume["short_label"] if best_resume else "Базовый профиль"
    if verdict == "apply":
        summary = f"Сильное совпадение ({score}%) под резюме «{resume_label}». Рекомендуется откликнуться."
    elif verdict == "maybe":
        summary = f"Среднее совпадение ({score}%) под резюме «{resume_label}». Стоит просмотреть детали перед откликом."
    else:
        summary = f"Отсеяно ИИ-фильтром ({score}%): {reject_reason or 'слабое совпадение с профилем'}."

    return {
        "ai_score": score,
        "ai_verdict": verdict,
        "ai_best_resume_slug": best_resume["slug"] if best_resume else None,
        "ai_summary": summary,
        "ai_pros": pros[:5],
        "ai_cons": cons[:5],
        "ai_matched_skills": best_matched_skills[:8],
        "ai_reject_reason": reject_reason,
        "ai_evaluated_by": "heuristic",
    }


# ---------------- LLM Provider Transport ----------------

def _is_local_url(url: str) -> bool:
    u = (url or "").strip().lower()
    return u.startswith("http://127.0.0.1") or u.startswith("http://localhost") or u.startswith("http://[::1]")


async def check_ollama_status(ollama_url: str) -> Dict[str, Any]:
    url = ollama_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=4.0, trust_env=not _is_local_url(url)) as client:
            resp = await client.get(f"{url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models = [m.get("name") for m in (data.get("models") or []) if m.get("name")]
            return {"available": True, "models": models, "url": url}
    except Exception as e:
        return {"available": False, "models": [], "url": url, "error": str(e)}


async def _call_llm(
    system_prompt: str,
    user_prompt: str,
    settings: Dict[str, Any],
    json_mode: bool = False,
    timeout: float = 120.0,
) -> Optional[str]:
    provider = settings.get("ai_provider", "ollama")
    if provider == "heuristic":
        return None

    if provider == "openai" and settings.get("openai_api_key"):
        base = (settings.get("openai_base_url") or "https://api.openai.com/v1").rstrip("/")
        model = settings.get("openai_model") or "gpt-4o-mini"
        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.35 if json_mode else 0.6,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings['openai_api_key']}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    if provider == "ollama":
        url = (settings.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
        model = settings.get("ollama_model") or "qwen2.5:3b"
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.25 if json_mode else 0.55},
        }
        if json_mode:
            payload["format"] = "json"
        async with httpx.AsyncClient(timeout=timeout, trust_env=not _is_local_url(url)) as client:
            resp = await client.post(f"{url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
            return (data.get("message") or {}).get("content")

    return None


def _parse_json_safe(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    raw = raw.strip()
    try:
        return json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
    return None


async def deep_evaluate_vacancy(
    vacancy: Dict[str, Any],
    resumes: List[Dict[str, Any]],
    settings: Dict[str, Any],
    use_llm: bool = True,
) -> Dict[str, Any]:
    """Глубокий ИИ-анализ вакансии (локальная Ollama / OpenAI + надёжный fallback на мгновенный скоринг)."""
    base = heuristic_evaluate(vacancy, resumes, settings)
    if not use_llm or settings.get("ai_provider") == "heuristic":
        return base

    cand = settings.get("candidate_profile") or CANDIDATE_PROFILE
    best_resume = next((r for r in resumes if r["slug"] == base.get("ai_best_resume_slug")), resumes[0] if resumes else None)
    resume_list_brief = "\n".join([f"- {r['slug']}: {r['title']}" for r in resumes if r.get("is_active", True)])

    cand_name = cand.get("full_name") or "Кандидат"
    cand_city = cand.get("city") or ""
    cand_fmts = ", ".join(cand.get("preferred_work_formats") or ["remote", "hybrid", "office"])

    system_prompt = (
        f"Ты — строгий и честный карьерный ИИ-агент для кандидата {cand_name}. "
        "Оцени вакансию по профилю кандидата, предпочтительным форматам работы и текстовым правилам ИИ-фильтра. "
        "Отвечай ТОЛЬКО валидным JSON на русском языке без markdown."
    )
    desc = (vacancy.get("description_text") or vacancy.get("tldr") or "")[:3200]
    user_prompt = f"""КАНДИДАТ: {cand_name} (Город: {cand_city}, форматы работы: {cand_fmts}, английский: {cand.get('english_level', 'B2')}).
ДОСТУПНЫЕ РЕЗЮМЕ:
{resume_list_brief}

ОСНОВНОЕ ПОДОБРАННОЕ РЕЗЮМЕ ({best_resume['slug'] if best_resume else ''}):
{(best_resume.get('full_text') or '')[:2200] if best_resume else ''}

ПРАВИЛА ИИ-ФИЛЬТРА КАНДИДАТА:
{settings.get('ai_filter_rules', '')}

ВАКАНСИЯ:
Название: {vacancy.get('title')}
Компания: {vacancy.get('company_title')}
Источник: {vacancy.get('source_secondary')}
Формат работы: {', '.join(vacancy.get('work_format') or [])}
Города: {', '.join(vacancy.get('cities') or []) or 'не указан'}
Грейд: {', '.join(vacancy.get('grades') or [])}
Зарплата: {vacancy.get('salary_display') or 'не указана'}
Английский: {vacancy.get('english_level') or 'не указан'}
Регионы/ограничения: {', '.join((vacancy.get('regions') or []) + (vacancy.get('remote_restrictions') or []))}
Теги: {', '.join((vacancy.get('tags') or [])[:12])}
Описание:
{desc}

Верни JSON строго такой структуры:
{{
  "score": <целое 0-100>,
  "verdict": "<apply | maybe | reject>",
  "best_resume_slug": "<slug из списка резюме>",
  "summary": "<1-2 предложения: почему подходит или нет>",
  "pros": ["<плюс 1>", "<плюс 2>", "<плюс 3>"],
  "cons": ["<риск или минус 1>", "<риск или минус 2>"],
  "reject_reason": "<причина отсева если verdict=reject, иначе null>"
}}"""

    try:
        raw = await _call_llm(system_prompt, user_prompt, settings, json_mode=True, timeout=90.0)
        parsed = _parse_json_safe(raw)
        if parsed and isinstance(parsed.get("score"), (int, float)):
            valid_slugs = {r["slug"] for r in resumes}
            slug = parsed.get("best_resume_slug")
            if slug not in valid_slugs:
                slug = base["ai_best_resume_slug"]
            verdict = str(parsed.get("verdict") or "").lower()
            if verdict not in ("apply", "maybe", "reject"):
                verdict = base["ai_verdict"]
            return {
                "ai_score": max(0, min(100, int(round(parsed["score"])))),
                "ai_verdict": verdict,
                "ai_best_resume_slug": slug,
                "ai_summary": str(parsed.get("summary") or base["ai_summary"]),
                "ai_pros": [str(x) for x in (parsed.get("pros") or base["ai_pros"])][:5],
                "ai_cons": [str(x) for x in (parsed.get("cons") or base["ai_cons"])][:5],
                "ai_matched_skills": base["ai_matched_skills"],
                "ai_reject_reason": parsed.get("reject_reason") if verdict == "reject" else None,
                "ai_evaluated_by": "llm",
            }
    except Exception as e:
        base["llm_note"] = f"Использован быстрый локальный скоринг (LLM недоступна: {type(e).__name__})"
    return base


# ---------------- Cover Letter Generator ----------------

def normalize_portfolio_doc_url(url: Optional[str]) -> str:
    u = str(url or "").strip()
    if not u:
        return ""
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    return u


def append_portfolio_link_if_missing(
    text: str,
    portfolio_doc_url: Optional[str],
    lang: str = "ru",
) -> str:
    """Аккуратно добавляет ссылку на открытый документ портфолио в текст письма, если ссылка задана."""
    clean_text = (text or "").strip()
    url = normalize_portfolio_doc_url(portfolio_doc_url)
    if not clean_text or not url:
        return clean_text
    if url.lower() in clean_text.lower() or re.sub(r"^https?://", "", url, flags=re.I).lower() in clean_text.lower():
        return clean_text

    is_en = (lang == "en") or (len(re.findall(r"[а-яё]", clean_text, re.I)) < 10)
    line = f"Portfolio: {url}" if is_en else f"Портфолио: {url}"

    lines = clean_text.splitlines()
    for idx in range(max(0, len(lines) - 4), len(lines)):
        if re.search(r"^(с уважением|best regards|контакты:|telegram:|kind regards|sincerely)", lines[idx].strip(), re.I):
            before = "\n".join(lines[:idx]).rstrip()
            after = "\n".join(lines[idx:]).lstrip()
            return f"{before}\n\n{line}\n\n{after}".strip()
    return f"{clean_text}\n\n{line}".strip()


def _build_instant_cover_letter(
    vacancy: Dict[str, Any],
    resume: Dict[str, Any],
    candidate: Optional[Dict[str, Any]] = None,
    tone: str = "balanced",
    lang: str = "ru",
    portfolio_doc_url: Optional[str] = None,
) -> str:
    """Мгновенное живое сопроводительное письмо строго по данным активного резюме и профиля кандидата."""
    cand = candidate or CANDIDATE_PROFILE
    full_name = str(cand.get("full_name") or "Кандидат").strip()
    full_name_en = str(cand.get("full_name_en") or full_name).strip()
    tg = str(cand.get("telegram") or "").strip()
    phone = str(cand.get("phone") or "").strip()
    email = str(cand.get("email") or "").strip()

    title = vacancy.get("title") or ("your open role" if lang == "en" else "вашу позицию")
    company = str(vacancy.get("company_title") or "").strip()
    company_clean = "" if ("не указана" in company.lower()) else company
    comp_phrase_ru = f" в команде «{company_clean}»" if company_clean else ""
    comp_phrase_en = f" at {company_clean}" if company_clean else ""

    matched = vacancy.get("ai_matched_skills") or []
    skills = resume.get("skills") or []
    summary = str(resume.get("summary") or "").strip()
    exp_list = resume.get("experience") or []

    # Собираем 2–3 конкретных буллита из реального опыта в резюме
    points: List[str] = []
    for ex in exp_list[:2]:
        for b in (ex.get("bullets") or [])[:2]:
            clean_b = str(b).strip()
            if clean_b and len(points) < 3:
                points.append(clean_b)
    if not points and summary:
        points.append(summary)

    port_url = normalize_portfolio_doc_url(portfolio_doc_url)
    contacts_parts = [p for p in [f"Telegram: {tg}" if tg else "", f"Тел.: {phone}" if phone else "", email] if p]
    contacts_line_ru = " | ".join(contacts_parts)
    contacts_parts_en = [p for p in [f"Telegram: {tg}" if tg else "", email, phone] if p]
    contacts_line_en = " | ".join(contacts_parts_en)

    if lang == "en":
        port_line = f"\nPortfolio: {port_url}" if port_url else ""
        skill_str = ", ".join(matched[:6] or skills[:6])
        bullets_en = "\n".join(f"• {p}" for p in points[:3]) if points else f"• Key skills: {skill_str}"
        return (
            f"Hello!\n\n"
            f"I am excited to apply for the {title} role{comp_phrase_en}.\n\n"
            f"{summary}\n\n"
            f"Relevant highlights:\n{bullets_en}\n"
            + (f"\nCore stack & skills: {skill_str}." if skill_str else "")
            + f"{port_line}\n\n"
            f"I would be glad to discuss how I can contribute to your team.\n\n"
            f"Best regards,\n{full_name_en}\n{contacts_line_en}"
        ).strip()

    port_line_ru = f"\nПортфолио: {port_url}" if port_url else ""
    extra_hook = (
        f"В работе напрямую опираюсь на релевантный стек из описания вакансии ({', '.join(matched[:5])})."
        if matched
        else "Быстро погружаюсь в задачи, работаю системно и ориентируюсь на измеримый результат."
    )

    if tone == "telegram_short":
        short_exp = points[0] if points else summary
        return (
            f"Здравствуйте! Меня зовут {full_name}, откликаюсь на позицию «{title}»{comp_phrase_ru}.\n\n"
            f"{short_exp} {extra_hook}{port_line_ru}\n\n"
            f"Буду рад короткому созвону или тестовому заданию! {contacts_line_ru}"
        ).strip()

    if tone == "startup":
        greeting = f"Привет! Увидел вакансию «{title}»{comp_phrase_ru} — задачи выглядят очень интересно, хочу присоединиться к команде."
        closing = (
            f"{extra_hook}{port_line_ru}\n\n"
            f"Буду рад обсудить задачи на созвоне.\n{full_name}\n{contacts_line_ru}"
        )
    else:
        greeting = f"Здравствуйте! Меня зовут {full_name}, заинтересовала ваша вакансия «{title}»{comp_phrase_ru}."
        closing = (
            f"{extra_hook}{port_line_ru}\n\n"
            f"Буду рад обсудить, чем смогу усилить команду, и ответить на вопросы на интервью.\n"
            f"С уважением, {full_name}\n{contacts_line_ru}"
        )

    bullets = "\n".join(f"• {p}" for p in points[:3])
    return f"{greeting}\n\nПочему мой опыт релевантен:\n{bullets}\n\n{closing}".strip()


async def generate_cover_letter(
    vacancy: Dict[str, Any],
    resume: Dict[str, Any],
    settings: Dict[str, Any],
    tone: str = "balanced",
    lang: Optional[str] = None,
    use_llm: bool = False,
) -> Dict[str, Any]:
    cand = settings.get("candidate_profile") or CANDIDATE_PROFILE
    target_lang = lang or ("en" if _norm(vacancy.get("vacancy_language")) == "en" else "ru")
    portfolio_doc_url = normalize_portfolio_doc_url(settings.get("portfolio_doc_url"))
    instant = _build_instant_cover_letter(
        vacancy,
        resume,
        candidate=cand,
        tone=tone,
        lang=target_lang,
        portfolio_doc_url=portfolio_doc_url,
    )

    if not use_llm or settings.get("ai_provider") == "heuristic":
        return {"cover_letter": instant, "generated_by": "smart_template", "lang": target_lang}

    tone_desc = {
        "balanced": "Уверенный, конкретный, деловой и живой стиль без канцеляризмов.",
        "startup": "Энергичный, прямой, продуктовый стиль для стартапа или современной IT-команды.",
        "telegram_short": "Очень компактное сообщение для Telegram / прямого контакта HR (до 600 символов).",
    }.get(tone, "Уверенный деловой стиль.")

    lang_instr = "Пиши на английском языке (natural professional English)." if target_lang == "en" else "Пиши на русском языке."
    desc = (vacancy.get("description_text") or vacancy.get("tldr") or "")[:2800]
    cand_name = (cand.get("full_name_en") if target_lang == "en" else cand.get("full_name")) or cand.get("full_name") or "Кандидат"
    tg = cand.get("telegram") or ""
    port_prompt_note = (
        f"\nОБЯЗАТЕЛЬНО включи в письмо прямую ссылку на портфолио кандидата: {portfolio_doc_url}"
        if portfolio_doc_url
        else ""
    )

    system_prompt = (
        f"Ты пишешь сильные, живые сопроводительные письма от лица кандидата {cand_name}. "
        "СТРОГОЕ ПРАВИЛО: используй ТОЛЬКО факты, компании, цифры и навыки из резюме кандидата. "
        "Ничего не выдумывай. Без шаблонных фраз вроде 'С большим интересом ознакомился' или 'динамично развивающаяся компания'. "
        f"{lang_instr} {tone_desc}"
    )
    user_prompt = f"""РЕЗЮМЕ КАНДИДАТА:
{(resume.get('full_text') or '')[:2600]}

ВАКАНСИЯ:
Позиция: {vacancy.get('title')}
Компания: {vacancy.get('company_title')}
Формат: {', '.join(vacancy.get('work_format') or [])}
Города: {', '.join(vacancy.get('cities') or []) or 'не указан'}
Описание:
{desc}

Напиши готовое сопроводительное письмо от первого лица (подпись: {cand_name}, контакт: {tg or cand.get('email', '')}).{port_prompt_note} Верни ТОЛЬКО текст письма."""

    try:
        llm_text = await _call_llm(system_prompt, user_prompt, settings, json_mode=False, timeout=90.0)
        if llm_text and len(llm_text.strip()) > 80:
            final_text = append_portfolio_link_if_missing(llm_text.strip(), portfolio_doc_url, lang=target_lang)
            return {"cover_letter": final_text, "generated_by": "llm", "lang": target_lang}
    except Exception as e:
        return {
            "cover_letter": instant,
            "generated_by": "smart_template",
            "lang": target_lang,
            "llm_note": f"LLM не ответила ({type(e).__name__}), сформировано точное письмо по резюме",
        }
    return {"cover_letter": instant, "generated_by": "smart_template", "lang": target_lang}


# ---------------- Resume Audit / Optimizer ----------------

async def review_resume(
    resume: Dict[str, Any],
    settings: Dict[str, Any],
    vacancy: Optional[Dict[str, Any]] = None,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """ИИ-аудит резюме под прохождение ATS и рекрутеров (локальная Ollama / OpenAI + быстрый эвристический аудит)."""
    skills = resume.get("skills") or []
    exp = resume.get("experience") or []
    summary = str(resume.get("summary") or "").strip()
    all_bullets = [str(b) for ex in exp for b in (ex.get("bullets") or [])]
    has_digits = sum(1 for b in all_bullets if re.search(r"\d", b))

    score = 62
    strengths: List[str] = []
    improvements: List[str] = []

    if len(skills) >= 8:
        score += 10
        strengths.append(f"Хорошо заполненный блок навыков ({len(skills)} ключевых компетенций) — удобно для ATS-парсинга.")
    else:
        improvements.append("Добавьте больше конкретных инструментов и технологий в список навыков (оптимально 10–18).")

    if has_digits >= 2:
        score += 12
        strengths.append(f"В опыте есть измеримые результаты ({has_digits} буллитов с цифрами и метриками).")
    else:
        improvements.append("Оцифруйте достижения в буллитах опыта: добавьте проценты роста, объёмы, сроки или размер команды.")

    if len(summary) >= 120:
        score += 6
        strengths.append("Заполнен информативный блок «О себе» для быстрого скрининга за 5–10 секунд.")
    else:
        improvements.append("Расширьте блок «О себе» до 3–4 конкретных предложений с вашим грейдом, стеком и ключевым результатом.")

    if len(exp) >= 2:
        score += 4
        strengths.append(f"Последовательно описаны {len(exp)} блока опыта и проектов.")
    else:
        improvements.append("Добавьте больше деталей по коммерческому опыту или ключевым пет-проектам.")

    if not settings.get("portfolio_doc_url"):
        improvements.append("Укажите ссылку на портфолио или GitHub в Настройках — она автоматически добавится в PDF-CV и письма.")

    fallback = {
        "overall_score": min(96, score),
        "generated_by": "ats_audit",
        "strengths": strengths[:4] or ["Структура резюме подходит для первичного ATS-скрининга."],
        "improvements": improvements[:4] or ["Адаптируйте ключевые слова резюме под конкретную вакансию перед отправкой."],
        "ats_keywords_to_add": ["KPI / OKR", "Stakeholder Management", "SQL", "Agile / Scrum", "Git"],
        "summary_tip": (
            f"Резюме «{resume.get('short_label')}» содержит {len(skills)} навыков и {len(exp)} блоков опыта. "
            "Подключите локальную Ollama для глубокого анализа формулировок и рекомендаций под конкретную вакансию."
        ),
    }

    if not use_llm or settings.get("ai_provider") == "heuristic":
        return fallback

    vac_block = ""
    if vacancy:
        vac_block = f"\nЦЕЛЕВАЯ ВАКАНСИЯ ДЛЯ АДАПТАЦИИ:\n{vacancy.get('title')} ({vacancy.get('company_title')})\n{(vacancy.get('description_text') or vacancy.get('tldr') or '')[:1800]}"

    system_prompt = (
        "Ты — опытный Tech Recruiter и Hiring Manager. Проведи честный, практичный аудит резюме кандидата "
        "для прохождения ATS и рекрутеров. Отвечай ТОЛЬКО валидным JSON на русском языке."
    )
    user_prompt = f"""РЕЗЮМЕ:
{(resume.get('full_text') or '')[:3200]}
{vac_block}

Верни JSON строго такой структуры:
{{
  "overall_score": <целое 0-100>,
  "strengths": ["<сильная сторона 1>", "<сильная сторона 2>", "<сильная сторона 3>"],
  "improvements": ["<конкретное улучшение 1>", "<конкретное улучшение 2>", "<конкретное улучшение 3>"],
  "ats_keywords_to_add": ["<ключевое слово 1>", "<ключевое слово 2>", "<ключевое слово 3>", "<ключевое слово 4>"],
  "summary_tip": "<короткий итоговый вывод в 1-2 предложения>"
}}"""

    try:
        raw = await _call_llm(system_prompt, user_prompt, settings, json_mode=True, timeout=90.0)
        parsed = _parse_json_safe(raw)
        if parsed and isinstance(parsed.get("overall_score"), (int, float)):
            return {
                "overall_score": max(0, min(100, int(round(parsed["overall_score"])))),
                "generated_by": "llm",
                "strengths": [str(x) for x in (parsed.get("strengths") or fallback["strengths"])][:5],
                "improvements": [str(x) for x in (parsed.get("improvements") or fallback["improvements"])][:5],
                "ats_keywords_to_add": [str(x) for x in (parsed.get("ats_keywords_to_add") or fallback["ats_keywords_to_add"])][:8],
                "summary_tip": str(parsed.get("summary_tip") or fallback["summary_tip"]),
            }
    except Exception as e:
        fallback["llm_note"] = f"Выполнен быстрый ATS-аудит (LLM недоступна: {type(e).__name__})"
    return fallback
