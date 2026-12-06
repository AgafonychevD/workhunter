"""
Универсальные стартовые шаблоны профиля кандидата, резюме и поисковых пресетов WorkHunter.
По умолчанию предзаполнены демонстрационным шаблоном («Алексей Смирнов») — любой пользователь
может заменить данные на свои в «Настройки → 00 · Профиль кандидата» и вкладке «Резюме» за 1 минуту.
"""

import re
from typing import Any, Dict, List, Optional

CANDIDATE_PROFILE: Dict[str, Any] = {
    "full_name": "Алексей Смирнов",
    "full_name_en": "Alexey Smirnov",
    "role_headline": "PM · Product Analyst · Python Dev",
    "city": "Москва",
    "country": "Россия",
    "target_cities": ["Москва", "Санкт-Петербург"],
    "preferred_work_formats": ["remote", "hybrid", "office"],
    "english_level": "B2",
    "target_grades": ["intern", "junior", "middle"],
    "experience_years": "3",
    "current_company": "Demo Tech Studio",
    "salary_expectation": "Обсуждается по итогам интервью",
    "phone": "+7 (900) 000-00-00",
    "email": "candidate@example.com",
    "telegram": "@your_telegram",
    "github_url": "https://github.com/example",
    "linkedin_url": "",
    "portfolio_links": [
        "https://github.com/example",
    ],
    "education": "МГТУ им. Баумана, Бакалавр «Прикладная информатика» (2023)",
    "courses": "Продуктовая аналитика и управление IT-проектами (2024)",
    "languages": "Русский — родной; Английский — B2 (Upper-Intermediate)",
    "is_demo_template": True,
}

DEFAULT_AI_FILTER_RULES = """Приоритетные направления (повышать оценку):
- Вакансии, соответствующие активным резюме кандидата (например: Project Manager, Product / Data Analyst, Python / Full-Stack Developer — отредактируйте под свою профессию).
- Формат работы: удалёнка (remote), гибрид (hybrid) или офис (office) в подходящем городе — настройте в «Профиле кандидата» и фильтрах поиска.
- Прозрачные задачи, понятный стек, живые продуктовые или сервисные команды (стартапы, средний бизнес, крупные IT-компании).
- Грейд: стажёр / Junior / Middle (или выбранный в профиле).

Стоп-факторы (отсеивать или снижать оценку):
- Нерелевантные сферы: холодные звонки (cold calling), колл-центры, вахта, сетевой маркетинг, казино/сомнительные схемы.
- Явно неподходящий стек, не совпадающий с профилем кандидата (например, 1С-разработка, если не в навыках).
- Несовместимый формат работы или жёсткое требование релокации без готовности кандидата."""


def build_safe_filename(candidate: Optional[Dict[str, Any]], suffix: str, ext: str = "pdf") -> str:
    """Формирует аккуратное имя файла вида Alexey_Smirnov_CV_project_manager.pdf из профиля кандидата."""
    cand = candidate or CANDIDATE_PROFILE
    raw_name = str(cand.get("full_name_en") or cand.get("full_name") or "Candidate").strip()
    translit = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    }
    out_chars: List[str] = []
    for ch in raw_name:
        low = ch.lower()
        if low in translit:
            t = translit[low]
            out_chars.append(t.capitalize() if ch.isupper() and t else t)
        elif ch.isascii() and (ch.isalnum() or ch in ("_", "-")):
            out_chars.append(ch)
        elif ch.isspace():
            out_chars.append("_")
    safe_name = re.sub(r"_+", "_", "".join(out_chars)).strip("_") or "Candidate"
    safe_suffix = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(suffix or "Document")).strip("_") or "Document"
    return f"{safe_name}_{safe_suffix}.{ext}"


def format_work_formats_badge(candidate: Optional[Dict[str, Any]]) -> str:
    cand = candidate or CANDIDATE_PROFILE
    city = str(cand.get("city") or "").strip()
    fmts = [str(f).lower() for f in (cand.get("preferred_work_formats") or ["remote", "hybrid", "office"])]
    labels = []
    if "remote" in fmts:
        labels.append("Удалённо")
    if "hybrid" in fmts:
        labels.append("Гибрид")
    if "office" in fmts or "onsite" in fmts:
        labels.append("Офис")
    fmt_str = " / ".join(labels) if labels else "Любой формат"
    return f"{city} · {fmt_str}" if city else fmt_str


DEFAULT_RESUMES: List[Dict[str, Any]] = [
    {
        "slug": "project-manager",
        "title": "Project Manager (IT / Digital)",
        "short_label": "Project Manager",
        "color": "#0071E3",
        "is_active": 1,
        "target_roles": [
            "Project Manager",
            "IT Project Manager",
            "Digital Project Manager",
            "Менеджер проектов",
            "Руководитель проектов",
            "Delivery Manager",
        ],
        "search_queries": [
            "Project Manager",
            "Менеджер проектов",
            "Delivery Manager",
        ],
        "skills": [
            "Project Management", "Agile", "Scrum", "Kanban", "Jira", "Confluence",
            "Notion", "Постановка ТЗ", "Декомпозиция задач", "Управление рисками",
            "P&L", "Бюджетирование", "QA-приёмка", "SQL", "REST API", "Figma",
            "Коммуникация со стейкхолдерами", "Roadmap",
        ],
        "summary": (
            "IT Project Manager с 3 годами опыта вывода веб-сервисов и мобильных продуктов в релиз. "
            "Умею переводить бизнес-цели в структурированные ТЗ и дорожные карты, синхронизировать "
            "разработку, дизайн и QA, управлять сроками, рисками и проектными бюджетами. "
            "Замените этот шаблон на свой реальный опыт через кнопку «Редактировать»."
        ),
        "experience": [
            {
                "role": "IT Project Manager",
                "company": "Digital Product Studio (пример опыта)",
                "period": "2024 — настоящее время",
                "bullets": [
                    "Вёл 4 кросс-функциональные команды разработки (до 12 человек) по Scrum/Kanban — 95% релизов сданы в срок без превышения бюджета.",
                    "Внедрил единый процесс оценки задач, QA-приёмки и ретроспектив, сократив средний цикл доставки фич (Time-to-Market) на 28%.",
                    "Управлял бэклогом, сметами и коммуникацией с ключевыми заказчиками; повысил индекс удовлетворённости клиентов (CSAT) до 4.8/5.",
                ],
            },
            {
                "role": "Junior Project Manager / Координатор проектов",
                "company": "E-commerce Platform (пример опыта)",
                "period": "2023 — 2024",
                "bullets": [
                    "Готовил ТЗ для разработчиков, дизайнеров и подрядчиков, контролировал выполнение SLA и приёмку доработок.",
                    "Координировал запуск 15+ маркетинговых и продуктовых интеграций совместно с аналитикой и разработкой.",
                ],
            },
        ],
        "full_text": "",
    },
    {
        "slug": "product-analyst",
        "title": "Product / Data Analyst (SQL, Python, BI)",
        "short_label": "Product Analyst",
        "color": "#1D1D1F",
        "is_active": 1,
        "target_roles": [
            "Product Analyst",
            "Data Analyst",
            "Marketing Analyst",
            "BI Analyst",
            "Продуктовый аналитик",
            "Аналитик данных",
            "Веб-аналитик",
        ],
        "search_queries": [
            "Product Analyst",
            "Продуктовый аналитик",
            "Аналитик данных",
        ],
        "skills": [
            "SQL", "PostgreSQL", "ClickHouse", "Python", "Pandas", "SciPy",
            "A/B-тестирование", "Когортный анализ", "Retention", "Воронки конверсии",
            "Юнит-экономика", "Metabase", "Power BI", "Tableau", "Apache Superset",
            "Amplitude", "Яндекс Метрика", "ETL", "Excel",
        ],
        "summary": (
            "Продуктовый и дата-аналитик с опытом проектирования систем метрик, сложных SQL-витрин "
            "(PostgreSQL / ClickHouse), проведения A/B-экспериментов и построения BI-дашбордов. "
            "Помогаю продуктовым командам находить точки роста конверсии, удержания и выручки. "
            "Отредактируйте этот шаблон под свой стек и достижения."
        ),
        "experience": [
            {
                "role": "Product Analyst",
                "company": "SaaS Analytics Corp (пример опыта)",
                "period": "2024 — настоящее время",
                "bullets": [
                    "Спроектировал систему продуктовых метрик и 8 регулярных SQL-витрин (CTE, оконные функции, когортный Retention D1/D7/D30).",
                    "Провёл более 20 A/B-экспериментов (оценка MDE, SRM, Bootstrap, Mann-Whitney U): оптимизация онбординга увеличила конверсию в активацию на +14%.",
                    "Автоматизировал еженедельную отчётность на Python + Metabase, сэкономив команде ~10 часов ручного сбора данных в неделю.",
                ],
            },
            {
                "role": "Junior Data / Web Analyst",
                "company": "Retail Digital (пример опыта)",
                "period": "2023 — 2024",
                "bullets": [
                    "Анализировал воронки привлечения, сквозную атрибуцию и эффективность рекламных кампаний в Яндекс Метрике и SQL.",
                    "Подготовил модель юнит-экономики товарных категорий (LTV, CAC, ROI) в Python и Excel.",
                ],
            },
        ],
        "full_text": "",
    },
    {
        "slug": "python-developer",
        "title": "Python / Full-Stack Developer (FastAPI, React, SQL)",
        "short_label": "Python Developer",
        "color": "#5856D6",
        "is_active": 1,
        "target_roles": [
            "Python Developer",
            "Backend Developer",
            "Full-Stack Developer",
            "Python-разработчик",
            "Backend-разработчик",
            "Software Engineer",
        ],
        "search_queries": [
            "Python Developer",
            "Python разработчик",
            "Backend Developer",
        ],
        "skills": [
            "Python", "FastAPI", "Django", "SQLAlchemy", "PostgreSQL", "Redis",
            "Docker", "Git", "REST API", "Asyncio", "Pytest", "TypeScript",
            "React", "Linux", "CI/CD", "LLM / AI Automation",
        ],
        "summary": (
            "Python / Full-Stack разработчик с фокусом на надёжные веб-сервисы на FastAPI, "
            "асинхронные пайплайны, PostgreSQL и интеграцию LLM-агентов. Пишу чистый тестируемый код "
            "и довожу фичи от архитектуры до продакшена в Docker. Замените шаблон на свои проекты и стек."
        ),
        "experience": [
            {
                "role": "Python Backend Developer",
                "company": "FinTech & Automation Lab (пример опыта)",
                "period": "2024 — настоящее время",
                "bullets": [
                    "Разработал высоконагруженный REST API на FastAPI + PostgreSQL + Redis с покрытием тестами Pytest >85%.",
                    "Оптимизировал медленные SQL-запросы и кэширование, снизив p95 время ответа ключевых эндпоинтов с 620 мс до 95 мс.",
                    "Настроил CI/CD пайплайны в GitHub Actions и контейнеризацию сервисов в Docker.",
                ],
            },
            {
                "role": "Junior Full-Stack Developer",
                "company": "Web Solutions Team (пример опыта)",
                "period": "2023 — 2024",
                "bullets": [
                    "Создавал внутренние веб-интерфейсы на React + TypeScript и интегрировал их с Python-бэкендом.",
                    "Разрабатывал парсеры, Telegram-ботов и сервисы автоматизации рутинных бизнес-процессов.",
                ],
            },
        ],
        "full_text": "",
    },
]


def format_resume_text(r: Dict[str, Any], candidate: Optional[Dict[str, Any]] = None) -> str:
    cand = candidate or CANDIDATE_PROFILE
    lines = [
        f"{cand.get('full_name', 'Кандидат')} — {r.get('title', '')}",
        f"Локация и формат: {format_work_formats_badge(cand)}",
        f"Контакты: {cand.get('phone', '')} | {cand.get('email', '')} | Telegram: {cand.get('telegram', '')}",
        f"Образование: {cand.get('education', '')}",
        f"Языки: {cand.get('languages', '')}",
        "",
        "О СЕБЕ:",
        r.get("summary", ""),
        "",
        "КЛЮЧЕВЫЕ НАВЫКИ:",
        ", ".join(r.get("skills", [])),
        "",
        "ОПЫТ РАБОТЫ И ПРОЕКТЫ:",
    ]
    for exp in r.get("experience", []):
        lines.append(f"- {exp.get('role', '')} — {exp.get('company', '')} ({exp.get('period', '')})")
        for b in exp.get("bullets", []):
            lines.append(f"  • {b}")
    return "\n".join(lines)


for _r in DEFAULT_RESUMES:
    _r["full_text"] = format_resume_text(_r)


DEFAULT_SEARCH_PRESETS: List[Dict[str, Any]] = [
    {
        "name": "Project Manager (Все форматы · РФ и СНГ)",
        "search": "Project Manager",
        "sources": ["hh_public", "telegram_web", "getmatch", "habr", "geekjob", "ru_companies", "cis", "ats"],
        "work_format": ["remote", "hybrid", "office"],
        "city": "",
        "grade": ["junior", "middle"],
        "my_location": "russia",
        "worldwide_remote": True,
        "period": "month",
        "resume_slug": "project-manager",
        "is_active": 1,
    },
    {
        "name": "Менеджер проектов (Офис / Гибрид / Удалёнка · РФ)",
        "search": "Менеджер проектов",
        "sources": ["hh_public", "telegram_web", "getmatch", "habr", "geekjob", "ru_companies"],
        "work_format": ["remote", "hybrid", "office"],
        "city": "",
        "grade": [],
        "my_location": "russia",
        "worldwide_remote": False,
        "period": "month",
        "resume_slug": "project-manager",
        "is_active": 1,
    },
    {
        "name": "Product / Data Analyst (SQL, Python · Все форматы)",
        "search": "Product Analyst",
        "sources": ["hh_public", "telegram_web", "getmatch", "habr", "geekjob", "ru_companies", "cis", "ats"],
        "work_format": ["remote", "hybrid", "office"],
        "city": "",
        "grade": ["junior", "middle"],
        "my_location": "russia",
        "worldwide_remote": True,
        "period": "month",
        "resume_slug": "product-analyst",
        "is_active": 1,
    },
    {
        "name": "Python / Backend Developer (Офис, Гибрид и Remote)",
        "search": "Python Developer",
        "sources": ["hh_public", "telegram_web", "getmatch", "habr", "geekjob", "ru_companies", "cis", "ats", "startups"],
        "work_format": ["remote", "hybrid", "office"],
        "city": "",
        "grade": ["junior", "middle"],
        "my_location": "russia",
        "worldwide_remote": True,
        "period": "month",
        "resume_slug": "python-developer",
        "is_active": 1,
    },
    {
        "name": "🚀 Стартапы, GameDev и Global (Remote / Релокация)",
        "search": "Product Manager",
        "sources": ["startups", "gamedev", "cis", "ats", "workingnomads", "wwr", "jobicy", "remotive"],
        "work_format": ["remote", "hybrid"],
        "city": "",
        "grade": ["junior", "middle"],
        "my_location": "any",
        "worldwide_remote": True,
        "period": "month",
        "resume_slug": "project-manager",
        "is_active": 1,
    },
]
