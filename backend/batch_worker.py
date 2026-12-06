"""
Фоновый пакетный воркер для раздела «Отклики»:
1. find_emails   — автопоиск корпоративных почт HR и @telegram контактов для всех подготовленных вакансий
2. send_letters  — массовая отправка сопроводительных писем + адаптированных PDF-CV на найденные почты HR
3. send_telegrams — отправка в Telegram (через подключённого бота @BotFather или MTProto)
4. auto_apply    — умный автоотклик на все подготовленные вакансии (корпоративная почта HR + Telegram)

Работает асинхронно с живым прогрессом, поддержкой остановки и безопасной паузой/лимитом.
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend import db
from backend.ai_engine import append_portfolio_link_if_missing, generate_cover_letter
from backend.cv_builder import render_cv_pdf_bytes
from backend.portfolio_builder import render_portfolio_pdf_bytes
from backend.seed_resumes import build_safe_filename
from backend.hr_mailer import build_email_subject, find_company_hr_contacts, send_hr_email
from backend.telegram_client import get_telegram_status, normalize_tg_username, send_telegram_application


class BatchWorker:
    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self._stop_requested = False
        self.state: Dict[str, Any] = {
            "is_running": False,
            "mode": None,  # find_emails | send_letters | auto_apply
            "title": "",
            "current": 0,
            "total": 0,
            "current_item": "",
            "found": 0,
            "not_found": 0,
            "sent": 0,
            "applied_hirify": 0,
            "manual_needed": 0,
            "failed": 0,
            "skipped": 0,
            "last_finished_at": None,
            "last_error": None,
            "events": [],
        }

    def get_status(self) -> Dict[str, Any]:
        return dict(self.state)

    def _log(self, kind: str, title: str, detail: str) -> None:
        ev = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "kind": kind,  # info | ok | warn | error
            "title": title,
            "detail": detail,
        }
        self.state["events"] = ([ev] + self.state["events"])[:60]

    def stop(self) -> Dict[str, Any]:
        if not self.state["is_running"]:
            return {"stopped": False, "message": "Пакетная задача сейчас не запущена"}
        self._stop_requested = True
        if self._task and not self._task.done():
            self._task.cancel()
        self._log("info", "Остановка", "Задача остановлена пользователем.")
        return {"stopped": True, "message": "Задача остановлена"}

    def _reset_state(self, mode: str, title: str, total: int) -> None:
        self._stop_requested = False
        self.state.update(
            {
                "is_running": True,
                "mode": mode,
                "title": title,
                "current": 0,
                "total": total,
                "current_item": "",
                "found": 0,
                "not_found": 0,
                "sent": 0,
                "applied_hirify": 0,
                "manual_needed": 0,
                "failed": 0,
                "skipped": 0,
                "last_error": None,
                "events": [],
            }
        )

    async def start_find_emails(self, force_refresh: bool = False) -> Dict[str, Any]:
        if self.state["is_running"]:
            return {"started": False, "message": "Дождитесь завершения текущей пакетной операции", "status": self.get_status()}

        prepared = db.list_applications(stage="prepared")
        if not prepared:
            return {"started": False, "message": "Нет вакансий в статусе «Подготовлено»", "status": self.get_status()}

        self._reset_state("find_emails", "Автопоиск почт HR компаний", len(prepared))
        self._task = asyncio.create_task(self._run_find_emails(prepared, force_refresh=force_refresh))
        return {"started": True, "total": len(prepared), "status": self.get_status()}

    async def start_send_letters(
        self,
        attach_pdf: bool = True,
        tailored_cv: bool = True,
        attach_portfolio: bool = False,
        delay_seconds: float = 4.5,
    ) -> Dict[str, Any]:
        if self.state["is_running"]:
            return {"started": False, "message": "Дождитесь завершения текущей пакетной операции", "status": self.get_status()}

        settings = db.get_all_settings(mask_secrets=False)
        if not settings.get("smtp_user") or not settings.get("smtp_password"):
            return {
                "started": False,
                "requires_smtp": True,
                "message": "Сначала укажите Gmail и Пароль приложения в «Настройки → 04 · Почта HR (SMTP)».",
                "status": self.get_status(),
            }

        prepared = db.list_applications(stage="prepared")
        with_email = [a for a in prepared if (a.get("contact_info") or {}).get("email")]
        if not with_email:
            return {
                "started": False,
                "message": "Среди подготовленных вакансий пока нет найденных email HR. Сначала нажмите «🔍 Автопоиск почт HR».",
                "status": self.get_status(),
            }

        self._reset_state("send_letters", "Отправка сопроводительных писем + PDF-CV", len(with_email))
        self._task = asyncio.create_task(
            self._run_send_letters(
                with_email,
                attach_pdf=attach_pdf,
                tailored_cv=tailored_cv,
                attach_portfolio=attach_portfolio,
                delay_seconds=delay_seconds,
            )
        )
        return {"started": True, "total": len(with_email), "status": self.get_status()}

    async def start_send_telegrams(
        self,
        attach_pdf: bool = True,
        tailored_cv: bool = True,
        attach_portfolio: bool = False,
        delay_seconds: float = 12.0,
    ) -> Dict[str, Any]:
        if self.state["is_running"]:
            return {"started": False, "message": "Дождитесь завершения текущей пакетной операции", "status": self.get_status()}

        settings = db.get_all_settings(mask_secrets=False)
        tg_st = await get_telegram_status(settings)
        if not tg_st.get("connected"):
            return {
                "started": False,
                "requires_tg": True,
                "message": "Для пакетной отправки в Telegram подключите Telegram-бота (@BotFather) в «Настройки → 05 · Telegram» (30 сек, без my.telegram.org) или открывайте чаты по одному кнопкой «Telegram Desktop (tg://)».",
                "status": self.get_status(),
            }

        prepared = db.list_applications(stage="prepared")
        with_tg = [
            a for a in prepared
            if normalize_tg_username(
                (a.get("contact_info") or {}).get("telegram")
                or (((a.get("contact_info") or {}).get("telegrams") or [""])[0])
            )
        ]
        # Если подключён Бот @BotFather, можно отправить пакеты и для всех подготовленных с @telegram
        if not with_tg:
            return {
                "started": False,
                "message": "Среди подготовленных вакансий пока нет контактов @telegram. Запустите «Обновить базу / Сканировать Telegram-каналы» или укажите @ник HR в карточке.",
                "status": self.get_status(),
            }

        via_label = "через @BotFather в ваш Telegram" if not tg_st.get("mtproto_connected") else "напрямую рекрутерам (MTProto)"
        self._reset_state("send_telegrams", f"Отправка пакетов в Telegram ({via_label})", len(with_tg))
        self._task = asyncio.create_task(
            self._run_send_telegrams(
                with_tg,
                attach_pdf=attach_pdf,
                tailored_cv=tailored_cv,
                attach_portfolio=attach_portfolio,
                delay_seconds=1.5 if not tg_st.get("mtproto_connected") else delay_seconds,
            )
        )
        return {"started": True, "total": len(with_tg), "status": self.get_status()}

    async def start_auto_apply(
        self,
        attach_pdf: bool = True,
        tailored_cv: bool = True,
        attach_portfolio: bool = False,
        auto_find_missing_emails: bool = True,
        delay_seconds: float = 4.0,
    ) -> Dict[str, Any]:
        if self.state["is_running"]:
            return {"started": False, "message": "Дождитесь завершения текущей пакетной операции", "status": self.get_status()}

        prepared = db.list_applications(stage="prepared")
        if not prepared:
            return {"started": False, "message": "Нет вакансий в статусе «Подготовлено»", "status": self.get_status()}

        settings = db.get_all_settings(mask_secrets=False)
        has_smtp = bool(settings.get("smtp_user") and settings.get("smtp_password"))
        tg_st = await get_telegram_status(settings)
        has_tg = bool(tg_st.get("connected"))
        if not has_smtp and not has_tg:
            return {
                "started": False,
                "requires_setup": True,
                "message": "Для автоотклика подключите Почту HR (SMTP, Настройки → 04) и/или Telegram-бота @BotFather (Настройки → 05, без my.telegram.org).",
                "status": self.get_status(),
            }

        self._reset_state("auto_apply", "Автоотклик на подготовленные вакансии (Email + Telegram)", len(prepared))
        self._task = asyncio.create_task(
            self._run_auto_apply(
                prepared,
                attach_pdf=attach_pdf,
                tailored_cv=tailored_cv,
                attach_portfolio=attach_portfolio,
                auto_find_missing_emails=auto_find_missing_emails,
                delay_seconds=delay_seconds,
                has_tg=has_tg,
            )
        )
        return {"started": True, "total": len(prepared), "status": self.get_status()}

    # ---------------- Internal Workers ----------------

    async def _ensure_letter_and_resume(
        self,
        app_rec: Dict[str, Any],
        vacancy: Dict[str, Any],
        resumes_by_slug: Dict[str, Dict[str, Any]],
        default_resume: Dict[str, Any],
        settings: Dict[str, Any],
    ) -> tuple[str, Dict[str, Any]]:
        slug = app_rec.get("resume_slug") or vacancy.get("ai_best_resume_slug")
        resume = resumes_by_slug.get(slug or "") or default_resume
        letter = (app_rec.get("cover_letter") or "").strip()
        if not letter:
            gen = await generate_cover_letter(
                vacancy=vacancy,
                resume=resume,
                settings=settings,
                tone=settings.get("default_tone", "balanced"),
                use_llm=False,
            )
            letter = gen["cover_letter"]
            db.upsert_application({"vacancy_id": vacancy["id"], "cover_letter": letter, "resume_slug": resume["slug"]})
        return letter, resume

    async def _discover_and_save_email(
        self, app_rec: Dict[str, Any], vacancy: Dict[str, Any], force_refresh: bool = False
    ) -> Dict[str, Any]:
        company = vacancy.get("company_title") or ""
        res = await find_company_hr_contacts(
            company_name=company,
            vacancy_text=(vacancy.get("description_text") or "") + "\n" + (vacancy.get("tldr") or ""),
            apply_url=vacancy.get("apply_url") or vacancy.get("hirify_url"),
            revealed_contacts=vacancy.get("revealed_contacts"),
        )
        prev = dict(app_rec.get("contact_info") or {})
        found_tgs = res.get("telegrams") or []
        best_email = res.get("best_email") or ""
        # При повторном поиске (force_refresh) или если компания имеет закрытую HR-почту (карьерный портал),
        # НЕ оставляем старый ошибочный email (например vkusvill.ru для VK)
        keep_prev_email = (not force_refresh) and (not res.get("career_portal_url")) and bool(prev.get("email"))
        contact_info = {
            **prev,
            "email": best_email or (prev.get("email") if keep_prev_email else ""),
            "telegram": prev.get("telegram") or (found_tgs[0] if found_tgs else ""),
            "domain": res.get("domain") if (force_refresh or res.get("domain")) else prev.get("domain"),
            "website_url": res.get("website_url") if (force_refresh or res.get("website_url")) else prev.get("website_url"),
            "career_portal_url": res.get("career_portal_url") or "",
            "career_portal_name": res.get("career_portal_name") or "",
            "portal_note": res.get("portal_note") or "",
            "emails": res.get("emails") or [],
            "telegrams": found_tgs or (prev.get("telegrams") or []),
            "searched": True,
            "searched_at": datetime.now(timezone.utc).isoformat(),
        }
        db.upsert_application({"vacancy_id": vacancy["id"], "contact_info": contact_info})
        return contact_info

    async def _run_find_emails(self, items: List[Dict[str, Any]], force_refresh: bool = False) -> None:
        try:
            self._log("info", "Старт автопоиска почт", f"Ищем через Google Поиск + сайты для {len(items)} вакансий")
            sem = asyncio.Semaphore(3)
            company_cache: Dict[str, Dict[str, Any]] = {}
            company_locks: Dict[str, asyncio.Lock] = {}

            async def process_one(app_rec: Dict[str, Any]) -> None:
                if self._stop_requested:
                    return
                vid = app_rec["vacancy_id"]
                vacancy = db.get_vacancy(vid) or (app_rec.get("vacancy") or {"id": vid, "title": app_rec["hirify_slug"]})
                title = vacancy.get("title") or app_rec["hirify_slug"]
                company = (vacancy.get("company_title") or "Компания не указана").strip()
                ckey = company.lower()

                existing_ci = app_rec.get("contact_info") or {}
                if not force_refresh and existing_ci.get("email"):
                    self.state["current"] += 1
                    self.state["skipped"] += 1
                    self.state["found"] += 1
                    self._log("ok", company, f"Уже найдена почта: {existing_ci['email']}")
                    return

                lock = company_locks.setdefault(ckey, asyncio.Lock())
                async with lock:
                    if self._stop_requested:
                        return
                    self.state["current_item"] = f"{company} — {title}"
                    if ckey in company_cache and "не указана" not in ckey and "hirify plus" not in ckey:
                        cached_ci = dict(company_cache[ckey])
                        db.upsert_application({"vacancy_id": vid, "contact_info": cached_ci})
                        ci = cached_ci
                    else:
                        async with sem:
                            if self._stop_requested:
                                return
                            try:
                                ci = await self._discover_and_save_email(app_rec, vacancy, force_refresh=force_refresh)
                                company_cache[ckey] = ci
                            except Exception as e:
                                self.state["current"] += 1
                                self.state["failed"] += 1
                                self._log("error", company, f"Ошибка поиска: {str(e)[:120]}")
                                return

                    self.state["current"] += 1
                    if ci.get("email"):
                        self.state["found"] += 1
                        cnt = len(ci.get("emails") or [])
                        self._log("ok", company, f"Найдено: {ci['email']}" + (f" (+ ещё {cnt - 1})" if cnt > 1 else ""))
                    elif ci.get("career_portal_url"):
                        self.state["not_found"] += 1
                        portal_lbl = ci.get("career_portal_name") or ci.get("career_portal_url")
                        self._log("info", company, f"Нет открытой HR-почты → карьерный портал: {portal_lbl}")
                    else:
                        self.state["not_found"] += 1
                        dom_note = f"сайт {ci['domain']} проверен, открытого email нет" if ci.get("domain") else "домен компании не определён"
                        self._log("warn", company, f"Почта не найдена ({dom_note})")

            await asyncio.gather(*(process_one(it) for it in items))

            self._log(
                "info",
                "Поиск почт завершён" if not self._stop_requested else "Поиск остановлен",
                f"Найдено почт: {self.state['found']} · Не найдено: {self.state['not_found']}",
            )
        except asyncio.CancelledError:
            self._log(
                "info",
                "Поиск остановлен",
                f"Проверено: {self.state['current']} · Найдено почт: {self.state['found']}",
            )
        except Exception as e:
            self.state["last_error"] = str(e)
            self._log("error", "Ошибка автопоиска", str(e))
        finally:
            self.state["is_running"] = False
            self.state["last_finished_at"] = datetime.now(timezone.utc).isoformat()
            self.state["current_item"] = ""

    async def _run_send_letters(
        self,
        items: List[Dict[str, Any]],
        attach_pdf: bool,
        tailored_cv: bool,
        attach_portfolio: bool,
        delay_seconds: float,
    ) -> None:
        try:
            settings = db.get_all_settings(mask_secrets=False)
            resumes = db.list_resumes()
            resumes_by_slug = {r["slug"]: r for r in resumes}
            default_resume = resumes[0]
            daily_limit = int(settings.get("email_daily_limit") or 20)
            extra_att = (
                [(render_portfolio_pdf_bytes(candidate=settings.get("candidate_profile"), custom_data=settings.get("portfolio_data")), build_safe_filename(settings.get("candidate_profile"), "Portfolio", "pdf"))]
                if attach_portfolio
                else None
            )

            self._log("info", "Старт отправки писем", f"В очереди: {len(items)} · Дневной лимит: {daily_limit}")

            for idx, app_rec in enumerate(items, start=1):
                if self._stop_requested:
                    break

                sent_today = db.count_emails_sent_today()
                if sent_today >= daily_limit:
                    self._log("warn", "Дневной лимит достигнут", f"Отправлено {sent_today}/{daily_limit} за 24 ч — остановка ради защиты от спама")
                    break

                vid = app_rec["vacancy_id"]
                vacancy = db.get_vacancy(vid) or (app_rec.get("vacancy") or {"id": vid, "slug": app_rec["hirify_slug"], "title": app_rec["hirify_slug"]})
                ci = dict(app_rec.get("contact_info") or {})
                to_email = (ci.get("email") or "").strip()
                company = vacancy.get("company_title") or to_email

                self.state["current"] = idx
                self.state["current_item"] = f"{to_email} ({vacancy.get('title')})"

                if not to_email:
                    self.state["skipped"] += 1
                    continue

                if db.was_email_sent_recently(to_email, hours=24):
                    self.state["skipped"] += 1
                    self._log("warn", f"{company} · {to_email}", "На этот адрес уже отправляли письмо за последние 24ч — пропущено от дублей")
                    continue

                try:
                    letter, resume = await self._ensure_letter_and_resume(app_rec, vacancy, resumes_by_slug, default_resume, settings)
                    letter = append_portfolio_link_if_missing(letter, settings.get("portfolio_doc_url"), lang=str(vacancy.get("vacancy_language") or "ru"))
                    subject = build_email_subject(vacancy.get("title") or "Вакансия", resume["short_label"], (settings.get("candidate_profile") or {}).get("full_name") or "")
                    pdf_bytes = None
                    pdf_filename = build_safe_filename(settings.get("candidate_profile"), f"CV_{resume['slug']}", "pdf")
                    if attach_pdf:
                        pdf_bytes = render_cv_pdf_bytes(
                            resume,
                            candidate=settings.get("candidate_profile"),
                            tailor_vacancy=vacancy if tailored_cv else None,
                            portfolio_doc_url=settings.get("portfolio_doc_url"),
                        )

                    res = await send_hr_email(
                        settings=settings,
                        to_email=to_email,
                        subject=subject,
                        body_text=letter,
                        pdf_bytes=pdf_bytes,
                        pdf_filename=pdf_filename,
                        extra_attachments=extra_att,
                    )
                    db.log_sent_email(
                        vacancy_id=vid,
                        to_email=to_email,
                        subject=subject,
                        resume_slug=resume["slug"],
                        tailored=tailored_cv,
                        status="sent" if res.get("ok") else "error",
                        error_message=res.get("error"),
                    )
                    if res.get("ok"):
                        self.state["sent"] += 1
                        ci["sent_via"] = "smtp"
                        ci["sent_at"] = datetime.now(timezone.utc).isoformat()
                        db.upsert_application(
                            {
                                "vacancy_id": vid,
                                "stage": "applied",
                                "applied_via": "hr_email",
                                "resume_slug": resume["slug"],
                                "cover_letter": letter,
                                "contact_info": ci,
                            }
                        )
                        self._log("ok", f"{company} · {to_email}", f"Отправлено письмо + CV ({resume['short_label']})")
                    else:
                        self.state["failed"] += 1
                        self._log("error", f"{company} · {to_email}", res.get("error") or "Ошибка SMTP")
                        if res.get("auth_error"):
                            self._log("error", "Остановка рассылки", "Исправьте пароль приложения SMTP в Настройках → 04 и запустите снова.")
                            break
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    self.state["failed"] += 1
                    self._log("error", company, str(e)[:140])

                if idx < len(items) and not self._stop_requested:
                    await asyncio.sleep(max(1.5, delay_seconds))

            self._log(
                "info",
                "Рассылка завершена" if not self._stop_requested else "Рассылка остановлена",
                f"Отправлено: {self.state['sent']} · Ошибок: {self.state['failed']}",
            )
        except asyncio.CancelledError:
            self._log("info", "Рассылка остановлена", f"Отправлено: {self.state['sent']}")
        except Exception as e:
            self.state["last_error"] = str(e)
            self._log("error", "Ошибка рассылки", str(e))
        finally:
            self.state["is_running"] = False
            self.state["last_finished_at"] = datetime.now(timezone.utc).isoformat()
            self.state["current_item"] = ""

    async def _run_send_telegrams(
        self,
        items: List[Dict[str, Any]],
        attach_pdf: bool,
        tailored_cv: bool,
        attach_portfolio: bool,
        delay_seconds: float,
    ) -> None:
        try:
            settings = db.get_all_settings(mask_secrets=False)
            resumes = db.list_resumes()
            resumes_by_slug = {r["slug"]: r for r in resumes}
            default_resume = resumes[0]
            daily_limit = int(settings.get("tg_daily_limit") or 12)
            tg_st = await get_telegram_status(settings)
            is_mtproto = bool(tg_st.get("mtproto_connected"))
            extra_files = (
                [(render_portfolio_pdf_bytes(candidate=settings.get("candidate_profile"), custom_data=settings.get("portfolio_data")), build_safe_filename(settings.get("candidate_profile"), "Portfolio", "pdf"))]
                if attach_portfolio
                else None
            )

            mode_desc = f"MTProto · Дневной лимит: {daily_limit}" if is_mtproto else "Бот @BotFather (единые пакеты для пересылки HR)"
            self._log("info", "Старт отправки в Telegram", f"В очереди: {len(items)} · Режим: {mode_desc}")

            for idx, app_rec in enumerate(items, start=1):
                if self._stop_requested:
                    break
                if is_mtproto:
                    sent_today = db.count_telegrams_sent_today()
                    if sent_today >= daily_limit:
                        self._log("warn", "Дневной лимит Telegram достигнут", f"Отправлено {sent_today}/{daily_limit} за 24 ч — остановка от спамблока")
                        break

                vid = app_rec["vacancy_id"]
                vacancy = db.get_vacancy(vid) or (app_rec.get("vacancy") or {"id": vid, "slug": app_rec["hirify_slug"], "title": app_rec["hirify_slug"]})
                ci = dict(app_rec.get("contact_info") or {})
                raw_tg = ci.get("telegram") or ((ci.get("telegrams") or [""])[0])
                handle = normalize_tg_username(raw_tg)
                company = vacancy.get("company_title") or handle

                self.state["current"] = idx
                self.state["current_item"] = f"{handle} ({vacancy.get('title')})"
                if not handle:
                    self.state["skipped"] += 1
                    continue

                try:
                    slug = app_rec.get("resume_slug") or vacancy.get("ai_best_resume_slug")
                    resume = resumes_by_slug.get(slug or "") or default_resume
                    # Для Telegram используем компактный стиль, если письмо слишком длинное или пустое
                    letter = (app_rec.get("cover_letter") or "").strip()
                    if not letter or len(letter) > 980:
                        gen = await generate_cover_letter(
                            vacancy=vacancy,
                            resume=resume,
                            settings=settings,
                            tone="telegram_short",
                            use_llm=False,
                        )
                        letter = gen["cover_letter"]

                    letter = append_portfolio_link_if_missing(letter, settings.get("portfolio_doc_url"), lang=str(vacancy.get("vacancy_language") or "ru"))

                    pdf_bytes = render_cv_pdf_bytes(
                        resume,
                        candidate=settings.get("candidate_profile"),
                        tailor_vacancy=vacancy if tailored_cv else None,
                        portfolio_doc_url=settings.get("portfolio_doc_url"),
                    ) if attach_pdf else None

                    res = await send_telegram_application(
                        settings=settings,
                        to_username=handle,
                        message_text=letter,
                        pdf_bytes=pdf_bytes,
                        pdf_filename=build_safe_filename(settings.get("candidate_profile"), f"CV_{resume['slug']}", "pdf"),
                        extra_files=extra_files,
                        vacancy=vacancy,
                        resume=resume,
                    )
                    via_mode = res.get("via", "telegram")
                    if via_mode == "mtproto" or not res.get("ok"):
                        db.log_sent_telegram(
                            vacancy_id=vid,
                            to_username=handle,
                            resume_slug=resume["slug"],
                            tailored=tailored_cv,
                            status="sent" if res.get("ok") else "error",
                            error_message=res.get("error"),
                        )
                    if res.get("ok"):
                        self.state["sent"] += 1
                        ci["telegram"] = handle
                        ci["sent_via"] = f"telegram_{via_mode}"
                        ci["sent_at"] = datetime.now(timezone.utc).isoformat()
                        db.upsert_application(
                            {
                                "vacancy_id": vid,
                                "stage": "applied" if via_mode == "mtproto" else "prepared",
                                "applied_via": "telegram" if via_mode == "mtproto" else "telegram_bot_queued",
                                "resume_slug": resume["slug"],
                                "cover_letter": letter,
                                "contact_info": ci,
                            }
                        )
                        if via_mode == "bot":
                            self._log("ok", f"{handle} · {company}", f"Единый пакет (CV + Портфолио + письмо) отправлен в бот — перешлите {handle} без автора")
                        else:
                            self._log("ok", f"{handle} · {company}", f"Отправлено в Telegram + PDF-CV ({resume['short_label']})")
                    else:
                        self.state["failed"] += 1
                        self._log("error", f"{handle}", res.get("error") or "Ошибка Telegram")
                        if res.get("flood_error") or res.get("requires_tg"):
                            break
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    self.state["failed"] += 1
                    self._log("error", handle, str(e)[:140])

                if idx < len(items) and not self._stop_requested:
                    await asyncio.sleep(max(1.2, delay_seconds))

            self._log(
                "info",
                "Отправка в Telegram завершена" if not self._stop_requested else "Остановлено",
                f"Отправлено: {self.state['sent']} · Ошибок: {self.state['failed']}",
            )
        except asyncio.CancelledError:
            self._log("info", "Отправка в Telegram остановлена", f"Отправлено: {self.state['sent']}")
        except Exception as e:
            self.state["last_error"] = str(e)
            self._log("error", "Ошибка отправки в Telegram", str(e))
        finally:
            self.state["is_running"] = False
            self.state["last_finished_at"] = datetime.now(timezone.utc).isoformat()
            self.state["current_item"] = ""

    async def _run_auto_apply(
        self,
        items: List[Dict[str, Any]],
        attach_pdf: bool,
        tailored_cv: bool,
        attach_portfolio: bool,
        auto_find_missing_emails: bool,
        delay_seconds: float,
        has_tg: bool = False,
    ) -> None:
        try:
            settings = db.get_all_settings(mask_secrets=False)
            resumes = db.list_resumes()
            resumes_by_slug = {r["slug"]: r for r in resumes}
            default_resume = resumes[0]
            daily_limit = int(settings.get("email_daily_limit") or 20)
            tg_daily_limit = int(settings.get("tg_daily_limit") or 12)
            has_smtp = bool(settings.get("smtp_user") and settings.get("smtp_password"))
            smtp_disabled_due_to_auth = False
            tg_disabled_due_to_flood = False
            portfolio_att = (
                [(render_portfolio_pdf_bytes(candidate=settings.get("candidate_profile"), custom_data=settings.get("portfolio_data")), build_safe_filename(settings.get("candidate_profile"), "Portfolio", "pdf"))]
                if attach_portfolio
                else None
            )

            channels = []
            if has_smtp:
                channels.append("Почта HR (SMTP)")
            if has_tg:
                channels.append("Telegram")
            self._log("info", "Старт автоотклика", f"Вакансий: {len(items)} · Каналы: {', '.join(channels)}")

            for idx, app_rec in enumerate(items, start=1):
                if self._stop_requested:
                    break

                vid = app_rec["vacancy_id"]
                vacancy = db.get_vacancy(vid) or (app_rec.get("vacancy") or {"id": vid, "slug": app_rec["hirify_slug"], "title": app_rec["hirify_slug"]})
                title = vacancy.get("title") or app_rec["hirify_slug"]
                company = vacancy.get("company_title") or "Компания"

                self.state["current"] = idx
                self.state["current_item"] = f"{title} ({company})"

                try:
                    letter, resume = await self._ensure_letter_and_resume(app_rec, vacancy, resumes_by_slug, default_resume, settings)
                    letter = append_portfolio_link_if_missing(letter, settings.get("portfolio_doc_url"), lang=str(vacancy.get("vacancy_language") or "ru"))
                    applied_done = False

                    # Канал 1: Корпоративная почта HR + адаптированный PDF-CV
                    if not applied_done and has_smtp and not smtp_disabled_due_to_auth:
                        sent_today = db.count_emails_sent_today()
                        if sent_today >= daily_limit:
                            self._log("warn", title, f"Дневной лимит SMTP ({sent_today}/{daily_limit}) — пробуем Telegram/ручной")
                        else:
                            ci = dict(app_rec.get("contact_info") or {})
                            if not ci.get("email") and auto_find_missing_emails and not ci.get("searched"):
                                ci = await self._discover_and_save_email(app_rec, vacancy)
                                if ci.get("email"):
                                    self.state["found"] += 1

                            to_email = (ci.get("email") or "").strip()
                            if to_email and db.was_email_sent_recently(to_email, hours=24):
                                self._log("warn", f"{company} · {to_email}", "На этот адрес уже отправляли сегодня — пропущено от дублей")
                                to_email = ""
                            if to_email:
                                subject = build_email_subject(title, resume["short_label"], (settings.get("candidate_profile") or {}).get("full_name") or "")
                                pdf_bytes = render_cv_pdf_bytes(
                                    resume,
                                    candidate=settings.get("candidate_profile"),
                                    tailor_vacancy=vacancy if tailored_cv else None,
                                    portfolio_doc_url=settings.get("portfolio_doc_url"),
                                ) if attach_pdf else None

                                e_res = await send_hr_email(
                                    settings=settings,
                                    to_email=to_email,
                                    subject=subject,
                                    body_text=letter,
                                    pdf_bytes=pdf_bytes,
                                    pdf_filename=build_safe_filename(settings.get("candidate_profile"), f"CV_{resume['slug']}", "pdf"),
                                    extra_attachments=portfolio_att,
                                )
                                db.log_sent_email(
                                    vacancy_id=vid,
                                    to_email=to_email,
                                    subject=subject,
                                    resume_slug=resume["slug"],
                                    tailored=tailored_cv,
                                    status="sent" if e_res.get("ok") else "error",
                                    error_message=e_res.get("error"),
                                )
                                if e_res.get("ok"):
                                    ci["sent_via"] = "smtp"
                                    ci["sent_at"] = datetime.now(timezone.utc).isoformat()
                                    db.upsert_application(
                                        {
                                            "vacancy_id": vid,
                                            "stage": "applied",
                                            "applied_via": "hr_email",
                                            "resume_slug": resume["slug"],
                                            "cover_letter": letter,
                                            "contact_info": ci,
                                        }
                                    )
                                    self.state["sent"] += 1
                                    applied_done = True
                                    self._log("ok", f"Email · {title}", f"Отправлено на {to_email} + PDF-CV")
                                    if idx < len(items) and not self._stop_requested:
                                        await asyncio.sleep(max(1.5, delay_seconds))
                                else:
                                    self.state["failed"] += 1
                                    self._log("error", f"{company} · {to_email}", e_res.get("error") or "Ошибка SMTP")
                                    if e_res.get("auth_error"):
                                        smtp_disabled_due_to_auth = True
                                        self._log("warn", "SMTP отключён на этот прогон", "Неверный пароль приложения SMTP — проверяем Telegram/Hirify для остальных.")

                    # Канал 3: Прямая отправка в Telegram рекрутеру (@username) + PDF-CV
                    if not applied_done and has_tg and not tg_disabled_due_to_flood:
                        tg_sent_today = db.count_telegrams_sent_today()
                        ci = dict(app_rec.get("contact_info") or {})
                        raw_tg = ci.get("telegram") or ((ci.get("telegrams") or [""])[0])
                        handle = normalize_tg_username(raw_tg)
                        if handle and tg_sent_today < tg_daily_limit:
                            tg_letter = letter
                            if len(tg_letter) > 980:
                                tg_gen = await generate_cover_letter(
                                    vacancy=vacancy,
                                    resume=resume,
                                    settings=settings,
                                    tone="telegram_short",
                                    use_llm=False,
                                )
                                tg_letter = tg_gen["cover_letter"]
                            tg_letter = append_portfolio_link_if_missing(tg_letter, settings.get("portfolio_doc_url"), lang=str(vacancy.get("vacancy_language") or "ru"))
                            pdf_bytes = render_cv_pdf_bytes(
                                resume,
                                candidate=settings.get("candidate_profile"),
                                tailor_vacancy=vacancy if tailored_cv else None,
                                portfolio_doc_url=settings.get("portfolio_doc_url"),
                            ) if attach_pdf else None
                            t_res = await send_telegram_application(
                                settings=settings,
                                to_username=handle,
                                message_text=tg_letter,
                                pdf_bytes=pdf_bytes,
                                pdf_filename=build_safe_filename(settings.get("candidate_profile"), f"CV_{resume['slug']}", "pdf"),
                                extra_files=portfolio_att,
                                vacancy=vacancy,
                                resume=resume,
                            )
                            via_mode = t_res.get("via", "telegram")
                            if via_mode == "mtproto" or not t_res.get("ok"):
                                db.log_sent_telegram(
                                    vacancy_id=vid,
                                    to_username=handle,
                                    resume_slug=resume["slug"],
                                    tailored=tailored_cv,
                                    status="sent" if t_res.get("ok") else "error",
                                    error_message=t_res.get("error"),
                                )
                            if t_res.get("ok"):
                                ci["telegram"] = handle
                                ci["sent_via"] = f"telegram_{via_mode}"
                                ci["sent_at"] = datetime.now(timezone.utc).isoformat()
                                db.upsert_application(
                                    {
                                        "vacancy_id": vid,
                                        "stage": "applied" if via_mode == "mtproto" else "prepared",
                                        "applied_via": "telegram" if via_mode == "mtproto" else "telegram_bot_queued",
                                        "resume_slug": resume["slug"],
                                        "cover_letter": tg_letter,
                                        "contact_info": ci,
                                    }
                                )
                                self.state["sent"] += 1
                                applied_done = True
                                self._log(
                                    "ok",
                                    f"Telegram · {title}",
                                    f"Единый пакет отправлен в бот — перешлите {handle} без автора" if via_mode == "bot" else f"Отправлено напрямую {handle} + PDF-CV",
                                )
                                if idx < len(items) and not self._stop_requested:
                                    await asyncio.sleep(1.5 if via_mode == "bot" else 10.0)
                            else:
                                self.state["failed"] += 1
                                self._log("error", f"{handle}", t_res.get("error") or "Ошибка Telegram")
                                if t_res.get("flood_error"):
                                    tg_disabled_due_to_flood = True

                    if not applied_done:
                        self.state["manual_needed"] += 1
                        self._log("warn", title, f"{company}: нет доступного автоканала — оставлено в «Подготовлено»")
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    self.state["failed"] += 1
                    self._log("error", title, str(e)[:140])

                await asyncio.sleep(0.2)

            self._log(
                "info",
                "Автоотклик завершён" if not self._stop_requested else "Автоотклик остановлен",
                f"Отправлено: {self.state['sent']} · Ручных: {self.state['manual_needed']} · Ошибок: {self.state['failed']}",
            )
        except asyncio.CancelledError:
            self._log("info", "Автоотклик остановлен", f"Отправлено: {self.state['sent']}")
        except Exception as e:
            self.state["last_error"] = str(e)
            self._log("error", "Ошибка автоотклика", str(e))
        finally:
            self.state["is_running"] = False
            self.state["last_finished_at"] = datetime.now(timezone.utc).isoformat()
            self.state["current_item"] = ""


batch_worker = BatchWorker()
