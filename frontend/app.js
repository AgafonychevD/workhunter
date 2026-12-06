/* =========================================================
   WorkHunter SPA Client — Open-Sources DB + Local AI Agent
   ========================================================= */

const state = {
  tab: 'dashboard',
  dashSource: 'all',
  activated: false,
  huntGradeFilter: localStorage.getItem('wh_hunt_grade') || 'all',
  huntFormatFilter: localStorage.getItem('wh_hunt_format') || 'all',
  huntCityFilter: localStorage.getItem('wh_hunt_city') || '',
  huntMaxVacancies: Number(localStorage.getItem('wh_hunt_max') || 20) || 20,
  huntIncludeGlobal: localStorage.getItem('wh_hunt_global') !== 'false',
  huntUseLlm: localStorage.getItem('wh_hunt_llm') === 'true',
  portfolioData: null,
  portfolioMode: 'dashboard',
  portfolioSlideIdx: 0,
  stats: {},
  openSourcesStats: { active: 200, telegram_channels: 64, gamedev_sources: 32, cis_sources: 12, ru_companies: 3, ru_boards: 4, ats_boards: 110, own_vacancies_indexed: 0 },
  openSources: [],
  syncStatus: { is_running: false, events: [] },
  syncPollTimer: null,
  settings: {},
  resumes: [],
  presets: [],
  ollama: { available: false, models: [] },
  telegram: { connected: false, configured: false, active_mode: 'desktop', user: null },
  huntStatus: { is_running: false, events: [] },
  recentRuns: [],
  // Vacancies feed
  feedMode: 'live', // live | cached
  feedPage: 1,
  feedLastPage: 1,
  feedTotal: 0,
  vacancies: [],
  // Applications tracker
  apps: [],
  appStageFilter: 'active',
  appResumeFilter: 'all',
  appQuery: '',
  selectedAppId: null,
  // Resumes tab
  selectedResumeSlug: null,
  resumeEditMode: false,
  // Active drawer vacancy
  drawerVacancy: null,
  huntPollTimer: null,
  batchStatus: { is_running: false, events: [] },
  batchPollTimer: null,
  autofillStatus: { is_running: false, events: [] },
  autofillPollTimer: null,
};

const SOURCE_META = {
  hh_public: { label: 'hh.ru API', cls: 'badge-hh_public' },
  telegram_web: { label: 'Telegram', cls: 'badge-telegram' },
  telegram: { label: 'Telegram', cls: 'badge-telegram' },
  gamedev: { label: '🎮 GameDev', cls: 'badge-gamedev' },
  cis: { label: '🌍 СНГ', cls: 'badge-cis' },
  startups: { label: '🚀 Стартап', cls: 'badge-ats' },
  getmatch: { label: 'GetMatch', cls: 'badge-getmatch' },
  habr: { label: 'Хабр Карьера', cls: 'badge-habr' },
  geekjob: { label: 'GeekJob', cls: 'badge-geekjob' },
  ru_companies: { label: 'Компании РФ', cls: 'badge-ru' },
  ru: { label: 'Компании РФ', cls: 'badge-ru' },
  ats: { label: 'ATS Компания', cls: 'badge-ats' },
  linkedin: { label: 'LinkedIn', cls: 'badge-linkedin' },
  workingnomads: { label: 'WorkingNomads', cls: 'badge-workingnomads' },
  wwr: { label: 'WeWorkRemotely', cls: 'badge-wwr' },
  jobicy: { label: 'Jobicy', cls: 'badge-jobicy' },
  himalayas: { label: 'Himalayas', cls: 'badge-himalayas' },
  remotive: { label: 'Remotive', cls: 'badge-remotive' },
  remoteok: { label: 'RemoteOK', cls: 'badge-remoteok' },
  arbeitnow: { label: 'Arbeitnow', cls: 'badge-arbeitnow' },
  local_db: { label: 'База SQLite', cls: 'badge-local_db' },
  hh: { label: 'hh.ru', cls: 'badge-hh_public' },
};

const STAGE_LABELS = {
  prepared: '✨ Подготовлено',
  applied: '📨 Откликнулся',
  viewed: '👀 Просмотрено',
  interview: '🎯 Собес',
  test_task: '🧪 Тестовое',
  offer: '🏆 Оффер',
  rejected: 'Отказ',
  filtered_out: '🛡 Отсеяно ИИ',
};

const WORK_FMT_LABELS = {
  remote: 'Удалёнка',
  hybrid: 'Гибрид',
  office: 'Офис',
  onsite: 'Офис',
};

// ---------------- Helpers ----------------

function esc(str) {
  if (str == null) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function sanitizeDescriptionHtml(htmlStr, fallbackText) {
  if (!htmlStr) {
    return `<p>${esc(fallbackText || 'Описание отсутствует').replace(/\n/g, '<br>')}</p>`;
  }
  const tpl = document.createElement('template');
  tpl.innerHTML = htmlStr;
  const blocked = tpl.content.querySelectorAll('script, style, iframe, object, embed, form, input');
  blocked.forEach((el) => el.remove());
  tpl.content.querySelectorAll('*').forEach((el) => {
    [...el.attributes].forEach((attr) => {
      if (attr.name.startsWith('on') || (attr.name === 'href' && attr.value.trim().toLowerCase().startsWith('javascript:'))) {
        el.removeAttribute(attr.name);
      }
    });
    if (el.tagName === 'A') {
      el.setAttribute('target', '_blank');
      el.setAttribute('rel', 'noopener noreferrer');
    }
  });
  return tpl.innerHTML || `<p>${esc(fallbackText || '')}</p>`;
}

function timeAgo(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const diffMin = Math.floor((Date.now() - d.getTime()) / 60000);
  if (diffMin < 1) return 'только что';
  if (diffMin < 60) return `${diffMin} мин назад`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr} ч назад`;
  const diffDays = Math.floor(diffHr / 24);
  if (diffDays < 30) return `${diffDays} дн назад`;
  return d.toLocaleDateString('ru-RU');
}

async function api(url, opts = {}) {
  const cfg = {
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    ...opts,
  };
  const resp = await fetch(url, cfg);
  let data = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }
  if (!resp.ok) {
    throw new Error((data && (data.detail || data.error || data.message)) || `HTTP ${resp.status}`);
  }
  return data;
}

function toast(msg, type = 'ok') {
  const box = document.getElementById('toastContainer');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    setTimeout(() => el.remove(), 220);
  }, 3400);
}

function getResumeBySlug(slug) {
  return state.resumes.find((r) => r.slug === slug) || state.resumes[0] || null;
}

function scoreBadgeHtml(score, verdict) {
  if (score == null) return '<span class="score-pill score-mid">—</span>';
  const cls = verdict === 'reject' || score < 45 ? 'score-low' : score >= 65 ? 'score-high' : 'score-mid';
  const lbl = verdict === 'apply' ? 'Подходит' : verdict === 'reject' ? 'Отсеяно' : 'Проверить';
  return `<span class="score-pill ${cls}">${score}% · ${lbl}</span>`;
}

function sourceBadgeHtml(srcSecondary) {
  const key = (srcSecondary || 'local_db').toLowerCase();
  const m = SOURCE_META[key] || { label: srcSecondary || 'Открытая база', cls: 'badge-local_db' };
  return `<span class="badge ${m.cls}">${esc(m.label)}</span>`;
}

// ---------------- Theme & Navigation ----------------

function applyTheme(theme) {
  const t = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.setAttribute('data-theme', t);
  localStorage.setItem('wh_theme', t);
  const ico = document.getElementById('themeToggleIcon');
  const lbl = document.getElementById('themeToggleLabel');
  if (ico) ico.textContent = t === 'dark' ? '☀️' : '🌙';
  if (lbl) lbl.textContent = t === 'dark' ? 'Светлая тема' : 'Тёмная тема';
  document.querySelectorAll('.theme-card').forEach((c) => {
    c.classList.toggle('active', c.dataset.themeChoice === t);
  });
}

function switchTab(tab) {
  state.tab = tab;
  window.scrollTo({ top: 0, behavior: 'instant' });
  const mainArea = document.getElementById('mainArea');
  if (mainArea) mainArea.scrollTop = 0;
  document.querySelectorAll('.nav-item').forEach((b) => {
    b.classList.toggle('active', b.dataset.tab === tab);
  });
  document.querySelectorAll('.tab-view').forEach((s) => {
    s.classList.toggle('active', s.id === `tab-${tab}`);
  });
  if (tab === 'vacancies' && state.vacancies.length === 0) {
    searchVacancies(1);
  }
  if (tab === 'applications') {
    loadApplications();
  }
  if (tab === 'resumes') {
    renderResumesTab();
  }
  if (tab === 'portfolio') {
    loadPortfolio();
  }
  if (tab === 'settings') {
    renderSettingsTab();
  }
}

// ---------------- Activation Gate & Bootstrap ----------------

function getCandidateProfile() {
  return (state.settings && state.settings.candidate_profile) || {
    full_name: 'Кандидат',
    role_headline: 'Настройте свой профиль',
    city: '',
    phone: '',
    email: '',
    telegram: '',
    preferred_work_formats: ['remote', 'hybrid', 'office'],
  };
}

function showActivationOverlay(gateInfo) {
  const ov = document.getElementById('activationOverlay');
  if (!ov) return;
  const link = document.getElementById('activationChannelLink');
  if (link && gateInfo?.channel_url) {
    link.href = gateInfo.channel_url;
    link.textContent = `✈️ Получить кодовое слово в Telegram (${gateInfo.channel_handle || '@I2slim'}) ↗`;
  }
  ov.style.display = 'flex';
  setTimeout(() => document.getElementById('activationCodeInput')?.focus(), 80);
}

function hideActivationOverlay() {
  const ov = document.getElementById('activationOverlay');
  if (ov) ov.style.display = 'none';
}

async function bootstrap() {
  const savedTheme = localStorage.getItem('wh_theme');
  if (savedTheme) applyTheme(savedTheme);

  try {
    const gate = await api('/api/activation/status');
    state.activated = Boolean(gate.activated);
    if (!state.activated) {
      showActivationOverlay(gate);
      return;
    }
    hideActivationOverlay();
  } catch (e) {
    toast(`Ошибка проверки активации: ${e.message}`, 'err');
    return;
  }

  try {
    const data = await api('/api/bootstrap');
    state.stats = data.stats || {};
    state.openSourcesStats = data.open_sources_stats || state.openSourcesStats;
    state.syncStatus = data.sync_status || { is_running: false, events: [] };
    state.settings = data.settings || {};
    state.resumes = data.resumes || [];
    state.presets = data.presets || [];
    state.ollama = data.ollama || { available: false, models: [] };
    state.telegram = data.telegram || { connected: false, configured: false, active_mode: 'desktop', user: null };
    state.huntStatus = data.hunt_status || { is_running: false, events: [] };
    state.batchStatus = data.batch_status || { is_running: false, events: [] };
    state.recentRuns = data.recent_runs || [];

    if (!savedTheme && state.settings.theme) {
      applyTheme(state.settings.theme);
    }
    if (!state.selectedResumeSlug && state.resumes.length) {
      state.selectedResumeSlug = state.resumes[0].slug;
    }

    renderSidebarStatus();
    renderDashboard();
    renderFeedPresets();
    populateResumeFilterDropdown();

    if (state.huntStatus.is_running) {
      startHuntPolling();
    }
    if (state.batchStatus.is_running) {
      startBatchPolling();
    }
    if (state.syncStatus.is_running) {
      startSyncPolling();
    }
  } catch (e) {
    toast(`Ошибка загрузки: ${e.message}`, 'err');
  }
}

function renderSidebarStatus() {
  const cand = getCandidateProfile();
  const sName = document.getElementById('sidebarCandidateName');
  const sRole = document.getElementById('sidebarCandidateRole');
  if (sName) sName.textContent = cand.full_name || 'Ваш профиль';
  if (sRole) sRole.textContent = cand.role_headline || cand.city || 'Нажмите для настройки';
  const resTitle = document.getElementById('resumesPageTitle');
  if (resTitle) resTitle.textContent = `Резюме · ${cand.full_name || 'Кандидат'}`;
  const bentoRes = document.getElementById('bentoResumesVal');
  if (bentoRes) bentoRes.textContent = String(state.resumes.length);
  const portCount = (state.settings?.portfolio_data?.projects?.length) || (state.portfolioData?.projects?.length) || 3;
  const navPort = document.getElementById('navPortfolioBadge');
  if (navPort) navPort.textContent = String(portCount);
  const bentoPort = document.getElementById('bentoPortfolioVal');
  if (bentoPort) bentoPort.textContent = `${portCount} пр.`;

  const prep = state.stats.prepared || 0;
  const navAppsBadge = document.getElementById('navAppsBadge');
  if (prep > 0) {
    navAppsBadge.style.display = 'inline-block';
    navAppsBadge.textContent = String(prep);
  } else {
    navAppsBadge.style.display = 'none';
  }
  document.getElementById('navResumesBadge').textContent = String(state.resumes.length);
  const srcStats = state.openSourcesStats || {};
  const cachedCnt = srcStats.own_vacancies_indexed != null ? srcStats.own_vacancies_indexed : (state.stats.total_vacancies_cached || 0);
  document.getElementById('cachedCountBadge').textContent = String(cachedCnt);
  const navVacBadge = document.getElementById('navVacBadge');
  if (navVacBadge && srcStats.active) navVacBadge.textContent = String(srcStats.active);

  const chipS = document.getElementById('chipSources');
  if (chipS) {
    chipS.innerHTML = `<span class="dot green"></span><span class="chip-text">База: ${srcStats.active || 200} ист. · ${cachedCnt} вак.</span>`;
  }

  const chipT = document.getElementById('chipTelegram');
  if (chipT) {
    const tg = state.telegram || {};
    if (tg.mtproto_connected) {
      const u = (tg.user && (tg.user.username || tg.user.first_name)) || 'OK';
      chipT.innerHTML = `<span class="dot green"></span><span class="chip-text">TG MTProto: ${esc(u)}</span>`;
    } else if (tg.bot_connected) {
      chipT.innerHTML = `<span class="dot green"></span><span class="chip-text">TG Бот: @${esc(tg.bot_username || 'Bot')}</span>`;
    } else {
      chipT.innerHTML = `<span class="dot green"></span><span class="chip-text">TG: ${tg.channels_count || 47} кан. + Desktop</span>`;
    }
  }

  const chipO = document.getElementById('chipOllama');
  if (state.ollama && state.ollama.available) {
    const m = state.settings.ollama_model || (state.ollama.models[0] || 'Ollama');
    chipO.innerHTML = `<span class="dot green"></span><span class="chip-text">Ollama: ${esc(m)}</span>`;
  } else if (state.settings.ai_provider === 'openai' && state.settings.openai_api_key_set) {
    chipO.innerHTML = `<span class="dot green"></span><span class="chip-text">LLM: ${esc(state.settings.openai_model || 'API')}</span>`;
  } else {
    chipO.innerHTML = `<span class="dot amber"></span><span class="chip-text">ИИ: быстрый скоринг</span>`;
  }
}

// ---------------- Tab 1: Dashboard ----------------

function renderDashboard() {
  const st = state.stats || {};
  const hs = state.huntStatus || {};

  // Hero card
  const heroCard = document.getElementById('heroCard');
  heroCard.classList.toggle('hunting', Boolean(hs.is_running));

  const btnStart = document.getElementById('btnStartHunt');
  const btnStop = document.getElementById('btnStopHunt');
  const progressWrap = document.getElementById('heroProgressWrap');

  if (hs.is_running) {
    btnStart.style.display = 'none';
    btnStop.style.display = 'inline-flex';
    progressWrap.style.display = 'block';
    const pct = hs.total_steps > 0 ? Math.min(100, Math.round((hs.current_step / hs.total_steps) * 100)) : 10;
    document.getElementById('heroStatusText').textContent = `Идёт поиск · ${hs.preset_name || 'Своя база'}`;
    document.getElementById('heroBigNum').textContent = String(hs.checked || 0);
    document.getElementById('heroMetricTitle').textContent = `проверено · подходит: ${hs.matched || 0} · отсеяно: ${hs.filtered_out || 0}`;
    document.getElementById('heroMetricSub').textContent = hs.current_vacancy
      ? `Проверяю: ${hs.current_vacancy} (${hs.current_company || 'Открытая база'})`
      : 'Собираем свежие вакансии из собственной открытой базы (Telegram, GetMatch, Хабр, РФ, ATS)…';
    document.getElementById('heroProgressFill').style.width = `${pct}%`;
    document.getElementById('heroProgressMeta').textContent = hs.total_steps
      ? `Шаг ${hs.current_step} из ${hs.total_steps} (${pct}%)`
      : 'Опрос открытых источников…';
  } else {
    btnStart.style.display = 'inline-flex';
    btnStop.style.display = 'none';
    progressWrap.style.display = 'none';
    document.getElementById('heroStatusText').textContent = 'Агент готов к работе';
    document.getElementById('heroBigNum').textContent = String(st.prepared || 0);
    document.getElementById('heroMetricTitle').textContent = 'вакансий подготовлено к отклику';
    const ownCnt = (state.openSourcesStats && state.openSourcesStats.own_vacancies_indexed) || 0;
    const srcCnt = (state.openSourcesStats && state.openSourcesStats.active) || 136;
    document.getElementById('heroMetricSub').textContent = ownCnt > 0
      ? `В собственной базе ${ownCnt} открытых вакансий из ${srcCnt} источников (РФ, СНГ, GameDev, ATS, LinkedIn — 0 ₽, все компании и контакты HR открыты).`
      : `Подключено ${srcCnt} открытых источников (Telegram 47+, GameDev Remote, СНГ Dev.by/Djinni/KZ, Яндекс/Ozon/Сбер, 70+ ATS, LinkedIn). Нажмите «Запустить поиск» или «Обновить базу».`;
  }

  // Синхронизируем контролы количества вакансий и Global/ATS
  const qtyInput = document.getElementById('huntMaxVacancies');
  if (qtyInput && document.activeElement !== qtyInput) {
    qtyInput.value = String(state.huntMaxVacancies);
  }
  document.querySelectorAll('#huntQtyChips .hunt-qty-chip').forEach((btn) => {
    btn.classList.toggle('active', Number(btn.dataset.huntQty) === Number(state.huntMaxVacancies));
  });
  const globChk = document.getElementById('huntIncludeGlobal');
  if (globChk) globChk.checked = Boolean(state.huntIncludeGlobal);
  document.querySelectorAll('#huntModeSeg .hunt-mode-btn').forEach((btn) => {
    btn.classList.toggle('active', (btn.dataset.huntLlm === 'true') === Boolean(state.huntUseLlm));
  });
  document.querySelectorAll('#huntGradeChips .hunt-grade-chip').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.huntGrade === state.huntGradeFilter);
  });

  const srcLblMap = {
    all: 'Telegram (64+) · СНГ (7 площадок) · Стартапы (7) · GameDev · GetMatch · Хабр · РФ · ATS (110+)',
    local_db: '🗄 Локальная SQLite-база (мгновенно)',
    gamedev: '🎮 GameDev Remote (InGameJob, RemoteGameJobs, GameJobs.co + 20+ студий)',
    cis: '🌍 СНГ Remote (Dev.by, Djinni, Remocate, Vseti, Budu, Rabota.by, Jobs.ge)',
    startups: '🚀 Стартапы Remote (Startup.jobs, HN Who\'s Hiring, RealWorkFromAnywhere, RemoteFirstJobs, Web3, Jobspresso)',
    telegram_web: '✈️ Telegram-каналы напрямую (64+, t.me/s/ без API)',
    getmatch: '🎯 GetMatch (прямой JSON API · 690+ вакансий)',
    habr: '💙 Хабр Карьера (прямой RSS + детали)',
    geekjob: '🟣 GeekJob (прямой JSON API)',
    ru_companies: '🏢 Прямые API компаний РФ (Яндекс, Ozon, Сбер)',
    ats: '⚡ Прямые ATS-борды стартапов и компаний (110+: Ashby, Greenhouse, Lever, SR, Workable, Recruitee)',
    linkedin: '💼 LinkedIn Public Jobs (Remote + EMEA/Worldwide, нужен VPN/прокси)',
    workingnomads: '🌍 WorkingNomads (открытый JSON API)',
    wwr: '🚀 WeWorkRemotely (Product, Marketing, Management, Support RSS)',
    jobicy: '🌍 Jobicy (глобальная удалёнка)',
    himalayas: '🏔 Himalayas (глобальная удалёнка)',
    remotive: '🚀 Remotive (глобальная удалёнка)',
    remoteok: '🌐 RemoteOK (глобальная удалёнка)',
    arbeitnow: '🇪🇺 Arbeitnow (Европа и удалёнка)',
  };
  document.getElementById('heroSourceLabel').textContent = srcLblMap[state.dashSource] || 'Своя открытая база';

  // Funnel stats
  document.getElementById('statPreparedBig').textContent = String(st.prepared || 0);
  document.getElementById('statChecked24').textContent = String(st.checked_24h || 0);
  document.getElementById('statApplied').textContent = String(st.applied || 0);
  document.getElementById('statInterviews').textContent = String(st.interviews || 0);
  document.getElementById('statFiltered').textContent = String(st.filtered_out || 0);
  document.getElementById('statConversion').textContent = `${st.conversion_rate || 0}%`;

  // Own Open-Sources card
  const os = state.openSourcesStats || {};
  const bentoVal = document.getElementById('bentoSourcesVal');
  if (bentoVal) bentoVal.textContent = `${os.active || 136}+`;
  const dsTitle = document.getElementById('dashSourcesTitle');
  const dsDesc = document.getElementById('dashSourcesDesc');
  if (dsTitle) {
    dsTitle.textContent = `${os.active || 136} открытых источников · ${os.own_vacancies_indexed || 0} вакансий в базе`;
  }
  if (dsDesc) {
    dsDesc.textContent = `Telegram: ${os.telegram_channels || 47} кан. · GameDev: ${os.gamedev_sources || 32} ист. · СНГ: ${os.cis_sources || 12} ист. · ATS-студий/компаний: ${os.ats_boards || 70} · LinkedIn (VPN).` +
      (os.last_synced_at ? ` Обновлено: ${timeAgo(os.last_synced_at)}.` : ' Нажмите «Обновить базу» для первичной индексации.');
  }

  // Quick tracks from user resumes
  const quickEl = document.getElementById('dashQuickTracks');
  quickEl.innerHTML = state.resumes
    .map(
      (r) => `
      <button class="quick-track-btn" data-quick-query="${esc((r.search_queries && r.search_queries[0]) || r.short_label)}">
        <span><span class="track-dot" style="background:${esc(r.color)}"></span>${esc(r.short_label)}</span>
        <span class="muted-text">Искать →</span>
      </button>
    `
    )
    .join('');

  // Activity log
  const events = (hs.events && hs.events.length ? hs.events : (state.recentRuns[0] && state.recentRuns[0].events)) || [];
  const lastRun = state.recentRuns[0];
  document.getElementById('huntLastRunLabel').textContent = hs.is_running
    ? 'Выполняется прямо сейчас…'
    : lastRun
      ? `Последний запуск: ${timeAgo(lastRun.started_at)} · проверено ${lastRun.checked_count}`
      : 'Ещё не запускался';

  const actEl = document.getElementById('dashActivityList');
  if (!events.length) {
    actEl.innerHTML = `
      <div class="empty-inline">
        Нажмите <strong>«Запустить поиск»</strong> — агент автоматически пройдётся по вашим ${state.presets.filter((p) => p.is_active).length} пресетам по открытой базе из 200+ источников (hh.ru API, Telegram, РФ, СНГ, GameDev, ATS), извлечёт реальные контакты HR и соберёт готовые отклики с письмами.
      </div>`;
  } else {
    const iconMap = { match: '✓', reject: '✕', maybe: '•', info: '⚡', error: '!' };
    actEl.innerHTML = events
      .slice(0, 20)
      .map(
        (ev) => `
        <div class="activity-item">
          <div class="act-left">
            <div class="act-icon ${esc(ev.kind)}">${iconMap[ev.kind] || '•'}</div>
            <div style="min-width:0;">
              <div class="act-title">${esc(ev.title)}</div>
              <div class="act-detail">${esc(ev.detail)}</div>
            </div>
          </div>
          ${ev.score != null ? `<span class="badge badge-neutral">${ev.score}%</span>` : ''}
        </div>
      `
      )
      .join('');
  }
}

async function startHunt(sourceFilter = state.dashSource) {
  const qtyEl = document.getElementById('huntMaxVacancies');
  const globEl = document.getElementById('huntIncludeGlobal');
  const cityEl = document.getElementById('huntCityFilter');
  const maxVac = Math.max(1, Math.min(200, Number(qtyEl ? qtyEl.value : state.huntMaxVacancies) || 20));
  const includeGlobal = globEl ? globEl.checked : state.huntIncludeGlobal;
  const cityVal = cityEl ? cityEl.value.trim() : (state.huntCityFilter || '');
  state.huntMaxVacancies = maxVac;
  state.huntIncludeGlobal = includeGlobal;
  state.huntCityFilter = cityVal;
  localStorage.setItem('wh_hunt_max', String(maxVac));
  localStorage.setItem('wh_hunt_global', String(includeGlobal));
  localStorage.setItem('wh_hunt_city', cityVal);

  try {
    const res = await api('/api/hunt/start', {
      method: 'POST',
      body: JSON.stringify({
        source_filter: sourceFilter,
        grade_filter: state.huntGradeFilter || 'all',
        work_format_filter: state.huntFormatFilter || 'all',
        city_filter: cityVal,
        max_vacancies: maxVac,
        include_global: includeGlobal,
        use_llm: Boolean(state.huntUseLlm),
      }),
    });
    if (res.started) {
      state.huntStatus = res.status;
      renderDashboard();
      const modeLbl = state.huntUseLlm ? 'Ollama LLM' : 'быстрый скоринг';
      const gradeMap = { all: 'все грейды', junior_all: 'Стажёр/Junior', junior: 'только Junior', middle: 'Middle', senior: 'Senior/Lead' };
      const fmtMap = { all: 'все форматы', remote: 'удалёнка', hybrid: 'гибрид', office: 'офис' };
      const gLbl = gradeMap[state.huntGradeFilter] || state.huntGradeFilter;
      const fLbl = fmtMap[state.huntFormatFilter] || state.huntFormatFilter;
      toast(`ИИ-охота запущена (до ${maxVac} · ${fLbl}${cityVal ? ' · ' + cityVal : ''} · ${gLbl} · ${modeLbl})…`);
      startHuntPolling();
    } else {
      toast(res.message || 'Охота уже идёт', 'err');
    }
  } catch (e) {
    toast(`Ошибка запуска охоты: ${e.message}`, 'err');
  }
}

async function stopHunt() {
  try {
    await api('/api/hunt/stop', { method: 'POST' });
    toast('Останавливаем ИИ-охоту…');
  } catch (e) {
    toast(e.message, 'err');
  }
}

function startHuntPolling() {
  if (state.huntPollTimer) clearInterval(state.huntPollTimer);
  state.huntPollTimer = setInterval(async () => {
    try {
      const data = await api('/api/hunt/status');
      const wasRunning = state.huntStatus.is_running;
      state.huntStatus = data.status || {};
      state.stats = data.stats || state.stats;
      state.recentRuns = data.recent_runs || state.recentRuns;
      renderSidebarStatus();
      renderDashboard();
      if (wasRunning && !state.huntStatus.is_running) {
        clearInterval(state.huntPollTimer);
        state.huntPollTimer = null;
        toast(`ИИ-охота завершена! Подготовлено: ${state.huntStatus.prepared || 0}, отсеяно: ${state.huntStatus.filtered_out || 0}`);
        if (state.tab === 'applications') loadApplications();
      }
    } catch {
      // Ignore transient poll errors
    }
  }, 1500);
}

// ---------------- Tab 2: Vacancies Feed ----------------

function renderFeedPresets() {
  const el = document.getElementById('feedPresetChips');
  el.innerHTML = state.presets
    .map(
      (p) => `<button type="button" class="preset-chip" data-preset-id="${p.id}">${esc(p.name)}</button>`
    )
    .join('');
}

function getCheckedValues(containerId) {
  return [...document.querySelectorAll(`#${containerId} input[type="checkbox"]:checked`)].map((i) => i.value);
}

function setCheckedValues(containerId, vals) {
  const set = new Set(vals || []);
  document.querySelectorAll(`#${containerId} input[type="checkbox"]`).forEach((i) => {
    i.checked = set.has(i.value);
  });
}

async function searchVacancies(page = 1) {
  const reqId = (state.feedReqId = (state.feedReqId || 0) + 1);
  state.feedMode = 'live';
  state.feedPage = page;
  const listEl = document.getElementById('vacanciesList');
  listEl.innerHTML = `<div class="card empty-state"><div class="empty-icon">⏳</div><div class="empty-title">Ищем свежие вакансии по открытой базе…</div><div class="empty-sub">Опрашиваем hh.ru API, Telegram-каналы, GetMatch, Хабр, GeekJob, Яндекс/Ozon/Сбер, ATS-борды и рассчитываем AI Match по вашим резюме</div></div>`;

  const params = new URLSearchParams();
  const q = document.getElementById('filterSearch').value.trim();
  if (q) params.set('search', q);
  const sources = getCheckedValues('filterSources');
  params.set('sources', sources.length ? sources.join(',') : 'all');
  const wf = getCheckedValues('filterWorkFormat');
  if (wf.length) params.set('work_format', wf.join(','));
  const city = (document.getElementById('filterCity')?.value || '').trim();
  if (city) params.set('city', city);
  const gr = getCheckedValues('filterGrade');
  if (gr.length) params.set('grade', gr.join(','));
  const loc = document.getElementById('filterLocation').value;
  if (loc) params.set('my_location', loc);
  if (document.getElementById('filterWorldwide').checked) params.set('worldwide_remote', 'true');
  params.set('period', document.getElementById('filterPeriod').value);
  params.set('sort_by', document.getElementById('filterSort').value);
  const sal = document.getElementById('filterSalaryFrom').value.trim();
  if (sal) params.set('salary_from', sal);
  if (document.getElementById('filterHideRejected').checked) params.set('hide_rejected', 'true');
  if (document.getElementById('filterDirectOnly').checked) params.set('only_direct_contact', 'true');
  params.set('page', String(page));
  params.set('per_page', '15');

  try {
    const res = await api(`/api/vacancies/search?${params.toString()}`);
    if (reqId !== state.feedReqId) return;
    state.vacancies = res.items || [];
    state.feedTotal = res.total || 0;
    state.feedPage = res.page || 1;
    state.feedLastPage = res.last_page || 1;
    const warnBox = document.getElementById('feedWarningsBox');
    if (res.warnings && res.warnings.length) {
      warnBox.style.display = 'block';
      warnBox.innerHTML = 'ℹ️ ' + res.warnings.map((w) => esc(w)).join('<br>');
    } else {
      warnBox.style.display = 'none';
    }
    renderVacanciesFeed();
    // Refresh cached counter silently
    api('/api/stats').then((s) => {
      state.stats = s.stats || state.stats;
      renderSidebarStatus();
    }).catch(() => {});
  } catch (e) {
    if (reqId !== state.feedReqId) return;
    listEl.innerHTML = `<div class="card empty-state"><div class="empty-icon">⚠️</div><div class="empty-title">Не удалось загрузить вакансии</div><div class="empty-sub">${esc(e.message)}</div></div>`;
  }
}

async function loadCachedVacancies() {
  const reqId = (state.feedReqId = (state.feedReqId || 0) + 1);
  state.feedMode = 'cached';
  const warnBox = document.getElementById('feedWarningsBox');
  if (warnBox) warnBox.style.display = 'none';
  const listEl = document.getElementById('vacanciesList');
  listEl.innerHTML = `<div class="card empty-state">Загружаем сохранённые вакансии…</div>`;
  try {
    const res = await api('/api/vacancies/cached?limit=80');
    if (reqId !== state.feedReqId) return;
    state.vacancies = res.items || [];
    state.feedTotal = res.total || 0;
    state.feedPage = 1;
    state.feedLastPage = 1;
    renderVacanciesFeed();
  } catch (e) {
    toast(e.message, 'err');
  }
}

function renderVacanciesFeed() {
  const countEl = document.getElementById('feedResultCount');
  countEl.innerHTML = state.feedMode === 'cached'
    ? `Показана локальная база SQLite: <strong>${state.vacancies.length}</strong> вакансий, отсортировано по AI Match`
    : `Найдено в открытой базе: <strong>${state.feedTotal.toLocaleString('ru-RU')}</strong> вакансий · страница ${state.feedPage} из ${state.feedLastPage}`;

  const pagEl = document.getElementById('feedPagination');
  if (state.feedMode === 'live' && state.feedLastPage > 1) {
    pagEl.innerHTML = `
      <button class="btn btn-outline btn-xs" id="btnPrevPage" ${state.feedPage <= 1 ? 'disabled' : ''}>← Назад</button>
      <span class="muted-text">${state.feedPage} / ${state.feedLastPage}</span>
      <button class="btn btn-outline btn-xs" id="btnNextPage" ${state.feedPage >= state.feedLastPage ? 'disabled' : ''}>Далее →</button>
    `;
    document.getElementById('btnPrevPage')?.addEventListener('click', () => searchVacancies(state.feedPage - 1));
    document.getElementById('btnNextPage')?.addEventListener('click', () => searchVacancies(state.feedPage + 1));
  } else {
    pagEl.innerHTML = '';
  }

  const listEl = document.getElementById('vacanciesList');
  if (!state.vacancies.length) {
    listEl.innerHTML = `
      <div class="card empty-state">
        <div class="empty-icon">🔍</div>
        <div class="empty-title">По этим фильтрам вакансий не нашлось</div>
        <div class="empty-sub">Попробуйте расширить запрос, отключить жёсткий фильтр грейда или включить «Глобальная удалёнка».</div>
      </div>`;
    return;
  }

  listEl.innerHTML = state.vacancies.map(renderVacancyCardHtml).join('');
}

function renderVacancyCardHtml(v) {
  const bestResume = getResumeBySlug(v.ai_best_resume_slug);
  const fmtStr = (v.work_format || []).map((f) => WORK_FMT_LABELS[f] || f).join(' / ');
  const gradesStr = (v.grades || []).join(', ');
  const matchedSet = new Set((v.ai_matched_skills || []).map((s) => s.toLowerCase()));
  const tagsHtml = (v.tags || [])
    .slice(0, 7)
    .map((t) => `<span class="skill-tag ${matchedSet.has(t.toLowerCase()) ? 'matched' : ''}">${esc(t)}</span>`)
    .join('');

  const appBadge = v.application
    ? `<span class="badge badge-neutral">${esc(STAGE_LABELS[v.application.stage] || v.application.stage)}</span>`
    : '';

  const hiCls = v.ai_verdict === 'reject' ? 'verdict-reject' : ((v.ai_score || 0) >= 70 ? 'verdict-high' : '');

  const directUrl = v.apply_url || v.hirify_url || '#';
  const rc = v.revealed_contacts || {};
  const rcTg = (rc.telegrams && rc.telegrams[0]) || '';
  const rcEm = (rc.emails && rc.emails[0]) || '';
  const contactPills = [
    rcTg ? `<span class="tg-found-pill">✈ ${esc(rcTg)}</span>` : '',
    rcEm ? `<span class="email-found-pill">✉ ${esc(rcEm)}</span>` : '',
  ].filter(Boolean).join('');

  return `
    <article class="vacancy-card ${hiCls}" data-vid="${v.id}">
      <div class="vac-top">
        <div class="vac-badges">
          ${sourceBadgeHtml(v.source_secondary)}
          ${v.salary_display ? `<span class="badge badge-salary">${esc(v.salary_display)}</span>` : ''}
          ${fmtStr ? `<span class="badge badge-neutral">${esc(fmtStr)}</span>` : ''}
          ${gradesStr ? `<span class="badge badge-neutral">${esc(gradesStr)}</span>` : ''}
          ${v.english_level ? `<span class="badge badge-neutral">EN: ${esc(v.english_level.toUpperCase())}</span>` : ''}
          ${bestResume ? `<span class="badge badge-resume" style="background:${esc(bestResume.color)}">Резюме: ${esc(bestResume.short_label)}</span>` : ''}
          ${appBadge}
        </div>
        ${scoreBadgeHtml(v.ai_score, v.ai_verdict)}
      </div>

      <h3 class="vac-title" data-action="open-vacancy" data-vid="${v.id}">${esc(v.title)}</h3>
      <div class="vac-company-row">
        <strong>${esc(v.company_title || 'Компания не указана')}</strong>
        ${v.regions && v.regions.length ? `<span>· ${esc(v.regions.slice(0, 3).join(', '))}</span>` : ''}
        ${v.published_at ? `<span class="muted-text">· ${esc(timeAgo(v.published_at))}</span>` : ''}
      </div>

      ${contactPills ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin:6px 0;">${contactPills}</div>` : ''}
      ${v.tldr ? `<p class="vac-tldr">${esc(v.tldr)}</p>` : ''}
      ${tagsHtml ? `<div class="vac-tags">${tagsHtml}</div>` : ''}

      <div class="vac-ai-strip ${v.ai_verdict === 'reject' ? 'reject-strip' : ''}">
        ${v.ai_verdict === 'reject' ? '🛡 ' : '✨ '}${esc(v.ai_summary || '')}
      </div>

      <div class="vac-actions">
        <div class="vac-actions-left">
          <button class="btn btn-coral btn-sm" data-action="open-vacancy" data-vid="${v.id}">Подробнее и письмо</button>
          <button class="btn btn-outline btn-sm" data-action="quick-save" data-vid="${v.id}">
            ${v.application ? '✓ В трекере' : '+ В отклики'}
          </button>
        </div>
        <div class="vac-actions-right">
          <a class="btn btn-outline btn-xs" href="/api/vacancies/${v.id}/tailored-cv.pdf" download title="Скачать PDF-CV, адаптированное под эту вакансию">🎯 CV PDF</a>
          <a class="btn btn-outline btn-xs" href="${esc(directUrl)}" target="_blank" rel="noopener">Открыть ↗</a>
          <button class="btn btn-outline btn-xs" data-action="hide-vacancy" data-vid="${v.id}" title="Скрыть вакансию">Скрыть</button>
        </div>
      </div>
    </article>
  `;
}

// ---------------- Vacancy Detail Drawer ----------------

async function openVacancyDrawer(vacancyId) {
  const backdrop = document.getElementById('vacancyDrawerBackdrop');
  const body = document.getElementById('drawerBody');
  backdrop.style.display = 'flex';
  document.getElementById('drawerTitle').textContent = 'Загрузка вакансии…';
  document.getElementById('drawerCompany').textContent = '';
  document.getElementById('drawerBadges').innerHTML = '';
  body.innerHTML = `<div class="empty-state">Загружаем полное описание вакансии…</div>`;

  try {
    const v = await api(`/api/vacancies/${vacancyId}`);
    state.drawerVacancy = v;
    renderVacancyDrawer(v);
  } catch (e) {
    body.innerHTML = `<div class="empty-state">Ошибка: ${esc(e.message)}</div>`;
  }
}

function closeVacancyDrawer() {
  document.getElementById('vacancyDrawerBackdrop').style.display = 'none';
  state.drawerVacancy = null;
}

function renderVacancyDrawer(v) {
  const bestResume = getResumeBySlug(v.ai_best_resume_slug);
  const fmtStr = (v.work_format || []).map((f) => WORK_FMT_LABELS[f] || f).join(' / ');

  document.getElementById('drawerBadges').innerHTML = `
    ${sourceBadgeHtml(v.source_secondary)}
    ${scoreBadgeHtml(v.ai_score, v.ai_verdict)}
    ${v.salary_display ? `<span class="badge badge-salary">${esc(v.salary_display)}</span>` : ''}
    ${fmtStr ? `<span class="badge badge-neutral">${esc(fmtStr)}</span>` : ''}
  `;
  document.getElementById('drawerTitle').textContent = v.title;
  document.getElementById('drawerCompany').textContent = [
    v.company_title,
    (v.regions || []).slice(0, 3).join(', '),
    v.published_at ? timeAgo(v.published_at) : '',
  ].filter(Boolean).join(' · ');

  const resumeOptions = state.resumes
    .map(
      (r) => `<option value="${esc(r.slug)}" ${bestResume && r.slug === bestResume.slug ? 'selected' : ''}>${esc(r.short_label)} — ${esc(r.title)}</option>`
    )
    .join('');

  const existingLetter = (v.application && v.application.cover_letter) || '';
  const contactsBlock = v.revealed_contacts
    ? `<div class="status-box ok mt-12"><strong>Раскрытые контакты:</strong><pre style="margin:6px 0 0;white-space:pre-wrap;font-size:12px;">${esc(JSON.stringify(v.revealed_contacts, null, 2))}</pre></div>`
    : '';

  const prosHtml = (v.ai_pros || []).map((p) => `<li>${esc(p)}</li>`).join('') || '<li>Нет явных совпадений</li>';
  const consHtml = (v.ai_cons || []).map((c) => `<li>${esc(c)}</li>`).join('') || '<li>Явных стоп-факторов не найдено</li>';

  document.getElementById('drawerBody').innerHTML = `
    <!-- AI Breakdown -->
    <div class="drawer-section">
      <div class="card-head-row">
        <div>
          <div class="micro-label">ИИ-ОЦЕНКА ПОД ВАШ ПРОФИЛЬ (${v.ai_evaluated_by === 'llm' ? 'LLM ГЛУБОКИЙ РАЗБОР' : 'БЫСТРЫЙ СКОРИНГ'})</div>
          <div style="font-weight:700;font-size:14px;">${esc(v.ai_summary || '')}</div>
        </div>
        <button class="btn btn-outline btn-sm" id="btnDeepEval">🧠 Глубокий разбор (LLM)</button>
      </div>
      <div class="pros-cons-grid">
        <div>
          <strong style="font-size:12px;color:var(--green);">✓ Сильные совпадения</strong>
          <ul class="pc-list">${prosHtml}</ul>
        </div>
        <div>
          <strong style="font-size:12px;color:var(--accent);">! Риски и ограничения</strong>
          <ul class="pc-list">${consHtml}</ul>
        </div>
      </div>
    </div>

    <!-- Cover Letter & Apply Actions -->
    <div class="drawer-section">
      <div class="micro-label">СОПРОВОДИТЕЛЬНОЕ ПИСЬМО И ОТКЛИК</div>
      <div class="form-grid-2">
        <div class="form-row">
          <label class="field-label">Резюме для отклика</label>
          <select id="drawerResumeSelect" class="input-select">${resumeOptions}</select>
        </div>
        <div class="form-row">
          <label class="field-label">Тон письма</label>
          <select id="drawerToneSelect" class="input-select">
            <option value="balanced" ${state.settings.default_tone === 'balanced' ? 'selected' : ''}>Уверенный деловой</option>
            <option value="startup" ${state.settings.default_tone === 'startup' ? 'selected' : ''}>Энергичный / Стартап</option>
            <option value="telegram_short" ${state.settings.default_tone === 'telegram_short' ? 'selected' : ''}>Короткий для Telegram / HR</option>
          </select>
        </div>
      </div>

      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <button class="btn btn-soft btn-sm" id="btnGenInstantLetter">⚡ Собрать письмо (мгновенно)</button>
        <button class="btn btn-outline btn-sm" id="btnGenLlmLetter">🤖 Написать через LLM (Ollama/API)</button>
        <button class="btn btn-outline btn-sm" id="btnCopyDrawerLetter">📋 Копировать</button>
      </div>

      <textarea id="drawerLetterArea" class="input-textarea" rows="8" placeholder="Нажмите «Собрать письмо» — мы подготовим персональное сопроводительное строго по вашему резюме…">${esc(existingLetter)}</textarea>

      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:12px;">
        <button class="btn btn-coral btn-sm" id="btnSaveAppPrepared">💾 В «Подготовлено»</button>
        <button class="btn btn-dark btn-sm" id="btnMarkAppSent">✓ Пометить «Откликнулся»</button>
        <a class="btn btn-soft btn-sm" id="btnDrawerTailoredPdf" href="/api/vacancies/${v.id}/tailored-cv.pdf?resume_slug=${esc(bestResume ? bestResume.slug : '')}" download>🎯 Скачать CV под вакансию (PDF)</a>
        <a class="btn btn-outline btn-sm" id="btnDrawerTailoredHtml" href="/api/vacancies/${v.id}/tailored-cv.html?resume_slug=${esc(bestResume ? bestResume.slug : '')}" target="_blank" rel="noopener">👁 Превью CV</a>
        <a class="btn btn-outline btn-sm" href="${esc(v.apply_url || v.hirify_url || '#')}" target="_blank" rel="noopener">Открыть вакансию ↗</a>
      </div>
      ${contactsBlock}

      <!-- Direct Corporate HR Email Sender -->
      <div class="hr-email-box" id="drawerHrEmailBox"></div>
    </div>

    <!-- Full Vacancy Description -->
    <div class="drawer-section">
      <div class="micro-label">ОПИСАНИЕ ВАКАНСИИ</div>
      <div class="desc-prose">${sanitizeDescriptionHtml(v.description_html, v.description_text || v.tldr)}</div>
    </div>
  `;

  // Wire drawer actions
  document.getElementById('btnDeepEval').addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    btn.textContent = '⏳ LLM анализирует…';
    try {
      const updated = await api(`/api/vacancies/${v.id}/evaluate`, {
        method: 'POST',
        body: JSON.stringify({ use_llm: true }),
      });
      updated.application = v.application;
      state.drawerVacancy = updated;
      renderVacancyDrawer(updated);
      toast(updated.llm_note || 'Глубокий ИИ-разбор обновлён!');
    } catch (e) {
      toast(`Ошибка: ${e.message}`, 'err');
      btn.disabled = false;
      btn.textContent = '🧠 Глубокий разбор (LLM)';
    }
  });

  const runCoverLetter = async (useLlm) => {
    const btn = document.getElementById(useLlm ? 'btnGenLlmLetter' : 'btnGenInstantLetter');
    const prevTxt = btn.textContent;
    btn.disabled = true;
    btn.textContent = useLlm ? '⏳ LLM пишет письмо…' : '⏳ Генерация…';
    try {
      const res = await api(`/api/vacancies/${v.id}/cover-letter`, {
        method: 'POST',
        body: JSON.stringify({
          resume_slug: document.getElementById('drawerResumeSelect').value,
          tone: document.getElementById('drawerToneSelect').value,
          use_llm: useLlm,
        }),
      });
      document.getElementById('drawerLetterArea').value = res.cover_letter || '';
      toast(res.llm_note || (res.generated_by === 'llm' ? 'Письмо сгенерировано через LLM!' : 'Письмо собрано по резюме!'));
    } catch (e) {
      toast(`Ошибка генерации: ${e.message}`, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = prevTxt;
    }
  };

  document.getElementById('btnGenInstantLetter').addEventListener('click', () => runCoverLetter(false));
  document.getElementById('btnGenLlmLetter').addEventListener('click', () => runCoverLetter(true));

  document.getElementById('btnCopyDrawerLetter').addEventListener('click', () => {
    const txt = document.getElementById('drawerLetterArea').value;
    if (!txt.trim()) return toast('Сначала сгенерируйте письмо', 'err');
    navigator.clipboard.writeText(txt);
    toast('Сопроводительное письмо скопировано!');
  });

  const saveApp = async (stage) => {
    const letter = document.getElementById('drawerLetterArea').value;
    const resumeSlug = document.getElementById('drawerResumeSelect').value;
    try {
      const res = await api('/api/applications', {
        method: 'POST',
        body: JSON.stringify({
          vacancy_id: v.id,
          resume_slug: resumeSlug,
          stage,
          cover_letter: letter,
        }),
      });
      toast(`Сохранено в «${STAGE_LABELS[stage] || stage}»`);
      v.application = res.application;
      const stData = await api('/api/stats');
      state.stats = stData.stats || state.stats;
      renderSidebarStatus();
      renderDashboard();
    } catch (e) {
      toast(`Ошибка сохранения: ${e.message}`, 'err');
    }
  };

  document.getElementById('btnSaveAppPrepared').addEventListener('click', () => saveApp('prepared'));
  document.getElementById('btnMarkAppSent').addEventListener('click', () => saveApp('applied'));

  document.getElementById('drawerResumeSelect').addEventListener('change', (e) => {
    const slug = encodeURIComponent(e.target.value);
    document.getElementById('btnDrawerTailoredPdf').href = `/api/vacancies/${v.id}/tailored-cv.pdf?resume_slug=${slug}`;
    document.getElementById('btnDrawerTailoredHtml').href = `/api/vacancies/${v.id}/tailored-cv.html?resume_slug=${slug}`;
  });

  const appCi = (v.application && v.application.contact_info) || {};
  const revC = v.revealed_contacts || {};
  const mergedInitCi = {
    ...appCi,
    telegram: appCi.telegram || (revC.telegrams && revC.telegrams[0]) || '',
    telegrams: (appCi.telegrams && appCi.telegrams.length ? appCi.telegrams : revC.telegrams) || [],
    email: appCi.email || (revC.emails && revC.emails[0]) || '',
  };

  mountHrEmailPanel(document.getElementById('drawerHrEmailBox'), {
    vacancyId: v.id,
    vacancyTitle: v.title,
    companyTitle: v.company_title,
    applyUrl: v.apply_url || v.hirify_url || '',
    getResumeSlug: () => document.getElementById('drawerResumeSelect').value,
    getLetterText: () => document.getElementById('drawerLetterArea').value,
    initialEmail: mergedInitCi.email || '',
    initialContactInfo: mergedInitCi,
    onMarkApplied: async () => saveApp('applied'),
    onSent: async () => {
      const stData = await api('/api/stats');
      state.stats = stData.stats || state.stats;
      renderSidebarStatus();
      renderDashboard();
    },
  });
}

// ---------------- Reusable Direct HR Email Panel ----------------

function mountHrEmailPanel(container, cfg) {
  if (!container) return;
  const uid = `hr_${cfg.vacancyId}_${Math.floor(Math.random() * 10000)}`;
  const resumeObj = getResumeBySlug(cfg.getResumeSlug());
  const candName = getCandidateProfile().full_name || '';
  const defaultSubj = `${candName ? candName + ' — отклик' : 'Отклик'} на вакансию «${cfg.vacancyTitle || 'Вакансия'}» (${resumeObj ? resumeObj.short_label : 'CV'})`;

  container.innerHTML = `
    <div class="card-head-row" style="align-items:center;margin-bottom:8px;">
      <div>
        <div class="micro-label" style="margin:0;">✉ НАПИСАТЬ НАПРЯМУЮ НА ПОЧТУ HR</div>
        <div class="muted-text">Ищем в Google («компания + почта корпоративная hr») и на сайте компании, отправляем письмо + PDF-CV</div>
      </div>
      <button type="button" class="btn btn-soft btn-xs" id="${uid}_findBtn">🔍 Найти почту HR</button>
    </div>

    <div class="input-with-btn" style="margin-bottom:8px;">
      <input type="text" class="input-field" id="${uid}_domain" placeholder="Сайт компании (опционально, напр. aviasales.ru)…" />
      <button type="button" class="btn btn-outline btn-xs" id="${uid}_findDomBtn">По домену</button>
    </div>

    <div id="${uid}_foundBox"></div>

    <div class="form-grid-2">
      <div class="form-row" style="margin-bottom:8px;">
        <label class="field-label">Кому (Email HR)</label>
        <input type="email" class="input-field" id="${uid}_to" value="${esc(cfg.initialEmail || '')}" placeholder="hr@company.ru" />
      </div>
      <div class="form-row" style="margin-bottom:8px;">
        <label class="field-label">Тема письма</label>
        <input type="text" class="input-field" id="${uid}_subj" value="${esc(defaultSubj)}" />
      </div>
    </div>

    <label class="inline-check" style="margin-bottom:6px;">
      <input type="checkbox" id="${uid}_attachTailored" checked />
      <span>Прикрепить адаптированный 1-страничный PDF-CV с фотографией под эту вакансию</span>
    </label>
    <div class="muted-text" style="font-size:11.5px;margin-bottom:6px;">
      ${state.settings && state.settings.portfolio_doc_url
        ? `🔗 Портфолио отправляется ссылкой на открытый документ: <a href="${esc(state.settings.portfolio_doc_url)}" target="_blank" rel="noopener">${esc(state.settings.portfolio_doc_url.replace(/^https?:\/\//, '').slice(0, 46))} ↗</a>`
        : `🔗 Совет: укажите ссылку на открытый документ портфолио во вкладке <strong>«Портфолио»</strong> — она автоматически добавится в 1-стр. резюме и письма.`}
    </div>
    <label class="inline-check" style="margin-bottom:10px;">
      <input type="checkbox" id="${uid}_attachPortfolio" />
      <span>📎 Также прикрепить 2-й файл Портфолио PDF (опционально)</span>
    </label>

    <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
      <button type="button" class="btn btn-coral btn-sm" id="${uid}_sendBtn">✉ Отправить сопроводительное + CV</button>
      <button type="button" class="btn btn-outline btn-sm" id="${uid}_gmailBtn">Открыть в Gmail ↗</button>
    </div>

    <div class="tg-send-divider">
      <div class="micro-label" style="margin-bottom:6px;">✈ ОТПРАВИТЬ В TELEGRAM РЕКРУТЕРУ (+ PDF-CV И ПОРТФОЛИО)</div>
      <div id="${uid}_tgChips"></div>
      <div class="input-with-btn" style="margin-bottom:8px;">
        <input type="text" class="input-field" id="${uid}_tgTo" value="${esc((cfg.initialContactInfo && cfg.initialContactInfo.telegram) || '')}" placeholder="@hr_username или t.me/hr_username" />
        <button type="button" class="btn ${state.telegram && state.telegram.bot_connected ? 'btn-tg' : 'btn-soft'} btn-sm" id="${uid}_tgBotBtn" title="Присылает единый чистый пакет (CV PDF + Портфолио PDF + письмо) в ваш Telegram-бот — перешлите HR с «Скрыть имя отправителя» и нажмите «✅ Откликнулся» прямо в боте">🤖 Пакет в бот → HR</button>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
        <button type="button" class="btn btn-outline btn-xs" id="${uid}_tgDesktopBtn" title="Сохраняет адаптированный PDF-CV в cv_exports/tg_ready/ и открывает чат в Telegram Desktop с готовым текстом">✈ Telegram Desktop</button>
        <button type="button" class="btn btn-outline btn-xs" id="${uid}_tgOpenBtn">Веб-чат t.me ↗</button>
        ${state.telegram && state.telegram.mtproto_connected ? `<button type="button" class="btn btn-tg btn-xs" id="${uid}_tgSendBtn">⚡ Авто-ЛС (MTProto)</button>` : ''}
      </div>
      <div id="${uid}_tgHintBox" class="muted-text" style="margin-top:6px;font-size:11.5px;"></div>
    </div>

    <div class="tg-send-divider">
      <div class="micro-label" style="margin-bottom:6px;">📝 АВТОЗАПОЛНЕНИЕ ФОРМЫ В БРАУЗЕРЕ (GOOGLE FORMS · PLAYRIX · ATS)</div>
      <div class="input-with-btn" style="margin-bottom:6px;">
        <input type="url" class="input-field" id="${uid}_afUrl" value="${esc(cfg.applyUrl || '')}" placeholder="https://docs.google.com/forms/... или ссылка на вакансию Playrix/ATS" />
        <button type="button" class="btn btn-coral btn-sm" id="${uid}_afBtn" title="Откроет видимый Chromium, заполнит поля профиля + загрузит PDF-CV + ответит на вопросы анкеты и остановится перед «Отправить»">📝 Заполнить форму</button>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;justify-content:space-between;">
        <label class="inline-check" style="font-size:12px;">
          <input type="checkbox" id="${uid}_afUseLlm" checked />
          <span>🤖 ИИ-ответы на открытые вопросы (Ollama/OpenAI)</span>
        </label>
        <button type="button" class="btn btn-outline btn-xs" id="${uid}_afProfileBtn" title="Открыть профиль браузера, чтобы 1 раз войти в Google-аккаунт">🔐 Вход в Google (1 раз)</button>
      </div>
      <div id="${uid}_afStatus" style="margin-top:6px;"></div>
    </div>
  `;

  const initCi = cfg.initialContactInfo || {};
  if (initCi.domain) {
    document.getElementById(`${uid}_domain`).value = initCi.domain;
  }

  const renderPortalCallout = (portalUrl, portalName, portalNote) => {
    if (!portalUrl && !portalNote) return '';
    const linkBtn = portalUrl
      ? `<a class="btn btn-soft btn-xs" href="${esc(portalUrl)}" target="_blank" rel="noopener">🏢 Открыть сервис найма (${esc(portalName || 'Карьера')}) ↗</a>`
      : '';
    return `
      <div class="portal-callout">
        <div>${esc(portalNote || `Официальный сервис найма компании: ${portalName || portalUrl}`)}</div>
        ${linkBtn ? `<div class="portal-callout-actions">${linkBtn}</div>` : ''}
      </div>`;
  };

  if ((initCi.emails && initCi.emails.length) || initCi.career_portal_url || initCi.portal_note) {
    const foundBox = document.getElementById(`${uid}_foundBox`);
    const portalHtml = renderPortalCallout(initCi.career_portal_url, initCi.career_portal_name, initCi.portal_note);
    let emailsHtml = '';
    if (initCi.emails && initCi.emails.length) {
      const chips = initCi.emails
        .map(
          (em) => `<button type="button" class="email-chip ${em.kind === 'hr' ? 'hr-kind' : ''}" data-pick-email="${esc(em.email)}" title="${esc(em.source_label || '')}">
            <span>${em.kind === 'hr' ? '🎯 HR' : '✉'}</span> ${esc(em.email)}
          </button>`
        )
        .join('');
      emailsHtml = `<div style="margin-bottom:8px;"><div class="muted-text">Найденные адреса (${esc(initCi.domain || 'сайт')}):</div><div class="email-chip-row">${chips}</div></div>`;
    }
    foundBox.innerHTML = portalHtml + emailsHtml;
    foundBox.querySelectorAll('[data-pick-email]').forEach((b) => {
      b.addEventListener('click', () => {
        document.getElementById(`${uid}_to`).value = b.dataset.pickEmail;
        if (cfg.onEmailChange) cfg.onEmailChange(b.dataset.pickEmail);
        toast(`Подставлен адрес ${b.dataset.pickEmail}`);
      });
    });
  }

  document.getElementById(`${uid}_to`).addEventListener('change', (e) => {
    if (cfg.onEmailChange) cfg.onEmailChange(e.target.value.trim());
  });

  // Telegram-хэндлы из найденных контактов + обработчики Telegram-отправки
  const renderTgChips = (tgArr) => {
    const box = document.getElementById(`${uid}_tgChips`);
    if (!box || !tgArr || !tgArr.length) return;
    box.innerHTML = `<div class="email-chip-row">${tgArr.map((t) => `<button type="button" class="email-chip" data-pick-tg="${esc(t)}">✈ ${esc(t)}</button>`).join('')}</div>`;
    box.querySelectorAll('[data-pick-tg]').forEach((b) => {
      b.addEventListener('click', () => {
        document.getElementById(`${uid}_tgTo`).value = b.dataset.pickTg;
        if (cfg.onTelegramChange) cfg.onTelegramChange(b.dataset.pickTg);
        toast(`Подставлен Telegram ${b.dataset.pickTg}`);
      });
    });
  };
  if (initCi.telegrams && initCi.telegrams.length) {
    renderTgChips(initCi.telegrams);
    if (!document.getElementById(`${uid}_tgTo`).value) {
      document.getElementById(`${uid}_tgTo`).value = initCi.telegrams[0];
    }
  }
  document.getElementById(`${uid}_tgTo`).addEventListener('change', (e) => {
    if (cfg.onTelegramChange) cfg.onTelegramChange(e.target.value.trim());
  });
  document.getElementById(`${uid}_tgOpenBtn`).addEventListener('click', () => {
    const raw = document.getElementById(`${uid}_tgTo`).value.trim();
    const clean = raw.replace(/^https?:\/\/(www\.)?(t\.me|telegram\.me)\//i, '').replace(/^@/, '').split('/')[0];
    if (!clean) return toast('Введите @username рекрутера в Telegram', 'err');
    const txt = encodeURIComponent((cfg.getLetterText() || '').slice(0, 1200));
    window.open(`https://t.me/${clean}?text=${txt}`, '_blank', 'noopener');
    toast(`Открыт чат t.me/${clean} — прикрепите скачанный PDF-CV!`);
  });

  // 1-Click Telegram Desktop Dispatch (0 ключей, без my.telegram.org!)
  document.getElementById(`${uid}_tgDesktopBtn`).addEventListener('click', async () => {
    const handle = document.getElementById(`${uid}_tgTo`).value.trim();
    const msgText = (cfg.getLetterText() || '').trim();
    if (!handle) return toast('Укажите @username рекрутера в Telegram', 'err');
    const btn = document.getElementById(`${uid}_tgDesktopBtn`);
    const hintBox = document.getElementById(`${uid}_tgHintBox`);
    btn.disabled = true;
    btn.textContent = '⏳ Готовим CV…';
    try {
      const res = await api(`/api/vacancies/${cfg.vacancyId}/prepare-tg-dispatch`, {
        method: 'POST',
        body: JSON.stringify({
          to_username: handle,
          message_text: msgText,
          resume_slug: cfg.getResumeSlug(),
          tailored_cv: document.getElementById(`${uid}_attachTailored`).checked,
          attach_portfolio: Boolean(document.getElementById(`${uid}_attachPortfolio`)?.checked),
        }),
      });
      if (res.message_text) {
        navigator.clipboard?.writeText(res.message_text).catch(() => {});
      }
      if (hintBox) {
        hintBox.innerHTML = `✅ PDF-CV сохранён: <code>${esc(res.cv_file_path || res.folder_path)}</code> · текст скопирован в буфер!`;
      }
      if (res.tg_desktop_url) {
        window.location.href = res.tg_desktop_url;
      } else if (res.tg_web_url) {
        window.open(res.tg_web_url, '_blank', 'noopener');
      }
      toast(`Чат ${res.to} открыт в Telegram Desktop! Прикрепите PDF из cv_exports/tg_ready/`);
    } catch (e) {
      toast(e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = '✈ Telegram Desktop';
    }
  });

  // Отправка единого чистого пакета (CV + Портфолио + письмо) в @BotFather для пересылки HR за 2 сек
  document.getElementById(`${uid}_tgBotBtn`).addEventListener('click', async () => {
    const handle = document.getElementById(`${uid}_tgTo`).value.trim();
    const msgText = (cfg.getLetterText() || '').trim();
    if (!msgText) return toast('Сначала соберите или введите сопроводительное письмо', 'err');
    const btn = document.getElementById(`${uid}_tgBotBtn`);
    const hintBox = document.getElementById(`${uid}_tgHintBox`);
    btn.disabled = true;
    btn.textContent = '⏳ Шлём пакет в бот…';
    try {
      const res = await api(`/api/vacancies/${cfg.vacancyId}/send-telegram-bot`, {
        method: 'POST',
        body: JSON.stringify({
          to_username: handle || '',
          message_text: msgText,
          resume_slug: cfg.getResumeSlug(),
          attach_pdf: true,
          tailored_cv: document.getElementById(`${uid}_attachTailored`).checked,
          attach_portfolio: Boolean(document.getElementById(`${uid}_attachPortfolio`)?.checked),
        }),
      });
      if (res.ok) {
        const botName = (state.telegram && state.telegram.bot_username) ? `@${state.telegram.bot_username}` : 'бота';
        if (hintBox) {
          hintBox.innerHTML = `✅ Единый пакет доставлен в <strong>${esc(botName)}</strong>! В Telegram нажмите <strong>«Переслать» → ${esc(handle || 'HR')} → «Скрыть имя отправителя»</strong> и тапните «✅ Откликнулся» под пакетом.`;
        }
        toast(res.message || 'Единый пакет отклика доставлен в ваш Telegram-бот!');
        if (cfg.onSent) await cfg.onSent(res);
      } else {
        toast(res.error || 'Подключите бота @BotFather в Настройках → 05 · Telegram', 'err');
      }
    } catch (e) {
      toast(e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = '🤖 Пакет в бот → HR';
    }
  });

  // Опциональный прямой MTProto (если пользователь подключил api_id / api_hash)
  document.getElementById(`${uid}_tgSendBtn`)?.addEventListener('click', async () => {
    const handle = document.getElementById(`${uid}_tgTo`).value.trim();
    const msgText = (cfg.getLetterText() || '').trim();
    if (!handle) return toast('Укажите @username рекрутера в Telegram', 'err');
    if (!msgText) return toast('Сначала соберите или введите сопроводительное письмо', 'err');
    if (!confirm(`Отправить сообщение + PDF-CV в Telegram пользователю ${handle}?`)) return;
    const btn = document.getElementById(`${uid}_tgSendBtn`);
    btn.disabled = true;
    btn.textContent = '⏳ Отправляем…';
    try {
      const res = await api(`/api/vacancies/${cfg.vacancyId}/send-telegram`, {
        method: 'POST',
        body: JSON.stringify({
          to_username: handle,
          message_text: msgText,
          resume_slug: cfg.getResumeSlug(),
          attach_pdf: true,
          tailored_cv: document.getElementById(`${uid}_attachTailored`).checked,
          attach_portfolio: Boolean(document.getElementById(`${uid}_attachPortfolio`)?.checked),
        }),
      });
      if (res.ok) {
        toast(res.message || `Отправлено в Telegram (${res.to}) + PDF!`);
        if (cfg.onSent) await cfg.onSent(res);
      } else {
        toast(res.error || 'Ошибка отправки в Telegram', 'err');
      }
    } catch (e) {
      toast(e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = '⚡ Авто-ЛС (MTProto)';
    }
  });

  document.getElementById(`${uid}_afBtn`)?.addEventListener('click', () => {
    const formUrl = document.getElementById(`${uid}_afUrl`)?.value?.trim() || '';
    startFormAutofill({
      url: formUrl,
      vacancyId: cfg.vacancyId,
      resumeSlug: cfg.getResumeSlug(),
      coverLetter: (cfg.getLetterText() || '').trim(),
      tailoredCv: Boolean(document.getElementById(`${uid}_attachTailored`)?.checked),
      attachPortfolio: Boolean(document.getElementById(`${uid}_attachPortfolio`)?.checked),
      useLlm: Boolean(document.getElementById(`${uid}_afUseLlm`)?.checked),
      statusEl: document.getElementById(`${uid}_afStatus`),
      onMarkApplied: cfg.onMarkApplied,
    });
  });

  document.getElementById(`${uid}_afProfileBtn`)?.addEventListener('click', openAutofillProfile);

  const runFind = async (customDomain = '') => {
    const btn = document.getElementById(`${uid}_findBtn`);
    const foundBox = document.getElementById(`${uid}_foundBox`);
    btn.disabled = true;
    btn.textContent = '⏳ Ищем на сайте…';
    foundBox.innerHTML = `<div class="muted-text" style="margin-bottom:8px;">Сканируем официальный сайт компании и раздел Карьера/Контакты…</div>`;
    try {
      const res = await api(`/api/vacancies/${cfg.vacancyId}/find-hr-email`, {
        method: 'POST',
        body: JSON.stringify({ custom_domain: customDomain || null }),
      });
      if (res.domain) {
        document.getElementById(`${uid}_domain`).value = res.domain;
      }
      if (res.suggested_subject) {
        document.getElementById(`${uid}_subj`).value = res.suggested_subject;
      }
      const emails = res.emails || [];
      const tgs = res.telegrams || [];
      const portalHtml = renderPortalCallout(res.career_portal_url, res.career_portal_name, res.portal_note);
      if (tgs.length) {
        renderTgChips(tgs);
        if (!document.getElementById(`${uid}_tgTo`).value) {
          document.getElementById(`${uid}_tgTo`).value = tgs[0];
          if (cfg.onTelegramChange) cfg.onTelegramChange(tgs[0]);
        }
      }
      if (emails.length) {
        if (res.best_email) {
          document.getElementById(`${uid}_to`).value = res.best_email;
          if (cfg.onEmailChange) cfg.onEmailChange(res.best_email);
        }
        const chips = emails
          .map(
            (em) => `<button type="button" class="email-chip ${em.kind === 'hr' ? 'hr-kind' : ''}" data-pick-email="${esc(em.email)}" title="${esc(em.source_label)}">
              <span>${em.kind === 'hr' ? '🎯 HR' : '✉'}</span> ${esc(em.email)}
            </button>`
          )
          .join('');
        const tgPart = tgs.length ? `<div class="muted-text" style="margin-top:4px;">Telegram на сайте: ${tgs.map((t) => esc(t)).join(', ')}</div>` : '';
        foundBox.innerHTML = portalHtml + `
          <div style="margin-bottom:8px;">
            <div class="muted-text">Найдено на <strong>${esc(res.domain || 'странице вакансии')}</strong> (нажмите, чтобы подставить):</div>
            <div class="email-chip-row">${chips}</div>
            ${tgPart}
          </div>`;
        foundBox.querySelectorAll('[data-pick-email]').forEach((b) => {
          b.addEventListener('click', () => {
            document.getElementById(`${uid}_to`).value = b.dataset.pickEmail;
            if (cfg.onEmailChange) cfg.onEmailChange(b.dataset.pickEmail);
            toast(`Подставлен адрес ${b.dataset.pickEmail}`);
          });
        });
      } else {
        if (res.career_portal_url) {
          document.getElementById(`${uid}_to`).value = '';
          if (cfg.onEmailChange) cfg.onEmailChange('');
          foundBox.innerHTML = portalHtml;
        } else {
          const siteHint = res.portal_note
            ? esc(res.portal_note)
            : res.website_url
              ? `Сайт найден (<a href="${esc(res.website_url)}" target="_blank" rel="noopener">${esc(res.domain)}</a>), но открытый email не опубликован — введите адрес вручную или уточните домен.`
              : 'Домен компании не определился автоматически — введите сайт компании (например, company.ru) и нажмите «По домену».';
          foundBox.innerHTML = `<div class="status-box" style="margin-bottom:8px;">${siteHint}</div>`;
        }
      }
    } catch (e) {
      foundBox.innerHTML = `<div class="status-box err" style="margin-bottom:8px;">Ошибка поиска: ${esc(e.message)}</div>`;
    } finally {
      btn.disabled = false;
      btn.textContent = '🔍 Найти почту HR';
    }
  };

  document.getElementById(`${uid}_findBtn`).addEventListener('click', () => runFind(document.getElementById(`${uid}_domain`).value.trim()));
  document.getElementById(`${uid}_findDomBtn`).addEventListener('click', () => runFind(document.getElementById(`${uid}_domain`).value.trim()));

  document.getElementById(`${uid}_gmailBtn`).addEventListener('click', () => {
    const to = encodeURIComponent(document.getElementById(`${uid}_to`).value.trim());
    const su = encodeURIComponent(document.getElementById(`${uid}_subj`).value.trim());
    const body = encodeURIComponent(cfg.getLetterText() || '');
    window.open(`https://mail.google.com/mail/?view=cm&fs=1&to=${to}&su=${su}&body=${body}`, '_blank', 'noopener');
    toast('Открыт черновик Gmail — не забудьте прикрепить PDF-CV!');
  });

  document.getElementById(`${uid}_sendBtn`).addEventListener('click', async () => {
    const toEmail = document.getElementById(`${uid}_to`).value.trim();
    const subject = document.getElementById(`${uid}_subj`).value.trim();
    const bodyText = (cfg.getLetterText() || '').trim();
    if (!toEmail) return toast('Укажите email HR (или нажмите «Найти почту HR»)', 'err');
    if (!bodyText) return toast('Сначала соберите или введите сопроводительное письмо', 'err');
    if (!confirm(`Отправить письмо с прикреплённым PDF-CV на ${toEmail}?`)) return;

    const btn = document.getElementById(`${uid}_sendBtn`);
    btn.disabled = true;
    btn.textContent = '⏳ Отправляем + PDF…';
    try {
      const res = await api(`/api/vacancies/${cfg.vacancyId}/send-hr-email`, {
        method: 'POST',
        body: JSON.stringify({
          to_email: toEmail,
          subject,
          body_text: bodyText,
          resume_slug: cfg.getResumeSlug(),
          attach_pdf: true,
          tailored_cv: document.getElementById(`${uid}_attachTailored`).checked,
          attach_portfolio: Boolean(document.getElementById(`${uid}_attachPortfolio`)?.checked),
        }),
      });
      if (res.ok) {
        toast(`Письмо + CV${res.attached_portfolio ? ' + Портфолио PDF' : ''} отправлено на ${toEmail}! (${res.sent_today}/${res.daily_limit} за 24ч)`);
        if (cfg.onSent) await cfg.onSent(res);
      } else {
        toast(res.error || 'Ошибка отправки', 'err');
      }
    } catch (e) {
      toast(e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = '✉ Отправить сопроводительное + CV';
    }
  });
}

// ---------------- Batch Automation Pipeline (Find Emails / Send Letters / Auto-Apply) ----------------

function renderBatchBar() {
  const bs = state.batchStatus || {};
  const preparedAll = state.apps.filter((a) => a.stage === 'prepared');
  const prepTotal = state.stats.prepared != null ? state.stats.prepared : preparedAll.length;
  const withEmailInView = preparedAll.filter((a) => a.contact_info && a.contact_info.email).length;
  const withTgInView = preparedAll.filter((a) => a.contact_info && (a.contact_info.telegram || (a.contact_info.telegrams && a.contact_info.telegrams.length))).length;

  const summaryEl = document.getElementById('batchSummaryText');
  if (summaryEl) {
    const smtpHint = state.settings.smtp_password_set ? 'SMTP ✓' : 'SMTP не настроен';
    const tg = state.telegram || {};
    const tgHint = tg.mtproto_connected ? 'TG MTProto ✓' : (tg.bot_connected ? `TG Бот @${tg.bot_username} ✓` : 'TG Desktop готов');
    summaryEl.innerHTML = `Подготовлено: <strong>${prepTotal}</strong>` +
      (withEmailInView ? ` · почт HR: <strong>${withEmailInView}</strong>` : '') +
      (withTgInView ? ` · Telegram: <strong>${withTgInView}</strong>` : '') +
      ` · ${smtpHint} · ${tgHint}`;
  }

  const running = Boolean(bs.is_running);
  const btnFind = document.getElementById('btnBatchFindEmails');
  const btnRefind = document.getElementById('btnBatchRefindAll');
  const btnSend = document.getElementById('btnBatchSendLetters');
  const btnTgSend = document.getElementById('btnBatchSendTelegrams');
  const btnAuto = document.getElementById('btnBatchAutoApply');
  const btnStop = document.getElementById('btnBatchStop');
  if (btnFind) btnFind.disabled = running;
  if (btnRefind) btnRefind.disabled = running;
  if (btnSend) btnSend.disabled = running;
  if (btnTgSend) btnTgSend.disabled = running;
  if (btnAuto) btnAuto.disabled = running;
  if (btnStop) btnStop.style.display = running ? 'inline-flex' : 'none';

  const panel = document.getElementById('batchProgressPanel');
  if (!panel) return;
  const hasEvents = bs.events && bs.events.length > 0;
  if (!running && !hasEvents) {
    panel.style.display = 'none';
    return;
  }

  panel.style.display = 'block';
  const pct = bs.total > 0 ? Math.min(100, Math.round((bs.current / bs.total) * 100)) : (running ? 10 : 100);
  document.getElementById('batchProgTitle').textContent = running
    ? `⏳ ${bs.title || 'Выполняется…'}`
    : `✓ ${bs.title || 'Операция завершена'}`;

  let countersTxt = `Шаг ${bs.current || 0} из ${bs.total || 0}`;
  if (bs.mode === 'find_emails') {
    countersTxt += ` · Найдено почт: ${bs.found || 0} · Не найдено: ${bs.not_found || 0}`;
  } else if (bs.mode === 'send_letters' || bs.mode === 'send_telegrams') {
    countersTxt += ` · Отправлено: ${bs.sent || 0} · Ошибок: ${bs.failed || 0}`;
  } else if (bs.mode === 'auto_apply') {
    countersTxt += ` · Отправлено: ${bs.sent || 0} · Ручных: ${bs.manual_needed || 0} · Ошибок: ${bs.failed || 0}`;
  }
  document.getElementById('batchProgCounters').textContent = countersTxt;
  document.getElementById('batchProgFill').style.width = `${pct}%`;
  document.getElementById('batchProgCurrent').textContent = running && bs.current_item ? `Текущая: ${bs.current_item}` : '';

  const evEl = document.getElementById('batchEventsList');
  evEl.innerHTML = (bs.events || [])
    .slice(0, 12)
    .map(
      (ev) => `
      <div class="batch-ev-row">
        <span class="batch-ev-dot ${esc(ev.kind)}"></span>
        <strong>${esc(ev.title)}</strong>
        <span class="muted-text">— ${esc(ev.detail)}</span>
      </div>
    `
    )
    .join('');
}

function startBatchPolling() {
  if (state.batchPollTimer) clearInterval(state.batchPollTimer);
  state.batchPollTimer = setInterval(async () => {
    try {
      const data = await api('/api/batch/status');
      const wasRunning = state.batchStatus.is_running;
      state.batchStatus = data.status || {};
      state.stats = data.stats || state.stats;
      renderSidebarStatus();
      renderBatchBar();
      if (state.tab === 'applications') {
        loadApplications(true);
      }
      if (wasRunning && !state.batchStatus.is_running) {
        clearInterval(state.batchPollTimer);
        state.batchPollTimer = null;
        if (state.batchStatus.mode === 'find_emails') {
          toast(`Автопоиск почт завершён! Найдено: ${state.batchStatus.found || 0}`);
        } else {
          toast(`Готово! Отправлено: ${state.batchStatus.sent || 0}`);
        }
        loadApplications();
      }
    } catch {
      // Ignore transient poll error
    }
  }, 1400);
}

async function runBatchFindEmails(forceRefresh = false) {
  try {
    const res = await api('/api/batch/find-emails', {
      method: 'POST',
      body: JSON.stringify({ force_refresh: Boolean(forceRefresh) }),
    });
    if (res.started) {
      state.batchStatus = res.status;
      renderBatchBar();
      toast(`Запущен поиск почт HR через Google Поиск для ${res.total} вакансий…`);
      startBatchPolling();
    } else {
      toast(res.message || 'Не удалось запустить поиск', 'err');
    }
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function runBatchSendLetters() {
  const withPort = Boolean(document.getElementById('batchAttachPortfolio')?.checked);
  if (!confirm(`Отправить сопроводительные письма + PDF-CV${withPort ? ' + Портфолио PDF' : ''} на все найденные почты HR среди подготовленных вакансий?`)) {
    return;
  }
  try {
    const res = await api('/api/batch/send-letters', {
      method: 'POST',
      body: JSON.stringify({ attach_pdf: true, tailored_cv: true, attach_portfolio: withPort }),
    });
    if (res.started) {
      state.batchStatus = res.status;
      renderBatchBar();
      toast(`Отправка сопроводительных запущена (${res.total} получателей)…`);
      startBatchPolling();
    } else {
      toast(res.message || 'Не удалось запустить отправку', 'err');
    }
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function runBatchSendTelegrams() {
  const withPort = Boolean(document.getElementById('batchAttachPortfolio')?.checked);
  if (!confirm(`Отправить короткие сопроводительные + PDF-CV${withPort ? ' + Портфолио PDF' : ''} в Telegram всем найденным рекрутерам? (пауза 12с для защиты от спамблока)`)) {
    return;
  }
  try {
    const res = await api('/api/batch/send-telegrams', {
      method: 'POST',
      body: JSON.stringify({ attach_pdf: true, tailored_cv: true, attach_portfolio: withPort, delay_seconds: 12.0 }),
    });
    if (res.started) {
      state.batchStatus = res.status;
      renderBatchBar();
      toast(`Отправка в Telegram запущена (${res.total} контактов)…`);
      startBatchPolling();
    } else {
      toast(res.message || 'Не удалось запустить отправку в Telegram', 'err');
    }
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function runBatchAutoApply() {
  const withPort = Boolean(document.getElementById('batchAttachPortfolio')?.checked);
  if (!confirm(`Запустить автоотклик на все подготовленные вакансии (PDF-CV${withPort ? ' + Портфолио PDF' : ''})?`)) {
    return;
  }
  try {
    const res = await api('/api/batch/auto-apply', {
      method: 'POST',
      body: JSON.stringify({ attach_pdf: true, tailored_cv: true, attach_portfolio: withPort, auto_find_missing_emails: true }),
    });
    if (res.started) {
      state.batchStatus = res.status;
      renderBatchBar();
      toast(`Автоотклик запущен (${res.total} вакансий)…`);
      startBatchPolling();
    } else {
      toast(res.message || 'Не удалось запустить автоотклик', 'err');
    }
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function stopBatchTask() {
  try {
    await api('/api/batch/stop', { method: 'POST' });
    toast('Останавливаем пакетную операцию…');
  } catch (e) {
    toast(e.message, 'err');
  }
}

// ---------------- Browser Form Autofiller (Google Forms / Playrix / ATS) ----------------

function renderAutofillStatusInto(el, st, onMarkApplied) {
  if (!el || !st) return;
  const running = Boolean(st.is_running);
  const cls = st.last_error ? 'status-box err' : (!running && (st.filled_count > 0 || st.files_uploaded > 0) ? 'status-box ok' : 'status-box');
  const notesHtml = (st.manual_fields && st.manual_fields.length)
    ? `<ul style="margin:6px 0 4px 16px;padding:0;font-size:12px;">${st.manual_fields.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>`
    : '';
  const evHtml = (st.events && st.events.length)
    ? `<div style="margin-top:6px;font-size:11.5px;color:var(--text-3);">${st.events.slice(0, 4).map((e) => `<div>• <strong>${esc(e.title)}</strong> — ${esc(e.detail)}</div>`).join('')}</div>`
    : '';
  const markBtnId = `afMark_${Math.floor(Math.random() * 100000)}`;
  const markBtnHtml = (!running && !st.last_error && onMarkApplied)
    ? `<div style="margin-top:8px;"><button type="button" class="btn btn-coral btn-xs" id="${markBtnId}">✅ Я отправил форму — отметить «Откликнулся»</button></div>`
    : '';

  el.className = cls;
  el.innerHTML = `
    <div><strong>${running ? '⏳ ' : (st.last_error ? '✕ ' : '✓ ')}${esc(st.step || 'Готово')}</strong></div>
    ${(st.filled_count || st.files_uploaded) ? `<div style="margin-top:3px;font-size:12px;">Тип: <code>${esc(st.detected_kind || 'form')}</code> · Заполнено полей: <strong>${st.filled_count || 0}</strong> · Файлов PDF: <strong>${st.files_uploaded || 0}</strong></div>` : ''}
    ${notesHtml}
    ${evHtml}
    ${markBtnHtml}
  `;

  if (markBtnHtml && onMarkApplied) {
    document.getElementById(markBtnId)?.addEventListener('click', async () => {
      try {
        await onMarkApplied();
      } catch (e) {
        toast(e.message, 'err');
      }
    });
  }
}

async function openAutofillProfile() {
  try {
    toast('Открываем окно Chromium для входа в Google…');
    const res = await api('/api/autofill/open-profile', {
      method: 'POST',
      body: JSON.stringify({ url: 'https://accounts.google.com/' }),
    });
    if (res.ok) {
      toast(res.message || 'Окно браузера открыто — войдите в Google 1 раз!');
    } else {
      toast(res.error || 'Не удалось открыть браузер', 'err');
    }
  } catch (e) {
    toast(e.message, 'err');
  }
}

async function startFormAutofill({
  url,
  vacancyId = null,
  resumeSlug = null,
  coverLetter = '',
  tailoredCv = true,
  attachPortfolio = true,
  useLlm = true,
  statusEl = null,
  onMarkApplied = null,
}) {
  if (!url || !/^https?:\/\//i.test(url)) {
    return toast('Вставьте корректную ссылку на форму (https://...)', 'err');
  }
  const btnStopModal = document.getElementById('btnAfModalStop');
  const btnStartModal = document.getElementById('btnAfModalStart');
  try {
    const res = await api('/api/autofill/start', {
      method: 'POST',
      body: JSON.stringify({
        url,
        vacancy_id: vacancyId,
        resume_slug: resumeSlug,
        cover_letter: coverLetter,
        tailored_cv: tailoredCv,
        attach_portfolio: attachPortfolio,
        use_llm: useLlm,
      }),
    });
    if (!res.started) {
      toast(res.error || 'Не удалось запустить автозаполнение', 'err');
      return;
    }
    state.autofillStatus = res.status;
    if (statusEl) renderAutofillStatusInto(statusEl, res.status, onMarkApplied);
    if (btnStopModal) btnStopModal.style.display = 'inline-flex';
    if (btnStartModal) btnStartModal.disabled = true;
    toast('Открываем форму в браузере Chromium и начинаем заполнение…');

    if (state.autofillPollTimer) clearInterval(state.autofillPollTimer);
    state.autofillPollTimer = setInterval(async () => {
      try {
        const st = await api('/api/autofill/status');
        state.autofillStatus = st;
        if (statusEl && document.body.contains(statusEl)) {
          renderAutofillStatusInto(statusEl, st, onMarkApplied);
        }
        if (!st.is_running) {
          clearInterval(state.autofillPollTimer);
          state.autofillPollTimer = null;
          if (btnStopModal) btnStopModal.style.display = 'none';
          if (btnStartModal) btnStartModal.disabled = false;
          if (st.last_error) {
            toast(`Автозаполнение: ${st.last_error}`, 'err');
          } else {
            toast(`Готово! Заполнено полей: ${st.filled_count || 0}, PDF: ${st.files_uploaded || 0}. Проверьте окно браузера!`);
          }
        }
      } catch {}
    }, 1000);
  } catch (e) {
    toast(e.message, 'err');
  }
}

// ---------------- Tab 3: 3-Column Applications Tracker ----------------

function populateResumeFilterDropdown() {
  const sel = document.getElementById('trackerResumeFilter');
  sel.innerHTML = `<option value="all">Все резюме</option>` +
    state.resumes.map((r) => `<option value="${esc(r.slug)}">${esc(r.short_label)}</option>`).join('');
  const afSel = document.getElementById('afModalResume');
  if (afSel) {
    afSel.innerHTML = state.resumes.map((r) => `<option value="${esc(r.slug)}">${esc(r.short_label)} — ${esc(r.title)}</option>`).join('');
  }
}

async function loadApplications(quiet = false) {
  const params = new URLSearchParams();
  params.set('stage', state.appStageFilter);
  params.set('resume_slug', state.appResumeFilter);
  if (state.appQuery.trim()) params.set('q', state.appQuery.trim());

  try {
    const data = await api(`/api/applications?${params.toString()}`);
    state.apps = data.items || [];
    state.stats = data.stats || state.stats;
    renderSidebarStatus();
    renderTrackerCounts();
    renderBatchBar();
    renderTrackerList();
    if (quiet) return;
    if (state.selectedAppId) {
      const found = state.apps.find((a) => a.id === state.selectedAppId);
      if (found) renderTrackerDetail(found);
      else if (state.apps.length) {
        state.selectedAppId = state.apps[0].id;
        renderTrackerDetail(state.apps[0]);
      } else {
        renderTrackerEmptyDetail();
      }
    } else if (state.apps.length) {
      state.selectedAppId = state.apps[0].id;
      renderTrackerDetail(state.apps[0]);
    } else {
      renderTrackerEmptyDetail();
    }
  } catch (e) {
    if (!quiet) toast(`Ошибка загрузки трекера: ${e.message}`, 'err');
  }
}

function renderTrackerCounts() {
  const st = state.stats || {};
  const stages = st.stages || {};
  const activeTotal = Object.entries(stages)
    .filter(([k]) => k !== 'filtered_out')
    .reduce((acc, [, v]) => acc + v, 0);

  const map = {
    active: activeTotal,
    prepared: stages.prepared || 0,
    applied: stages.applied || 0,
    viewed: stages.viewed || 0,
    interview: stages.interview || 0,
    test_task: stages.test_task || 0,
    offer: stages.offer || 0,
    rejected: stages.rejected || 0,
    filtered_out: stages.filtered_out || 0,
  };
  Object.entries(map).forEach(([k, val]) => {
    const el = document.getElementById(`cnt-${k}`);
    if (el) el.textContent = String(val);
  });

  document.getElementById('trStatSent').textContent = String(st.applied || 0);
  document.getElementById('trStatInv').textContent = String(st.interviews || 0);
  document.getElementById('trStatConv').textContent = `${st.conversion_rate || 0}%`;
}

function renderTrackerList() {
  const col = document.getElementById('trackerListCol');
  if (!state.apps.length) {
    col.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">📭</div>
        <div class="empty-title">Пока пусто</div>
        <div class="empty-sub">Запустите поиск на Главной, просканируйте Telegram-каналы или добавьте вакансии из вашей открытой базы.</div>
      </div>`;
    return;
  }

  col.innerHTML = state.apps
    .map((a) => {
      const v = a.vacancy || {};
      const res = getResumeBySlug(a.resume_slug);
      const ci = a.contact_info || {};
      const tgHandle = ci.telegram || (ci.telegrams && ci.telegrams[0]) || '';
      const contactTags = [];
      if (ci.email) contactTags.push(`<span class="email-found-pill">✉ ${esc(ci.email)}</span>`);
      else if (ci.career_portal_url) contactTags.push(`<span class="tg-found-pill">🏢 ${esc(ci.career_portal_name || 'Сервис найма')}</span>`);
      else if (ci.searched && !tgHandle) contactTags.push(`<span class="email-miss-pill">почта HR не найдена</span>`);
      if (tgHandle) contactTags.push(`<span class="tg-found-pill">✈ ${esc(tgHandle)}</span>`);
      const emailTag = contactTags.length ? `<div style="margin-top:6px;display:flex;gap:5px;flex-wrap:wrap;">${contactTags.join('')}</div>` : '';
      return `
        <div class="tracker-item ${a.id === state.selectedAppId ? 'active' : ''}" data-app-id="${a.id}">
          <div class="tracker-item-title">${esc(v.title || a.hirify_slug)}</div>
          <div class="tracker-item-company">${esc(v.company_title || 'Компания не указана')} ${v.salary_display ? `· ${esc(v.salary_display)}` : ''}</div>
          <div class="tracker-item-meta">
            <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
              ${sourceBadgeHtml(v.source_secondary)}
              ${res ? `<span class="badge badge-resume" style="background:${esc(res.color)}">${esc(res.short_label)}</span>` : ''}
            </div>
            <span class="muted-text">${a.ai_match_score != null ? `${a.ai_match_score}%` : ''} · ${esc(STAGE_LABELS[a.stage] || a.stage)}</span>
          </div>
          ${emailTag}
        </div>
      `;
    })
    .join('');
}

function renderTrackerEmptyDetail() {
  document.getElementById('trackerDetailCol').innerHTML = `
    <div class="empty-state">
      <div class="empty-icon">💼</div>
      <div class="empty-title">Выберите отклик</div>
      <div class="empty-sub">Здесь можно отредактировать сопроводительное письмо, сменить статус, отправить на почту HR или в Telegram (Desktop / Бот).</div>
    </div>`;
}

function renderTrackerDetail(a) {
  const v = a.vacancy || {};
  const col = document.getElementById('trackerDetailCol');
  const stageBtns = ['prepared', 'applied', 'viewed', 'interview', 'test_task', 'offer', 'rejected']
    .map(
      (st) => `<button class="stage-pill-btn ${a.stage === st ? 'active' : ''}" data-set-stage="${st}">${esc(STAGE_LABELS[st])}</button>`
    )
    .join('');

  const resumeOpts = state.resumes
    .map((r) => `<option value="${esc(r.slug)}" ${r.slug === a.resume_slug ? 'selected' : ''}>${esc(r.short_label)}</option>`)
    .join('');

  col.innerHTML = `
    <div class="card-head-row">
      <div>
        <div class="vac-badges" style="margin-bottom:8px;">
          ${sourceBadgeHtml(v.source_secondary)}
          ${scoreBadgeHtml(a.ai_match_score, a.ai_verdict)}
          ${v.salary_display ? `<span class="badge badge-salary">${esc(v.salary_display)}</span>` : ''}
        </div>
        <h2 style="margin:0 0 4px;font-size:19px;">${esc(v.title || a.hirify_slug)}</h2>
        <div class="muted-text">${esc(v.company_title || '')} · обновлено ${esc(timeAgo(a.updated_at))}</div>
      </div>
      <button class="btn btn-outline btn-xs" id="trOpenFullVac">Полное описание ↗</button>
    </div>

    ${a.stage === 'filtered_out' ? `
      <div class="status-box err mt-12">
        <strong>🛡 Отсеяно ИИ-фильтром:</strong> ${esc(a.ai_reason || v.ai_reject_reason || 'Низкое совпадение с правилами')}
        <div class="mt-6">
          <button class="btn btn-coral btn-xs" id="trRestoreBtn">Вернуть в «Подготовлено»</button>
        </div>
      </div>
    ` : ''}

    <div class="stage-pill-bar">${stageBtns}</div>

    <div class="form-grid-2">
      <div class="form-row">
        <label class="field-label">Выбранное резюме</label>
        <select id="trResumeSel" class="input-select">${resumeOpts}</select>
      </div>
      <div class="form-row">
        <label class="field-label">Быстрые действия</label>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <a class="btn btn-coral btn-sm" href="${esc(v.apply_url || v.hirify_url || '#')}" target="_blank" rel="noopener">Открыть вакансию ↗</a>
          <a class="btn btn-soft btn-sm" id="trTailoredPdfLink" href="/api/vacancies/${a.vacancy_id}/tailored-cv.pdf?resume_slug=${esc(a.resume_slug || '')}" download>🎯 CV PDF</a>
        </div>
      </div>
    </div>

    <div class="form-row">
      <div class="card-head-row" style="margin-bottom:6px;align-items:center;">
        <label class="field-label" style="margin:0;">Сопроводительное письмо</label>
        <div style="display:flex;gap:6px;">
          <button class="btn btn-soft btn-xs" id="trRegenLetter">⚡ Пересобрать</button>
          <button class="btn btn-outline btn-xs" id="trLlmLetter">🤖 Через LLM</button>
          <button class="btn btn-outline btn-xs" id="trCopyLetter">📋 Копировать</button>
        </div>
      </div>
      <textarea id="trLetterArea" class="input-textarea" rows="8">${esc(a.cover_letter || '')}</textarea>
    </div>

    <div class="hr-email-box" id="trHrEmailBox" style="margin-bottom:14px;"></div>

    <div class="form-row">
      <label class="field-label">Личные заметки / контакты HR / ответы по собеседованию</label>
      <textarea id="trNotesArea" class="input-textarea" rows="3" placeholder="Например: созвон с HR в четверг в 15:00, вилка 220k net…">${esc(a.notes || '')}</textarea>
    </div>

    <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding-top:10px;border-top:1px solid var(--border);">
      <button class="btn btn-coral btn-sm" id="trSaveChanges">💾 Сохранить изменения</button>
      <button class="btn btn-outline btn-xs" id="trDeleteApp">Удалить из трекера</button>
    </div>
  `;

  // Bind detail handlers
  col.querySelectorAll('[data-set-stage]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const nextStage = btn.dataset.setStage;
      try {
        await api(`/api/applications/${a.id}`, {
          method: 'PATCH',
          body: JSON.stringify({
            stage: nextStage,
            cover_letter: document.getElementById('trLetterArea').value,
            notes: document.getElementById('trNotesArea').value,
            resume_slug: document.getElementById('trResumeSel').value,
            sync_hirify_tracker: true,
          }),
        });
        toast(`Статус изменён на «${STAGE_LABELS[nextStage]}»`);
        loadApplications();
      } catch (e) {
        toast(e.message, 'err');
      }
    });
  });

  document.getElementById('trRestoreBtn')?.addEventListener('click', async () => {
    await api(`/api/applications/${a.id}`, { method: 'PATCH', body: JSON.stringify({ stage: 'prepared' }) });
    toast('Вакансия возвращена в «Подготовлено»');
    loadApplications();
  });

  document.getElementById('trOpenFullVac')?.addEventListener('click', () => openVacancyDrawer(a.vacancy_id));

  document.getElementById('trResumeSel')?.addEventListener('change', (e) => {
    const lnk = document.getElementById('trTailoredPdfLink');
    if (lnk) lnk.href = `/api/vacancies/${a.vacancy_id}/tailored-cv.pdf?resume_slug=${encodeURIComponent(e.target.value)}`;
  });

  mountHrEmailPanel(document.getElementById('trHrEmailBox'), {
    vacancyId: a.vacancy_id,
    vacancyTitle: v.title || a.hirify_slug,
    companyTitle: v.company_title || '',
    applyUrl: v.apply_url || v.hirify_url || '',
    getResumeSlug: () => document.getElementById('trResumeSel').value,
    getLetterText: () => document.getElementById('trLetterArea').value,
    initialEmail: (a.contact_info && a.contact_info.email) || '',
    initialContactInfo: a.contact_info || {},
    onMarkApplied: async () => {
      await api(`/api/applications/${a.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          stage: 'applied',
          applied_via: 'browser_autofill',
          cover_letter: document.getElementById('trLetterArea').value,
          notes: document.getElementById('trNotesArea').value,
        }),
      });
      toast('Статус обновлён: 📨 Откликнулся!');
      await loadApplications();
    },
    onEmailChange: async (newEmail) => {
      try {
        await api(`/api/applications/${a.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ contact_info: { email: newEmail } }),
        });
        a.contact_info = { ...(a.contact_info || {}), email: newEmail };
        renderTrackerList();
        renderBatchBar();
      } catch {}
    },
    onTelegramChange: async (newTg) => {
      try {
        await api(`/api/applications/${a.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ contact_info: { telegram: newTg } }),
        });
        a.contact_info = { ...(a.contact_info || {}), telegram: newTg };
        renderTrackerList();
        renderBatchBar();
      } catch {}
    },
    onSent: async () => {
      await loadApplications();
    },
  });

  const regen = async (useLlm) => {
    const btn = document.getElementById(useLlm ? 'trLlmLetter' : 'trRegenLetter');
    btn.disabled = true;
    try {
      const res = await api(`/api/vacancies/${a.vacancy_id}/cover-letter`, {
        method: 'POST',
        body: JSON.stringify({
          resume_slug: document.getElementById('trResumeSel').value,
          tone: state.settings.default_tone || 'balanced',
          use_llm: useLlm,
        }),
      });
      document.getElementById('trLetterArea').value = res.cover_letter || '';
      toast(res.llm_note || 'Письмо обновлено!');
    } catch (e) {
      toast(e.message, 'err');
    } finally {
      btn.disabled = false;
    }
  };
  document.getElementById('trRegenLetter')?.addEventListener('click', () => regen(false));
  document.getElementById('trLlmLetter')?.addEventListener('click', () => regen(true));

  document.getElementById('trCopyLetter')?.addEventListener('click', () => {
    navigator.clipboard.writeText(document.getElementById('trLetterArea').value || '');
    toast('Письмо скопировано!');
  });

  document.getElementById('trSaveChanges')?.addEventListener('click', async () => {
    try {
      await api(`/api/applications/${a.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          resume_slug: document.getElementById('trResumeSel').value,
          cover_letter: document.getElementById('trLetterArea').value,
          notes: document.getElementById('trNotesArea').value,
        }),
      });
      toast('Изменения сохранены');
      loadApplications();
    } catch (e) {
      toast(e.message, 'err');
    }
  });

  document.getElementById('trDeleteApp')?.addEventListener('click', async () => {
    if (!confirm('Удалить запись из трекера откликов?')) return;
    await api(`/api/applications/${a.id}`, { method: 'DELETE' });
    state.selectedAppId = null;
    toast('Удалено из трекера');
    loadApplications();
  });
}

// ---------------- Tab 4: Resumes Vault ----------------

function renderResumesTab() {
  const listCol = document.getElementById('resumesListCol');
  listCol.innerHTML = state.resumes
    .map(
      (r) => `
      <div class="resume-card ${r.slug === state.selectedResumeSlug ? 'active' : ''}" data-resume-slug="${esc(r.slug)}">
        <div class="resume-card-top">
          <div class="resume-color-pill">
            <span class="track-dot" style="background:${esc(r.color)};margin:0;"></span>
            <span>${esc(r.short_label)}</span>
          </div>
          <span class="badge ${r.is_active ? 'badge-salary' : 'badge-neutral'}">${r.is_active ? 'Активно' : 'Выкл'}</span>
        </div>
        <div class="resume-card-title">${esc(r.title)}</div>
        <div class="muted-text">${(r.skills || []).length} навыков · ${(r.experience || []).length} блоков опыта</div>
      </div>
    `
    )
    .join('');

  const cur = getResumeBySlug(state.selectedResumeSlug);
  const detailCol = document.getElementById('resumeDetailCol');
  if (!cur) {
    detailCol.innerHTML = `<div class="empty-state">Выберите резюме</div>`;
    return;
  }

  if (state.resumeEditMode) {
    detailCol.innerHTML = `
      <div class="card-head-row" style="margin-bottom:14px;">
        <h2 style="margin:0;">Редактирование: ${esc(cur.short_label)}</h2>
        <button class="btn btn-outline btn-sm" id="btnCancelResumeEdit">Отмена</button>
      </div>
      <div class="form-grid-2">
        <div class="form-row">
          <label class="field-label">Заголовок резюме</label>
          <input type="text" id="edResTitle" class="input-field" value="${esc(cur.title)}" />
        </div>
        <div class="form-row">
          <label class="field-label">Короткий ярлык</label>
          <input type="text" id="edResLabel" class="input-field" value="${esc(cur.short_label)}" />
        </div>
      </div>
      <div class="form-row">
        <label class="field-label">Целевые должности (через запятую)</label>
        <input type="text" id="edResRoles" class="input-field" value="${esc((cur.target_roles || []).join(', '))}" />
      </div>
      <div class="form-row">
        <label class="field-label">Поисковые запросы (через запятую)</label>
        <input type="text" id="edResQueries" class="input-field" value="${esc((cur.search_queries || []).join(', '))}" />
      </div>
      <div class="form-row">
        <label class="field-label">Ключевые навыки (через запятую)</label>
        <textarea id="edResSkills" class="input-textarea" rows="3">${esc((cur.skills || []).join(', '))}</textarea>
      </div>
      <div class="form-row">
        <label class="field-label">О себе</label>
        <textarea id="edResSummary" class="input-textarea" rows="4">${esc(cur.summary || '')}</textarea>
      </div>
      <label class="inline-check" style="margin-bottom:16px;">
        <input type="checkbox" id="edResActive" ${cur.is_active ? 'checked' : ''} />
        <span>Участвует в автоматическом ИИ-мэтчинге вакансий</span>
      </label>
      <div style="display:flex;gap:10px;">
        <button class="btn btn-coral" id="btnSaveResumeEdit">💾 Сохранить резюме</button>
      </div>
    `;

    document.getElementById('btnCancelResumeEdit').addEventListener('click', () => {
      state.resumeEditMode = false;
      renderResumesTab();
    });

    document.getElementById('btnSaveResumeEdit').addEventListener('click', async () => {
      const splitComma = (s) => s.split(',').map((x) => x.trim()).filter(Boolean);
      try {
        const updated = await api(`/api/resumes/${encodeURIComponent(cur.slug)}`, {
          method: 'PUT',
          body: JSON.stringify({
            title: document.getElementById('edResTitle').value.trim(),
            short_label: document.getElementById('edResLabel').value.trim(),
            target_roles: splitComma(document.getElementById('edResRoles').value),
            search_queries: splitComma(document.getElementById('edResQueries').value),
            skills: splitComma(document.getElementById('edResSkills').value),
            summary: document.getElementById('edResSummary').value.trim(),
            is_active: document.getElementById('edResActive').checked,
            experience: cur.experience,
          }),
        });
        const idx = state.resumes.findIndex((r) => r.slug === cur.slug);
        if (idx >= 0) state.resumes[idx] = updated;
        state.resumeEditMode = false;
        renderResumesTab();
        populateResumeFilterDropdown();
        renderDashboard();
        toast('Резюме обновлено!');
      } catch (e) {
        toast(e.message, 'err');
      }
    });
    return;
  }

  const rev = cur.ai_review;
  const reviewHtml = rev
    ? `
      <div class="review-box">
        <div class="card-head-row">
          <div>
            <div class="micro-label">ИИ-ПРОЖАРКА РЕЗЮМЕ (${rev.generated_by === 'llm' ? 'LLM' : 'ATS-АУДИТ'})</div>
            <strong>Оценка готовности: ${rev.overall_score}/100</strong>
          </div>
          <span class="badge badge-salary">${rev.overall_score}%</span>
        </div>
        <p class="card-sub mt-6">${esc(rev.summary_tip || '')}</p>
        <div class="pros-cons-grid">
          <div>
            <strong style="font-size:12px;color:var(--green);">✓ Сильные стороны</strong>
            <ul class="pc-list">${(rev.strengths || []).map((s) => `<li>${esc(s)}</li>`).join('')}</ul>
          </div>
          <div>
            <strong style="font-size:12px;color:var(--accent);">↑ Что усилить</strong>
            <ul class="pc-list">${(rev.improvements || []).map((s) => `<li>${esc(s)}</li>`).join('')}</ul>
          </div>
        </div>
        ${(rev.ats_keywords_to_add || []).length ? `
          <div class="mt-12">
            <strong style="font-size:12px;">Рекомендуемые ATS-ключевые слова:</strong>
            <div class="vac-tags mt-6">${rev.ats_keywords_to_add.map((k) => `<span class="skill-tag">${esc(k)}</span>`).join('')}</div>
          </div>` : ''}
      </div>
    `
    : '';

  const cand = getCandidateProfile();
  const fmts = (cand.preferred_work_formats || ['remote', 'hybrid', 'office']).map((f) => WORK_FMT_LABELS[f] || f).join(' / ');
  const kpis = [
    [`${cand.experience_years || '2'}+ лет`, 'Опыт работы'],
    [(cur.skills || []).slice(0, 3).join(' · ') || cur.short_label, 'Ключевой стек'],
    [`${(cur.skills || []).length} навыков`, 'ATS-компетенции'],
    [fmts || 'Любой формат', `Английский ${(cand.english_level || 'B2').toUpperCase()}`],
  ];
  const contactLine = [cand.city ? `${cand.city} (${fmts})` : fmts, cand.phone, cand.telegram, cand.email].filter(Boolean).join(' · ');

  detailCol.innerHTML = `
    <div class="cv-header-card">
      <img class="cv-portrait" src="/api/profile/photo?t=${Date.now()}" alt="${esc(cand.full_name)}" />
      <div style="flex:1;min-width:0;">
        <div class="vac-badges" style="margin-bottom:8px;">
          <span class="badge badge-resume" style="background:${esc(cur.color)}">${esc(cur.short_label)}</span>
          <span class="badge ${cur.is_active ? 'badge-salary' : 'badge-neutral'}">${cur.is_active ? 'Активно в подборе' : 'Отключено'}</span>
          <span class="badge badge-neutral">ATS-ready CV</span>
        </div>
        <h2 style="margin:0 0 4px;font-size:20px;">${esc(cand.full_name || 'Кандидат')} · ${esc(cur.title)}</h2>
        <div class="muted-text" style="margin-bottom:12px;">${esc(contactLine || 'Укажите контакты в Настройки → 00 · Ваш профиль')}</div>
        <div style="display:flex;gap:7px;flex-wrap:wrap;">
          <a class="btn btn-coral btn-sm" href="/api/resumes/${encodeURIComponent(cur.slug)}/cv.pdf" download>Скачать PDF</a>
          <a class="btn btn-dark btn-sm" href="/api/resumes/${encodeURIComponent(cur.slug)}/cv.html" target="_blank" rel="noopener">Открыть CV (A4) ↗</a>
          <button class="btn btn-soft btn-sm" id="btnRoastResume">Аудит резюме</button>
          <button class="btn btn-outline btn-sm" id="btnSearchByResume">Найти вакансии</button>
          <button class="btn btn-outline btn-sm" id="btnEditResume">Редактировать</button>
          <button class="btn btn-outline btn-sm" id="btnCopyResumeText">Копировать текст</button>
        </div>
      </div>
    </div>

    <div class="cv-kpi-grid">
      ${kpis.map(([val, lbl]) => `
        <div class="cv-kpi-tile">
          <div class="cv-kpi-val">${esc(val)}</div>
          <div class="cv-kpi-lbl">${esc(lbl)}</div>
        </div>
      `).join('')}
    </div>

    ${reviewHtml}

    <div class="mt-12">
      <div class="micro-label">О СЕБЕ</div>
      <p style="margin:0;line-height:1.6;">${esc(cur.summary)}</p>
    </div>

    <div class="mt-12">
      <div class="micro-label">КЛЮЧЕВЫЕ НАВЫКИ</div>
      <div class="vac-tags">${(cur.skills || []).map((s) => `<span class="skill-tag">${esc(s)}</span>`).join('')}</div>
    </div>

    <div class="mt-12">
      <div class="micro-label">ОПЫТ РАБОТЫ И ПРОЕКТЫ</div>
      ${(cur.experience || [])
        .map(
          (ex) => `
          <div class="exp-card">
            <div class="exp-head">
              <strong>${esc(ex.role)} — ${esc(ex.company)}</strong>
              <span class="muted-text">${esc(ex.period || '')}</span>
            </div>
            <ul class="exp-bullets">${(ex.bullets || []).map((b) => `<li>${esc(b)}</li>`).join('')}</ul>
          </div>
        `
        )
        .join('')}
    </div>
  `;

  document.getElementById('btnSearchByResume').addEventListener('click', () => {
    const q = (cur.search_queries && cur.search_queries[0]) || cur.short_label;
    document.getElementById('filterSearch').value = q;
    switchTab('vacancies');
    searchVacancies(1);
  });

  document.getElementById('btnEditResume').addEventListener('click', () => {
    state.resumeEditMode = true;
    renderResumesTab();
  });

  document.getElementById('btnCopyResumeText').addEventListener('click', () => {
    navigator.clipboard.writeText(cur.full_text || cur.summary || '');
    toast('Полный текст резюме скопирован!');
  });

  document.getElementById('btnRoastResume').addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    btn.textContent = '⏳ ИИ анализирует…';
    try {
      const review = await api(`/api/resumes/${encodeURIComponent(cur.slug)}/review`, {
        method: 'POST',
        body: JSON.stringify({ use_llm: true }),
      });
      cur.ai_review = review;
      renderResumesTab();
      toast(review.llm_note || 'ИИ-прожарка резюме готова!');
    } catch (e) {
      toast(e.message, 'err');
      btn.disabled = false;
      btn.textContent = '🔥 ИИ-прожарка';
    }
  });
}

// ---------------- Tab 5: Settings ----------------

function renderSettingsTab() {
  const s = state.settings || {};
  const cand = getCandidateProfile();

  // 00: Candidate Profile
  const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v || ''; };
  setVal('profFullName', cand.full_name);
  setVal('profFullNameEn', cand.full_name_en);
  setVal('profHeadline', cand.role_headline);
  setVal('profCity', cand.city);
  setVal('profTargetCities', (cand.target_cities || []).join(', '));
  setVal('profEnglish', cand.english_level || 'B2');
  setVal('profTargetGrades', (cand.target_grades || ['intern', 'junior', 'middle']).join(', '));
  setVal('profEmail', cand.email);
  setVal('profPhone', cand.phone);
  setVal('profTelegram', cand.telegram);
  setVal('profGithub', cand.github_url || (cand.portfolio_links && cand.portfolio_links[0]) || '');
  setVal('profEducation', cand.education);
  setVal('profCourses', cand.courses);
  setVal('profLanguages', cand.languages);
  setVal('profExpYears', cand.experience_years);
  setVal('profSalaryExp', cand.salary_expectation);
  setCheckedValues('profWorkFormats', cand.preferred_work_formats || ['remote', 'hybrid', 'office']);
  const photoPrev = document.getElementById('profilePhotoPreview');
  if (photoPrev) photoPrev.src = `/api/profile/photo?t=${Date.now()}`;

  document.getElementById('setAiFilterRules').value = s.ai_filter_rules || '';
  document.getElementById('setStopKeywords').value = (s.stop_keywords || []).join(', ');
  document.getElementById('setMinScore').value = String(s.min_match_score || 60);
  document.getElementById('minScoreVal').textContent = `${s.min_match_score || 60}%`;
  document.getElementById('setDefaultTone').value = s.default_tone || 'balanced';
  document.getElementById('setAutoLetter').checked = Boolean(s.auto_generate_letter);
  const setPortUrl = document.getElementById('setPortfolioDocUrl');
  if (setPortUrl) setPortUrl.value = s.portfolio_doc_url || '';
  renderPortfolioDocUrlBox();

  document.getElementById('setProxyUrl').value = s.proxy_url || '';
  document.getElementById('setAiProvider').value = s.ai_provider || 'ollama';
  document.getElementById('setOllamaUrl').value = s.ollama_url || 'http://127.0.0.1:11434';
  document.getElementById('setOpenaiBase').value = s.openai_base_url || 'https://api.openai.com/v1';
  document.getElementById('setOpenaiModel').value = s.openai_model || 'gpt-4o-mini';
  document.getElementById('setOpenaiKey').value = s.openai_api_key || '';
  document.getElementById('setHuntUseLlm').checked = Boolean(s.hunt_use_llm);
  document.getElementById('setHuntLimit').value = String(s.hunt_limit_per_preset || 10);
  document.getElementById('setHuntInterval').value = String(s.hunt_interval_minutes || 0);

  document.getElementById('setSmtpHost').value = s.smtp_host || 'smtp.gmail.com';
  document.getElementById('setSmtpPort').value = String(s.smtp_port || 465);
  document.getElementById('setSmtpUser').value = s.smtp_user || '';
  document.getElementById('setSmtpPass').value = s.smtp_password || '';
  document.getElementById('setSmtpFromName').value = s.smtp_from_name || cand.full_name || '';
  document.getElementById('setEmailDailyLimit').value = String(s.email_daily_limit || 20);
  const smtpBox = document.getElementById('smtpStatusBox');
  if (smtpBox) {
    smtpBox.textContent = s.smtp_password_set
      ? `Пароль приложения сохранён для ${s.smtp_user || 'SMTP'} · отправлено сегодня: ${state.stats.emails_sent_today || 0}/${s.email_daily_limit || 20}`
      : 'Пароль приложения ещё не указан — можно отправлять вручную через «Открыть в Gmail ↗» или подключить SMTP';
  }

  // Telegram 3 modes
  const tg = state.telegram || {};
  const botTokEl = document.getElementById('setTgBotToken');
  if (botTokEl) botTokEl.value = s.tg_bot_token || '';
  const botBox = document.getElementById('tgBotStatusBox');
  const botBadge = document.getElementById('tgBotBadge');
  const botLink = document.getElementById('tgBotStartLink');
  if (tg.bot_username && botLink) {
    botLink.href = `https://t.me/${tg.bot_username}?start=workhunter`;
    botLink.textContent = `Открыть @${tg.bot_username} → /start ↗`;
  }
  if (botBox) {
    if (tg.bot_connected) {
      botBox.className = 'status-box ok';
      botBox.textContent = `✓ Бот @${tg.bot_username || 'WorkHunter'} подключён (chat_id: ${tg.bot_chat_id}). Единые пакеты (CV PDF + Портфолио PDF + чистое письмо) готовы к пересылке HR!`;
      if (botBadge) botBadge.textContent = `Подключён @${tg.bot_username || 'Bot'} ✓`;
    } else if (tg.bot_configured) {
      botBox.className = 'status-box';
      botBox.textContent = `Токен сохранён (@${tg.bot_username || 'бот'}) — откройте бота, нажмите /start и затем кнопку «2. Определить мой чат».`;
      if (botBadge) botBadge.textContent = 'Нужен /start';
    } else {
      botBox.className = 'status-box';
      botBox.textContent = 'Бот ещё не подключён — создайте за 30 секунд у @BotFather (работает без my.telegram.org!).';
      if (botBadge) botBadge.textContent = '30 сек · без my.telegram.org';
    }
  }

  document.getElementById('setTgApiId').value = s.tg_api_id || '';
  document.getElementById('setTgApiHash').value = s.tg_api_hash || '';
  document.getElementById('setTgPhone').value = s.tg_phone || '';
  document.getElementById('setTgDailyLimit').value = String(s.tg_daily_limit || 12);
  document.getElementById('setTgChannels').value = (s.tg_channels || []).join(', ');
  const tgBox = document.getElementById('tgStatusBox');
  if (tgBox) {
    if (tg.mtproto_connected) {
      tgBox.className = 'status-box ok';
      tgBox.textContent = `✓ MTProto подключён (${(tg.user && (tg.user.username || tg.user.first_name)) || 'OK'}) · отправлено сегодня: ${tg.sent_today || 0}/${tg.daily_limit || 12}`;
    } else {
      tgBox.className = 'status-box';
      tgBox.textContent = tg.error || 'MTProto не подключён (необязателен: Способ 1 и Способ 2 выше работают без my.telegram.org)';
    }
  }

  // Populate Ollama models
  const modelSel = document.getElementById('setOllamaModel');
  const models = (state.ollama && state.ollama.models && state.ollama.models.length)
    ? state.ollama.models
    : ['qwen2.5:3b', 'qwen2.5:7b'];
  modelSel.innerHTML = models
    .map((m) => `<option value="${esc(m)}" ${m === s.ollama_model ? 'selected' : ''}>${esc(m)}</option>`)
    .join('');

  toggleProviderFields();

  const olBox = document.getElementById('ollamaStatusBox');
  const olGuide = document.getElementById('ollamaSetupGuide');
  if (state.ollama && state.ollama.available) {
    olBox.className = 'status-box ok';
    olBox.textContent = `✓ Локальная Ollama онлайн (${state.ollama.url}) · Модели: ${state.ollama.models.join(', ') || 'установите qwen2.5:3b'}`;
    if (olGuide) olGuide.style.display = state.ollama.models.length ? 'none' : 'block';
  } else {
    olBox.className = 'status-box';
    olBox.textContent = `Локальная Ollama не запущена на ${s.ollama_url || '127.0.0.1:11434'} — работает быстрый локальный скоринг (<5 мс). Установите Ollama по инструкции ниже для глубокого ИИ-анализа и генерации писем.`;
    if (olGuide) olGuide.style.display = 'block';
  }

  renderSettingsPresets();
  renderSyncProgress();
  loadOpenSources();
}

// ---------------- Own Open-Sources Manager & Sync ----------------

async function loadOpenSources() {
  const kind = document.getElementById('srcFilterKind')?.value || 'all';
  const q = document.getElementById('srcSearchInput')?.value?.trim() || '';
  const params = new URLSearchParams();
  if (kind && kind !== 'all') params.set('kind', kind);
  if (q) params.set('q', q);
  try {
    const res = await api(`/api/sources?${params.toString()}`);
    state.openSources = res.items || [];
    state.openSourcesStats = res.stats || state.openSourcesStats;
    state.syncStatus = res.sync_status || state.syncStatus;
    renderOpenSourcesPanel();
    renderSidebarStatus();
    renderDashboard();
  } catch (e) {
    const box = document.getElementById('openSourcesList');
    if (box) box.innerHTML = `<div class="muted-text" style="padding:10px;">Ошибка загрузки источников: ${esc(e.message)}</div>`;
  }
}

function renderOpenSourcesPanel() {
  const os = state.openSourcesStats || {};
  const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = String(v); };
  setTxt('srcKpiActive', os.active || 0);
  setTxt('srcKpiTg', os.telegram_channels || 0);
  setTxt('srcKpiGamedev', os.gamedev_sources || 0);
  setTxt('srcKpiCis', os.cis_sources || 0);
  setTxt('srcKpiStartups', os.startup_sources || 0);
  setTxt('srcKpiAts', os.ats_boards || 0);
  setTxt('srcKpiVacs', os.own_vacancies_indexed || 0);

  const listEl = document.getElementById('openSourcesList');
  if (!listEl) return;
  if (!state.openSources.length) {
    listEl.innerHTML = `<div class="muted-text" style="padding:12px;">Источники по фильтру не найдены.</div>`;
    return;
  }
  const kindLabels = {
    telegram_web: 'TG',
    gamedev_board: '🎮 GameDev',
    cis_board: '🌍 СНГ',
    startup_board: '🚀 Стартап',
    ru_company: 'РФ API',
    ru_board: 'РФ IT',
    global_board: 'Global',
    ats_greenhouse: 'Greenhouse',
    ats_ashby: 'Ashby',
    ats_lever: 'Lever',
    ats_smartrecruiters: 'SmartRecruiters',
    ats_workable: 'Workable',
    ats_recruitee: 'Recruitee',
    rss_feed: 'RSS',
  };
  listEl.innerHTML = state.openSources
    .map((src) => {
      const kLbl = kindLabels[src.kind] || src.kind;
      const stDot = src.last_status === 'ok' ? '✓' : (src.last_status === 'error' ? '!' : '•');
      const vacHint = src.vacancies_count > 0 ? `${src.vacancies_count} вак.` : (src.last_synced_at ? '0 вак.' : 'не синхр.');
      return `
        <div class="source-row-item">
          <label class="source-row-left">
            <input type="checkbox" data-toggle-src="${src.id}" ${src.is_active ? 'checked' : ''} />
            <span class="badge badge-neutral" style="font-size:10.5px;">${esc(kLbl)}</span>
            <span style="font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(src.url || src.identifier)}">${esc(src.name)}</span>
          </label>
          <div class="source-row-meta">
            <span title="${esc(src.last_error || '')}">${stDot} ${esc(vacHint)}</span>
            ${src.url ? `<a href="${esc(src.url)}" target="_blank" rel="noopener" class="btn-link sm">↗</a>` : ''}
            <button type="button" class="btn btn-outline btn-xs" data-del-src="${src.id}" title="Удалить источник">✕</button>
          </div>
        </div>`;
    })
    .join('');
}

function renderSyncProgress() {
  const ss = state.syncStatus || {};
  const running = Boolean(ss.is_running);
  const panel = document.getElementById('sourcesSyncPanel');
  const btnFast = document.getElementById('btnSyncSourcesFast');
  const btnGamedev = document.getElementById('btnSyncSourcesGamedev');
  const btnCis = document.getElementById('btnSyncSourcesCis');
  const btnStartups = document.getElementById('btnSyncSourcesStartups');
  const btnAll = document.getElementById('btnSyncSourcesAll');
  const btnAts = document.getElementById('btnSyncSourcesAts');
  const btnStop = document.getElementById('btnSyncSourcesStop');
  const btnDash = document.getElementById('btnDashSyncFast');
  if (btnFast) btnFast.disabled = running;
  if (btnGamedev) btnGamedev.disabled = running;
  if (btnCis) btnCis.disabled = running;
  if (btnStartups) btnStartups.disabled = running;
  if (btnAll) btnAll.disabled = running;
  if (btnAts) btnAts.disabled = running;
  if (btnStop) btnStop.style.display = running ? 'inline-flex' : 'none';
  if (btnDash) {
    btnDash.disabled = running;
    btnDash.textContent = running ? `⏳ Синхронизация (${ss.current || 0}/${ss.total || 0})…` : '🔄 Обновить базу';
  }
  if (!panel) return;
  if (!running && !(ss.events && ss.events.length)) {
    panel.style.display = 'none';
    return;
  }
  panel.style.display = 'block';
  const pct = ss.total > 0 ? Math.min(100, Math.round((ss.current / ss.total) * 100)) : (running ? 10 : 100);
  document.getElementById('srcSyncTitle').textContent = running ? `⏳ Синхронизация базы (${ss.scope})…` : '✓ Синхронизация завершена';
  document.getElementById('srcSyncCounters').textContent = `${ss.current || 0} / ${ss.total || 0} ист. · Вакансий: ${ss.saved || 0} · Подходит: ${ss.matched || 0} · В «Подготовлено»: +${ss.prepared_added || 0}`;
  document.getElementById('srcSyncFill').style.width = `${pct}%`;
  document.getElementById('srcSyncCurrent').textContent = running && ss.current_source ? `Обходим: ${ss.current_source}` : '';
  document.getElementById('srcSyncEvents').innerHTML = (ss.events || [])
    .slice(0, 10)
    .map((ev) => `<div class="batch-ev-row"><span class="batch-ev-dot ${esc(ev.kind)}"></span><strong>${esc(ev.title)}</strong> <span class="muted-text">— ${esc(ev.detail)}</span></div>`)
    .join('');
}

async function startSourcesSync(scope = 'fast') {
  try {
    const res = await api('/api/sources/sync', {
      method: 'POST',
      body: JSON.stringify({ scope, auto_prepare: true }),
    });
    if (res.started) {
      state.syncStatus = res.status;
      renderSyncProgress();
      toast(`Запущена синхронизация открытой базы (${res.total} источников)…`);
      startSyncPolling();
    } else {
      toast(res.message || 'Не удалось запустить синхронизацию', 'err');
    }
  } catch (e) {
    toast(e.message, 'err');
  }
}

function startSyncPolling() {
  if (state.syncPollTimer) clearInterval(state.syncPollTimer);
  state.syncPollTimer = setInterval(async () => {
    try {
      const data = await api('/api/sources/sync/status');
      const wasRunning = state.syncStatus.is_running;
      state.syncStatus = data.status || {};
      state.openSourcesStats = data.open_sources_stats || state.openSourcesStats;
      state.stats = data.stats || state.stats;
      renderSyncProgress();
      renderSidebarStatus();
      renderDashboard();
      if (wasRunning && !state.syncStatus.is_running) {
        clearInterval(state.syncPollTimer);
        state.syncPollTimer = null;
        toast(`Синхронизация завершена! Загружено: ${state.syncStatus.saved || 0} · В «Подготовлено»: +${state.syncStatus.prepared_added || 0}`);
        if (state.tab === 'settings') loadOpenSources();
      }
    } catch {}
  }, 1400);
}

async function stopSourcesSync() {
  try {
    await api('/api/sources/sync/stop', { method: 'POST' });
    toast('Останавливаем синхронизацию…');
  } catch (e) {
    toast(e.message, 'err');
  }
}

function toggleProviderFields() {
  const p = document.getElementById('setAiProvider').value;
  document.getElementById('ollamaFields').style.display = p === 'ollama' ? 'grid' : 'none';
  document.getElementById('openaiFields').style.display = p === 'openai' ? 'block' : 'none';
}

function renderSettingsPresets() {
  const el = document.getElementById('settingsPresetsList');
  el.innerHTML = state.presets
    .map(
      (p) => `
      <div class="preset-row">
        <div>
          <label class="inline-check">
            <input type="checkbox" data-toggle-preset="${p.id}" ${p.is_active ? 'checked' : ''} />
            <span><strong>${esc(p.name)}</strong> · запрос «${esc(p.search)}» · ${esc((p.sources || []).join(', '))}</span>
          </label>
        </div>
        <button class="btn btn-outline btn-xs" data-del-preset="${p.id}">Удалить</button>
      </div>
    `
    )
    .join('');
}

async function saveSettings() {
  const stopWords = document.getElementById('setStopKeywords').value
    .split(',')
    .map((x) => x.trim().toLowerCase())
    .filter(Boolean);

  const prevCand = getCandidateProfile();
  const githubVal = (document.getElementById('profGithub')?.value || '').trim();
  const profFormats = getCheckedValues('profWorkFormats');
  const candidate_profile = {
    ...prevCand,
    full_name: (document.getElementById('profFullName')?.value || '').trim() || prevCand.full_name,
    full_name_en: (document.getElementById('profFullNameEn')?.value || '').trim(),
    role_headline: (document.getElementById('profHeadline')?.value || '').trim(),
    city: (document.getElementById('profCity')?.value || '').trim(),
    target_cities: (document.getElementById('profTargetCities')?.value || '').split(',').map((x) => x.trim()).filter(Boolean),
    preferred_work_formats: profFormats.length ? profFormats : ['remote', 'hybrid', 'office'],
    english_level: document.getElementById('profEnglish')?.value || 'B2',
    target_grades: (document.getElementById('profTargetGrades')?.value || '').split(',').map((x) => x.trim().toLowerCase()).filter(Boolean),
    email: (document.getElementById('profEmail')?.value || '').trim(),
    phone: (document.getElementById('profPhone')?.value || '').trim(),
    telegram: (document.getElementById('profTelegram')?.value || '').trim(),
    github_url: githubVal,
    portfolio_links: githubVal ? [githubVal] : [],
    education: (document.getElementById('profEducation')?.value || '').trim(),
    courses: (document.getElementById('profCourses')?.value || '').trim(),
    languages: (document.getElementById('profLanguages')?.value || '').trim(),
    experience_years: (document.getElementById('profExpYears')?.value || '').trim(),
    salary_expectation: (document.getElementById('profSalaryExp')?.value || '').trim(),
    is_demo_template: false,
  };

  const payload = {
    candidate_profile,
    ai_filter_rules: document.getElementById('setAiFilterRules').value,
    stop_keywords: stopWords,
    min_match_score: Number(document.getElementById('setMinScore').value),
    default_tone: document.getElementById('setDefaultTone').value,
    auto_generate_letter: document.getElementById('setAutoLetter').checked,
    portfolio_doc_url: document.getElementById('setPortfolioDocUrl')?.value?.trim() || (state.settings?.portfolio_doc_url || ''),
    proxy_url: document.getElementById('setProxyUrl').value.trim(),
    ai_provider: document.getElementById('setAiProvider').value,
    ollama_url: document.getElementById('setOllamaUrl').value.trim(),
    ollama_model: document.getElementById('setOllamaModel').value,
    openai_base_url: document.getElementById('setOpenaiBase').value.trim(),
    openai_model: document.getElementById('setOpenaiModel').value.trim(),
    openai_api_key: document.getElementById('setOpenaiKey').value.trim(),
    hunt_use_llm: document.getElementById('setHuntUseLlm').checked,
    hunt_limit_per_preset: Number(document.getElementById('setHuntLimit').value) || 10,
    hunt_interval_minutes: Number(document.getElementById('setHuntInterval').value) || 0,
    smtp_host: document.getElementById('setSmtpHost').value.trim(),
    smtp_port: Number(document.getElementById('setSmtpPort').value) || 465,
    smtp_user: document.getElementById('setSmtpUser').value.trim(),
    smtp_password: document.getElementById('setSmtpPass').value.trim(),
    smtp_from_name: document.getElementById('setSmtpFromName').value.trim(),
    email_daily_limit: Number(document.getElementById('setEmailDailyLimit').value) || 20,
    tg_bot_token: document.getElementById('setTgBotToken')?.value.trim() || '',
    tg_api_id: document.getElementById('setTgApiId').value.trim(),
    tg_api_hash: document.getElementById('setTgApiHash').value.trim(),
    tg_phone: document.getElementById('setTgPhone').value.trim(),
    tg_daily_limit: Number(document.getElementById('setTgDailyLimit').value) || 12,
    tg_channels: document.getElementById('setTgChannels').value.split(',').map((x) => x.trim().replace(/^@/, '')).filter(Boolean),
  };

  try {
    state.settings = await api('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    state.ollama = await api('/api/integrations/ollama-status');
    state.telegram = await api('/api/telegram/status');
    renderSidebarStatus();
    renderDashboard();
    renderSettingsTab();
    toast('Настройки сохранены!');
  } catch (e) {
    toast(`Ошибка сохранения: ${e.message}`, 'err');
  }
}

// ---------------- Global Event Listeners ----------------

function bindEvents() {
  // Activation Gate form (Telegram channel codeword)
  document.getElementById('activationForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const inp = document.getElementById('activationCodeInput');
    const errBox = document.getElementById('activationErrorBox');
    const btn = document.getElementById('btnActivateSubmit');
    const code = (inp?.value || '').trim();
    if (!code) return;
    if (errBox) errBox.style.display = 'none';
    if (btn) { btn.disabled = true; btn.textContent = '⏳ Проверка…'; }
    try {
      const res = await api('/api/activation/verify', {
        method: 'POST',
        body: JSON.stringify({ code }),
      });
      if (res.ok && res.activated) {
        state.activated = true;
        hideActivationOverlay();
        toast(res.message || 'Доступ активирован!');
        await bootstrap();
      } else {
        if (errBox) {
          errBox.textContent = res.error || 'Неверный код доступа';
          errBox.style.display = 'block';
        }
      }
    } catch (err) {
      if (errBox) {
        errBox.textContent = err.message;
        errBox.style.display = 'block';
      }
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '🔓 Активировать доступ'; }
    }
  });

  // Candidate pill opens Profile settings
  document.getElementById('sidebarCandidatePill')?.addEventListener('click', () => {
    switchTab('settings');
    setTimeout(() => document.getElementById('sec-profile')?.scrollIntoView({ behavior: 'smooth' }), 60);
  });

  // Profile photo upload & remove (zero-dependency base64 JSON)
  document.getElementById('profilePhotoInput')?.addEventListener('change', async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      toast('Файл слишком большой (максимум 5 МБ)', 'err');
      e.target.value = '';
      return;
    }
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error('Не удалось прочитать файл'));
        reader.readAsDataURL(file);
      });
      await api('/api/profile/photo', {
        method: 'POST',
        body: JSON.stringify({ data_url: dataUrl }),
      });
      const ts = Date.now();
      const sImg = document.getElementById('sidebarCandidatePhoto');
      const pImg = document.getElementById('profilePhotoPreview');
      if (sImg) sImg.src = `/api/profile/photo?t=${ts}`;
      if (pImg) pImg.src = `/api/profile/photo?t=${ts}`;
      toast('Фотография обновлена!');
    } catch (err) {
      toast(err.message, 'err');
    } finally {
      e.target.value = '';
    }
  });

  document.getElementById('btnRemoveProfilePhoto')?.addEventListener('click', async () => {
    try {
      await api('/api/profile/photo', { method: 'DELETE' });
      const ts = Date.now();
      const sImg = document.getElementById('sidebarCandidatePhoto');
      const pImg = document.getElementById('profilePhotoPreview');
      if (sImg) sImg.src = `/api/profile/photo?t=${ts}`;
      if (pImg) pImg.src = `/api/profile/photo?t=${ts}`;
      toast('Фото сброшено на стандартный аватар');
    } catch (err) {
      toast(err.message, 'err');
    }
  });

  // Live Ollama check button
  document.getElementById('btnCheckOllama')?.addEventListener('click', async () => {
    try {
      await api('/api/settings', {
        method: 'PUT',
        body: JSON.stringify({ ollama_url: document.getElementById('setOllamaUrl').value.trim() }),
      });
      state.ollama = await api('/api/integrations/ollama-status');
      renderSidebarStatus();
      renderSettingsTab();
      toast(state.ollama.available ? `Ollama онлайн (${state.ollama.models.length} мод.)` : 'Ollama не отвечает — проверьте, что она запущена', state.ollama.available ? 'ok' : 'err');
    } catch (err) {
      toast(err.message, 'err');
    }
  });

  // Main sidebar navigation
  document.getElementById('mainNav').addEventListener('click', (e) => {
    const btn = e.target.closest('.nav-item');
    if (btn) switchTab(btn.dataset.tab);
  });

  // Story cards & buttons with data-nav
  document.addEventListener('click', (e) => {
    const navEl = e.target.closest('[data-nav]');
    if (navEl) switchTab(navEl.dataset.nav);

    const qt = e.target.closest('[data-quick-query]');
    if (qt) {
      document.getElementById('filterSearch').value = qt.dataset.quickQuery;
      switchTab('vacancies');
      searchVacancies(1);
    }
  });

  // Theme toggles
  document.getElementById('themeToggleBtn').addEventListener('click', () => {
    const cur = document.documentElement.getAttribute('data-theme');
    const next = cur === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    api('/api/settings', { method: 'PUT', body: JSON.stringify({ theme: next }) }).catch(() => {});
  });

  document.querySelectorAll('.theme-card').forEach((c) => {
    c.addEventListener('click', () => {
      applyTheme(c.dataset.themeChoice);
      api('/api/settings', { method: 'PUT', body: JSON.stringify({ theme: c.dataset.themeChoice }) }).catch(() => {});
    });
  });

  // Dashboard controls
  document.getElementById('dashSourcePills').addEventListener('click', (e) => {
    const btn = e.target.closest('.source-pill');
    if (!btn) return;
    document.querySelectorAll('#dashSourcePills .source-pill').forEach((p) => p.classList.remove('active'));
    btn.classList.add('active');
    state.dashSource = btn.dataset.source;
    renderDashboard();
  });

  // Выбор количества вакансий для ИИ-охоты + чекбокс hh.ru в конце
  const qtyChipsEl = document.getElementById('huntQtyChips');
  if (qtyChipsEl) {
    qtyChipsEl.addEventListener('click', (e) => {
      const btn = e.target.closest('.hunt-qty-chip');
      if (!btn) return;
      const val = Number(btn.dataset.huntQty) || 20;
      state.huntMaxVacancies = val;
      localStorage.setItem('wh_hunt_max', String(val));
      document.getElementById('huntMaxVacancies').value = String(val);
      renderDashboard();
    });
  }
  const qtyInputEl = document.getElementById('huntMaxVacancies');
  if (qtyInputEl) {
    qtyInputEl.addEventListener('change', (e) => {
      const val = Math.max(1, Math.min(200, Number(e.target.value) || 20));
      state.huntMaxVacancies = val;
      e.target.value = String(val);
      localStorage.setItem('wh_hunt_max', String(val));
      renderDashboard();
    });
  }
  const globChkEl = document.getElementById('huntIncludeGlobal');
  if (globChkEl) {
    globChkEl.addEventListener('change', (e) => {
      state.huntIncludeGlobal = e.target.checked;
      localStorage.setItem('wh_hunt_global', String(e.target.checked));
    });
  }
  document.getElementById('btnDashSyncFast')?.addEventListener('click', () => startSourcesSync('fast'));
  const modeSegEl = document.getElementById('huntModeSeg');
  if (modeSegEl) {
    modeSegEl.addEventListener('click', (e) => {
      const btn = e.target.closest('.hunt-mode-btn');
      if (!btn) return;
      state.huntUseLlm = btn.dataset.huntLlm === 'true';
      localStorage.setItem('wh_hunt_llm', String(state.huntUseLlm));
      renderDashboard();
    });
  }
  const formatChipsEl = document.getElementById('huntFormatChips');
  if (formatChipsEl) {
    formatChipsEl.querySelectorAll('.hunt-grade-chip').forEach((b) => {
      b.classList.toggle('active', b.dataset.huntFormat === state.huntFormatFilter);
    });
    formatChipsEl.addEventListener('click', (e) => {
      const btn = e.target.closest('.hunt-grade-chip');
      if (!btn) return;
      state.huntFormatFilter = btn.dataset.huntFormat || 'all';
      localStorage.setItem('wh_hunt_format', state.huntFormatFilter);
      formatChipsEl.querySelectorAll('.hunt-grade-chip').forEach((b) => b.classList.toggle('active', b === btn));
    });
  }
  const huntCityEl = document.getElementById('huntCityFilter');
  if (huntCityEl) {
    huntCityEl.value = state.huntCityFilter || '';
    huntCityEl.addEventListener('input', (e) => {
      state.huntCityFilter = e.target.value.trim();
      localStorage.setItem('wh_hunt_city', state.huntCityFilter);
    });
  }
  const gradeChipsEl = document.getElementById('huntGradeChips');
  if (gradeChipsEl) {
    gradeChipsEl.addEventListener('click', (e) => {
      const btn = e.target.closest('.hunt-grade-chip');
      if (!btn) return;
      state.huntGradeFilter = btn.dataset.huntGrade || 'all';
      localStorage.setItem('wh_hunt_grade', state.huntGradeFilter);
      renderDashboard();
    });
  }

  // Быстрый фильтр грейда в ленте «Вакансии»
  const feedQGrades = document.getElementById('feedQuickGrades');
  if (feedQGrades) {
    feedQGrades.addEventListener('click', (e) => {
      const btn = e.target.closest('.qgrade-chip');
      if (!btn) return;
      const g = btn.dataset.qgrade || 'all';
      feedQGrades.querySelectorAll('.qgrade-chip').forEach((b) => b.classList.toggle('active', b === btn));
      if (g === 'all') setCheckedValues('filterGrade', []);
      else if (g === 'junior_all') setCheckedValues('filterGrade', ['trainee', 'junior']);
      else if (g === 'junior') setCheckedValues('filterGrade', ['junior']);
      else if (g === 'middle') setCheckedValues('filterGrade', ['middle']);
      else if (g === 'senior') setCheckedValues('filterGrade', ['senior']);
      searchVacancies(1);
    });
  }

  // Быстрый выбор города в фильтрах вакансий
  const filterCityChips = document.getElementById('filterCityChips');
  if (filterCityChips) {
    filterCityChips.addEventListener('click', (e) => {
      const btn = e.target.closest('.city-chip');
      if (!btn) return;
      const city = btn.dataset.city || '';
      const inp = document.getElementById('filterCity');
      if (inp) inp.value = city;
      filterCityChips.querySelectorAll('.city-chip').forEach((b) => b.classList.toggle('active', b === btn));
      searchVacancies(1);
    });
  }

  // Портфолио: переключение Дашборд / Презентация + слайдер + экспорт PDF
  const portModeSeg = document.getElementById('portfolioModeSeg');
  if (portModeSeg) {
    portModeSeg.addEventListener('click', (e) => {
      const btn = e.target.closest('.port-mode-btn');
      if (!btn) return;
      state.portfolioMode = btn.dataset.portMode || 'dashboard';
      portModeSeg.querySelectorAll('.port-mode-btn').forEach((b) => b.classList.toggle('active', b === btn));
      document.getElementById('portfolioDashboardView').style.display = state.portfolioMode === 'dashboard' ? 'block' : 'none';
      document.getElementById('portfolioPresentationView').style.display = state.portfolioMode === 'presentation' ? 'block' : 'none';
      if (state.portfolioMode === 'presentation' && state.portfolioData) {
        renderPortfolioSlide();
      }
    });
  }
  document.getElementById('btnSlidePrev')?.addEventListener('click', () => {
    state.portfolioSlideIdx = Math.max(0, state.portfolioSlideIdx - 1);
    renderPortfolioSlide();
  });
  document.getElementById('btnSlideNext')?.addEventListener('click', () => {
    const totalSlides = 2 + Math.max(1, (state.portfolioData?.projects || []).length);
    state.portfolioSlideIdx = Math.min(totalSlides - 1, state.portfolioSlideIdx + 1);
    renderPortfolioSlide();
  });
  document.getElementById('btnSavePortfolioDocUrl')?.addEventListener('click', async () => {
    const inp = document.getElementById('portfolioDocUrlInput');
    let val = (inp?.value || '').trim();
    if (val && !/^https?:\/\//i.test(val)) val = `https://${val}`;
    try {
      state.settings = await api('/api/settings', {
        method: 'PUT',
        body: JSON.stringify({ portfolio_doc_url: val, portfolio_send_mode: 'link' }),
      });
      if (inp) inp.value = val;
      const setEl = document.getElementById('setPortfolioDocUrl');
      if (setEl) setEl.value = val;
      renderPortfolioDocUrlBox();
      await api('/api/resumes/export-all', { method: 'POST' });
      toast(val ? 'Ссылка на портфолио сохранена и вшита во все ваши PDF-резюме!' : 'Ссылка на портфолио очищена');
    } catch (e) {
      toast(e.message, 'err');
    }
  });
  document.getElementById('btnCopyPortfolioDocUrl')?.addEventListener('click', () => {
    const val = (document.getElementById('portfolioDocUrlInput')?.value || state.settings?.portfolio_doc_url || '').trim();
    if (!val) return toast('Сначала вставьте и сохраните ссылку на открытый документ портфолио', 'err');
    navigator.clipboard?.writeText(val).then(() => toast('Ссылка на портфолио скопирована!')).catch(() => toast(val));
  });

  document.getElementById('btnExportPortfolioPdf')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    btn.textContent = '⏳ Собираем PDF…';
    try {
      const res = await api('/api/portfolio/export', { method: 'POST' });
      toast(`Портфолио экспортировано (${res.size_kb || 0} КБ PDF + HTML)`);
      state.portfolioData = null;
      await loadPortfolio();
    } catch (e) {
      toast(e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Обновить PDF';
    }
  });

  // Редактор проектов портфолио
  document.getElementById('btnEditPortfolioProjects')?.addEventListener('click', openPortfolioEditorModal);
  document.getElementById('portfolioModalClose')?.addEventListener('click', closePortfolioEditorModal);
  document.getElementById('portfolioModalCancel')?.addEventListener('click', closePortfolioEditorModal);
  document.getElementById('btnAddPortfolioProject')?.addEventListener('click', addPortfolioEditorRow);
  document.getElementById('btnSavePortfolioProjects')?.addEventListener('click', savePortfolioEditorProjects);

  document.getElementById('btnStartHunt').addEventListener('click', () => startHunt(state.dashSource));
  document.getElementById('btnStopHunt').addEventListener('click', stopHunt);
  document.getElementById('btnOpenVacancies').addEventListener('click', () => switchTab('vacancies'));
  document.getElementById('btnGoTracker').addEventListener('click', () => switchTab('applications'));

  document.getElementById('btnExploreSource').addEventListener('click', () => {
    if (state.dashSource === 'all') {
      setCheckedValues('filterSources', ['hh_public', 'cis', 'startups', 'gamedev', 'telegram_web', 'getmatch', 'habr', 'geekjob', 'ru_companies', 'ats', 'workingnomads', 'wwr', 'jobicy', 'remotive']);
    } else {
      setCheckedValues('filterSources', [state.dashSource]);
    }
    switchTab('vacancies');
    searchVacancies(1);
  });

  // Vacancies controls
  document.getElementById('vacancySearchForm').addEventListener('submit', (e) => {
    e.preventDefault();
    searchVacancies(1);
  });
  document.getElementById('btnApplyFilters').addEventListener('click', () => searchVacancies(1));
  document.getElementById('btnShowCached').addEventListener('click', loadCachedVacancies);
  document.getElementById('btnHuntFromFeed').addEventListener('click', () => {
    switchTab('dashboard');
    startHunt('all');
  });

  document.getElementById('btnResetFilters').addEventListener('click', () => {
    document.getElementById('filterSearch').value = '';
    const fCity = document.getElementById('filterCity');
    if (fCity) fCity.value = '';
    document.querySelectorAll('#filterCityChips .city-chip').forEach((b) => b.classList.toggle('active', b.dataset.city === ''));
    setCheckedValues('filterSources', ['hh_public', 'cis', 'startups', 'gamedev', 'telegram_web', 'getmatch', 'habr', 'geekjob', 'ru_companies', 'ats', 'workingnomads', 'wwr', 'jobicy', 'remotive']);
    setCheckedValues('filterWorkFormat', ['remote', 'hybrid', 'office']);
    setCheckedValues('filterGrade', []);
    document.getElementById('filterLocation').value = 'russia';
    document.getElementById('filterWorldwide').checked = false;
    document.getElementById('filterPeriod').value = 'month';
    document.getElementById('filterSort').value = 'ai_score';
    document.getElementById('filterSalaryFrom').value = '';
    document.getElementById('filterHideRejected').checked = false;
    document.getElementById('filterDirectOnly').checked = false;
    searchVacancies(1);
  });

  document.getElementById('feedPresetChips').addEventListener('click', (e) => {
    const chip = e.target.closest('.preset-chip');
    if (!chip) return;
    const p = state.presets.find((x) => x.id === Number(chip.dataset.presetId));
    if (!p) return;
    document.getElementById('filterSearch').value = p.search || '';
    const fCity = document.getElementById('filterCity');
    if (fCity) fCity.value = p.city || '';
    const presetSrcs = (p.sources || ['hh_public', 'telegram_web', 'getmatch', 'habr', 'geekjob', 'ru_companies']).filter((s) => s !== 'hirify');
    setCheckedValues('filterSources', presetSrcs.length ? presetSrcs : ['hh_public', 'telegram_web', 'getmatch', 'habr', 'geekjob', 'ru_companies']);
    setCheckedValues('filterWorkFormat', (p.work_format && p.work_format.length) ? p.work_format : ['remote', 'hybrid', 'office']);
    setCheckedValues('filterGrade', p.grade || []);
    document.getElementById('filterLocation').value = p.my_location || 'russia';
    document.getElementById('filterWorldwide').checked = Boolean(p.worldwide_remote);
    document.getElementById('filterPeriod').value = p.period || 'month';
    searchVacancies(1);
  });

  // Vacancy card actions delegation
  document.getElementById('vacanciesList').addEventListener('click', async (e) => {
    const actEl = e.target.closest('[data-action]');
    if (!actEl) return;
    const action = actEl.dataset.action;
    const vid = Number(actEl.dataset.vid);
    if (action === 'open-vacancy') {
      openVacancyDrawer(vid);
    } else if (action === 'quick-save') {
      const v = state.vacancies.find((x) => x.id === vid);
      try {
        const gen = await api(`/api/vacancies/${vid}/cover-letter`, {
          method: 'POST',
          body: JSON.stringify({
            resume_slug: v?.ai_best_resume_slug,
            tone: state.settings.default_tone || 'balanced',
            use_llm: false,
          }),
        });
        const res = await api('/api/applications', {
          method: 'POST',
          body: JSON.stringify({
            vacancy_id: vid,
            resume_slug: gen.resume_slug,
            stage: 'prepared',
            cover_letter: gen.cover_letter,
          }),
        });
        if (v) v.application = { id: res.application.id, stage: 'prepared', resume_slug: gen.resume_slug };
        renderVacanciesFeed();
        const stData = await api('/api/stats');
        state.stats = stData.stats || state.stats;
        renderSidebarStatus();
        toast('Вакансия + письмо сохранены в «Отклики»!');
      } catch (err) {
        toast(err.message, 'err');
      }
    } else if (action === 'hide-vacancy') {
      await api(`/api/vacancies/${vid}/hide`, { method: 'POST', body: JSON.stringify({ hidden: true }) });
      state.vacancies = state.vacancies.filter((x) => x.id !== vid);
      renderVacanciesFeed();
      toast('Вакансия скрыта');
    }
  });

  // Drawer close
  document.getElementById('drawerCloseBtn').addEventListener('click', closeVacancyDrawer);
  document.getElementById('vacancyDrawerBackdrop').addEventListener('click', (e) => {
    if (e.target.id === 'vacancyDrawerBackdrop') closeVacancyDrawer();
  });

  // Batch automation controls
  document.getElementById('btnBatchFindEmails').addEventListener('click', () => runBatchFindEmails(false));
  document.getElementById('btnBatchRefindAll').addEventListener('click', () => runBatchFindEmails(true));
  document.getElementById('btnBatchSendLetters').addEventListener('click', runBatchSendLetters);
  document.getElementById('btnBatchSendTelegrams').addEventListener('click', runBatchSendTelegrams);
  document.getElementById('btnBatchAutoApply').addEventListener('click', runBatchAutoApply);
  document.getElementById('btnBatchStop').addEventListener('click', stopBatchTask);

  // Form Autofill Modal (Google Forms / Playrix / ATS)
  const closeAfModal = () => {
    const bd = document.getElementById('autofillModalBackdrop');
    if (bd) bd.style.display = 'none';
  };
  document.getElementById('btnOpenAutofillModal')?.addEventListener('click', () => {
    const bd = document.getElementById('autofillModalBackdrop');
    if (bd) bd.style.display = 'flex';
  });
  document.getElementById('autofillModalClose')?.addEventListener('click', closeAfModal);
  document.getElementById('autofillModalBackdrop')?.addEventListener('click', (e) => {
    if (e.target.id === 'autofillModalBackdrop') closeAfModal();
  });
  document.getElementById('btnAfOpenProfile')?.addEventListener('click', openAutofillProfile);
  document.getElementById('btnAfModalStart')?.addEventListener('click', () => {
    startFormAutofill({
      url: document.getElementById('afModalUrl')?.value?.trim() || '',
      vacancyId: null,
      resumeSlug: document.getElementById('afModalResume')?.value || null,
      coverLetter: document.getElementById('afModalLetter')?.value?.trim() || '',
      tailoredCv: true,
      attachPortfolio: Boolean(document.getElementById('afModalPortfolio')?.checked),
      useLlm: Boolean(document.getElementById('afModalUseLlm')?.checked),
      statusEl: document.getElementById('afModalStatusBox'),
    });
  });
  document.getElementById('btnAfModalStop')?.addEventListener('click', async () => {
    await api('/api/autofill/stop', { method: 'POST', body: JSON.stringify({ close_browser: false }) });
    toast('Останавливаем заполнение формы…');
  });

  // Tracker controls
  document.getElementById('trackerStageTabs').addEventListener('click', (e) => {
    const btn = e.target.closest('.stage-tab');
    if (!btn) return;
    document.querySelectorAll('.stage-tab').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    state.appStageFilter = btn.dataset.stage;
    loadApplications();
  });

  document.getElementById('trackerResumeFilter').addEventListener('change', (e) => {
    state.appResumeFilter = e.target.value;
    loadApplications();
  });

  let trSearchTimer = null;
  document.getElementById('trackerSearch').addEventListener('input', (e) => {
    state.appQuery = e.target.value;
    clearTimeout(trSearchTimer);
    trSearchTimer = setTimeout(loadApplications, 250);
  });

  document.getElementById('trackerListCol').addEventListener('click', (e) => {
    const item = e.target.closest('.tracker-item');
    if (!item) return;
    state.selectedAppId = Number(item.dataset.appId);
    renderTrackerList();
    const found = state.apps.find((a) => a.id === state.selectedAppId);
    if (found) renderTrackerDetail(found);
  });

  document.getElementById('btnTrackerScanTg')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    btn.textContent = '⏳ Сканируем 47+ каналов…';
    try {
      const res = await api('/api/telegram/scan-channels', {
        method: 'POST',
        body: JSON.stringify({ limit_per_channel: 20 }),
      });
      if (res.ok) {
        toast(`Готово! Каналов: ${res.channels_scanned} · постов: ${res.posts_parsed} · в «Подготовлено»: +${res.prepared_added}`);
        await loadApplications();
      } else {
        toast(res.error || 'Ошибка сканирования', 'err');
      }
    } catch (e) {
      toast(e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = '📡 Сканировать Telegram-каналы';
    }
  });

  // Resumes list selection & new resume
  document.getElementById('resumesListCol').addEventListener('click', (e) => {
    const card = e.target.closest('.resume-card');
    if (!card) return;
    state.selectedResumeSlug = card.dataset.resumeSlug;
    state.resumeEditMode = false;
    renderResumesTab();
  });

  document.getElementById('btnNewResume').addEventListener('click', async () => {
    const title = prompt('Название нового профиля резюме (например, Product Manager):');
    if (!title || !title.trim()) return;
    try {
      const created = await api('/api/resumes', {
        method: 'POST',
        body: JSON.stringify({
          title: title.trim(),
          short_label: title.trim().slice(0, 22),
          color: '#0EA5E9',
          target_roles: [title.trim()],
          search_queries: [title.trim()],
          skills: ['Agile', 'SQL', 'Python'],
          summary: 'Новый профиль резюме — заполните описание и опыт через кнопку «Редактировать».',
          experience: [],
        }),
      });
      state.resumes.push(created);
      state.selectedResumeSlug = created.slug;
      state.resumeEditMode = true;
      renderSidebarStatus();
      populateResumeFilterDropdown();
      renderResumesTab();
      toast('Новое резюме создано');
    } catch (e) {
      toast(e.message, 'err');
    }
  });

  // Settings events
  document.getElementById('btnSaveSettingsTop').addEventListener('click', saveSettings);
  document.getElementById('setMinScore').addEventListener('input', (e) => {
    document.getElementById('minScoreVal').textContent = `${e.target.value}%`;
  });
  document.getElementById('setAiProvider').addEventListener('change', toggleProviderFields);

  // SMTP provider presets
  document.querySelectorAll('[data-smtp-preset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const p = btn.dataset.smtpPreset;
      if (p === 'gmail') {
        document.getElementById('setSmtpHost').value = 'smtp.gmail.com';
        document.getElementById('setSmtpPort').value = '465';
      } else if (p === 'yandex') {
        document.getElementById('setSmtpHost').value = 'smtp.yandex.ru';
        document.getElementById('setSmtpPort').value = '465';
      } else if (p === 'mailru') {
        document.getElementById('setSmtpHost').value = 'smtp.mail.ru';
        document.getElementById('setSmtpPort').value = '465';
      }
      toast(`Подставлен сервер ${document.getElementById('setSmtpHost').value}:465`);
    });
  });

  // Telegram Bot Companion (@BotFather — работает БЕЗ my.telegram.org!)
  document.getElementById('btnTgBotConnect')?.addEventListener('click', async () => {
    const token = document.getElementById('setTgBotToken').value.trim();
    const box = document.getElementById('tgBotStatusBox');
    box.className = 'status-box';
    box.textContent = 'Проверяем токен у Telegram Bot API…';
    try {
      const res = await api('/api/telegram/bot/connect', {
        method: 'POST',
        body: JSON.stringify({ bot_token: token }),
      });
      if (res.ok) {
        state.telegram = await api('/api/telegram/status');
        state.settings = await api('/api/settings');
        renderSidebarStatus();
        renderSettingsTab();
        box.className = res.connected ? 'status-box ok' : 'status-box';
        box.textContent = res.message;
        toast(res.message);
      } else {
        box.className = 'status-box err';
        box.textContent = res.error || 'Ошибка подключения бота';
        toast(res.error || 'Ошибка бота', 'err');
      }
    } catch (e) {
      box.className = 'status-box err';
      box.textContent = e.message;
    }
  });

  document.getElementById('btnTgBotDetectChat')?.addEventListener('click', async () => {
    const box = document.getElementById('tgBotStatusBox');
    box.className = 'status-box';
    box.textContent = 'Ищем ваш /start в сообщениях бота…';
    try {
      const res = await api('/api/telegram/bot/detect-chat', { method: 'POST' });
      if (res.ok) {
        state.telegram = await api('/api/telegram/status');
        renderSidebarStatus();
        renderSettingsTab();
        box.className = 'status-box ok';
        box.textContent = `✓ ${res.message}`;
        toast(res.message);
      } else {
        box.className = 'status-box err';
        box.textContent = res.error || 'Не найден /start';
        toast(res.error || 'Отправьте /start боту', 'err');
      }
    } catch (e) {
      box.className = 'status-box err';
      box.textContent = e.message;
    }
  });

  document.getElementById('btnTgBotDisconnect')?.addEventListener('click', async () => {
    if (!confirm('Отключить Telegram-бота от WorkHunter?')) return;
    await api('/api/telegram/bot/disconnect', { method: 'POST' });
    state.telegram = await api('/api/telegram/status');
    state.settings = await api('/api/settings');
    renderSidebarStatus();
    renderSettingsTab();
    toast('Telegram-бот отключён');
  });

  // Own Open-Sources Database management & sync
  document.getElementById('btnSyncSourcesFast')?.addEventListener('click', () => startSourcesSync('fast'));
  document.getElementById('btnSyncSourcesGamedev')?.addEventListener('click', () => startSourcesSync('gamedev'));
  document.getElementById('btnSyncSourcesCis')?.addEventListener('click', () => startSourcesSync('cis'));
  document.getElementById('btnSyncSourcesStartups')?.addEventListener('click', () => startSourcesSync('startups'));
  document.getElementById('btnSyncSourcesAll')?.addEventListener('click', () => startSourcesSync('all'));
  document.getElementById('btnSyncSourcesAts')?.addEventListener('click', () => startSourcesSync('ats'));
  document.getElementById('btnSyncSourcesStop')?.addEventListener('click', stopSourcesSync);

  // LinkedIn + Proxy connectivity check
  document.getElementById('btnCheckLinkedin')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    const box = document.getElementById('linkedinStatusBox');
    const proxyVal = document.getElementById('setProxyUrl')?.value?.trim() || '';
    btn.disabled = true;
    btn.textContent = '⏳ Проверяем LinkedIn…';
    if (box) {
      box.className = 'status-box mt-6';
      box.textContent = proxyVal ? `Проверяем LinkedIn через прокси ${proxyVal}…` : 'Проверяем доступность LinkedIn Jobs API напрямую / через системный VPN…';
    }
    try {
      const q = proxyVal ? `?proxy_url=${encodeURIComponent(proxyVal)}` : '';
      const res = await api(`/api/integrations/linkedin-status${q}`);
      if (box) {
        box.className = res.ok ? 'status-box ok mt-6' : 'status-box err mt-6';
        box.textContent = (res.ok ? '✓ ' : '✕ ') + (res.message || '');
      }
      toast(res.ok ? `LinkedIn доступен (${res.count} тестовых вакансий)!` : 'LinkedIn недоступен без VPN/прокси', res.ok ? 'ok' : 'err');
    } catch (err) {
      if (box) {
        box.className = 'status-box err mt-6';
        box.textContent = `Ошибка проверки: ${err.message}`;
      }
      toast(err.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = '🔌 Проверить LinkedIn / Прокси';
    }
  });

  document.getElementById('srcFilterKind')?.addEventListener('change', loadOpenSources);
  let srcSearchTimer = null;
  document.getElementById('srcSearchInput')?.addEventListener('input', () => {
    clearTimeout(srcSearchTimer);
    srcSearchTimer = setTimeout(loadOpenSources, 220);
  });

  document.getElementById('openSourcesList')?.addEventListener('change', async (e) => {
    const chk = e.target.closest('[data-toggle-src]');
    if (!chk) return;
    const id = Number(chk.dataset.toggleSrc);
    try {
      const res = await api(`/api/sources/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: chk.checked }),
      });
      state.openSourcesStats = res.stats || state.openSourcesStats;
      renderSidebarStatus();
      renderDashboard();
      renderOpenSourcesPanel();
    } catch (err) {
      toast(err.message, 'err');
    }
  });

  document.getElementById('openSourcesList')?.addEventListener('click', async (e) => {
    const del = e.target.closest('[data-del-src]');
    if (!del) return;
    const id = Number(del.dataset.delSrc);
    try {
      const res = await api(`/api/sources/${id}`, { method: 'DELETE' });
      state.openSourcesStats = res.stats || state.openSourcesStats;
      toast('Источник удалён');
      loadOpenSources();
    } catch (err) {
      toast(err.message, 'err');
    }
  });

  document.getElementById('btnAddSingleSource')?.addEventListener('click', async () => {
    const kind = document.getElementById('newSourceKind').value;
    const ident = document.getElementById('newSourceIdent').value.trim();
    if (!ident) return toast('Введите @канал, slug компании или RSS URL', 'err');
    try {
      const res = await api('/api/sources', {
        method: 'POST',
        body: JSON.stringify({ kind, identifier: ident }),
      });
      document.getElementById('newSourceIdent').value = '';
      state.openSourcesStats = res.stats || state.openSourcesStats;
      toast(`Источник добавлен: ${res.source.name}`);
      loadOpenSources();
    } catch (err) {
      toast(err.message, 'err');
    }
  });

  document.getElementById('btnBulkAddSources')?.addEventListener('click', async () => {
    const defaultKind = document.getElementById('newSourceKind').value;
    const text = document.getElementById('bulkSourcesText').value.trim();
    if (!text) return toast('Вставьте список источников (каналов, slug или RSS)', 'err');
    try {
      const res = await api('/api/sources/bulk', {
        method: 'POST',
        body: JSON.stringify({ text, default_kind: defaultKind }),
      });
      document.getElementById('bulkSourcesText').value = '';
      state.openSourcesStats = res.stats || state.openSourcesStats;
      toast(`Добавлено в базу источников: ${res.added}`);
      loadOpenSources();
    } catch (err) {
      toast(err.message, 'err');
    }
  });

  // Telegram MTProto (optional advanced) & zero-key channel scanner
  document.getElementById('btnTgSendCode').addEventListener('click', async () => {
    await saveSettings();
    const box = document.getElementById('tgStatusBox');
    box.className = 'status-box';
    box.textContent = 'Отправляем код подтверждения в Telegram…';
    try {
      const res = await api('/api/telegram/send-code', {
        method: 'POST',
        body: JSON.stringify({ phone: document.getElementById('setTgPhone').value.trim() }),
      });
      if (res.ok) {
        box.className = 'status-box ok';
        box.textContent = `✓ ${res.message}`;
        toast(res.message);
      } else {
        box.className = 'status-box err';
        box.textContent = res.error || 'Ошибка отправки кода';
        toast(res.error || 'Ошибка Telegram', 'err');
      }
    } catch (e) {
      box.className = 'status-box err';
      box.textContent = e.message;
    }
  });

  document.getElementById('btnTgVerifyCode').addEventListener('click', async () => {
    const code = document.getElementById('setTgCode').value.trim();
    const pw2fa = document.getElementById('setTg2fa').value;
    const box = document.getElementById('tgStatusBox');
    box.className = 'status-box';
    box.textContent = 'Проверяем код входа…';
    try {
      const res = await api('/api/telegram/verify-code', {
        method: 'POST',
        body: JSON.stringify({
          code,
          password_2fa: pw2fa || null,
          phone: document.getElementById('setTgPhone').value.trim(),
        }),
      });
      if (res.ok) {
        state.telegram = await api('/api/telegram/status');
        renderSidebarStatus();
        renderSettingsTab();
        toast(res.message);
      } else {
        box.className = 'status-box err';
        box.textContent = res.error || 'Ошибка входа';
        toast(res.error || 'Ошибка входа', 'err');
      }
    } catch (e) {
      box.className = 'status-box err';
      box.textContent = e.message;
    }
  });

  document.getElementById('btnTgLogout').addEventListener('click', async () => {
    if (!confirm('Отключить сессию Telegram от WorkHunter?')) return;
    await api('/api/telegram/logout', { method: 'POST' });
    state.telegram = await api('/api/telegram/status');
    renderSidebarStatus();
    renderSettingsTab();
    toast('Telegram отключён');
  });

  document.getElementById('btnScanTgChannels').addEventListener('click', async (ev) => {
    await saveSettings();
    const btn = ev.currentTarget;
    btn.disabled = true;
    btn.textContent = '⏳ Сканируем каналы Telegram…';
    try {
      const res = await api('/api/telegram/scan-channels', {
        method: 'POST',
        body: JSON.stringify({ limit_per_channel: 20 }),
      });
      if (res.ok) {
        toast(`Готово! Проверено постов: ${res.posts_parsed} · Подходящих в «Подготовлено»: ${res.prepared_added}`);
        const stData = await api('/api/stats');
        state.stats = stData.stats || state.stats;
        renderSidebarStatus();
        renderDashboard();
      } else {
        toast(res.error || 'Ошибка сканирования', 'err');
      }
    } catch (e) {
      toast(e.message, 'err');
    } finally {
      btn.disabled = false;
      btn.textContent = '📡 Сканировать Telegram-каналы сейчас (без API-ключей)';
    }
  });

  document.getElementById('btnTestSmtp').addEventListener('click', async () => {
    await saveSettings();
    const box = document.getElementById('smtpStatusBox');
    box.className = 'status-box';
    box.textContent = 'Проверяем подключение к SMTP…';
    try {
      const res = await api('/api/integrations/smtp-test', { method: 'POST' });
      if (res.ok) {
        box.className = 'status-box ok';
        box.textContent = `✓ ${res.message}`;
        toast('SMTP подключён успешно!');
      } else {
        box.className = 'status-box err';
        box.textContent = res.error || 'Ошибка подключения SMTP';
        toast(res.error || 'Ошибка SMTP', 'err');
      }
    } catch (e) {
      box.className = 'status-box err';
      box.textContent = e.message;
    }
  });

  // Presets management
  document.getElementById('settingsPresetsList').addEventListener('change', async (e) => {
    const chk = e.target.closest('[data-toggle-preset]');
    if (!chk) return;
    const id = Number(chk.dataset.togglePreset);
    const updated = await api(`/api/presets/${id}`, {
      method: 'PUT',
      body: JSON.stringify({ is_active: chk.checked }),
    });
    const idx = state.presets.findIndex((p) => p.id === id);
    if (idx >= 0) state.presets[idx] = updated;
    renderDashboard();
    toast('Пресет обновлён');
  });

  document.getElementById('settingsPresetsList').addEventListener('click', async (e) => {
    const del = e.target.closest('[data-del-preset]');
    if (!del) return;
    const id = Number(del.dataset.delPreset);
    await api(`/api/presets/${id}`, { method: 'DELETE' });
    state.presets = state.presets.filter((p) => p.id !== id);
    renderSettingsPresets();
    renderFeedPresets();
    toast('Пресет удалён');
  });

  // Add Preset Modal
  const closePresetModal = () => {
    document.getElementById('presetModalBackdrop').style.display = 'none';
  };
  document.getElementById('btnAddPresetModal').addEventListener('click', () => {
    document.getElementById('presetModalBackdrop').style.display = 'flex';
  });
  document.getElementById('presetModalClose').addEventListener('click', closePresetModal);
  document.getElementById('presetModalCancel').addEventListener('click', closePresetModal);

  document.getElementById('newPresetForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const wfVals = getCheckedValues('npWorkFormats');
      const created = await api('/api/presets', {
        method: 'POST',
        body: JSON.stringify({
          name: document.getElementById('npName').value.trim(),
          search: document.getElementById('npSearch').value.trim(),
          city: (document.getElementById('npCity')?.value || '').trim(),
          my_location: document.getElementById('npLocation').value,
          period: document.getElementById('npPeriod').value,
          worldwide_remote: document.getElementById('npWorldwide').checked,
          sources: ['hh_public', 'telegram_web', 'getmatch', 'habr', 'geekjob', 'ru_companies', 'cis', 'startups', 'gamedev', 'ats', 'workingnomads', 'wwr', 'jobicy', 'remotive'],
          work_format: wfVals.length ? wfVals : ['remote', 'hybrid', 'office'],
        }),
      });
      state.presets.push(created);
      renderSettingsPresets();
      renderFeedPresets();
      closePresetModal();
      e.target.reset();
      toast('Новый поисковый пресет добавлен!');
    } catch (err) {
      toast(err.message, 'err');
    }
  });
}

// ---------------- Tab: Portfolio Dashboard, Interactive Presentation & Editor ----------------

function renderPortfolioDocUrlBox() {
  const url = (state.settings?.portfolio_doc_url || '').trim();
  const inp = document.getElementById('portfolioDocUrlInput');
  const openBtn = document.getElementById('btnOpenPortfolioDocUrl');
  const stEl = document.getElementById('portfolioDocUrlStatus');
  if (inp && document.activeElement !== inp) inp.value = url;
  if (openBtn) {
    if (url) {
      openBtn.href = url;
      openBtn.style.display = 'inline-flex';
    } else {
      openBtn.style.display = 'none';
    }
  }
  if (stEl) {
    stEl.innerHTML = url
      ? `✅ <strong>Активна ссылка на открытый документ:</strong> <a href="${esc(url)}" target="_blank" rel="noopener">${esc(url)} ↗</a> — автоматически добавляется в 1-стр. резюме, все сопроводительные письма, Telegram и автозаполнение форм.`
      : `Как сделать за 30 сек: нажмите <strong>«Скачать PDF»</strong> выше → загрузите <code>Portfolio.pdf</code> в Google Drive или Яндекс Диск → откройте доступ по ссылке → вставьте ссылку сюда.`;
  }
}

async function loadPortfolio() {
  renderPortfolioDocUrlBox();
  const dashEl = document.getElementById('portfolioDashboardView');
  if (!dashEl) return;
  if (!state.portfolioData) {
    dashEl.innerHTML = `<div class="card empty-state">Загружаем дашборд портфолио…</div>`;
    try {
      state.portfolioData = await api('/api/portfolio/data');
    } catch (e) {
      dashEl.innerHTML = `<div class="card empty-state">Ошибка загрузки портфолио: ${esc(e.message)}</div>`;
      return;
    }
  }
  renderSidebarStatus();
  renderPortfolioDashboard();
  if (state.portfolioMode === 'presentation') {
    renderPortfolioSlide();
  }
}

function renderPortfolioDashboard() {
  const d = state.portfolioData;
  const dashEl = document.getElementById('portfolioDashboardView');
  if (!d || !dashEl) return;

  const kpisHtml = (d.summary_kpis || []).map((k) => `
    <div class="port-kpi-card">
      <div class="port-kpi-val">${esc(k.value)}</div>
      <div class="port-kpi-lbl">${esc(k.label)}</div>
      <div class="port-kpi-sub">${esc(k.sub)}</div>
    </div>
  `).join('');

  const projectsHtml = (d.projects || []).map((p) => {
    const metrics = (p.metrics || []).map((m) => `
      <div class="port-pm-tile">
        <div class="port-pm-val">${esc(m.val)}</div>
        <div class="port-pm-lbl">${esc(m.label)}</div>
      </div>
    `).join('');
    const bullets = (p.done || []).map((b) => `<li>${esc(b)}</li>`).join('');
    const tags = (p.stack || []).map((s) => `<span class="skill-tag">${esc(s)}</span>`).join('');
    const links = (p.live_links || []).filter((l) => l.url).map((l) => `<a class="btn btn-outline btn-xs" href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.label || l.url)} ↗</a>`).join('');
    return `
      <article class="port-proj-card">
        <div>
          <div class="card-head-row" style="margin-bottom:8px;">
            <div>
              <div class="micro-label" style="margin-bottom:2px;">${esc(p.period)} · ${esc(p.category)}</div>
              <h3 style="margin:0;font-size:16px;font-weight:700;">${esc(p.name)}</h3>
            </div>
            <span class="badge badge-neutral">${esc(p.badge || 'Проект')}</span>
          </div>
          <p class="card-sub" style="margin-bottom:10px;">${esc(p.tagline)}</p>
          ${metrics ? `<div class="port-proj-metrics" style="margin-bottom:10px;">${metrics}</div>` : ''}
          <ul class="port-bullets">${bullets}</ul>
        </div>
        <div style="display:flex;flex-direction:column;gap:8px;">
          ${p.impact ? `<div class="port-impact"><strong>Результат:</strong> ${esc(p.impact)}</div>` : ''}
          <div class="vac-tags" style="margin:0;">${tags}</div>
          ${links ? `<div style="display:flex;gap:7px;flex-wrap:wrap;">${links}</div>` : ''}
        </div>
      </article>
    `;
  }).join('');

  const skillsHtml = (d.skills_matrix || []).map((g) => `
    <div class="card">
      <div style="font-weight:700;margin-bottom:4px;">${esc(g.group)}</div>
      <p class="card-sub" style="margin:0 0 10px;">${esc(g.desc || '')}</p>
      <div class="vac-tags" style="margin:0;">${(g.items || []).map((it) => `<span class="skill-tag">${esc(it)}</span>`).join('')}</div>
    </div>
  `).join('');

  dashEl.innerHTML = `
    <div class="port-kpi-grid">${kpisHtml}</div>
    <div class="micro-label" style="margin:6px 0 10px;">ПРОЕКТЫ ПОРТФОЛИО (${(d.projects || []).length})</div>
    <div class="port-projects-grid">${projectsHtml || '<div class="card empty-state">Нажмите «✏️ Редактировать проекты», чтобы добавить свои кейсы</div>'}</div>
    <div class="micro-label" style="margin:16px 0 10px;">МАТРИЦА КОМПЕТЕНЦИЙ</div>
    <div class="port-projects-grid">${skillsHtml}</div>
  `;
}

function renderPortfolioSlide() {
  const d = state.portfolioData;
  const stage = document.getElementById('portSlideStage');
  const counter = document.getElementById('portSlideCounter');
  if (!d || !stage) return;

  const projs = d.projects || [];
  const totalSlides = 2 + Math.max(1, projs.length);
  const idx = Math.max(0, Math.min(totalSlides - 1, state.portfolioSlideIdx));
  state.portfolioSlideIdx = idx;
  if (counter) counter.textContent = `Слайд ${idx + 1} из ${totalSlides}`;

  const cand = d.candidate || getCandidateProfile();
  const tgClean = (cand.telegram || '').replace(/^@/, '');

  let html = '';
  if (idx === 0) {
    html = `
      <div class="port-slide-card cover-slide">
        <div style="display:flex;justify-content:space-between;align-items:center;font-size:12px;color:var(--text-3);border-bottom:1px solid var(--border);padding-bottom:10px;">
          <span class="badge badge-neutral">ПОРТФОЛИО ПРОЕКТОВ</span>
          <span>${esc(d.period)} · Презентация к резюме</span>
        </div>
        <div style="display:flex;align-items:center;gap:26px;flex-wrap:wrap;">
          <img src="/api/profile/photo?t=${Date.now()}" alt="${esc(cand.full_name)}" style="width:112px;height:138px;border-radius:18px;object-fit:cover;border:1px solid var(--border-strong);box-shadow:var(--shadow-sm);" />
          <div style="flex:1;min-width:260px;">
            <div style="font-size:13px;font-weight:600;color:var(--accent);margin-bottom:4px;">${esc(cand.full_name)}</div>
            <h2 style="margin:0 0 8px;font-size:30px;line-height:1.1;letter-spacing:-0.025em;">${esc(cand.role_headline || 'Портфолио проектов')}</h2>
            <p style="margin:0 0 14px;color:var(--text-2);font-size:14.5px;max-width:650px;line-height:1.5;">${esc(d.generated_note || '')}</p>
          </div>
        </div>
        <div class="port-kpi-grid" style="margin:0;">
          ${(d.summary_kpis || []).map((k) => `
            <div class="port-kpi-card" style="background:var(--surface-2);">
              <div class="port-kpi-val" style="font-size:24px;">${esc(k.value)}</div>
              <div class="port-kpi-lbl">${esc(k.label)}</div>
              <div class="port-kpi-sub">${esc(k.sub)}</div>
            </div>`).join('')}
        </div>
      </div>`;
  } else if (idx <= projs.length) {
    const p = projs[idx - 1];
    html = `
      <div class="port-slide-card">
        <div class="micro-label">СЛАЙД ${idx + 1} · КЕЙС ${idx}</div>
        <div class="card">
          <div class="card-head-row" style="margin-bottom:6px;">
            <div>
              <div class="micro-label">${esc(p.period)} · ${esc(p.category)}</div>
              <h3 style="margin:0;font-size:19px;">${esc(p.name)}</h3>
            </div>
            <span class="badge badge-neutral">${esc(p.badge || 'Проект')}</span>
          </div>
          <p class="card-sub" style="margin-bottom:10px;">${esc(p.tagline)}</p>
          <div class="port-proj-metrics" style="margin-bottom:10px;">
            ${(p.metrics || []).map((m) => `<div class="port-pm-tile"><div class="port-pm-val">${esc(m.val)}</div><div class="port-pm-lbl">${esc(m.label)}</div></div>`).join('')}
          </div>
          <ul class="port-bullets">${(p.done || []).map((b) => `<li>${esc(b)}</li>`).join('')}</ul>
          ${p.impact ? `<div class="port-impact mt-12"><strong>Результат:</strong> ${esc(p.impact)}</div>` : ''}
        </div>
      </div>`;
  } else {
    html = `
      <div class="port-slide-card">
        <div>
          <div class="micro-label">СЛАЙД ${totalSlides} · МАТРИЦА КОМПЕТЕНЦИЙ И КОНТАКТЫ</div>
          <h2 style="margin:0 0 12px;">Ключевые направления и контакты</h2>
          <div class="port-projects-grid">
            ${(d.skills_matrix || []).map((g) => `
              <div class="card">
                <div style="font-weight:700;margin-bottom:4px;">${esc(g.group)}</div>
                <p class="card-sub" style="margin:0 0 10px;">${esc(g.desc || '')}</p>
                <div class="vac-tags" style="margin:0;">${(g.items || []).map((it) => `<span class="skill-tag">${esc(it)}</span>`).join('')}</div>
              </div>`).join('')}
          </div>
        </div>
        <div class="card" style="background:#1D1D1F;color:#F5F5F7;border-color:#1D1D1F;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
          <div><strong>${esc(cand.full_name)}</strong> · ${esc(cand.city || '')}</div>
          <div>${tgClean ? `Telegram: <a href="https://t.me/${esc(tgClean)}" target="_blank" style="color:#2997FF;">@${esc(tgClean)}</a> · ` : ''}${esc(cand.email || '')} ${cand.phone ? '· ' + esc(cand.phone) : ''}</div>
        </div>
      </div>`;
  }

  stage.innerHTML = html;
}

function _portfolioEditorRowHtml(p, idx) {
  return `
    <div class="card" data-pe-row="${idx}" style="padding:12px;border:1px solid var(--border-strong);">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <strong>Проект #${idx + 1}</strong>
        <button type="button" class="btn btn-outline btn-xs" onclick="this.closest('[data-pe-row]').remove()">Удалить</button>
      </div>
      <div class="form-grid-2">
        <div class="form-row"><label class="field-label">Название</label><input type="text" class="input-field pe-name" value="${esc(p.name || '')}" placeholder="Название проекта" /></div>
        <div class="form-row"><label class="field-label">Категория и период</label><input type="text" class="input-field pe-cat" value="${esc(p.category || '')}" placeholder="Product / Python / Analytics" /></div>
      </div>
      <div class="form-row"><label class="field-label">Краткое описание (1 строка)</label><input type="text" class="input-field pe-tag" value="${esc(p.tagline || '')}" /></div>
      <div class="form-grid-2">
        <div class="form-row"><label class="field-label">Стек (через запятую)</label><input type="text" class="input-field pe-stack" value="${esc((p.stack || []).join(', '))}" /></div>
        <div class="form-row"><label class="field-label">Ссылка (опционально)</label><input type="url" class="input-field pe-link" value="${esc((p.live_links && p.live_links[0] && p.live_links[0].url) || '')}" placeholder="https://github.com/..." /></div>
      </div>
      <div class="form-row"><label class="field-label">Что сделано (каждый пункт с новой строки)</label><textarea class="input-textarea pe-done" rows="3">${esc((p.done || []).join('\n'))}</textarea></div>
      <div class="form-row" style="margin-bottom:0;"><label class="field-label">Итоговый результат / метрика</label><input type="text" class="input-field pe-impact" value="${esc(p.impact || '')}" /></div>
    </div>
  `;
}

function openPortfolioEditorModal() {
  const bd = document.getElementById('portfolioModalBackdrop');
  const list = document.getElementById('portfolioEditorList');
  if (!bd || !list) return;
  const projects = (state.portfolioData && state.portfolioData.projects) || [];
  list.innerHTML = projects.map((p, idx) => _portfolioEditorRowHtml(p, idx)).join('');
  bd.style.display = 'flex';
}

function closePortfolioEditorModal() {
  const bd = document.getElementById('portfolioModalBackdrop');
  if (bd) bd.style.display = 'none';
}

function addPortfolioEditorRow() {
  const list = document.getElementById('portfolioEditorList');
  if (!list) return;
  const idx = list.querySelectorAll('[data-pe-row]').length;
  list.insertAdjacentHTML('beforeend', _portfolioEditorRowHtml({ period: '2026', badge: 'Проект' }, idx));
}

async function savePortfolioEditorProjects() {
  const rows = [...document.querySelectorAll('#portfolioEditorList [data-pe-row]')];
  const projects = rows.map((row, idx) => {
    const name = row.querySelector('.pe-name')?.value?.trim() || `Проект ${idx + 1}`;
    const cat = row.querySelector('.pe-cat')?.value?.trim() || 'IT / Digital';
    const tagline = row.querySelector('.pe-tag')?.value?.trim() || '';
    const stack = (row.querySelector('.pe-stack')?.value || '').split(',').map((s) => s.trim()).filter(Boolean);
    const linkUrl = row.querySelector('.pe-link')?.value?.trim() || '';
    const done = (row.querySelector('.pe-done')?.value || '').split('\n').map((s) => s.trim()).filter(Boolean);
    const impact = row.querySelector('.pe-impact')?.value?.trim() || '';
    return {
      id: `project-${idx + 1}`,
      order: idx + 1,
      period: '2025 — 2026',
      category: cat,
      badge: `Кейс #${idx + 1}`,
      color: '#0071E3',
      name,
      tagline,
      status: 'В портфолио',
      live_links: linkUrl ? [{ label: 'Открыть проект', url: linkUrl }] : [],
      metrics: [],
      stack,
      problem: '',
      done,
      impact,
    };
  });
  try {
    const base = state.portfolioData || {};
    state.portfolioData = await api('/api/portfolio/data', {
      method: 'PUT',
      body: JSON.stringify({
        period: base.period || '2024 — 2026',
        generated_note: 'Персональное портфолио проектов кандидата.',
        projects,
        skills_matrix: base.skills_matrix || [],
      }),
    });
    closePortfolioEditorModal();
    renderPortfolioDashboard();
    renderSidebarStatus();
    toast('Портфолио сохранено!');
  } catch (err) {
    toast(err.message, 'err');
  }
}

// Init
document.addEventListener('DOMContentLoaded', () => {
  bindEvents();
  bootstrap();
});
