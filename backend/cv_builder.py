"""
Универсальный генератор ATS-совместимого 1-страничного CV (HTML + PDF A4)
в сдержанном Apple / Swiss-минимализме.
Автоматически подставляет профиль кандидата, загруженное фото (если есть) и адаптирует акценты под вакансию.
"""

import base64
import html
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.seed_resumes import (
    CANDIDATE_PROFILE,
    build_safe_filename,
    format_work_formats_badge,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
EXPORT_DIR = BASE_DIR / "cv_exports"

PROFILE_KPIS: Dict[str, List[Tuple[str, str]]] = {}

_DENSITY_PRESETS = [
    {"pad": "10mm 11mm", "font_pt": "8.4pt", "line_h": "1.34", "sec_mb": "7px", "exp_mb": "6px", "exp_li_mb": "2px", "sk_pad": "2.6px", "edu_pad": "2.4px", "exp_role_pt": "8.7pt", "exp_comp_pt": "8.3pt", "exp_bul_pt": "8.1pt", "exp_bul_lh": "1.32", "sk_pt": "8.0pt", "edu_pt": "8.0pt"},
    {"pad": "8.5mm 10mm", "font_pt": "7.9pt", "line_h": "1.28", "sec_mb": "5.5px", "exp_mb": "4.5px", "exp_li_mb": "1.5px", "sk_pad": "2.1px", "edu_pad": "2.0px", "exp_role_pt": "8.2pt", "exp_comp_pt": "7.9pt", "exp_bul_pt": "7.7pt", "exp_bul_lh": "1.26", "sk_pt": "7.6pt", "edu_pt": "7.6pt"},
    {"pad": "7.2mm 9.5mm", "font_pt": "7.4pt", "line_h": "1.22", "sec_mb": "4.5px", "exp_mb": "3.5px", "exp_li_mb": "1.0px", "sk_pad": "1.7px", "edu_pad": "1.7px", "exp_role_pt": "7.8pt", "exp_comp_pt": "7.5pt", "exp_bul_pt": "7.3pt", "exp_bul_lh": "1.21", "sk_pt": "7.2pt", "edu_pt": "7.2pt"},
]


def _esc(val: Optional[str]) -> str:
    return html.escape(str(val or ""), quote=True)


def get_avatar_path() -> Optional[Path]:
    for name in ("avatar.jpg", "avatar.jpeg", "avatar.png", "avatar.webp"):
        p = DATA_DIR / name
        if p.exists() and p.is_file():
            return p
    return None


def _photo_data_uri() -> str:
    p = get_avatar_path()
    if not p:
        return ""
    ext = p.suffix.lower().lstrip(".")
    mime = "image/png" if ext == "png" else ("image/webp" if ext == "webp" else "image/jpeg")
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _highlight_metrics(text: str) -> str:
    """Аккуратно выделяет числовые метрики и проценты в буллитах резюме."""
    safe = _esc(text)
    safe = re.sub(
        r"(\+?\d[\d\s,.–-]*%|(?<![A-Za-zА-Яа-я0-9])\d+[\d\s,.]*\s*(?:×|x|раз|млн|тыс\.?|K\b|M\b|₽|\$|€))",
        r"<strong>\1</strong>",
        safe,
    )
    return safe


def _build_dynamic_kpis(resume: Dict[str, Any], cand: Dict[str, Any]) -> List[Tuple[str, str]]:
    skills = resume.get("skills") or []
    exp = resume.get("experience") or []
    yrs = str(cand.get("experience_years") or "").strip()
    eng = str(cand.get("english_level") or "B2").strip().upper()
    fmts = cand.get("preferred_work_formats") or ["remote", "hybrid", "office"]
    fmt_lbl = " / ".join(
        {"remote": "Удалёнка", "hybrid": "Гибрид", "office": "Офис", "onsite": "Офис"}.get(str(f).lower(), str(f))
        for f in fmts[:3]
    )
    top_stack = " · ".join(skills[:3]) if skills else (resume.get("short_label") or "Профиль")
    return [
        (f"{yrs}+ лет" if yrs else f"{len(exp)} блока", "Опыт и проекты"),
        (top_stack[:28], "Ключевой стек"),
        (f"{len(skills)} навыков", "ATS-компетенции"),
        (fmt_lbl[:24] if fmt_lbl else f"English {eng}", f"Английский {eng}"),
    ]


def _build_skill_groups(resume: Dict[str, Any], tailor_vacancy: Optional[Dict[str, Any]] = None) -> List[Tuple[str, str]]:
    skills = list(resume.get("skills") or [])
    matched: List[str] = []
    if tailor_vacancy:
        matched = [s for s in (tailor_vacancy.get("ai_matched_skills") or []) if s]
        for ms in reversed(matched):
            if ms not in skills:
                skills.insert(0, ms)
    if not skills:
        return [("Навыки", "Укажите ключевые навыки в редакторе резюме")]

    n = len(skills)
    if n <= 8:
        return [("Ключевые навыки и инструменты", ", ".join(skills))]
    mid = (n + 1) // 2
    rows: List[Tuple[str, str]] = []
    if matched:
        rows.append(("Приоритетно под вакансию", ", ".join(matched[:8])))
    rows.append(("Основные компетенции", ", ".join(skills[:mid])))
    rows.append(("Инструменты и технологии", ", ".join(skills[mid:])))
    return rows


def render_cv_html(
    resume: Dict[str, Any],
    candidate: Optional[Dict[str, Any]] = None,
    include_print_toolbar: bool = True,
    tailor_vacancy: Optional[Dict[str, Any]] = None,
    portfolio_doc_url: Optional[str] = None,
    density: int = 0,
) -> str:
    cand = dict(CANDIDATE_PROFILE)
    if candidate:
        cand.update(candidate)

    d = _DENSITY_PRESETS[min(max(int(density), 0), len(_DENSITY_PRESETS) - 1)]
    accent = str(resume.get("color") or "#0071E3")
    photo_uri = _photo_data_uri()
    photo_html = f'<div class="photo-wrap"><img src="{photo_uri}" alt="{_esc(cand.get("full_name"))}" /></div>' if photo_uri else ""

    kpis = _build_dynamic_kpis(resume, cand)
    kpi_html = "".join(
        f'<div class="kpi-tile"><div class="kpi-val">{_esc(val)}</div><div class="kpi-lbl">{_esc(lbl)}</div></div>'
        for val, lbl in kpis
    )

    skill_rows = _build_skill_groups(resume, tailor_vacancy)
    skills_table_html = "".join(
        f'<tr><td class="sk-cat">{_esc(cat)}</td><td class="sk-val">{_esc(val)}</td></tr>'
        for cat, val in skill_rows
    )

    exp_blocks = []
    for ex in resume.get("experience") or []:
        bullets_html = "".join(f"<li>{_highlight_metrics(str(b))}</li>" for b in (ex.get("bullets") or []))
        exp_blocks.append(
            f"""
            <div class="exp-item">
              <div class="exp-header">
                <div class="exp-left">
                  <span class="exp-role">{_esc(ex.get('role'))}</span>
                  <span class="exp-sep">·</span>
                  <span class="exp-company">{_esc(ex.get('company'))}</span>
                </div>
                <span class="exp-period">{_esc(ex.get('period'))}</span>
              </div>
              <ul class="exp-bullets">{bullets_html}</ul>
            </div>
            """
        )
    exp_blocks_html = "".join(exp_blocks)

    tailor_banner_html = ""
    if tailor_vacancy:
        matched = tailor_vacancy.get("ai_matched_skills") or []
        t_title = tailor_vacancy.get("title") or ""
        t_comp = tailor_vacancy.get("company_title") or ""
        tailor_banner_html = f"""
        <div class="tailor-banner">
          <strong>Фокус под позицию:</strong> {_esc(t_title)}{f' ({_esc(t_comp)})' if t_comp else ''}
          {f' · Совпадающий стек: {_esc(", ".join(matched[:6]))}' if matched else ''}
        </div>
        """

    port_url = str(portfolio_doc_url or "").strip()
    if port_url and not re.match(r"^https?://", port_url, re.I):
        port_url = "https://" + port_url

    tg = str(cand.get("telegram") or "").strip()
    tg_clean = tg.lstrip("@")
    email = str(cand.get("email") or "").strip()
    phone = str(cand.get("phone") or "").strip()
    github = str(cand.get("github_url") or "").strip()
    linkedin = str(cand.get("linkedin_url") or "").strip()

    contact_items: List[str] = []
    if phone:
        contact_items.append(f'<span class="contact-item"><strong>Тел.:</strong> {_esc(phone)}</span>')
    if email:
        contact_items.append(f'<span class="contact-item"><strong>Email:</strong> <a href="mailto:{_esc(email)}">{_esc(email)}</a></span>')
    if tg_clean:
        contact_items.append(f'<span class="contact-item"><strong>Telegram:</strong> <a href="https://t.me/{_esc(tg_clean)}">@{_esc(tg_clean)}</a></span>')
    if port_url:
        contact_items.append(f'<span class="contact-item"><strong>Портфолио:</strong> <a href="{_esc(port_url)}">{_esc(re.sub(r"^https?://", "", port_url)[:36])}</a></span>')
    if github:
        contact_items.append(f'<span class="contact-item"><strong>GitHub:</strong> <a href="{_esc(github)}">{_esc(re.sub(r"^https?://", "", github)[:34])}</a></span>')
    if linkedin:
        contact_items.append(f'<span class="contact-item"><strong>LinkedIn:</strong> <a href="{_esc(linkedin)}">Профиль ↗</a></span>')

    portfolio_links = [u for u in (cand.get("portfolio_links") or []) if str(u).strip()]
    footer_links = []
    if port_url:
        footer_links.append(f'<a href="{_esc(port_url)}">Открытый документ портфолио ↗</a>')
    for u in portfolio_links[:3]:
        if u != port_url:
            footer_links.append(f'<a href="{_esc(u)}">{_esc(re.sub(r"^https?://", "", u))}</a>')
    footer_portfolio_html = " · ".join(footer_links) if footer_links else "Доступно по запросу"

    toolbar_html = ""
    if include_print_toolbar:
        slug = resume.get("slug") or "cv"
        toolbar_html = f"""
        <div class="print-toolbar no-print">
          <span>WorkHunter · 1-страничное ATS CV (A4)</span>
          <div style="display:flex;gap:8px;">
            <a class="tb-btn primary" href="/api/resumes/{_esc(slug)}/cv.pdf" download>⬇ Скачать PDF</a>
            <button class="tb-btn" onclick="window.print()">🖨 Печать</button>
          </div>
        </div>
        """

    loc_badge = format_work_formats_badge(cand)

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <title>{_esc(cand.get('full_name'))} — {_esc(resume.get('title'))}</title>
  <style>
    @page {{ size: A4 portrait; margin: 0; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: #1D1D1F;
      background: #F5F5F7;
      font-size: {d['font_pt']};
      line-height: {d['line_h']};
      -webkit-font-smoothing: antialiased;
    }}
    .print-toolbar {{
      position: sticky; top: 0; z-index: 10;
      display: flex; justify-content: space-between; align-items: center;
      padding: 10px 20px; background: #1D1D1F; color: #FFFFFF; font-size: 13px;
    }}
    .tb-btn {{
      display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px;
      border-radius: 8px; border: 1px solid rgba(255,255,255,0.22);
      background: transparent; color: #FFF; font-size: 12px; font-weight: 600;
      text-decoration: none; cursor: pointer;
    }}
    .tb-btn.primary {{ background: {accent}; border-color: {accent}; }}
    .cv-sheet {{
      width: 210mm; min-height: 297mm; margin: 16px auto;
      padding: {d['pad']}; background: #FFFFFF;
      box-shadow: 0 12px 36px rgba(0,0,0,0.08);
    }}
    @media print {{
      body {{ background: #FFFFFF; }}
      .no-print {{ display: none !important; }}
      .cv-sheet {{ margin: 0; box-shadow: none; width: 210mm; min-height: auto; }}
    }}
    .cv-header {{
      display: flex; align-items: center; gap: 14px;
      padding-bottom: 9px; margin-bottom: 9px; border-bottom: 1.5px solid #1D1D1F;
    }}
    .photo-wrap img {{
      width: 66px; height: 80px; object-fit: cover; border-radius: 10px;
      border: 1px solid #E5E5EA;
    }}
    .header-info {{ flex: 1; min-width: 0; }}
    .cand-name-row {{ display: flex; justify-content: space-between; align-items: baseline; gap: 10px; flex-wrap: wrap; }}
    .cand-name {{ margin: 0; font-size: 17pt; font-weight: 800; letter-spacing: -0.025em; color: #1D1D1F; }}
    .cand-loc-badge {{
      font-size: 7.4pt; font-weight: 600; color: #515154; background: #F5F5F7;
      border: 1px solid #E5E5EA; padding: 2px 8px; border-radius: 99px;
    }}
    .cand-title {{ font-size: 10.5pt; font-weight: 700; color: {accent}; margin-top: 2px; }}
    .contacts-grid {{ display: flex; flex-wrap: wrap; gap: 5px 12px; margin-top: 6px; font-size: 7.6pt; color: #515154; }}
    .contact-item a {{ color: #0071E3; text-decoration: none; }}
    .kpi-strip {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: {d['sec_mb']}; }}
    .kpi-tile {{ background: #F5F5F7; border: 1px solid #E5E5EA; border-radius: 8px; padding: 5px 8px; }}
    .kpi-val {{ font-size: 8.6pt; font-weight: 700; color: #1D1D1F; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .kpi-lbl {{ font-size: 6.7pt; color: #6E6E73; margin-top: 1px; }}
    .tailor-banner {{
      background: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 7px;
      padding: 4px 8px; margin-bottom: {d['sec_mb']}; font-size: 7.6pt; color: #1E3A8A;
    }}
    .section {{ margin-bottom: {d['sec_mb']}; }}
    .sec-title {{
      display: flex; justify-content: space-between; align-items: baseline;
      margin: 0 0 4px; padding-bottom: 2px; border-bottom: 1px solid #E5E5EA;
      font-size: 8.4pt; font-weight: 800; text-transform: uppercase; letter-spacing: 0.04em; color: #1D1D1F;
    }}
    .sec-title-en {{ font-size: 6.7pt; font-weight: 600; color: #86868B; }}
    .summary-text {{ margin: 0; color: #3A3A3C; text-align: left; line-height: {d['line_h']}; }}
    .skills-table {{ width: 100%; border-collapse: collapse; }}
    .skills-table tr {{ border-bottom: 1px solid #F2F2F7; }}
    .skills-table tr:last-child {{ border-bottom: none; }}
    .skills-table td {{ padding: {d['sk_pad']} 0; vertical-align: top; }}
    .sk-cat {{ width: 25%; padding-right: 8px; font-weight: 600; color: #1D1D1F; font-size: {d['sk_pt']}; }}
    .sk-val {{ color: #515154; font-size: {d['sk_pt']}; line-height: {d['exp_bul_lh']}; }}
    .exp-item {{ margin-bottom: {d['exp_mb']}; padding-left: 8px; border-left: 1.8px solid #E5E5EA; }}
    .exp-item:last-child {{ margin-bottom: 0; }}
    .exp-header {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 1.5px; }}
    .exp-left {{ flex: 1; min-width: 0; line-height: 1.2; }}
    .exp-role {{ font-size: {d['exp_role_pt']}; font-weight: 700; color: #1D1D1F; }}
    .exp-sep {{ margin: 0 4px; color: #AEAEB2; }}
    .exp-company {{ font-size: {d['exp_comp_pt']}; font-weight: 600; color: {accent}; }}
    .exp-period {{
      font-size: 6.8pt; font-weight: 600; color: #6E6E73; background: #F5F5F7;
      border: 1px solid #E5E5EA; padding: 1px 6px; border-radius: 99px; white-space: nowrap;
    }}
    .exp-bullets {{ margin: 2px 0 0; padding-left: 13px; color: #1D1D1F; font-size: {d['exp_bul_pt']}; line-height: {d['exp_bul_lh']}; }}
    .exp-bullets li {{ margin-bottom: {d['exp_li_mb']}; }}
    .exp-bullets li:last-child {{ margin-bottom: 0; }}
    .edu-table {{ width: 100%; border-collapse: collapse; }}
    .edu-table td {{ padding: {d['edu_pad']} 0; vertical-align: top; font-size: {d['edu_pt']}; line-height: {d['exp_bul_lh']}; }}
    .edu-label {{ width: 25%; padding-right: 8px; font-weight: 600; color: #1D1D1F; }}
    .edu-val {{ color: #515154; }}
    .edu-val a {{ color: #0071E3; text-decoration: none; }}
  </style>
</head>
<body>
  {toolbar_html}
  <div class="cv-sheet">
    <header class="cv-header">
      {photo_html}
      <div class="header-info">
        <div class="cand-name-row">
          <h1 class="cand-name">{_esc(cand.get('full_name'))}</h1>
          <span class="cand-loc-badge">{_esc(loc_badge)}</span>
        </div>
        <div class="cand-title">{_esc(resume.get('title'))}</div>
        <div class="contacts-grid">
          {''.join(contact_items)}
        </div>
      </div>
    </header>

    <div class="kpi-strip">{kpi_html}</div>
    {tailor_banner_html}

    <section class="section">
      <h2 class="sec-title"><span>О себе</span><span class="sec-title-en">SUMMARY</span></h2>
      <p class="summary-text">{_highlight_metrics(resume.get('summary') or '')}</p>
    </section>

    <section class="section">
      <h2 class="sec-title"><span>Ключевые компетенции и стек</span><span class="sec-title-en">CORE SKILLS &amp; TECH</span></h2>
      <table class="skills-table"><tbody>{skills_table_html}</tbody></table>
    </section>

    <section class="section">
      <h2 class="sec-title"><span>Опыт работы и проекты</span><span class="sec-title-en">EXPERIENCE &amp; PROJECTS</span></h2>
      {exp_blocks_html}
    </section>

    <section class="section">
      <h2 class="sec-title"><span>Образование, языки и портфолио</span><span class="sec-title-en">EDUCATION &amp; PORTFOLIO</span></h2>
      <table class="edu-table">
        <tbody>
          <tr>
            <td class="edu-label">Образование и курсы</td>
            <td class="edu-val"><strong>{_esc(cand.get('education'))}</strong>{f' · {_esc(cand.get("courses"))}' if cand.get('courses') else ''}</td>
          </tr>
          <tr>
            <td class="edu-label">Языки</td>
            <td class="edu-val">{_esc(cand.get('languages'))}</td>
          </tr>
          <tr>
            <td class="edu-label">Портфолио</td>
            <td class="edu-val">{footer_portfolio_html}</td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</body>
</html>
"""


def render_cv_pdf_bytes(
    resume: Dict[str, Any],
    candidate: Optional[Dict[str, Any]] = None,
    tailor_vacancy: Optional[Dict[str, Any]] = None,
    portfolio_doc_url: Optional[str] = None,
) -> bytes:
    """Генерирует строго 1-страничный векторный PDF (A4) с выделяемым UTF-8 текстом для ATS."""
    from weasyprint import HTML

    last_doc = None
    for density in range(len(_DENSITY_PRESETS)):
        html_str = render_cv_html(
            resume,
            candidate=candidate,
            include_print_toolbar=False,
            tailor_vacancy=tailor_vacancy,
            portfolio_doc_url=portfolio_doc_url,
            density=density,
        )
        doc = HTML(string=html_str, base_url=str(BASE_DIR)).render()
        last_doc = doc
        if len(doc.pages) <= 1:
            return doc.write_pdf()
    return last_doc.write_pdf()


def export_all_cvs(
    resumes: List[Dict[str, Any]],
    candidate: Optional[Dict[str, Any]] = None,
    portfolio_doc_url: Optional[str] = None,
) -> List[Path]:
    """Экспортирует 1-страничные PDF-резюме всех профилей кандидата в папку cv_exports/."""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    exported: List[Path] = []
    for r in resumes:
        fname = build_safe_filename(candidate, f"CV_{r['slug']}", ext="pdf")
        out_path = EXPORT_DIR / fname
        pdf_bytes = render_cv_pdf_bytes(
            r,
            candidate=candidate,
            portfolio_doc_url=portfolio_doc_url,
        )
        out_path.write_bytes(pdf_bytes)
        exported.append(out_path)
    return exported
