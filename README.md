<div align="center">

# 🎯 WorkHunter — Локальный ИИ-агент поиска работы

**Умный поиск вакансий (офис, гибрид и удалёнка · 200+ открытых источников), локальный ИИ-анализ на Ollama, 1-страничные ATS PDF-резюме, портфолио и автоматизация откликов**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Ollama](https://img.shields.io/badge/Ollama-Local%20AI-1D1D1F?style=for-the-badge)](docs/OLLAMA_SETUP.md)
[![OS](https://img.shields.io/badge/OS-Linux%20%7C%20macOS%20%7C%20Windows-0071E3?style=for-the-badge)](#быстрая-установка-и-запуск)
[![Telegram](https://img.shields.io/badge/Telegram-%40I2slim-229ED9?style=for-the-badge&logo=telegram&logoColor=white)](https://t.me/I2slim)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)](LICENSE)

<p>
  <a href="#демонстрация-интерфейса">📸 Скриншоты</a> •
  <a href="#быстрая-установка-и-запуск">🚀 Установка</a> •
  <a href="#установка-локальной-ollama-для-ии">🧠 Настройка Ollama</a> •
  <a href="#как-искать-вакансии-офис-гибрид-и-удалёнка">🔎 Как искать вакансии</a> •
  <a href="#архитектура-и-приватность">🛡 Приватность</a>
</p>

<img src="docs/screenshots/02_dashboard.png" alt="WorkHunter — Главная панель управления" width="100%" />

</div>

---

## ✨ Что умеет WorkHunter

WorkHunter заменяет десятки вкладок и платных агрегаторов одним локальным веб-приложением на вашем компьютере (`0 ₽` за подписки, все данные хранятся только в локальной SQLite-базе):

- **🌍 Поиск не только удалёнки — Офис, Гибрид, Удалёнка и любые города**
  - Открытый официальный **API `hh.ru`** (без ключей — все города РФ/СНГ, любые профессии, офис/гибрид/удалёнка).
  - **64+ публичных Telegram-канала** напрямую через `t.me/s/` (без `my.telegram.org` и API-ключей) с извлечением прямых `@username` рекрутеров и email.
  - **IT-площадки и компании РФ:** Хабр Карьера, GetMatch, GeekJob, прямые карьерные API Яндекса, Ozon и Сбера.
  - **СНГ, Стартапы, GameDev и Global:** Dev.by, Djinni, Remocate, Vseti, Budu, Rabota.by, Jobs.ge, Startup.jobs, Hacker News «Who is Hiring?», InGameJob, RemoteGameJobs, WorkingNomads, WeWorkRemotely, Jobicy, Himalayas, Remotive, RemoteOK, Arbeitnow, **110+ прямых ATS-бордов компаний** (Greenhouse, Ashby, Lever, SmartRecruiters, Workable, Recruitee) и LinkedIn (через VPN/прокси).
  - Можно добавлять **сотни своих Telegram-каналов, ATS-бордов и RSS-лент** за 1 клик.
- **🧠 Двухуровневый локальный ИИ-движок (быстрый скоринг + Ollama)**
  - **Мгновенный скоринг (`<5 мс`):** автоматически подбирает лучшее из ваших резюме под вакансию, проверяет формат работы, город, грейд, английский и ваши стоп-слова.
  - **Локальная Ollama (`qwen2.5:3b` / `qwen2.5:7b`):** глубокий разбор вакансий по текстовым правилам, генерация живых сопроводительных писем (RU/EN), аудит резюме под ATS и ответы на вопросы анкет. *(Опционально поддерживается любой OpenAI-совместимый API.)*
- **📄 Конструктор 1-страничных ATS PDF-резюме и Портфолио**
  - Создавайте сколько угодно профилей резюме под разные роли и профессии.
  - Генерация чистого 1-страничного векторного PDF (A4) с автоматической адаптацией акцентов под выбранную вакансию + редактируемый дашборд и PDF-презентация портфолио.
- **📊 3-колоночный трекер откликов и автоотклик (Human-in-the-Loop)**
  - Воронка этапов: *Подготовлено → Откликнулся → Просмотрено → Собеседование → Тестовое → Оффер*.
  - Поиск корпоративных почт HR и отправка писем с PDF-резюме через Gmail / Яндекс / Mail.ru SMTP.
  - **3 режима Telegram:** Desktop (`tg://`, 0 настроек), личный бот-помощник через `@BotFather` (30 сек) и опционально MTProto.
  - **Автозаполнение анкет (Playwright):** открывает Google Forms, Greenhouse, Ashby, Lever, Workable в видимом браузере, заполняет профиль, прикрепляет PDF-CV и останавливается перед кнопкой «Отправить».

---

## 📸 Демонстрация интерфейса

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/03_vacancies_search.png" alt="Поиск вакансий: Офис, Гибрид, Удалёнка и Город" />
      <p align="center"><strong>🔎 Мультипоиск (Офис / Гибрид / Удалёнка + Город + AI Match)</strong></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/04_vacancy_drawer.png" alt="Карточка вакансии и генерация письма" />
      <p align="center"><strong>🤖 Разбор вакансии, сопроводительное письмо и адаптация CV</strong></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/05_applications_tracker.png" alt="3-колоночный трекер откликов" />
      <p align="center"><strong>📊 3-колоночный трекер откликов + HR-почта, Telegram и автозаполнение</strong></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/06_resumes_ats.png" alt="Хранилище резюме и ATS PDF" />
      <p align="center"><strong>📄 Профили резюме, ИИ-аудит и экспорт 1-страничного ATS PDF</strong></p>
    </td>
  </tr>
</table>

<details>
<summary><strong>🖼 Показать ещё скриншоты (Экран активации · Портфолио · Настройки & Ollama · Тёмная тема)</strong></summary>
<br />
<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/01_activation_gate.png" alt="Экран активации кодовым словом" />
      <p align="center"><strong>🔐 Активация кодовым словом из Telegram (@I2slim)</strong></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/07_portfolio.png" alt="Редактируемое портфолио проектов" />
      <p align="center"><strong>🎨 Конструктор портфолио и экспорт презентации в PDF</strong></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/08_settings_ollama.png" alt="Настройки профиля и локальная Ollama" />
      <p align="center"><strong>🧠 Настройка локальной Ollama прямо в интерфейсе</strong></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/09_dark_theme.png" alt="Тёмная тема интерфейса" />
      <p align="center"><strong>🌙 Тёмная тема интерфейса</strong></p>
    </td>
  </tr>
</table>
</details>

---

## 🔐 Быстрая установка и запуск

> **📲 Где взять кодовое слово для установки и запуска?**
> Актуальное кодовое слово доступа опубликовано в Telegram-канале автора: **[t.me/I2slim](https://t.me/I2slim)**.
> Проверка выполняется **полностью локально (SHA-256)** и сохраняется на вашем ПК после первого ввода.

### Предварительные требования
1. **Python 3.10+** — скачать с [python.org](https://www.python.org/downloads/) *(на Windows обязательно отметьте галочку `Add Python to PATH`)*.
2. **Локальная Ollama** *(рекомендуется для всех ИИ-функций)* — см. раздел [ниже](#установка-локальной-ollama-для-ии).

### Linux / macOS
```bash
git clone https://github.com/AgafonychevD/workhunter.git
cd workhunter

# 1. Установка (попросит кодовое слово из t.me/I2slim, создаст .venv и проверит Ollama)
chmod +x install.sh
./install.sh

# 2. Запуск (откроет http://127.0.0.1:8085)
./start.sh

# Или запуск в фоне + остановка:
./start_daemon.sh
./stop.sh
```

### Windows
1. Скачайте репозиторий (`Code → Download ZIP` и распакуйте, либо через `git clone`).
2. Запустите двойным кликом **`install.bat`** — введите кодовое слово из **[t.me/I2slim](https://t.me/I2slim)**; скрипт сам создаст виртуальное окружение, установит зависимости и проверит Ollama.
3. Для запуска кликните **`start.bat`** — сервер поднимется на `http://127.0.0.1:8085` и автоматически откроет браузер.

> На Linux для генерации PDF через WeasyPrint при отсутствии системных библиотек выполните:
> `sudo apt install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libffi-dev`

---

## 🧠 Установка локальной Ollama (для ИИ)

WorkHunter изначально спроектирован так, чтобы **ИИ работал локально на вашем компьютере бесплатно и приватно**, без платных ключей OpenAI и VPN.

| Шаг | Windows / macOS | Linux |
| :--- | :--- | :--- |
| **1. Установить Ollama** | Скачать установщик с [ollama.com/download](https://ollama.com/download) | `curl -fsSL https://ollama.com/install.sh \| sh` |
| **2. Скачать модель** | `ollama pull qwen2.5:3b` *(8 ГБ ОЗУ)* или `ollama pull qwen2.5:7b` *(16+ ГБ ОЗУ / GPU)* | `ollama pull qwen2.5:3b` |
| **3. Проверить в WorkHunter** | Открыть **Настройки → 03 · Ollama / ИИ** и нажать **«🔄 Проверить»** | Статус в сайдбаре загорится зелёным `Ollama: qwen2.5:3b` |

- Без Ollama приложение **тоже работает**: быстрый локальный скоринг (`<5 мс`) и шаблоны сопроводительных писем по вашему резюме доступны сразу.
- Подробное руководство по выбору модели под объём ОЗУ/GPU и решению проблем: **[docs/OLLAMA_SETUP.md](docs/OLLAMA_SETUP.md)**.

---

## 🔎 Как искать вакансии (офис, гибрид и удалёнка)

После первого запуска и ввода кода доступа сделайте 3 простых шага (займёт 3 минуты):

1. **Заполните свой профиль (`Настройки → 00 · Ваш профиль`)**
   - Укажите ваши ФИО, контакты, загрузите фото (по желанию).
   - Отметьте нужные **форматы работы**: `Удалёнка`, `Гибрид`, `Офис` — ИИ-скоринг сразу подстроится под них (офисные и гибридные вакансии в вашем городе будут получать высокий балл, а не отсеиваться).
   - Укажите **целевые города** (например: `Москва, Санкт-Петербург`, `Казань`, `Екатеринбург`, `Алматы`, `Минск`) или оставьте поле пустым для поиска по всем городам.
2. **Отредактируйте или добавьте свои резюме (`Резюме`)**
   - Замените стартовые шаблоны на свой опыт или добавьте резюме под **любую профессию** (IT, дизайн, маркетинг, аналитика, продажи, управление, HR, инженерия).
3. **Ищите вакансии вручную или автоохотой:**
   - Во вкладке **«Вакансии»** выберите формат (`Удалёнка` / `Гибрид` / `Офис`), город, источники (для офиса и любых специальностей по РФ/СНГ лучше всего работают **`hh.ru API`**, **`Хабр Карьера`**, **`GetMatch`**, **`GeekJob`**, **`Яндекс / Ozon / Сбер`** и **`Telegram`**) и нажмите **«Найти»**.
   - На **«Главной»** выберите формат, город, грейд и нажмите **«Запустить поиск»** — агент автоматически соберёт и оценит вакансии по вашим пресетам и сложит лучшие в **«Отклики → Подготовлено»**.

📖 Полное пошаговое руководство по фильтрам, пресетам и добавлению своих источников: **[docs/SEARCH_GUIDE.md](docs/SEARCH_GUIDE.md)**.

---

## 🏗 Архитектура и приватность

```text
workhunter/
├── install.sh / install.bat     # Кроссплатформенные установщики с проверкой кода доступа
├── start.sh / start.bat         # Запуск сервера (+ start_daemon.sh / stop.sh для Linux/macOS)
├── launcher.py                  # Универсальный лаунчер + проверка кода и Ollama
├── backend/
│   ├── main.py                  # FastAPI API + Activation Gate middleware
│   ├── access_gate.py           # Локальная SHA-256 проверка кодового слова (@I2slim)
│   ├── db.py                    # Локальная SQLite (WAL) — вакансии, резюме, отклики, пресеты
│   ├── ai_engine.py             # Быстрый скоринг (<5 мс) + локальная Ollama / OpenAI API
│   ├── extra_sources.py         # hh.ru Public API, Хабр, GetMatch, GeekJob, LinkedIn, Global
│   ├── open_sources.py          # 200+ источников: 64+ TG-каналов, СНГ, Стартапы, GameDev, 110+ ATS
│   ├── hunt_worker.py           # Фоновый агент автопоиска по пресетам
│   ├── cv_builder.py            # Генератор 1-страничного ATS PDF-резюме (WeasyPrint)
│   ├── portfolio_builder.py     # Редактируемый дашборд и PDF-презентация портфолио
│   ├── hr_mailer.py             # Поиск корпоративных HR-почт + SMTP-отправка с PDF-CV
│   ├── telegram_client.py       # 3-режимная интеграция Telegram (Desktop / BotFather / MTProto)
│   └── form_autofiller.py       # Playwright автозаполнитель Google Forms и ATS-анкет
├── frontend/                    # Лёгкий Vanilla JS SPA + светлая и тёмная темы
└── docs/                        # Руководства по поиску, Ollama и скриншоты
```

- **100% локальное хранение:** ваша база (`data/workhunter.db`), загруженное фото (`data/avatar.*`), экспорты PDF (`cv_exports/`), логи (`logs/`) и файл активации (`data/.activation`) добавлены в `.gitignore` и никогда не покидают ваш ПК.
- **Никаких чужих личных данных:** репозиторий содержит только чистые стартовые шаблоны.

---

## ❓ Частые вопросы

<details>
<summary><strong>Где взять кодовое слово, если оно не подходит?</strong></summary>
Актуальный код доступа всегда закреплён в Telegram-канале <a href="https://t.me/I2slim">t.me/I2slim</a>. Проверьте отсутствие лишних пробелов при копировании.
</details>

<details>
<summary><strong>Нужна ли видеокарта (GPU) для Ollama?</strong></summary>
Нет, модель <code>qwen2.5:3b</code> уверенно работает на обычном процессоре (8 ГБ ОЗУ). На Mac с M1–M4 или ПК с NVIDIA/AMD GPU всё работает в разы быстрее.
</details>

<details>
<summary><strong>Подходит ли WorkHunter для поиска работы в офисе и не-IT профессий?</strong></summary>
Да! Встроенный официальный публичный API <code>hh.ru</code> поддерживает любые профессии и любые города России и СНГ (офис, гибрид и удалёнка). Просто выберите нужный формат и город в фильтрах, а в разделе «Резюме» создайте профиль под свою специальность.
</details>

---

<div align="center">
  <sub>Сделано для осознанного и быстрого поиска работы · Telegram-канал автора: <a href="https://t.me/I2slim">@I2slim</a> · Лицензия MIT</sub>
</div>
