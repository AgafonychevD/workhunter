"""
WorkHunter Portfolio Builder — универсальный дашборд и PDF-презентация проектов кандидата
в минималистичном стиле Apple Keynote.
Данные портфолио хранятся в SQLite (settings['portfolio_data']) и свободно редактируются
прямо из вкладки «Портфолио» в веб-интерфейсе.
"""

import html
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.cv_builder import _photo_data_uri
from backend.seed_resumes import (
    CANDIDATE_PROFILE,
    build_safe_filename,
    format_work_formats_badge,
)

BASE_DIR = Path(__file__).resolve().parent.parent
EXPORT_DIR = BASE_DIR / "cv_exports"

DEFAULT_PORTFOLIO_DATA: Dict[str, Any] = {
    "period": "2024 — 2026",
    "generated_note": "Демонстрационный шаблон портфолио — замените проекты на свои в кнопке «✏️ Редактировать проекты».",
    "summary_kpis": [
        {"label": "Ключевых проектов", "value": "3", "sub": "От идеи и архитектуры до продакшена", "accent": "#1D1D1F"},
        {"label": "Рост конверсии", "value": "+14%", "sub": "По результатам A/B-экспериментов", "accent": "#0071E3"},
        {"label": "Ускорение процессов", "value": "3×", "sub": "Автоматизация отчётности и CI/CD", "accent": "#0071E3"},
        {"label": "Доставка в срок", "value": "95%", "sub": "Кросс-функциональные релизы", "accent": "#1D1D1F"},
    ],
    "projects": [
        {
            "id": "analytics-platform",
            "order": 1,
            "period": "2025 — 2026",
            "category": "Product Analytics / SQL / BI",
            "badge": "Пример проекта #1",
            "color": "#0071E3",
            "name": "Платформа продуктовой аналитики и A/B-экспериментов",
            "tagline": "Единый контур сбора событий, SQL-витрин Retention/FTUE и автоматизированной оценки A/B-тестов.",
            "status": "В продакшене (шаблон — замените на свой кейс)",
            "live_links": [
                {"label": "GitHub / Демо", "url": "https://github.com/example"},
            ],
            "metrics": [
                {"label": "SQL-витрины", "val": "8 шт"},
                {"label": "A/B-тестов", "val": "20+"},
                {"label": "Активация", "val": "+14%"},
                {"label": "Экономия времени", "val": "10 ч/нед"},
            ],
            "stack": ["Python", "PostgreSQL", "ClickHouse", "Metabase", "SciPy", "Docker"],
            "problem": "Разрозненная аналитика мешала быстро проверять продуктовые гипотезы и оценивать влияние релизов на удержание.",
            "done": [
                "Спроектировал схему событий и 8 регулярных SQL-витрин (DAU/WAU/MAU, когортный Retention D1/D7/D30, воронки).",
                "Настроил статистическую проверку A/B-тестов (SRM, Bootstrap, Mann-Whitney U) и BI-дашборды в Metabase.",
                "Автоматизировал еженедельные дайджесты ключевых продуктовых метрик на Python.",
            ],
            "impact": "Ускорил принятие продуктовых решений и обеспечил измеримый рост активации пользователей на +14%.",
        },
        {
            "id": "delivery-hub",
            "order": 2,
            "period": "2024 — 2025",
            "category": "Project Management / Delivery",
            "badge": "Пример проекта #2",
            "color": "#1D1D1F",
            "name": "Перезапуск процесса разработки и релизов в продуктовой команде",
            "tagline": "Внедрение Scrum/Kanban, прозрачной приоритизации и QA-приёмки для 4 команд разработки.",
            "status": "Завершён (шаблон — замените на свой кейс)",
            "live_links": [],
            "metrics": [
                {"label": "Команда", "val": "12 чел."},
                {"label": "Time-to-Market", "val": "-28%"},
                {"label": "Релизы в срок", "val": "95%"},
                {"label": "CSAT", "val": "4.8 / 5"},
            ],
            "stack": ["Agile / Scrum", "Jira", "Confluence", "Figma", "BPMN", "P&L"],
            "problem": "Задачи застревали между дизайном, разработкой и тестированием, из-за чего сдвигались сроки релизов.",
            "done": [
                "Выстроил единый регламент постановки ТЗ, декомпозиции и QA-приёмки задач.",
                "Внедрил регулярные ретроспективы, контроль рисков и прозрачный дашборд статусов для стейкхолдеров.",
                "Синхронизировал релизный цикл с маркетинговыми и бизнес-командами.",
            ],
            "impact": "Сократил Time-to-Market на 28% и довёл долю релизов в срок до 95%.",
        },
        {
            "id": "ai-automation-service",
            "order": 3,
            "period": "2025 — 2026",
            "category": "Python / AI Automation",
            "badge": "Пример проекта #3",
            "color": "#5856D6",
            "name": "Веб-сервис автоматизации на FastAPI и локальной LLM",
            "tagline": "Асинхронный Python-сервис для обработки входящих заявок, классификации и генерации отчётов через Ollama.",
            "status": "Активно развивается (шаблон — замените на свой кейс)",
            "live_links": [
                {"label": "Репозиторий", "url": "https://github.com/example"},
            ],
            "metrics": [
                {"label": "p95 Latency", "val": "95 мс"},
                {"label": "Тесты Pytest", "val": "85%+"},
                {"label": "Стоимость LLM", "val": "0 ₽ (Ollama)"},
                {"label": "Ускорение", "val": "3×"},
            ],
            "stack": ["Python", "FastAPI", "React", "TypeScript", "SQLite / PostgreSQL", "Ollama", "Docker"],
            "problem": "Ручная сортировка и разбор текстовых данных занимали часы работы специалистов каждую неделю.",
            "done": [
                "Разработал REST API на FastAPI с асинхронными фоновыми задачами и удобным веб-интерфейсом.",
                "Подключил локальную модель Ollama для приватной обработки данных без отправки в облачные API.",
                "Покрыл ключевые модули автотестами Pytest и упаковал сервис в Docker.",
            ],
            "impact": "Снизил ручную нагрузку команды в 3 раза при нулевых расходах на облачные ИИ-API.",
        },
    ],
    "skills_matrix": [
        {
            "group": "Управление проектами и продуктом",
            "desc": "Полный цикл запуска цифровых решений: ТЗ, дорожные карты, координация команд и контроль метрик.",
            "items": ["Agile / Scrum / Kanban", "Roadmap & KPI", "Постановка ТЗ и QA", "Юнит-экономика / P&L", "Управление рисками"],
        },
        {
            "group": "Аналитика и работа с данными",
            "desc": "SQL-витрины, когортный анализ, A/B-эксперименты и визуализация бизнес-показателей.",
            "items": ["SQL (PostgreSQL / ClickHouse)", "Python (Pandas / SciPy)", "A/B-тестирование", "Metabase / Power BI", "Воронки и Retention"],
        },
        {
            "group": "Разработка и AI-автоматизация",
            "desc": "Создание веб-сервисов, API, парсеров и локальных AI-инструментов.",
            "items": ["Python / FastAPI", "React / TypeScript", "REST API / SQL", "Ollama LLM", "Docker / Git / Pytest"],
        },
    ],
}


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def get_portfolio_data(
    candidate: Optional[Dict[str, Any]] = None,
    custom_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Возвращает структурированную модель портфолио (дашборд + презентация)."""
    cand = dict(CANDIDATE_PROFILE)
    if candidate:
        cand.update(candidate)

    src = custom_data if isinstance(custom_data, dict) and custom_data.get("projects") is not None else DEFAULT_PORTFOLIO_DATA
    projects = src.get("projects") or []
    summary_kpis = src.get("summary_kpis") or [
        {"label": "Проектов в портфолио", "value": str(len(projects)), "sub": str(src.get("period") or "Ключевые кейсы"), "accent": "#1D1D1F"},
        {"label": "Локация / Формат", "value": cand.get("city") or "Удалённо", "sub": format_work_formats_badge(cand), "accent": "#0071E3"},
        {"label": "Опыт", "value": f"{cand.get('experience_years') or '2'}+ лет", "sub": cand.get("role_headline") or "IT / Digital", "accent": "#1D1D1F"},
        {"label": "Английский", "value": str(cand.get("english_level") or "B2").upper(), "sub": "Технический и деловой", "accent": "#0071E3"},
    ]

    return {
        "candidate": cand,
        "period": src.get("period") or "2024 — 2026",
        "generated_note": src.get("generated_note") or "Портфолио ключевых проектов и результатов кандидата.",
        "summary_kpis": summary_kpis[:4],
        "projects": projects,
        "skills_matrix": src.get("skills_matrix") or DEFAULT_PORTFOLIO_DATA["skills_matrix"],
    }


def render_portfolio_html(
    candidate: Optional[Dict[str, Any]] = None,
    custom_data: Optional[Dict[str, Any]] = None,
) -> str:
    """Рендерит презентацию-портфолио формата A4 Landscape в стиле Apple Keynote."""
    data = get_portfolio_data(candidate=candidate, custom_data=custom_data)
    cand = data["candidate"]
    projects = data["projects"]
    photo_uri = _photo_data_uri()
    total_slides = 2 + max(1, len(projects))

    kpi_cards_html = "".join(
        f"""
        <div class="kpi-tile">
          <div class="kpi-val">{_esc(k.get('value'))}</div>
          <div class="kpi-lbl">{_esc(k.get('label'))}</div>
          <div class="kpi-sub">{_esc(k.get('sub'))}</div>
        </div>
        """
        for k in data["summary_kpis"]
    )

    skills_html = "".join(
        f"""
        <div class="skill-card">
          <div class="skill-title">{_esc(g.get('group'))}</div>
          <div class="skill-desc">{_esc(g.get('desc'))}</div>
          <div class="tag-row">{''.join(f'<span class="tag">{_esc(i)}</span>' for i in (g.get('items') or []))}</div>
        </div>
        """
        for g in data["skills_matrix"][:4]
    )

    project_slides_html = []
    for idx, p in enumerate(projects, start=2):
        metrics_html = "".join(
            f'<div class="m-chip"><div class="m-val">{_esc(m.get("val"))}</div><div class="m-lbl">{_esc(m.get("label"))}</div></div>'
            for m in (p.get("metrics") or [])[:4]
        )
        stack_html = "".join(f'<span class="tag">{_esc(s)}</span>' for s in (p.get("stack") or [])[:10])
        bullets = "".join(f"<li>{_esc(b)}</li>" for b in (p.get("done") or [])[:5])
        links = "".join(
            f'<a class="link-pill" href="{_esc(l.get("url"))}">{_esc(l.get("label") or l.get("url"))} ↗</a>'
            for l in (p.get("live_links") or [])
            if l.get("url")
        )
        project_slides_html.append(
            f"""
            <section class="slide">
              <div class="slide-top">
                <span class="kicker">КЕЙС {idx - 1} · {_esc(p.get('category'))}</span>
                <span class="slide-num">{idx} / {total_slides}</span>
              </div>
              <div class="proj-box">
                <div class="proj-head">
                  <div>
                    <div class="proj-meta">{_esc(p.get('period'))} · {_esc(p.get('status'))}</div>
                    <h2 class="proj-title">{_esc(p.get('name'))}</h2>
                  </div>
                  <span class="status-pill">{_esc(p.get('badge') or 'Проект')}</span>
                </div>
                <p class="proj-tag">{_esc(p.get('tagline'))}</p>
                {f'<div class="metrics-row">{metrics_html}</div>' if metrics_html else ''}
                {f'<p class="problem-line"><strong>Задача:</strong> {_esc(p.get("problem"))}</p>' if p.get("problem") else ''}
                <ul class="bullet-list">{bullets}</ul>
                {f'<div class="impact-bar"><strong>Результат:</strong> {_esc(p.get("impact"))}</div>' if p.get("impact") else ''}
                <div class="proj-foot">
                  <div class="tag-row">{stack_html}</div>
                  {f'<div class="link-row">{links}</div>' if links else ''}
                </div>
              </div>
            </section>
            """
        )

    tg = str(cand.get("telegram") or "").strip()
    tg_clean = tg.lstrip("@")
    loc_badge = format_work_formats_badge(cand)

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <title>Портфолио — {_esc(cand.get('full_name'))}</title>
  <style>
    @page {{ size: A4 landscape; margin: 0; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
      background: #E8E8ED; color: #1D1D1F; -webkit-font-smoothing: antialiased;
    }}
    .slide {{
      width: 297mm; height: 210mm; margin: 14px auto; padding: 14mm 16mm;
      background: #FFFFFF; display: flex; flex-direction: column; justify-content: space-between;
      page-break-after: always; box-shadow: 0 14px 40px rgba(0,0,0,0.09); overflow: hidden;
    }}
    .slide:last-child {{ page-break-after: auto; }}
    @media print {{
      body {{ background: #FFFFFF; }}
      .slide {{ margin: 0; box-shadow: none; }}
    }}
    .slide-top {{
      display: flex; justify-content: space-between; align-items: center;
      font-size: 9pt; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: #6E6E73;
      border-bottom: 1px solid #E5E5EA; padding-bottom: 8px; margin-bottom: 14px;
    }}
    .cover-main {{ display: flex; align-items: center; gap: 28px; flex: 1; }}
    .cover-photo {{ width: 120px; height: 148px; border-radius: 20px; object-fit: cover; border: 1px solid #E5E5EA; }}
    .cover-title {{ margin: 0 0 8px; font-size: 30pt; font-weight: 800; letter-spacing: -0.03em; line-height: 1.08; }}
    .cover-sub {{ margin: 0 0 14px; font-size: 13pt; color: #515154; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-top: 14px; }}
    .kpi-tile {{ background: #F5F5F7; border: 1px solid #E5E5EA; border-radius: 14px; padding: 12px 14px; }}
    .kpi-val {{ font-size: 18pt; font-weight: 800; color: #1D1D1F; }}
    .kpi-lbl {{ font-size: 9pt; font-weight: 700; color: #1D1D1F; margin-top: 3px; }}
    .kpi-sub {{ font-size: 8pt; color: #6E6E73; margin-top: 2px; }}
    .proj-box {{ flex: 1; display: flex; flex-direction: column; justify-content: space-between; }}
    .proj-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }}
    .proj-meta {{ font-size: 9pt; color: #6E6E73; font-weight: 600; margin-bottom: 4px; }}
    .proj-title {{ margin: 0; font-size: 20pt; font-weight: 800; letter-spacing: -0.02em; }}
    .status-pill {{
      background: #F5F5F7; border: 1px solid #E5E5EA; padding: 5px 12px; border-radius: 99px;
      font-size: 8.5pt; font-weight: 700; color: #0071E3; white-space: nowrap;
    }}
    .proj-tag {{ margin: 8px 0 10px; font-size: 11.5pt; color: #515154; }}
    .metrics-row {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 10px; }}
    .m-chip {{ background: #F5F5F7; border: 1px solid #E5E5EA; border-radius: 12px; padding: 9px 12px; }}
    .m-val {{ font-size: 14pt; font-weight: 800; color: #0071E3; }}
    .m-lbl {{ font-size: 8pt; color: #6E6E73; margin-top: 2px; }}
    .problem-line {{ margin: 0 0 8px; font-size: 9.8pt; color: #3A3A3C; }}
    .bullet-list {{ margin: 0 0 10px; padding-left: 18px; font-size: 10pt; line-height: 1.48; color: #1D1D1F; }}
    .bullet-list li {{ margin-bottom: 5px; }}
    .impact-bar {{
      background: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 12px;
      padding: 10px 14px; font-size: 10pt; color: #1E3A8A; margin-bottom: 10px;
    }}
    .proj-foot {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
    .tag-row {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    .tag {{ background: #F5F5F7; border: 1px solid #E5E5EA; border-radius: 99px; padding: 3px 10px; font-size: 8.2pt; font-weight: 600; color: #3A3A3C; }}
    .link-pill {{ color: #0071E3; text-decoration: none; font-weight: 700; font-size: 9pt; margin-left: 10px; }}
    .skills-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; flex: 1; align-content: start; }}
    .skill-card {{ background: #F5F5F7; border: 1px solid #E5E5EA; border-radius: 16px; padding: 16px; }}
    .skill-title {{ font-size: 11.5pt; font-weight: 800; margin-bottom: 6px; }}
    .skill-desc {{ font-size: 9pt; color: #515154; margin-bottom: 10px; line-height: 1.45; }}
    .contact-bar {{
      background: #1D1D1F; color: #FFFFFF; border-radius: 16px; padding: 16px 20px;
      display: flex; justify-content: space-between; align-items: center; gap: 16px; font-size: 10pt;
    }}
    .contact-bar a {{ color: #60A5FA; text-decoration: none; }}
  </style>
</head>
<body>
  <section class="slide">
    <div class="slide-top">
      <span>ПОРТФОЛИО ПРОЕКТОВ · {_esc(data['period'])}</span>
      <span>1 / {total_slides}</span>
    </div>
    <div class="cover-main">
      {f'<img class="cover-photo" src="{photo_uri}" alt="{_esc(cand.get("full_name"))}" />' if photo_uri else ''}
      <div>
        <h1 class="cover-title">{_esc(cand.get('full_name'))}</h1>
        <p class="cover-sub">{_esc(cand.get('role_headline') or 'Портфолио ключевых проектов и результатов')} · {_esc(loc_badge)}</p>
        <div class="tag-row">
          {f'<span class="tag">Telegram: @{_esc(tg_clean)}</span>' if tg_clean else ''}
          {f'<span class="tag">{_esc(cand.get("email"))}</span>' if cand.get("email") else ''}
          {f'<span class="tag">{_esc(cand.get("phone"))}</span>' if cand.get("phone") else ''}
        </div>
      </div>
    </div>
    <div class="kpi-grid">{kpi_cards_html}</div>
  </section>

  {''.join(project_slides_html)}

  <section class="slide">
    <div class="slide-top">
      <span>МАТРИЦА КОМПЕТЕНЦИЙ И КОНТАКТЫ</span>
      <span>{total_slides} / {total_slides}</span>
    </div>
    <div class="skills-grid">{skills_html}</div>
    <div class="contact-bar">
      <div>
        <strong>{_esc(cand.get('full_name'))}</strong> · {_esc(loc_badge)}
      </div>
      <div>
        {f'Telegram: <a href="https://t.me/{_esc(tg_clean)}">@{_esc(tg_clean)}</a> · ' if tg_clean else ''}
        {_esc(cand.get('email') or '')}
        {f' · {_esc(cand.get("phone"))}' if cand.get('phone') else ''}
      </div>
    </div>
  </section>
</body>
</html>
"""


def render_portfolio_pdf_bytes(
    candidate: Optional[Dict[str, Any]] = None,
    custom_data: Optional[Dict[str, Any]] = None,
) -> bytes:
    """Рендерит портфолио в векторный PDF формата A4 Landscape."""
    from weasyprint import HTML

    html_str = render_portfolio_html(candidate=candidate, custom_data=custom_data)
    return HTML(string=html_str, base_url=str(BASE_DIR)).write_pdf()


def export_portfolio_pdf(
    candidate: Optional[Dict[str, Any]] = None,
    custom_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    pdf_path = EXPORT_DIR / build_safe_filename(candidate, "Portfolio", ext="pdf")
    html_path = EXPORT_DIR / build_safe_filename(candidate, "Portfolio", ext="html")
    html_str = render_portfolio_html(candidate=candidate, custom_data=custom_data)
    html_path.write_text(html_str, encoding="utf-8")
    pdf_bytes = render_portfolio_pdf_bytes(candidate=candidate, custom_data=custom_data)
    pdf_path.write_bytes(pdf_bytes)
    return {
        "ok": True,
        "pdf_path": str(pdf_path),
        "html_path": str(html_path),
        "size_kb": round(len(pdf_bytes) / 1024, 1),
    }
