"""
Фоновый автономный ИИ-агент поиска работы WorkHunter (100% на собственной открытой базе 136+ источников, БЕЗ hirify.me):
- Приоритет 1 (РФ + СНГ + GameDev + прямые контакты HR): Telegram-каналы напрямую (t.me/s/, 47+ каналов),
  GameDev Remote (InGameJob, RemoteGameJobs, GameJobs.co), СНГ (Dev.by, Djinni),
  GetMatch (690+), Хабр Карьера, GeekJob, прямые API компаний РФ (Яндекс, Ozon, Сбер)
- Приоритет 2 (Global + прямые ATS-борды): Greenhouse / Ashby / Lever / SmartRecruiters / Workable (70+ компаний, включая 23 GameDev-студии),
  WorkingNomads, WeWorkRemotely, Jobicy, Himalayas, Remotive, RemoteOK, Arbeitnow, LinkedIn (при VPN/прокси)
- Все работодатели, описания, прямые ссылки и @telegram / email рекрутеров — открытые и бесплатные!
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from backend import db
from backend.ai_engine import deep_evaluate_vacancy, generate_cover_letter
from backend.extra_sources import (
    EXTRA_SOURCE_KEYS,
    SOURCE_PRIORITY_RANK,
    _expand_query_tokens,
    fetch_geekjob_detail,
    fetch_habr_detail,
    fetch_linkedin_detail,
    grade_query_hint,
    matches_grade_filter,
    search_extra_source,
)
from backend.open_sources import fetch_ingamejob_detail

TIER1_RU_DIRECT = ["hh_public", "telegram_web", "cis", "startups", "gamedev", "getmatch", "habr", "geekjob", "ru_companies"]
TIER2_GLOBAL_DIRECT = ["ats", "workingnomads", "wwr", "jobicy", "himalayas", "remotive", "remoteok", "arbeitnow", "linkedin"]


class HuntWorker:
    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._stop_requested = False
        self.state: Dict[str, Any] = {
            "is_running": False,
            "run_id": None,
            "source_filter": "all",
            "grade_filter": "all",
            "max_vacancies": 20,
            "include_global": True,
            "preset_name": "",
            "current_step": 0,
            "total_steps": 0,
            "current_vacancy": "",
            "current_company": "",
            "checked": 0,
            "matched": 0,
            "filtered_out": 0,
            "prepared": 0,
            "last_finished_at": None,
            "last_error": None,
            "events": [],
        }

    def get_status(self) -> Dict[str, Any]:
        return dict(self.state)

    def _log_event(self, kind: str, title: str, detail: str, score: Optional[int] = None) -> None:
        ev = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "kind": kind,  # info | match | maybe | reject | error
            "title": title,
            "detail": detail,
            "score": score,
        }
        self.state["events"] = ([ev] + self.state["events"])[:40]

    async def start(
        self,
        source_filter: str = "all",
        preset_ids: Optional[List[int]] = None,
        use_llm: Optional[bool] = None,
        limit_per_preset: Optional[int] = None,
        max_vacancies: Optional[int] = None,
        include_hh: Optional[bool] = None,
        include_global: Optional[bool] = None,
        grade_filter: str = "all",
        work_format_filter: str = "all",
        city_filter: str = "",
    ) -> Dict[str, Any]:
        if self.state["is_running"]:
            return {"started": False, "message": "ИИ-охота уже запущена", "status": self.get_status()}

        settings = db.get_all_settings(mask_secrets=False)
        target_max = max(1, min(int(max_vacancies or settings.get("hunt_max_vacancies") or 20), 200))
        inc_global = bool(settings.get("hunt_include_global", True)) if include_global is None else bool(include_global)
        gf = (grade_filter or "all").strip().lower()
        wff = (work_format_filter or "all").strip().lower()
        cf = (city_filter or "").strip()

        self._stop_requested = False
        run_id = db.create_hunt_run(source_filter=f"{source_filter}:{gf}" if gf != "all" else source_filter)
        self.state.update(
            {
                "is_running": True,
                "run_id": run_id,
                "source_filter": source_filter,
                "grade_filter": gf,
                "work_format_filter": wff,
                "city_filter": cf,
                "max_vacancies": target_max,
                "include_global": inc_global,
                "preset_name": "Подготовка поиска по открытой базе…",
                "current_step": 0,
                "total_steps": target_max,
                "current_vacancy": "",
                "current_company": "",
                "checked": 0,
                "matched": 0,
                "filtered_out": 0,
                "prepared": 0,
                "last_error": None,
                "events": [],
            }
        )
        self._task = asyncio.create_task(
            self._run_loop(
                run_id=run_id,
                source_filter=source_filter,
                preset_ids=preset_ids,
                use_llm_override=use_llm,
                limit_override=limit_per_preset,
                max_vacancies=target_max,
                include_global=inc_global,
                grade_filter=gf,
                work_format_filter=wff,
                city_filter=cf,
            )
        )
        return {"started": True, "run_id": run_id, "status": self.get_status()}

    def stop(self) -> Dict[str, Any]:
        if not self.state["is_running"]:
            return {"stopped": False, "message": "ИИ-охота сейчас не запущена"}
        self._stop_requested = True
        self._log_event("info", "Остановка", "Запрошена остановка агента после текущего шага…")
        return {"stopped": True, "message": "Останавливаем ИИ-охоту…"}

    async def _run_loop(
        self,
        run_id: int,
        source_filter: str,
        preset_ids: Optional[List[int]],
        use_llm_override: Optional[bool],
        limit_override: Optional[int],
        max_vacancies: int,
        include_global: bool,
        grade_filter: str = "all",
        work_format_filter: str = "all",
        city_filter: str = "",
    ) -> None:
        try:
            settings = db.get_all_settings(mask_secrets=False)
            resumes = db.list_resumes(active_only=True) or db.list_resumes(active_only=False)
            resumes_by_slug = {r["slug"]: r for r in resumes}
            presets = db.list_search_presets(active_only=True)
            if preset_ids:
                presets = [p for p in db.list_search_presets(active_only=False) if p["id"] in preset_ids]

            if not presets:
                raise RuntimeError("Нет активных поисковых пресетов. Включите хотя бы один пресет в Настройках.")

            use_llm = bool(settings.get("hunt_use_llm", False)) if use_llm_override is None else bool(use_llm_override)
            per_preset_cap = max(
                2,
                min(int(limit_override or settings.get("hunt_limit_per_preset") or 10), max(3, (max_vacancies // max(len(presets), 1)) + 2)),
            )
            auto_letter = bool(settings.get("auto_generate_letter", True))
            tone = settings.get("default_tone", "balanced")
            proxy_url = settings.get("proxy_url") or None

            # Не тратим квоту на вакансии, по которым уже отправлен отклик / собес / оффер / отказ
            already_done_ids: Set[int] = {
                a["vacancy_id"]
                for a in db.list_applications(stage="all")
                if a.get("stage") in ("applied", "viewed", "interview", "test_task", "offer", "rejected")
            }

            grade_labels = {
                "all": "Все подходящие",
                "junior_all": "Стажёр + Junior",
                "trainee": "Только Стажёр",
                "junior": "Только Junior",
                "middle": "Только Middle",
                "senior": "Senior / Lead",
            }
            grade_lbl = grade_labels.get(grade_filter, grade_filter)
            glob_note = "+ Global/ATS" if include_global else "только РФ + Telegram"
            self._log_event(
                "info",
                "Запуск поиска по своей базе",
                f"Лимит: {max_vacancies} · Грейд: {grade_lbl} · Пресеты: {len(presets)} · Источник: {source_filter} ({glob_note})",
            )

            collected: Dict[int, Dict[str, Any]] = {}
            linkedin_warned = False

            def add_items(items: List[Dict[str, Any]], cap: int) -> int:
                added = 0
                for item in items:
                    if added >= cap or len(collected) >= max_vacancies:
                        break
                    vid = item.get("id")
                    if not vid or vid in collected or vid in already_done_ids:
                        continue
                    if grade_filter != "all" and not matches_grade_filter(item, grade_filter):
                        continue
                    collected[vid] = item
                    added += 1
                return added

            async def fetch_source_for_preset(src: str, preset: Dict[str, Any], lim: int) -> None:
                nonlocal linkedin_warned
                if self._stop_requested or len(collected) >= max_vacancies:
                    return
                if src == "linkedin" and linkedin_warned:
                    return
                try:
                    raw_q = preset.get("search", "")
                    q_eff = grade_query_hint(raw_q, grade_filter) if grade_filter != "all" else raw_q
                    fetch_lim = min(lim * 3, 25) if grade_filter != "all" else lim
                    eff_wf = [work_format_filter] if work_format_filter in ("remote", "hybrid", "office") else preset.get("work_format")
                    eff_city = city_filter or str(preset.get("city") or "")
                    ex_res = await search_extra_source(
                        src,
                        search=q_eff,
                        work_format=eff_wf,
                        my_location=preset.get("my_location") or "Worldwide",
                        city=eff_city,
                        limit=fetch_lim,
                        proxy_url=proxy_url,
                    )
                    if ex_res.get("warning"):
                        if src == "linkedin":
                            if not linkedin_warned:
                                linkedin_warned = True
                                self._log_event("info", "LinkedIn (нужен VPN/прокси)", ex_res["warning"])
                        else:
                            self._log_event("info", f"{src} · {preset['name']}", ex_res["warning"])
                        return
                    ex_items = ex_res.get("items") or []
                    n_add = add_items(ex_items, lim)
                    if n_add > 0:
                        self._log_event("info", f"{src} · {preset['name']}", f"Добавлено {n_add} из {len(ex_items)} вакансий")
                except Exception as e:
                    self._log_event("error", f"Ошибка {src} ({preset['name']})", str(e)[:140])

            # ---------------- Шаг 1: Сбор вакансий строго из собственной открытой базы ----------------
            sf = (source_filter or "all").strip().lower()
            if sf == "telegram":
                sf = "telegram_web"
            elif sf == "ru":
                sf = "ru_companies"

            if sf == "local_db":
                self.state["preset_name"] = "Поиск по локальной SQLite-базе…"
                for preset in presets:
                    if self._stop_requested or len(collected) >= max_vacancies:
                        break
                    q = preset.get("search", "")
                    eff_wf = [work_format_filter] if work_format_filter in ("remote", "hybrid", "office") else preset.get("work_format")
                    eff_city = city_filter or str(preset.get("city") or "")
                    loc_items = db.search_local_vacancies(
                        search=q,
                        work_format=eff_wf,
                        city=eff_city,
                        limit=min(per_preset_cap * 2, 30),
                        expand_tokens=_expand_query_tokens(q),
                    )
                    n_add = add_items(loc_items, min(per_preset_cap, max_vacancies - len(collected)))
                    if n_add > 0:
                        self._log_event("info", f"База SQLite · {preset['name']}", f"Найдено {n_add} свежих вакансий")
            elif sf != "all" and sf in EXTRA_SOURCE_KEYS:
                self.state["preset_name"] = f"Поиск напрямую: {sf}…"
                for preset in presets:
                    if self._stop_requested or len(collected) >= max_vacancies:
                        break
                    rem = max_vacancies - len(collected)
                    await fetch_source_for_preset(sf, preset, min(per_preset_cap, rem))
            else:
                # ПРИОРИТЕТ 1: Telegram-каналы (47+) + GameDev Remote + СНГ (Dev.by/Djinni) + GetMatch + Хабр + GeekJob + Яндекс/Ozon/Сбер
                self.state["preset_name"] = "Приоритет 1: Telegram (47+), GameDev, СНГ, GetMatch, Хабр, GeekJob, РФ-компании"
                t1_lim = max(2, min(per_preset_cap, 5))
                for src in TIER1_RU_DIRECT:
                    if self._stop_requested or len(collected) >= max_vacancies:
                        break
                    for preset in presets:
                        if self._stop_requested or len(collected) >= max_vacancies:
                            break
                        await fetch_source_for_preset(src, preset, min(t1_lim, max_vacancies - len(collected)))

                # ПРИОРИТЕТ 2: Прямые ATS-борды компаний (70+, в т.ч. GameDev) + Global Remote + LinkedIn
                if include_global and not self._stop_requested and len(collected) < max_vacancies:
                    self.state["preset_name"] = "Приоритет 2: ATS Компании (70+), WorkingNomads, WWR, Global, LinkedIn"
                    for gsrc in TIER2_GLOBAL_DIRECT:
                        if self._stop_requested or len(collected) >= max_vacancies:
                            break
                        for preset in presets:
                            if self._stop_requested or len(collected) >= max_vacancies:
                                break
                            await fetch_source_for_preset(gsrc, preset, min(3, max_vacancies - len(collected)))

                # Добор из уже синхронизированной локальной SQLite-базы, если осталось место
                if not self._stop_requested and len(collected) < max_vacancies:
                    for preset in presets:
                        if self._stop_requested or len(collected) >= max_vacancies:
                            break
                        q = preset.get("search", "")
                        loc_items = db.search_local_vacancies(
                            search=q,
                            work_format=preset.get("work_format"),
                            limit=15,
                            expand_tokens=_expand_query_tokens(q),
                        )
                        add_items(loc_items, max_vacancies - len(collected))

            # Сортируем очередь по приоритету открытых источников
            queue = sorted(
                collected.values(),
                key=lambda x: SOURCE_PRIORITY_RANK.get((x.get("source_secondary") or x.get("source") or "").lower(), 50),
            )[:max_vacancies]
            self.state["total_steps"] = len(queue)

            if not queue:
                self._log_event("info", "Новых вакансий не найдено", "Все найденные вакансии уже обработаны. Попробуйте нажать «Обновить базу источников» в Настройках.")

            # ---------------- Шаг 2: ИИ-оценка, извлечение контактов и подготовка писем ----------------
            for idx, v_raw in enumerate(queue, start=1):
                if self._stop_requested:
                    break

                self.state["current_step"] = idx
                self.state["current_vacancy"] = v_raw.get("title") or ""
                self.state["current_company"] = v_raw.get("company_title") or ""
                src_label = v_raw.get("source_label") or v_raw.get("source_secondary") or "Открытая база"
                self.state["preset_name"] = f"Анализ ({src_label})"

                existing = db.get_vacancy(v_raw["id"])
                vacancy_data = dict(v_raw)
                direct_tgs = vacancy_data.pop("direct_telegrams", []) or []
                direct_ems = vacancy_data.pop("direct_emails", []) or []
                rc = vacancy_data.get("revealed_contacts") or {}
                if not direct_tgs and isinstance(rc, dict):
                    direct_tgs = rc.get("telegrams") or []
                if not direct_ems and isinstance(rc, dict):
                    direct_ems = rc.get("emails") or []

                src_sec = (vacancy_data.get("source_secondary") or "").lower()
                try:
                    needs_full_desc = (
                        not vacancy_data.get("description_text")
                        or (
                            src_sec == "gamedev"
                            and "ingamejob.com" in (vacancy_data.get("hirify_url") or "")
                            and len(vacancy_data.get("description_text") or "") < 260
                        )
                    )
                    if needs_full_desc and (not existing or len(existing.get("description_text") or "") < 260):
                        try:
                            if src_sec == "habr" and vacancy_data.get("hirify_url"):
                                detail = await fetch_habr_detail(vacancy_data["hirify_url"])
                            elif src_sec == "linkedin":
                                jid = str(vacancy_data.get("slug", "")).replace("linkedin-", "")
                                detail = await fetch_linkedin_detail(jid, proxy_url=proxy_url)
                            elif src_sec == "geekjob":
                                gid = str(vacancy_data.get("slug", "")).replace("geekjob-", "")
                                detail = await fetch_geekjob_detail(gid)
                            elif src_sec == "gamedev" and "ingamejob.com" in (vacancy_data.get("hirify_url") or ""):
                                detail = await fetch_ingamejob_detail(vacancy_data["hirify_url"])
                            else:
                                detail = {}
                            vacancy_data.update({k: val for k, val in detail.items() if val not in (None, "", [])})
                        except Exception:
                            pass

                    eval_res = await deep_evaluate_vacancy(
                        vacancy=vacancy_data,
                        resumes=resumes,
                        settings=settings,
                        use_llm=use_llm,
                    )
                    vacancy_data.update(eval_res)
                    saved_v = db.upsert_vacancy(vacancy_data)
                except Exception as step_err:
                    self._log_event(
                        "error",
                        f"Пропуск [{src_label}] {vacancy_data.get('title') or 'Вакансия'}",
                        str(step_err)[:160],
                    )
                    continue

                self.state["checked"] += 1
                verdict = saved_v.get("ai_verdict")
                score = saved_v.get("ai_score") or 0
                best_slug = saved_v.get("ai_best_resume_slug") or (resumes[0]["slug"] if resumes else None)
                best_resume = resumes_by_slug.get(best_slug) or (resumes[0] if resumes else None)

                existing_app = db.get_application_by_vacancy(saved_v["id"])

                if verdict == "apply":
                    self.state["matched"] += 1
                    if not existing_app or existing_app["stage"] in ("prepared", "filtered_out"):
                        letter_text = existing_app["cover_letter"] if (existing_app and existing_app.get("cover_letter")) else ""
                        if auto_letter and best_resume and not letter_text:
                            gen = await generate_cover_letter(
                                vacancy=saved_v,
                                resume=best_resume,
                                settings=settings,
                                tone="telegram_short" if direct_tgs else tone,
                                use_llm=use_llm,
                            )
                            letter_text = gen["cover_letter"]
                        ci = dict((existing_app or {}).get("contact_info") or {})
                        if direct_tgs:
                            ci.setdefault("telegram", direct_tgs[0])
                            ci["telegrams"] = direct_tgs
                        if direct_ems:
                            ci.setdefault("email", direct_ems[0])
                            ci["emails"] = [{"email": e, "kind": "hr", "source_label": "Из текста вакансии"} for e in direct_ems]

                        db.upsert_application(
                            {
                                "vacancy_id": saved_v["id"],
                                "hirify_slug": saved_v["slug"],
                                "resume_slug": best_slug,
                                "stage": "prepared",
                                "cover_letter": letter_text,
                                "ai_match_score": score,
                                "ai_verdict": verdict,
                                "ai_reason": saved_v.get("ai_summary"),
                                "contact_info": ci if ci else None,
                            }
                        )
                        self.state["prepared"] += 1
                    contact_hint = f" · HR: {direct_tgs[0]}" if direct_tgs else (f" · {direct_ems[0]}" if direct_ems else "")
                    self._log_event(
                        "match",
                        f"[{src_label}] {saved_v['title']}",
                        f"{saved_v['company_title']} · {best_resume['short_label'] if best_resume else ''}{contact_hint}",
                        score=score,
                    )
                elif verdict == "reject":
                    self.state["filtered_out"] += 1
                    if not existing_app:
                        db.upsert_application(
                            {
                                "vacancy_id": saved_v["id"],
                                "hirify_slug": saved_v["slug"],
                                "resume_slug": best_slug,
                                "stage": "filtered_out",
                                "ai_match_score": score,
                                "ai_verdict": verdict,
                                "ai_reason": saved_v.get("ai_reject_reason") or saved_v.get("ai_summary"),
                            }
                        )
                    self._log_event(
                        "reject",
                        f"[{src_label}] {saved_v['title']}",
                        saved_v.get("ai_reject_reason") or "Отсеяно ИИ-фильтром",
                        score=score,
                    )
                else:
                    self._log_event(
                        "maybe",
                        f"[{src_label}] {saved_v['title']}",
                        f"{saved_v['company_title']} · сохранено в базе на ваше усмотрение",
                        score=score,
                    )

                db.update_hunt_run(
                    run_id,
                    checked_count=self.state["checked"],
                    matched_count=self.state["matched"],
                    filtered_count=self.state["filtered_out"],
                    prepared_count=self.state["prepared"],
                    events=self.state["events"],
                )
                await asyncio.sleep(0.05)

            final_status = "stopped" if self._stop_requested else "completed"
            self._log_event(
                "info",
                "Поиск завершён" if final_status == "completed" else "Поиск остановлен",
                f"Проверено: {self.state['checked']}/{max_vacancies} · Подходит: {self.state['matched']} · Отсеяно: {self.state['filtered_out']}",
            )
            db.update_hunt_run(
                run_id,
                status=final_status,
                checked_count=self.state["checked"],
                matched_count=self.state["matched"],
                filtered_count=self.state["filtered_out"],
                prepared_count=self.state["prepared"],
                events=self.state["events"],
                finished=True,
            )
        except Exception as e:
            self.state["last_error"] = str(e)
            self._log_event("error", "Ошибка ИИ-поиска", str(e))
            db.update_hunt_run(
                run_id,
                status="error",
                error_message=str(e),
                events=self.state["events"],
                finished=True,
            )
        finally:
            self.state["is_running"] = False
            self.state["last_finished_at"] = datetime.now(timezone.utc).isoformat()
            self.state["current_vacancy"] = ""
            self.state["current_company"] = ""


hunt_worker = HuntWorker()
