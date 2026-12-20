/* =========================================================
 * 悬浮智能助手 · DSH 风格会话悬浮框
 * 自包含 IIFE：不依赖 app.js 内部状态，仅通过 HTTP API 交互。
 * 暴露 window.MetAssistant.open / close / toggle / isOpen
 * ========================================================= */
(function () {
  'use strict';

  /* ----------------------------- 常量 ----------------------------- */
  const STORE = {
    sessions: 'met.assistant.sessions.v1',
    active: 'met.assistant.active.v1',
    prefs: 'met.assistant.prefs.v1',
    dock: 'met.assistant.dock.v1'
  };
  const DEFAULT_PREFS = { orbit: true, replay: true, autoRun: true, saveHistory: true, forecastMode: 'train' };
  const PREF_LABELS = { orbit: '协作气泡', replay: '过程回放', autoRun: '自动执行分析', saveHistory: '会话本地保存' };
  const PREF_DESCS = {
    orbit: '调用其他智能体时，在悬浮圆周围显示小圆与运行省略号',
    replay: '任务很快完成时，也按真实智能体顺序短暂展示协作过程',
    autoRun: '识别到分析问题后直接调度多智能体执行；关闭则先展示方案等待确认',
    saveHistory: '把会话历史保存在当前浏览器中；关闭后仅保留在当前页面内存'
  };
  const TABS = ['chat', 'trace', 'context', 'crew'];
  const VIEW_KEYS = ['chat', 'plugins', 'settings'];
  const CALL_ORDER = ['data-steward', 'met-analyst', 'chart-artist', 'report-writer', 'reviewer'];
  const ROLE_META = {
    orchestrator: { name: '指挥调度', short: '指挥' },
    'data-steward': { name: '数据管家', short: '数据' },
    'met-analyst': { name: '气象分析', short: '分析' },
    'chart-artist': { name: '图表', short: '图表' },
    'report-writer': { name: '报告', short: '报告' },
    reviewer: { name: '审校', short: '审校' },
    'forecast-planner': { name: '预测规划', short: '预测' },
    'privacy-guard': { name: '隐私守卫', short: '隐私' }
  };
  const FALLBACK_AGENTS = [
    { role: 'orchestrator', name: '指挥调度智能体', duty: '拆解任务、生成计划、分派角色、跟踪任务板并汇总裁决', status: 'online' },
    { role: 'data-steward', name: '数据管家智能体', duty: '数据接入、目录检索、质量巡检与问题单', status: 'online' },
    { role: 'met-analyst', name: '气象分析智能体', duty: '描述统计、阈值诊断、天气过程识别与证据整理', status: 'online' },
    { role: 'chart-artist', name: '图表智能体', duty: '根据分析结论生成逐日过程图与月尺度图', status: 'online' },
    { role: 'report-writer', name: '报告智能体', duty: '整合数据质量、统计结论与图表，生成结论报告', status: 'online' },
    { role: 'reviewer', name: '审校智能体', duty: '从黑板读取产物，独立复算关键统计量并审校完整性', status: 'online' },
    { role: 'forecast-planner', name: '预测规划智能体', duty: '对齐同源最新观测，支持模型训练与大模型预测两种方式，生成未来预测报告并审校', status: 'online' },
    { role: 'privacy-guard', name: '隐私守卫智能体', duty: '用本地模型分析其他智能体的数据请求：拒绝隐私请求，或遮盖为统一标识/公开标签后下发；所有裁决留痕', status: 'online' }
  ];
  const STATUS_LABELS = {
    queued: '排队中', running: '执行中', completed: '已完成', failed: '失败',
    done: '完成', error: '失败', skipped: '跳过', online: '在线', interface: '规划中'
  };
  const ICONS = {
    logo: '<path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2L12 3z" fill="currentColor" stroke="none"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    chevronDown: '<path d="m6 9 6 6 6-6"/>',
    chevronRight: '<path d="m9 6 6 6-6 6"/>',
    chevronLeft: '<path d="m15 6-6 6 6 6"/>',
    message: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12z"/>',
    trash: '<path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13M10 11v5M14 11v5"/>',
    grid: '<rect x="4" y="4" width="6" height="6" rx="1.5"/><rect x="14" y="4" width="6" height="6" rx="1.5"/><rect x="4" y="14" width="6" height="6" rx="1.5"/><rect x="14" y="14" width="6" height="6" rx="1.5"/>',
    sliders: '<path d="M4 6h10M18 6h2M4 12h2M10 12h10M4 18h8M16 18h4"/><circle cx="16" cy="6" r="2"/><circle cx="8" cy="12" r="2"/><circle cx="14" cy="18" r="2"/>',
    spark: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/>',
    shield: '<path d="M12 3l7 3v5c0 4.4-2.9 8.1-7 9.6C7.9 19.1 5 15.4 5 11V6l7-3z"/><path d="m9 12 2 2 4-4"/>',
    arrowUp: '<path d="M12 19V5M6 11l6-6 6 6"/>',
    check: '<path d="m5 13 4 4L19 7"/>',
    copy: '<rect x="9" y="9" width="10" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h8"/>',
    external: '<path d="M14 4h6v6M20 4l-9 9M10 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-4"/>',
    trace: '<path d="M3 12h4l2.2-7 4.2 14L15.6 12H21"/>',
    layers: '<path d="m12 3 9 5-9 5-9-5 9-5z"/><path d="m3 13 9 5 9-5M3 17l9 5 9-5"/>',
    users: '<circle cx="9" cy="8" r="3.2"/><path d="M3.5 20a5.5 5.5 0 0 1 11 0"/><circle cx="17" cy="9" r="2.6"/><path d="M15.8 14.9A4.6 4.6 0 0 1 20.5 20"/>',
    refresh: '<path d="M20 11a8 8 0 0 0-14.7-3.5M4 4v4h4M4 13a8 8 0 0 0 14.7 3.5M20 20v-4h-4"/>',
    download: '<path d="M12 4v11M7 11l5 5 5-5M5 20h14"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.2"/>',
    play: '<path d="M8 5.5v13l11-6.5-11-6.5z"/>',
    edit: '<path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-3-3L5 17v3z"/><path d="M13.5 6.5l3 3"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>',
    file: '<path d="M6 3h8l4 4v14H6V3z"/><path d="M14 3v4h4M9 12h6M9 16h6"/>',
    database: '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.8"/><path d="M4.5 5.5v6c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8v-6M4.5 11.5v6c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8v-6"/>'
  };
  const ROBOT_SVG = `<svg class="ma-robot" viewBox="0 0 64 64" aria-hidden="true">
    <path class="ma-r-antenna-line" d="M32 14V8"/>
    <circle class="ma-r-antenna-dot" cx="32" cy="5" r="2.7"/>
    <rect class="ma-r-ear" x="3" y="27" width="9" height="15" rx="4.5"/>
    <rect class="ma-r-ear" x="52" y="27" width="9" height="15" rx="4.5"/>
    <rect class="ma-r-head" x="10" y="15" width="44" height="36" rx="13"/>
    <rect class="ma-r-face" x="16" y="22" width="32" height="23" rx="10"/>
    <circle class="ma-eye" cx="25" cy="32" r="3.2"/>
    <circle class="ma-eye" cx="39" cy="32" r="3.2"/>
    <path class="ma-mouth" d="M27 39q5 3.6 10 0"/>
  </svg>`;

  /* ----------------------------- 工具函数 ----------------------------- */
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(v) {
    return String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function ic(name, cls) {
    return `<svg${cls ? ` class="${cls}"` : ''} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ''}</svg>`;
  }
  function uid(prefix) {
    return (prefix || 'm') + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
  }
  function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
  function clamp(v, min, max) { return Math.min(max, Math.max(min, v)); }
  function readLS(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return fallback;
      return JSON.parse(raw);
    } catch (e) { return fallback; }
  }
  function writeLS(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* 忽略存储异常 */ }
  }
  function removeLS(key) { try { localStorage.removeItem(key); } catch (e) { /* ignore */ } }
  function fmtNum(v, digits) {
    if (v === null || v === undefined || v === '') return '—';
    const n = Number(v);
    if (!Number.isFinite(n)) return String(v);
    return n.toLocaleString('zh-CN', { maximumFractionDigits: digits === undefined ? 0 : digits });
  }
  function num(v) {
    if (v === null || v === undefined || v === '') return '—';
    const n = Number(v);
    if (!Number.isFinite(n)) return String(v);
    return String(Number(n.toFixed(2)));
  }
  function truncate(s, n) {
    const str = String(s === null || s === undefined ? '' : s).replace(/\s+/g, ' ').trim();
    return str.length > n ? str.slice(0, n - 1) + '…' : str;
  }
  function pad2(n) { return String(n).padStart(2, '0'); }
  function clockText(ts) {
    if (!ts) return '';
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return '';
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }
  function timeAgo(ts) {
    if (!ts) return '';
    const diff = Date.now() - new Date(ts).getTime();
    if (!Number.isFinite(diff) || diff < 0) return '刚刚';
    const min = Math.floor(diff / 60000);
    if (min < 1) return '刚刚';
    if (min < 60) return min + '分钟前';
    const hr = Math.floor(min / 60);
    if (hr < 24) return hr + '小时前';
    const day = Math.floor(hr / 24);
    if (day < 7) return day + '天前';
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return '';
    return (d.getMonth() + 1) + '/' + d.getDate();
  }
  function rangeText(d) {
    const a = d && d.time_start ? String(d.time_start).slice(0, 10) : '';
    const b = d && d.time_end ? String(d.time_end).slice(0, 10) : '';
    if (a && b) return a === b ? a : a + ' ~ ' + b;
    if (a) return a;
    if (b) return b;
    return '非时间序列 / 网格';
  }
  function rangeFrom(a, b) {
    const x = a ? String(a).slice(0, 10) : '';
    const y = b ? String(b).slice(0, 10) : '';
    if (x && y) return x === y ? x : x + ' ~ ' + y;
    if (x) return x + ' 起';
    if (y) return '截至 ' + y;
    return '全时段 / 全域';
  }
  function datasetRange(d) {
    const a = d && d.start ? String(d.start).slice(0, 10) : '';
    const b = d && d.end ? String(d.end).slice(0, 10) : '';
    if (a && b) return a === b ? a : a + ' ~ ' + b;
    return rangeText(d);
  }
  async function api(path, opts) {
    const options = opts || {};
    const headers = Object.assign({ Accept: 'application/json' }, options.body ? { 'Content-Type': 'application/json' } : {}, options.headers || {});
    let res;
    try {
      res = await fetch(path, Object.assign({}, options, { headers }));
    } catch (e) {
      throw new Error('无法连接本地服务，请确认服务已启动');
    }
    if (!res.ok) {
      let detail = '';
      try {
        const ct = res.headers.get('content-type') || '';
        if (ct.indexOf('json') >= 0) {
          const j = await res.json();
          detail = j.detail || j.message || JSON.stringify(j);
        } else {
          detail = await res.text();
        }
      } catch (e) { /* ignore */ }
      throw new Error(detail || ('HTTP ' + res.status));
    }
    const ct = res.headers.get('content-type') || '';
    return ct.indexOf('json') >= 0 ? res.json() : res.text();
  }
  function unpackList(v) {
    if (Array.isArray(v)) return v;
    if (v && Array.isArray(v.items)) return v.items;
    if (v && Array.isArray(v.datasets)) return v.datasets;
    return [];
  }
  function statusText(status) { return STATUS_LABELS[status] || status || '—'; }

  /* ----------------------------- Markdown ----------------------------- */
  function inlineMd(s) {
    let out = esc(s);
    out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
    out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    return out;
  }
  function md(text) {
    const lines = String(text === null || text === undefined ? '' : text).replace(/\r\n?/g, '\n').split('\n');
    let html = '';
    let list = null;
    let para = [];
    const flushPara = function () {
      if (para.length) { html += '<p>' + para.map(inlineMd).join('<br>') + '</p>'; para = []; }
    };
    const closeList = function () {
      if (list) { html += '</' + list + '>'; list = null; }
    };
    for (const raw of lines) {
      const line = raw.trim();
      if (!line) { flushPara(); closeList(); continue; }
      let m;
      if ((m = line.match(/^[-*]\s+(.*)$/))) {
        flushPara();
        if (list !== 'ul') { closeList(); html += '<ul>'; list = 'ul'; }
        html += '<li>' + inlineMd(m[1]) + '</li>';
        continue;
      }
      if ((m = line.match(/^\d+[.)]\s+(.*)$/))) {
        flushPara();
        if (list !== 'ol') { closeList(); html += '<ol>'; list = 'ol'; }
        html += '<li>' + inlineMd(m[1]) + '</li>';
        continue;
      }
      if ((m = line.match(/^>\s?(.*)$/))) {
        flushPara(); closeList();
        html += '<div class="ma-quote">' + inlineMd(m[1]) + '</div>';
        continue;
      }
      if ((m = line.match(/^#{1,4}\s+(.*)$/))) {
        flushPara(); closeList();
        html += '<p><strong>' + inlineMd(m[1]) + '</strong></p>';
        continue;
      }
      closeList();
      para.push(line);
    }
    flushPara();
    closeList();
    return html;
  }

  /* ----------------------------- 状态 ----------------------------- */
  let prefs = Object.assign({}, DEFAULT_PREFS);
  let sessions = [];
  let activeId = '';
let dock = { cx: null, cy: null, rx: null, ry: null };
  let mounted = false;
  let rootEl = null;
  let panelEl = null;
  let dockEl = null;
  let avatarEl = null;
  let hostEl = null;
  const ui = {
    open: false, view: 'chat', tab: 'chat',
    busy: false, workingText: '', workingDetail: '',
    orbit: [], orbitTotal: 0, liveKey: '', replaying: false,
    trace: null, clearArmed: false, aiClearArmed: false,
    doneAlert: false, doneAlertPage: false, modelMode: '', aiVerified: false, strategyApplying: false,
    externalBusy: {},
    reportPending: {},
    reportOpen: {}
  };
  const sys = {
    loaded: false, loading: false, pending: null, error: null, backendOk: false,
    ai: {}, local: {}, datasets: [], agents: [], overview: null, system: null, dataDir: null
  };
  const AI_MODE_LABELS = { local: '本地 LLM', api: 'API LLM', none: '不调用 LLM' };
  function currentAIMode() {
    const ai = sys.ai || {};
    const mode = ui.modelMode || ai.mode || (ai.configured ? 'api' : 'local');
    return AI_MODE_LABELS[mode] ? mode : 'local';
  }
  function localLLMState() { return sys.local || {}; }
  function localLLMReady() {
    const l = localLLMState();
    return !!(l.available || (l.loaded && l.model));
  }
  function localLLMStatusText() {
    const l = localLLMState();
    if (localLLMReady()) return '可用' + (l.model ? ' · ' + l.model : '');
    if (String(l.state || '') === 'disabled') return '已停用';
    return '不可用（未加载或未启动）' + (l.detail ? ' · ' + l.detail : '');
  }

  /* ----------------------------- 会话 ----------------------------- */
  function greetingMessage() {
    return {
      id: uid('m'), role: 'assistant', kind: 'greeting', time: Date.now(),
      content: '我是 **气象智能助手**。可以帮你分析气象数据、调度多智能体协作，也可以回答数据目录里的问题。'
    };
  }
  function createSession(activate) {
    const now = Date.now();
    const s = {
      id: uid('c'), title: '新会话', createdAt: now, updatedAt: now,
      messages: [greetingMessage()], taskId: null, datasetId: null
    };
    sessions.unshift(s);
    if (sessions.length > 30) sessions.length = 30;
    if (activate) activeId = s.id;
    persist();
    return s;
  }
  function normalizeSessions(raw) {
    if (!Array.isArray(raw)) return [];
    const out = [];
    for (const item of raw) {
      if (!item || typeof item !== 'object' || !item.id) continue;
      const messages = Array.isArray(item.messages) ? item.messages.filter(m => m && (m.role === 'user' || m.role === 'assistant')).map(m => Object.assign({}, m, { id: m.id || uid('m'), time: m.time || Date.now() })) : [];
      if (!messages.length) messages.push(greetingMessage());
      out.push({
        id: String(item.id),
        title: String(item.title || '新会话'),
        createdAt: Number(item.createdAt) || Date.now(),
        updatedAt: Number(item.updatedAt) || Date.now(),
        messages: messages,
        taskId: item.taskId || null,
        datasetId: item.datasetId || null
      });
    }
    return out;
  }
  function currentSession() {
    let s = sessions.find(x => x.id === activeId);
    if (!s) {
      if (!sessions.length) { s = createSession(false); activeId = s.id; }
      else { s = sessions[0]; activeId = s.id; }
    }
    return s;
  }
  function persist() {
    if (!prefs.saveHistory) return;
    try {
      let payload = sessions.slice(0, 30);
      let text = JSON.stringify(payload);
      while (text.length > 3500000 && payload.length > 1) {
        payload = payload.slice(0, -1);
        text = JSON.stringify(payload);
      }
      localStorage.setItem(STORE.sessions, text);
      localStorage.setItem(STORE.active, JSON.stringify(activeId));
    } catch (e) { /* 本地存储已满或不可用时静默降级到内存 */ }
  }
  function saveDock() {
    const v = viewportSize();
    const rx = Number.isFinite(dock.rx) ? dock.rx : (Number.isFinite(dock.cx) ? dock.cx / v.vw : 0.9);
    const ry = Number.isFinite(dock.ry) ? dock.ry : (Number.isFinite(dock.cy) ? dock.cy / v.vh : 0.9);
    writeLS(STORE.dock, { rx: clamp(rx, 0, 1), ry: clamp(ry, 0, 1) });
  }
  function initState() {
    const storedPrefs = readLS(STORE.prefs, null);
    prefs = Object.assign({}, DEFAULT_PREFS, storedPrefs && typeof storedPrefs === 'object' ? storedPrefs : {});
    if (prefs.saveHistory) {
      sessions = normalizeSessions(readLS(STORE.sessions, []));
      const savedActive = readLS(STORE.active, '');
      activeId = typeof savedActive === 'string' ? savedActive : '';
    }
    if (!sessions.length) {
      const s = createSession(false);
      activeId = s.id;
    }
    if (!sessions.some(s => s.id === activeId)) activeId = sessions[0].id;
    const savedDock = readLS(STORE.dock, null);
    const v = viewportSize();
    if (savedDock && Number.isFinite(savedDock.rx) && Number.isFinite(savedDock.ry)) {
      dock = { rx: savedDock.rx, ry: savedDock.ry, cx: v.vw * savedDock.rx, cy: v.vh * savedDock.ry };
    } else if (savedDock && Number.isFinite(savedDock.cx) && Number.isFinite(savedDock.cy)) {
      dock = { rx: savedDock.cx / v.vw, ry: savedDock.cy / v.vh, cx: savedDock.cx, cy: savedDock.cy };
    }
  }
  function switchSession(id) {
    if (ui.busy) { toast('当前任务还在协作中，请等待完成'); return; }
    if (!sessions.some(s => s.id === id)) return;
    activeId = id;
    ui.view = 'chat';
    ui.tab = 'chat';
    ui.trace = null;
    ui.clearArmed = false;
    persist();
    rootEl.classList.remove('ma-sidebar-open');
    renderAll();
    setInputFocus();
  }
  function newChat() {
    if (ui.busy) { toast('当前任务还在协作中，请等待完成'); return; }
    const s = createSession(true);
    ui.view = 'chat';
    ui.tab = 'chat';
    ui.trace = null;
    ui.clearArmed = false;
    rootEl.classList.remove('ma-sidebar-open');
    const input = $('#ma-input');
    if (input) { input.value = ''; autoSizeInput(); }
    updateComposerState();
    renderAll();
    setInputFocus();
  }
  function deleteSession(id) {
    if (ui.busy && id === activeId) { toast('当前会话有任务在执行，请等待完成'); return; }
    sessions = sessions.filter(s => s.id !== id);
    if (!sessions.length) {
      const s = createSession(false);
      activeId = s.id;
    } else if (activeId === id) {
      activeId = sessions[0].id;
      ui.trace = null;
    }
    persist();
    renderAll();
    toast('会话已删除');
  }
  function appendMessage(role, content, extra) {
    const s = currentSession();
    const msg = Object.assign({ id: uid('m'), role: role, content: content, time: Date.now() }, extra || {});
    s.messages.push(msg);
    s.updatedAt = Date.now();
    return msg;
  }
  function appendAssistant(content, extra) {
    return appendMessage('assistant', content, extra);
  }
  function updateTitleFromQuestion(q) {
    const s = currentSession();
    if (!s.title || s.title === '新会话') {
      const clean = String(q || '').replace(/\s+/g, ' ').trim();
      s.title = clean.length > 24 ? clean.slice(0, 24) + '…' : (clean || '新会话');
    }
  }

  /* ----------------------------- 系统状态 ----------------------------- */
  function loadSystem(force) {
    if (sys.loading) return sys.pending;
    if (sys.loaded && !force) return Promise.resolve(sys);
    sys.loading = true;
    const p = (async function () {
      const results = await Promise.allSettled([
        api('/api/overview'), api('/api/datasets'), api('/api/system'), api('/api/agents'),
        api('/api/local-llm/status')
      ]);
      const ov = results[0].status === 'fulfilled' ? results[0].value : null;
      const ds = results[1].status === 'fulfilled' ? results[1].value : null;
      const sy = results[2].status === 'fulfilled' ? results[2].value : null;
      const ag = results[3].status === 'fulfilled' ? results[3].value : null;
      const lc = results[4].status === 'fulfilled' ? results[4].value : null;
      sys.overview = ov;
      sys.datasets = unpackList(ds);
      sys.agents = unpackList(ag);
      if (!sys.agents.length) sys.agents = unpackList(ov && ov.agents);
      sys.system = sy && sy.system ? sy.system : null;
      sys.dataDir = sy && sy.data_dir ? sy.data_dir : null;
      sys.ai = (sy && sy.ai) || (ov && ov.ai) || {};
      sys.local = (lc && lc.local_llm && lc.local_llm.local) || (lc && lc.local) || {};
      sys.backendOk = results[0].status === 'fulfilled' || results[2].status === 'fulfilled';
      if (!sys.backendOk) {
        sys.error = (results[0].reason && results[0].reason.message) || (results[2].reason && results[2].reason.message) || '无法连接本地服务';
      } else {
        sys.error = null;
      }
      sys.loaded = true;
    })();
    sys.pending = p;
    return p.then(function () {
      sys.loading = false;
      sys.pending = null;
      if (rootEl) onSystemLoaded();
    }).catch(function (e) {
      sys.loading = false;
      sys.pending = null;
      sys.loaded = true;
      sys.backendOk = false;
      sys.error = (e && e.message) || String(e);
      if (rootEl) onSystemLoaded();
    });
  }
  function onSystemLoaded() {
    if (!rootEl) return;
    renderHeader();
    updateFooter();
    updateComposerState();
    const key = activePaneKey();
    if (key === 'context' || key === 'crew' || key === 'plugins' || key === 'settings') renderCurrentView();
  }
  function updateFooter() {
    const el = $('#ma-foot-service');
    if (!el) return;
    el.textContent = sys.loading ? '连接本地服务…' : (sys.backendOk ? '● 本地服务在线' : '● 本地服务离线');
    el.classList.toggle('ma-online', sys.backendOk);
  }
  function ensureDataSystem() {
    if (!sys.loaded && !sys.loading) loadSystem();
  }

  /* ----------------------------- 渲染：侧栏 / 头部 ----------------------------- */
  function renderSidebar() {
    const box = $('#ma-history');
    if (!box) return;
    const sorted = sessions.slice().sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
    let html = '';
    if (sorted.length) html += '<div class="ma-history-group">最近会话</div>';
    html += sorted.map(function (s) {
      return '<div class="ma-history-row' + (s.id === activeId ? ' is-active' : '') + '">' +
        '<button type="button" class="ma-history-item" data-ma-open-session="' + esc(s.id) + '" title="' + esc(s.title) + '">' +
        ic('message') + '<span class="ma-history-title">' + esc(s.title || '新会话') + '</span>' +
        '<span class="ma-history-time">' + esc(timeAgo(s.updatedAt)) + '</span></button>' +
        '<button type="button" class="ma-history-del" data-ma-del-session="' + esc(s.id) + '" title="删除会话" aria-label="删除会话">' + ic('trash') + '</button>' +
        '</div>';
    }).join('');
    if (!sorted.length) html = '<div class="ma-history-empty">还没有会话。点击“新会话”开始，或者直接问我。</div>';
    box.innerHTML = html;
    const countEl = $('#ma-history-count');
    if (countEl) countEl.textContent = sessions.length + ' 个';
    renderHeader();
  }
  function renderHeader() {
    if (!rootEl) return;
    const s = currentSession();
    const subPage = ui.view === 'plugins' || ui.view === 'settings';
    const titleEl = $('#ma-session-title');
    if (titleEl) titleEl.textContent = subPage ? (ui.view === 'plugins' ? '插件栏' : '设置') : (s.title || '新会话');
    const ai = sys.ai || {};
    const mode = currentAIMode();
    const modeCard = $('#ma-mode-chip');
    if (modeCard) {
      modeCard.hidden = subPage;
      modeCard.textContent = sys.backendOk ? '多智能体协作' : '本地模式';
    }
    const onlineCount = (sys.agents || []).filter(a => a.status === 'online').length;
    const modeCard2 = $('#ma-mode-chip2');
    if (modeCard2) {
      modeCard2.hidden = subPage;
      modeCard2.textContent = onlineCount ? onlineCount + ' 角色在线'
        : (mode === 'none' ? '不调用 LLM' : mode === 'local' ? (localLLMReady() ? '本地 LLM' : '基础功能') : (ai.configured ? 'API LLM' : '基础功能'));
    }
    const backBtn = $('#ma-back-chat');
    if (backBtn) backBtn.hidden = !subPage;
    const tabs = $('#ma-tabs');
    if (tabs) tabs.classList.toggle('is-hidden', subPage);
    const topbar = $('.ma-topbar', rootEl);
    if (topbar) topbar.classList.toggle('is-subpage', subPage);
    $$('[data-ma-tab]', rootEl).forEach(function (b) {
      if (b.classList.contains('ma-tab')) b.classList.toggle('is-active', ui.view === 'chat' && b.dataset.maTab === ui.tab);
    });
    $$('.ma-side-link', rootEl).forEach(function (b) {
      b.classList.toggle('is-active', b.dataset.maView === ui.view);
    });
    const taskChip = $('#ma-task-chip');
    if (taskChip) taskChip.hidden = subPage || !s.taskId;
    const hs = $('#ma-head-status');
    const hst = $('#ma-head-status-text');
    if (hs) hs.classList.toggle('is-offline', !sys.backendOk);
    if (hst) hst.textContent = sys.loading ? '连接中…'
      : (sys.backendOk ? (mode === 'none' ? 'LLM 已关闭'
        : mode === 'local' ? (localLLMReady() ? '本地 LLM 就绪' : '本地服务在线')
        : (ai.configured ? 'API LLM 已配置' : '本地服务在线')) : '本地服务离线');
  }
  function renderAll() {
    if (!rootEl) return;
    renderSidebar();
    renderHeader();
    updateFooter();
    updateComposerState();
    renderCurrentView();
  }
  function activePaneKey() {
    return ui.view === 'chat' ? ui.tab : ui.view;
  }
  function renderCurrentView() {
    if (!rootEl) return;
    const active = activePaneKey();
    const panes = { chat: 'ma-pane-chat', trace: 'ma-pane-trace', context: 'ma-pane-context', crew: 'ma-pane-crew', plugins: 'ma-pane-plugins', settings: 'ma-pane-settings' };
    Object.keys(panes).forEach(function (k) {
      const el = document.getElementById(panes[k]);
      if (el) el.classList.toggle('is-active', k === active);
    });
    renderHeader();
    if (active === 'chat') renderMessages();
    else if (active === 'trace') renderTrace();
    else if (active === 'context') renderContext();
    else if (active === 'crew') renderCrew();
    else if (active === 'plugins') renderPlugins();
    else if (active === 'settings') renderSettings();
  }

  /* ----------------------------- 渲染：对话 ----------------------------- */
  function renderMessage(m) {
    if (m.role === 'user') {
      return '<div class="ma-msg user" data-ma-msg-id="' + esc(m.id) + '"><div class="ma-bubble">' + esc(m.content) + '</div>' +
        '<div class="ma-user-meta"><span>' + esc(clockText(m.time)) + '</span>' +
        '<button type="button" class="ma-copy-btn" data-ma-copy="' + esc(m.id) + '" title="复制" aria-label="复制">' + ic('copy') + '</button></div></div>';
    }
    let body = m.kind === 'error'
      ? '<div class="ma-error">' + esc(m.content) + '</div>'
      : '<div class="ma-md">' + md(m.content) + '</div>';
    let extra = '';
    if (m.kind === 'plan' && m.plan) extra += renderPlanCard(m);
    if (m.kind === 'result' && m.result) extra += renderResultCard(m.result);
    if (m.kind === 'forecast-plan' && m.forecast) extra += renderForecastPlanCard(m);
    if (m.kind === 'forecast-result' && m.forecastResult) extra += renderForecastResultCard(m.forecastResult);
    if (m.kind === 'report' && m.report) extra += renderReportCard(m.report, m.id, !!ui.reportOpen[m.id]);
    return '<div class="ma-msg assistant" data-ma-msg-id="' + esc(m.id) + '"><div class="ma-assistant-head"><span class="ma-ai-avatar">' + ic('spark') + '</span><span>气象智能助手</span><span class="ma-msg-time">' + esc(clockText(m.time)) + '</span></div>' + body + extra + '</div>';
  }
  function renderPlanCard(m) {
    const p = m.plan || {};
    const ds = p.dataset || {};
    const ran = !!p.ran;
    const title = ds.name || p.dataset_id || '分析方案';
    const vm = p.variable_meta || {};
    const meta = [(vm.name || p.variable || '自动变量'), rangeFrom(p.start, p.end)].filter(Boolean).join(' · ') + (p.quality_score !== null && p.quality_score !== undefined ? ' · 数据质量 ' + p.quality_score : '');
    const reasons = Array.isArray(p.reasons) ? p.reasons.slice(0, 3) : [];
    return '<div class="ma-result-card">' +
      '<div class="ma-card-head"><span class="ma-card-title">' + esc(title) + '</span><span class="ma-badge ' + (ran ? 'gray' : 'blue') + '">' + (ran ? '已执行' : '待确认') + '</span></div>' +
      '<div class="ma-card-meta">' + esc(meta) + '</div>' +
      (reasons.length ? '<ul class="ma-plan-reasons">' + reasons.map(r => '<li>' + esc(r) + '</li>').join('') + '</ul>' : '') +
      (ran ? '' : '<div class="ma-card-actions"><button type="button" class="ma-btn primary" data-ma-run-plan="' + esc(m.id) + '">' + ic('play') + '开始分析</button><button type="button" class="ma-btn" data-ma-edit-plan="' + esc(m.id) + '">' + ic('edit') + '调整方案</button></div>') +
      '</div>';
  }
  function renderResultCard(r) {
    const st = r.stats || {};
    const unit = st.unit ? ' · ' + st.unit : '';
    const count = st.valid !== undefined ? st.valid : (st.n !== undefined ? st.n : st.count);
    const stats = [
      ['有效样本', fmtNum(count), ''],
      ['平均值', num(st.mean), unit],
      ['最大值', num(st.max), unit],
      ['最小值', num(st.min), unit]
    ];
    const ok = !(r.review && r.review.passed === false);
    const badge = ok
      ? '<span class="ma-badge ok">' + ic('check') + '审校通过</span>'
      : '<span class="ma-badge warn">' + ic('info') + '需人工复核</span>';
    const meta = [rangeFrom(r.start, r.end), r.quality !== null && r.quality !== undefined ? '数据质量 ' + r.quality : '', r.agents ? r.agents + ' 个智能体协作' : ''].filter(Boolean).join(' · ');
    return '<div class="ma-result-card">' +
      '<div class="ma-card-head"><span class="ma-card-title">' + esc((r.datasetName || '分析结果') + (r.variable ? ' · ' + r.variable : '')) + '</span>' + badge + '</div>' +
      '<div class="ma-card-meta">' + esc(meta) + '</div>' +
      '<div class="ma-stat-grid">' + stats.map(function (it) {
        return '<div class="ma-stat"><b>' + esc(it[1]) + '</b><span>' + esc(it[0]) + esc(it[2]) + '</span></div>';
      }).join('') + '</div>' +
      '<div class="ma-card-actions">' +
      (r.taskId ? '<button type="button" class="ma-btn primary" data-ma-open-report="' + esc(r.taskId) + '">' + ic('external') + '查看完整报告</button>' : '') +
      (r.taskId ? '<button type="button" class="ma-btn" data-ma-trace="' + esc(r.taskId) + '">' + ic('trace') + '协作轨迹</button>' : '') +
      '</div></div>';
  }
  function renderForecastPlanCard(m) {
    const p = m.forecast || {};
    const ds = p.dataset || {};
    const model = p.model || {};
    const hw = p.hardware || {};
    const target = p.target || {};
    const win = p.window || {};
    const cat = model.catalog || {};
    const mode = p.mode || {};
    const modeLabel = mode.label || (model.mode === 'quick' ? '大模型预测' : '模型训练');
    const modeId = mode.id || model.mode || '';
    const ran = !!m.ran;
    const est = Number(p.estimated_seconds);
    const estText = Number.isFinite(est) ? '约 ' + (est < 60 ? Math.max(1, Math.round(est)) + ' 秒' : (est / 60).toFixed(1) + ' 分钟') : '视训练/推理情况而定';
    const hwOk = hw.supported !== false;
    const hwText = hwOk
      ? (hw.need_training === false ? 'CPU 推理即可' : (hw.gpu ? 'GPU 可用 · CPU 亦可' : 'CPU 可运行'))
      : '硬件不支持本地训练，请改用大模型预测';
    const meta = [ds.name || '数据集', (target.label || '—') + ' · ' + (planFreqText(p.frequency)),
      (modeId === 'quick' ? '大模型预测（不训练）' : (model.architecture || '模型') + ' · ' + modeLabel) + (model.reuse ? '（复用已训练模型）' : ''),
      '预计 ' + estText].join(' · ');
    const warns = Array.from(new Set([].concat(p.warnings || [], hw.warnings || []).filter(Boolean)));
    return '<div class="ma-result-card">' +
      '<div class="ma-card-head"><span class="ma-card-title">' + esc(p.title || '未来预测方案') + '</span><span class="ma-badge ' + (ran ? 'gray' : 'blue') + '">' + (ran ? '已启动' : '待确认') + '</span></div>' +
      '<div class="ma-card-meta">' + esc(meta) + '</div>' +
      '<ul class="ma-plan-reasons">' +
        '<li>方式：' + esc(modeLabel) + (mode.description ? ' — ' + esc(mode.description) : '') + '</li>' +
        '<li>数据：' + esc(ds.name || '—') + ' · 同源观测至 ' + esc(String(win.training_effective_end || ds.time_end || '—').slice(0, 10)) + '</li>' +
        (p.coverage ? '<li>完整序列：共 ' + esc(p.coverage.total_steps_from_history || '—') + ' 步，其中衔接 ' + esc(p.coverage.lead_steps || 0) + ' 步</li>' : '') +
        '<li>硬件：' + esc(hwText) + (hw.estimated_memory_gb !== undefined ? ' · 预计内存 ' + esc(Number(hw.estimated_memory_gb).toFixed(2)) + ' GB' : '') + '</li>' +
        '<li>推理：' + esc(p.online && p.online.enabled ? '优先联网对齐最新观测（' + (p.online.provider || 'Open-Meteo') + '）' : '使用系统内数据') + '</li>' +
        (modeId === 'quick' ? '<li>说明：大模型预测不绑定单一论文模型、不训练模型参数，由已配置的大模型凭经验挑选同季相似轨迹并加权。</li>' : (cat.paper_title ? '<li>来源：' + esc(cat.paper_title) + (cat.paper_url ? ' · <a href="' + esc(cat.paper_url) + '" target="_blank" rel="noopener">论文</a>' : '') + (cat.code_url ? ' · <a href="' + esc(cat.code_url) + '" target="_blank" rel="noopener">源码</a>' : '') + '</li>' : '')) +
      '</ul>' +
      (p.coverage && p.coverage.note ? '<div class="ma-card-meta">' + esc(p.coverage.note) + '</div>' : '') +
      (warns.length ? '<div class="ma-forecast-warn">' + warns.map(w => '· ' + esc(w)).join('<br>') + '</div>' : '') +
      (ran ? '' : '<div class="ma-card-actions"><button type="button" class="ma-btn primary" data-ma-run-forecast="' + esc(m.id) + '">' + ic('play') + '开始预测（' + esc(estText) + '）</button><button type="button" class="ma-btn" data-ma-edit-forecast="' + esc(m.id) + '">' + ic('edit') + '调整问题</button></div>') +
      '</div>';
  }
  function planFreqText(freq) {
    return freq === 'hour' ? '小时尺度' : (freq === 'day' ? '日尺度' : (freq || '—'));
  }
  function renderForecastResultCard(r) {
    const review = r.review || {};
    const checks = review.checks || [];
    const ok = review.passed !== false;
    const bullets = (r.bullets || []).slice(0, 4);
    return '<div class="ma-result-card">' +
      '<div class="ma-card-head"><span class="ma-card-title">' + esc(r.title || '未来预测结果') + '</span>' +
        (ok ? '<span class="ma-badge ok">' + ic('check') + '审校 ' + esc(review.passed_count || checks.length) + '/' + esc(review.total || checks.length) + '</span>' : '<span class="ma-badge warn">' + ic('info') + '需人工复核</span>') + '</div>' +
      '<div class="ma-card-meta">' + esc([r.modeLabel || '', (r.sequence || []).length ? ('完整 ' + r.sequence.length + ' 步' + (r.lead ? '（衔接 ' + r.lead + ' 步）' : '')) : '', r.targetLabel || '', r.generatedAt ? clockText(r.generatedAt) : ''].filter(Boolean).join(' · ')) + '</div>' +
      (r.headline ? '<div class="ma-forecast-headline">' + esc(r.headline) + '</div>' : '') +
      (bullets.length ? '<ul class="ma-forecast-bullets">' + bullets.map(b => '<li>' + esc(b) + '</li>').join('') + '</ul>' : '') +
      ((r.chart_url || (r.sequence && r.sequence.length) || r.chartData) ? '<div class="ma-forecast-chart" data-ma-forecast-chart="' + esc(r.id || '') + '"></div>' : '') +
      '<div class="ma-card-actions">' +
        '<button type="button" class="ma-btn primary" data-ma-open-forecast="' + esc(r.id) + '">' + ic('external') + '查看完整预测报告</button>' +
        (r.report_url ? '<a class="ma-btn" href="/api/predictions/' + encodeURIComponent(r.id) + '/report/download" target="_blank" rel="noopener">' + ic('download') + '下载报告</a>' : '') +
    '</div></div>';
  }
  function reportPreview(content) {
    const host = document.createElement('div');
    host.innerHTML = content || '';
    let text = (host.textContent || '').replace(/\s+/g, ' ').trim();
    if (text.length > 180) text = text.slice(0, 180).replace(/\s+\S*$/, '') + '…';
    return text || '报告已生成。';
  }
  function renderReportCard(rep, msgId, open) {
    const isForecast = rep.kind === 'forecast';
    const title = rep.title || (isForecast ? '完整预测报告' : '完整分析报告');
    let content = '';
    if (isForecast) {
      if (window.MetPredictions && typeof window.MetPredictions.mdToHtml === 'function') {
        content = window.MetPredictions.mdToHtml(rep.markdown || '');
      } else {
        content = md(rep.markdown || '');
      }
    } else {
      content = rep.html || md(rep.markdown || '');
    }
    if (!content) content = '<p class="ma-report-empty">报告正文为空。</p>';
    const meta = isForecast ? '未来预测 · 已生成报告' : '多智能体分析 · 已生成报告';
    const download = rep.downloadUrl
      ? '<a class="ma-btn" href="' + esc(rep.downloadUrl) + '" target="_blank" rel="noopener">' + ic('download') + '下载报告</a>'
      : '';
    const preview = reportPreview(content);
    const toggle = '<button type="button" class="ma-btn' + (open ? '' : ' primary') + '" data-ma-report-toggle="' + esc(msgId || '') + '" aria-expanded="' + (open ? 'true' : 'false') + '">' +
      ic(open ? 'chevronDown' : 'chevronRight') + (open ? '收起报告' : '展开完整报告') + '</button>';
    return '<div class="ma-report-card' + (open ? ' is-open' : ' is-collapsed') + '" data-ma-report-card="' + esc(rep.kind || '') + '"' +
      (isForecast ? ' data-ma-report-pred="' + esc(rep.predId || '') + '"' : '') + '>' +
      '<div class="ma-report-head"><div class="ma-report-heading"><span class="ma-report-kicker">完整报告</span>' +
      '<span class="ma-report-title">' + esc(title) + '</span></div>' +
      '<span class="ma-report-meta">' + esc(meta) + '</span></div>' +
      (open
        ? '<div class="ma-report-body">' + content + '</div>'
        : '<div class="ma-report-preview"><span class="ma-report-preview-label">报告预览</span><p>' + esc(preview) + '</p></div>') +
      '<div class="ma-card-actions">' + toggle + download + '</div></div>';
  }
  function promptSuggestionsHtml() {
    return '<div class="ma-prompts">' +
      '<button type="button" class="ma-prompt" data-ma-prompt="预测武汉未来3天气温">预测武汉未来3天气温</button>' +
      '<button type="button" class="ma-prompt" data-ma-prompt="分析 2024 年武汉气温变化">分析 2024 年武汉气温变化</button>' +
      '<button type="button" class="ma-prompt" data-ma-prompt="2025 年 4 月湖北强降水过程">2025 年 4 月湖北强降水过程</button>' +
      '<button type="button" class="ma-prompt" data-ma-prompt="当前有哪些数据？">当前有哪些数据？</button>' +
      '</div>';
  }
  function renderMessages(opts) {
    opts = opts || {};
    const box = $('#ma-messages');
    if (!box) return;
    const prevTop = box.scrollTop;
    const wasNearBottom = box.scrollHeight - box.scrollTop - box.clientHeight <= 48;
    const s = currentSession();
    const msgs = s.messages || [];
    let html = msgs.map(renderMessage).join('');
    if (ui.busy) {
      html += '<div class="ma-msg assistant"><div class="ma-working"><span class="ma-ai-avatar">' + ic('spark') + '</span>' +
        '<span class="ma-dots"><i></i><i></i><i></i></span>' +
        '<span class="ma-working-text" id="ma-working-text">' + esc(ui.workingText || '正在处理…') + '</span></div>' +
        '<div class="ma-working-detail" id="ma-working-detail">' + (ui.workingDetail || '') + '</div></div>';
    }
    if (!msgs.some(m => m.role === 'user')) html += promptSuggestionsHtml();
    box.innerHTML = html;
    mountForecastCharts(box);
    const applyScroll = function () {
      if (!box.isConnected) return;
      if (opts.anchor) {
        // 一次性展示长消息（如完整报告）时对齐到该消息顶部，而不是盲目滚到底。
        const target = box.querySelector('[data-ma-msg-id="' + String(opts.anchor).replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"]');
        if (target) {
          const boxRect = box.getBoundingClientRect();
          const targetRect = target.getBoundingClientRect();
          box.scrollTop += targetRect.top - boxRect.top - 8;
        } else {
          box.scrollTop = Math.max(0, Math.min(prevTop, box.scrollHeight));
        }
        return;
      }
      // 流式生成/过程进度：原本在底部（或显式 follow）则持续跟随；用户翻到上面时不打扰。
      if (opts.follow === true || wasNearBottom) box.scrollTop = box.scrollHeight;
      else box.scrollTop = Math.max(0, Math.min(prevTop, box.scrollHeight));
    };
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(applyScroll); else applyScroll();
  }

  function mountForecastCharts(box) {
    if (!box) return;
    const s = currentSession();
    const byId = {};
    const reportById = {};
    (s.messages || []).forEach(function (m) {
      if (m && m.kind === 'forecast-result' && m.forecastResult && m.forecastResult.id) {
        byId[m.forecastResult.id] = m.forecastResult;
      }
      if (m && m.kind === 'report' && m.report && m.report.kind === 'forecast' && m.report.predId) {
        reportById[m.report.predId] = m.report;
      }
    });
    function specFor(fr, id, height) {
      const target = (fr && fr.targetLabel) || '预测目标';
      let subtitle = '目标：' + target;
      if (fr && fr.targetUnit) subtitle += '（' + fr.targetUnit + '）';
      if (fr && fr.historyEnd) subtitle += ' · 历史截至 ' + String(fr.historyEnd).replace('T', ' ').slice(0, 16);
      if (fr && fr.sequence && fr.sequence.length) subtitle += ' · 预测 ' + fr.sequence.length + ' 步';
      return {
        id: (fr && fr.id) || id || '',
        chartData: (fr && fr.chartData) || null,
        rows: (fr && fr.sequence) || [],
        columns: (fr && fr.columns) || [],
        targetKey: (fr && fr.targetKey) || '',
        label: (fr && fr.targetLabel) || '',
        unit: (fr && fr.targetUnit) || '',
        freq: (fr && fr.freq) || 'hour',
        windowStart: (fr && fr.windowStart) || null,
        title: (fr && fr.title) || '预测曲线',
        subtitle: subtitle,
        fallbackUrl: (fr && fr.chart_url) || (id ? '/api/predictions/' + encodeURIComponent(id) + '/chart' : ''),
        height: height
      };
    }
    if (window.MetChart && window.MetChart.mountForecast) {
      box.querySelectorAll('[data-ma-forecast-chart]').forEach(function (host) {
        const id = host.getAttribute('data-ma-forecast-chart') || '';
        const fr = byId[id];
        if (!fr) return;
        window.MetChart.mountForecast(host, specFor(fr, id, 250));
      });
    }
    // 助手内完整报告中的预测图：用报告消息携带的原始结果挂载动态 SVG。
    box.querySelectorAll('[data-ma-report-card="forecast"]').forEach(function (card) {
      const predId = card.getAttribute('data-ma-report-pred') || '';
      const rep = reportById[predId] || null;
      const fr = (rep && rep.forecastResult) || byId[predId] || null;
      const body = card.querySelector('.ma-report-body');
      if (!body) return;
      body.querySelectorAll('img').forEach(function (img) {
        const src = img.getAttribute('src') || '';
        if (src.indexOf('/api/predictions/') !== 0 || src.indexOf('/chart') === -1 || src.indexOf('/chart-data') >= 0) return;
        const host = document.createElement('div');
        host.className = 'ma-report-chart';
        host.setAttribute('data-ma-report-chart', predId);
        const p = img.closest('p');
        if (p && p.children.length === 1 && !p.textContent.trim()) p.replaceWith(host);
        else img.replaceWith(host);
      });
      if (!window.MetChart || !window.MetChart.mountForecast) return;
      body.querySelectorAll('[data-ma-report-chart]').forEach(function (host) {
        window.MetChart.mountForecast(host, specFor(fr, predId, 300));
      });
    });
  }

  /* ----------------------------- 渲染：轨迹 / 上下文 / 编队 ----------------------------- */
  function pageHead(title, sub, extra) {
    return '<div class="ma-page-head"><div><h2>' + esc(title) + '</h2><p>' + esc(sub) + '</p></div>' + (extra || '') + '</div>';
  }
  function loadingHtml(label) {
    return '<div class="ma-loading"><span class="ma-dots"><i></i><i></i><i></i></span>' + esc(label) + '</div>';
  }
  function emptyHtml(iconName, title, desc, extra) {
    return '<div class="ma-empty"><div class="ma-empty-icon">' + ic(iconName) + '</div><b>' + esc(title) + '</b>' + esc(desc) + (extra || '') + '</div>';
  }
  function ensureTrace(taskId) {
    if (!taskId) { ui.trace = null; return; }
    if (ui.trace && ui.trace.taskId === taskId && (ui.trace.loading || ui.trace.data || ui.trace.error)) return;
    ui.trace = { taskId: taskId, loading: true, data: null, error: null };
    api('/api/tasks/' + encodeURIComponent(taskId)).then(function (data) {
      if (!ui.trace || ui.trace.taskId !== taskId) return;
      ui.trace = { taskId: taskId, loading: false, data: data, error: null };
    }).catch(function (e) {
      if (!ui.trace || ui.trace.taskId !== taskId) return;
      ui.trace = { taskId: taskId, loading: false, data: null, error: (e && e.message) || String(e) };
    }).finally(function () {
      if (ui.view === 'chat' && ui.tab === 'trace' && currentSession().taskId === taskId) renderCurrentView();
    });
  }
  function stepDuration(step) {
    if (!step || !step.started_at || !step.finished_at) return '';
    const a = new Date(step.started_at).getTime();
    const b = new Date(step.finished_at).getTime();
    if (!Number.isFinite(a) || !Number.isFinite(b) || b < a) return '';
    const ms = b - a;
    if (ms < 1000) return Math.max(1, Math.round(ms)) + 'ms';
    if (ms < 60000) return (ms / 1000).toFixed(ms < 10000 ? 1 : 0) + 's';
    return Math.floor(ms / 60000) + 'm ' + Math.round((ms % 60000) / 1000) + 's';
  }
  function stepOutput(step) {
    const o = step && step.output;
    if (!o) return '';
    if (typeof o === 'string') return truncate(o, 190);
    if (typeof o === 'object') {
      for (const k of ['summary', 'finding', 'message', 'description', 'conclusion', 'text']) {
        if (o[k]) return truncate(o[k], 190);
      }
    }
    return '';
  }
  function renderTrace() {
    const page = $('#ma-trace-page');
    if (!page) return;
    const s = currentSession();
    const head = pageHead('协作轨迹', '查看智能体的执行步骤、耗时与交汇点；数据来自任务黑板。');
    if (!s.taskId) {
      page.innerHTML = head + emptyHtml('trace', '还没有协作轨迹',
        '先让我分析一个历史天气过程，我会把每个智能体做的事记录在这里。',
        '<div style="margin-top:14px"><button type="button" class="ma-btn primary" data-ma-prompt="分析 2024 年武汉气温变化">' + ic('play') + '开始一个分析</button></div>');
      return;
    }
    if (!ui.trace || ui.trace.taskId !== s.taskId) ensureTrace(s.taskId);
    const t = ui.trace;
    if (!t || t.loading) {
      page.innerHTML = head + loadingHtml('正在读取任务轨迹…');
      return;
    }
    if (t.error) {
      page.innerHTML = head + emptyHtml('info', '读取轨迹失败', t.error,
        '<div style="margin-top:14px"><button type="button" class="ma-btn" data-ma-refresh="trace">重试</button></div>');
      return;
    }
    const detail = t.data || {};
    const task = detail.task || {};
    const steps = (detail.steps || []).slice().sort((a, b) => (a.seq || 0) - (b.seq || 0));
    const agents = detail.agents || [];
    const agentMap = {};
    agents.forEach(function (a) { agentMap[a.id] = a; });
    const badgeCls = task.status === 'completed' ? 'ok' : (task.status === 'failed' ? 'warn' : 'blue');
    const title = task.title || task.question || task.dataset_name || s.title || '任务轨迹';
    const subParts = [];
    if (task.dataset_name) subParts.push(task.dataset_name);
    if (task.variable) subParts.push(task.variable);
    if (task.quality_score !== null && task.quality_score !== undefined) subParts.push('质量 ' + task.quality_score);
    subParts.push(steps.length + ' 个步骤');
    const stepHtml = steps.length ? steps.map(function (step) {
      const ag = agentMap[step.agent_id];
      const dur = stepDuration(step);
      const out = stepOutput(step);
      const failed = step.status === 'failed' || step.status === 'error';
      return '<div class="ma-trace-item"><div class="ma-trace-rail"><span class="ma-trace-dot' + (failed ? ' is-failed' : '') + '"></span></div>' +
        '<div class="ma-trace-body"><div class="ma-trace-name">' + esc(step.name || '执行步骤') + '</div>' +
        '<div class="ma-trace-meta"><b>' + esc(ag ? ag.name : (ROLE_META[step.agent_role] && ROLE_META[step.agent_role].name) || '智能体') + '</b>' +
        (dur ? ' · ' + esc(dur) : '') + (step.status ? ' · ' + esc(statusText(step.status)) : '') + '</div>' +
        (out ? '<div class="ma-trace-meta">' + esc(out) + '</div>' : '') + '</div></div>';
    }).join('') : '<div class="ma-empty">该任务还没有步骤记录。</div>';
    page.innerHTML = head +
      '<div class="ma-trace-card"><div class="ma-trace-head"><div><div class="ma-trace-title">' + esc(title) + '</div><div class="ma-trace-sub">' + esc(subParts.join(' · ')) + '</div></div>' +
      '<div class="ma-card-actions"><span class="ma-badge ' + badgeCls + '">' + esc(statusText(task.status)) + '</span>' +
      '<button type="button" class="ma-btn primary" data-ma-open-report="' + esc(s.taskId) + '">' + ic('external') + '查看完整报告</button></div></div></div>' +
      '<div class="ma-section-title">执行步骤</div>' +
      '<div class="ma-trace-card"><div class="ma-trace-list">' + stepHtml + '</div></div>';
  }
  function renderContext() {
    const page = $('#ma-context-page');
    if (!page) return;
    const head = pageHead('上下文', '当前会话可见的数据目录与数据质量概况；分析完成后关联数据集会高亮。',
      '<button type="button" class="ma-btn" data-ma-refresh="all" title="刷新数据目录">' + ic('refresh') + '刷新</button>');
    if (!sys.loaded) {
      page.innerHTML = head + loadingHtml('正在读取数据目录…');
      ensureDataSystem();
      return;
    }
    if (!sys.backendOk) {
      page.innerHTML = head + emptyHtml('info', '本地服务不可用', sys.error || '无法连接本地服务。请确认后端已启动。',
        '<div style="margin-top:14px"><button type="button" class="ma-btn" data-ma-refresh="all">' + ic('refresh') + '重试</button></div>');
      return;
    }
    const ov = sys.overview || {};
    const rows = sys.datasets || [];
    const totalRows = ov.rows !== undefined ? ov.rows : rows.reduce((acc, d) => acc + (Number(d.rows) || 0), 0);
    const avg = ov.avg_quality !== undefined ? ov.avg_quality : null;
    const cur = currentSession().datasetId;
    const summary = '<div class="ma-context-summary">' +
      '<span class="ma-summary-pill"><b>' + rows.length + '</b> 套数据集</span>' +
      '<span class="ma-summary-pill"><b>' + fmtNum(totalRows) + '</b> 总行数</span>' +
      '<span class="ma-summary-pill"><b>' + fmtNum(avg, 1) + '</b> 平均质量分</span>' +
      '<span class="ma-summary-pill"><b>' + fmtNum(ov.open_issues, 0) + '</b> 待处理问题</span>' +
      '</div>';
    const list = rows.length ? rows.map(function (d) {
      const score = Number(d.quality_score);
      const cls = Number.isFinite(score) ? (score >= 80 ? '' : (score >= 60 ? ' is-mid' : ' is-low')) : ' is-low';
      return '<div class="ma-dataset-row' + (d.id === cur ? ' is-current' : '') + '">' +
        '<span class="ma-dataset-format">' + esc(String(d.format || '—').toUpperCase().slice(0, 4)) + '</span>' +
        '<div class="ma-dataset-info"><div class="ma-dataset-name">' + esc(d.name || d.id) + '</div>' +
        '<div class="ma-dataset-meta">' + esc(rangeText(d)) + ' · ' + fmtNum(d.rows) + ' 行' + (d.license ? ' · ' + esc(d.license) : '') + '</div></div>' +
        '<span class="ma-dataset-score' + cls + '">质量 <b>' + (d.quality_score === null || d.quality_score === undefined ? '—' : esc(d.quality_score)) + '</b></span></div>';
    }).join('') : emptyHtml('database', '还没有接入数据', '可以到主系统的“数据目录”扫描或上传数据。');
    page.innerHTML = head + summary + '<div class="ma-section-title">数据集</div>' + list +
      '<div class="ma-help">当前会话分析完成后，使用的数据集会在这里高亮。质量分和问题数来自本地数据目录服务。</div>';
  }
  function renderCrew() {
    const page = $('#ma-crew-page');
    if (!page) return;
    const head = pageHead('智能体编队', '智能助手负责理解问题与编排；分析任务由以下角色通过共享黑板协作完成。');
    if (!sys.loaded) {
      page.innerHTML = head + loadingHtml('正在读取智能体编队…');
      ensureDataSystem();
      return;
    }
    if (!sys.backendOk) {
      page.innerHTML = head + emptyHtml('info', '本地服务不可用', sys.error || '无法读取智能体编队。',
        '<div style="margin-top:14px"><button type="button" class="ma-btn" data-ma-refresh="all">' + ic('refresh') + '重试</button></div>');
      return;
    }
    const agents = (sys.agents && sys.agents.length) ? sys.agents : FALLBACK_AGENTS;
    const flowRoles = ['orchestrator', 'data-steward', 'met-analyst', 'chart-artist', 'report-writer', 'reviewer'];
    const flowHtml = '<div class="ma-crew-flow"><span class="ma-crew-node is-ai">气象助手</span>' +
      flowRoles.map(function (r) {
        return '<span class="ma-crew-arrow">→</span><span class="ma-crew-node">' + esc(ROLE_META[r] ? ROLE_META[r].name : r) + '</span>';
      }).join('') + '</div>';
    const cards = agents.map(function (a) {
      const meta = ROLE_META[a.role] || { name: a.role || '智能体', short: '智' };
      const reserved = a.status !== 'online';
      return '<div class="ma-agent-card' + (reserved ? ' is-reserved' : '') + '">' +
        '<div class="ma-agent-head"><span class="ma-agent-avatar">' + esc(meta.short) + '</span>' +
        '<span class="ma-agent-name">' + esc(a.name || meta.name) + '</span>' +
        '<span class="ma-agent-status">' + esc(statusText(a.status)) + '</span></div>' +
        '<div class="ma-agent-duty">' + esc(a.duty || '') + '</div></div>';
    }).join('');
    page.innerHTML = head + flowHtml + '<div class="ma-section-title">角色清单</div><div class="ma-agent-grid">' + cards + '</div>' +
      '<div class="ma-help">历史分析任务经过：指挥调度 → 数据管家 → 气象分析 → 图表 → 报告 → 审校；预测任务由预测规划角色先出方案，确认后运行本地训练/推理并生成预测报告。隐私守卫已上线：用本地模型分析其他智能体的数据请求，给出放行/遮盖/拒绝裁决并留痕。</div>';
  }

  /* ----------------------------- 渲染：插件 / 设置 ----------------------------- */
  function toggleRow(key, iconName, title, desc) {
    const on = !!prefs[key];
    return '<div class="ma-row-card"><span class="ma-row-icon">' + ic(iconName) + '</span>' +
      '<div class="ma-row-info"><div class="ma-row-name">' + esc(title) + '</div><div class="ma-row-desc">' + esc(desc) + '</div></div>' +
      '<button type="button" class="ma-switch' + (on ? ' is-on' : '') + '" data-ma-toggle="' + esc(key) + '" role="switch" aria-checked="' + (on ? 'true' : 'false') + '" aria-label="' + esc(title) + '"></button></div>';
  }
  function renderPlugins() {
    const page = $('#ma-plugins-page');
    if (!page) return;
    const head = pageHead('插件栏', '控制悬浮助手的协作体验；开关只影响本浏览器中的助手，不会改动主系统服务。');
    if (!sys.loaded) {
      page.innerHTML = head + loadingHtml('正在读取可用插件…');
      ensureDataSystem();
      return;
    }
    const ov = sys.overview || {};
    const online = (sys.agents || []).filter(a => a.status === 'online').length;
    const rows = sys.datasets || [];
    let html = head;
    html += '<div class="ma-section-title">协作体验</div>';
    ['orbit', 'replay', 'autoRun', 'saveHistory'].forEach(function (k) {
      html += toggleRow(k, k === 'orbit' ? 'spark' : k === 'replay' ? 'trace' : k === 'autoRun' ? 'play' : 'file', PREF_LABELS[k], PREF_DESCS[k]);
    });
    html += '<div class="ma-section-title">内置能力</div>';
    const builtins = [
      { icon: 'database', title: '数据目录', desc: rows.length + ' 套数据集 · ' + fmtNum(ov.rows) + ' 行；支持接入、扫描与质量巡检', meta: '内置' },
      { icon: 'layers', title: '多智能体工作流', desc: (online || 6) + ' 个在线角色 · 共享黑板 · 审校复算', meta: '内置' },
      { icon: 'shield', title: '质量治理', desc: '待处理质量问题 ' + fmtNum(ov.open_issues, 0) + ' 个（高 ' + fmtNum((ov.issue_counts || {}).high, 0) + ' / 中 ' + fmtNum((ov.issue_counts || {}).medium, 0) + ' / 低 ' + fmtNum((ov.issue_counts || {}).low, 0) + '）', meta: '内置' },
      { icon: 'file', title: '报告与图表', desc: '每次分析生成过程图、月尺度图与可回看报告', meta: '内置' },
      { icon: 'spark', title: '预测规划', desc: '支持「模型训练」与「大模型预测」两种方式；对齐同源最新观测，输出完整历史+预测序列、预测报告与审校结论。', meta: '' }
    ];
    html += builtins.map(function (b) {
      return '<div class="ma-row-card"><span class="ma-row-icon green">' + ic(b.icon) + '</span>' +
        '<div class="ma-row-info"><div class="ma-row-name">' + esc(b.title) + '</div><div class="ma-row-desc">' + esc(b.desc) + '</div></div>' +
        '<span class="ma-row-meta">' + esc(b.meta) + '</span></div>';
    }).join('');
    html += '<div class="ma-help">协作气泡与过程回放用于展示“智能助手调用其他智能体”的过程；关闭“自动执行分析”后，分析问题会先给出方案卡片，由你点击“开始分析”确认。</div>';
    page.innerHTML = html;
  }
  function settingsKv(key, value) {
    return '<div class="ma-kv"><span class="ma-kv-key">' + esc(key) + '</span><span class="ma-kv-val">' + esc(value === null || value === undefined || value === '' ? '—' : value) + '</span></div>';
  }
  function renderSettings() {
    const page = $('#ma-settings-page');
    if (!page) return;
    const head = pageHead('设置', '模型连接、助手偏好、悬浮窗位置与本地会话数据。',
      '<button type="button" class="ma-btn" data-ma-refresh="all" title="刷新系统信息">' + ic('refresh') + '刷新</button>');
    if (!sys.loaded) {
      page.innerHTML = head + loadingHtml('正在读取系统信息…');
      ensureDataSystem();
      return;
    }
    const ai = sys.ai || {};
    const sy = sys.system || {};
    const mode = currentAIMode();
    const local = localLLMState();
    const localReady = localLLMReady();
    const verified = !!ui.aiVerified;
    const modeLabel = AI_MODE_LABELS[mode];
    const aiSource = mode === 'local' ? '本机硬件自动探测'
      : mode === 'none' ? '不调用模型'
      : ai.source === 'settings' ? '设置页配置（立即生效）' : ai.source === 'env' ? '环境变量 / .env' : '未配置';
    const keyPlaceholder = ai.has_key
      ? '已保存 ' + (ai.key_hint || '••••') + '，留空保持不变；输入新 Key 可替换'
      : 'sk-...（只写不读回）';
    const statusVal = mode === 'local'
      ? (localReady ? (verified ? '本地 LLM 可用（连接正常）' : '本地 LLM 可用（未测试）') + (local.model ? ' · ' + local.model : '') : '本地 LLM 不可用（将使用基础功能）')
      : mode === 'api'
        ? (ai.configured ? ((verified ? '已配置（连接正常）' : '已配置（未测试）') + ' · ' + (ai.model || '已配置模型')) : '未配置（云端不可用时可回退本地）')
        : '不调用 LLM（仅基础功能）';
    const workVal = mode === 'local' ? '自由对话调用本地 LLM；分析问题走本地多智能体工作流'
      : mode === 'api' ? '自由对话优先 API LLM，断网/不可用时自动回退本地 LLM；分析问题走本地多智能体工作流'
      : '基础功能 + 本地多智能体工作流；预测仍可用（本机有预测模型/训练能力时）';
    let html = head;
    html += '<div class="ma-section-title">模型与连接</div><div class="ma-settings-card">' +
      settingsKv('模型来源', modeLabel) +
      settingsKv('当前状态', statusVal) +
      settingsKv('配置来源', aiSource) +
      settingsKv('API Key', mode === 'api' ? (ai.has_key ? ('已保存 ' + (ai.key_hint || '••••')) : '未保存') : '无需填写') +
      settingsKv('工作方式', workVal) +
      settingsKv('本地服务', sys.backendOk ? ('在线 · ' + location.origin) : '离线') +
      '</div>';
    const modes = [
      { id: 'local', title: '本地 LLM', desc: '自动识别本机硬件；只读调用已加载模型；与隐私守卫共用' },
      { id: 'api', title: 'API LLM', desc: '填写云端 OpenAI / Anthropic 兼容接口' },
      { id: 'none', title: '不调用 LLM', desc: '仅使用基础功能与本地多智能体工作流' }
    ];
    const modesHtml = '<div class="ma-llm-modes" role="group" aria-label="模型来源">' + modes.map(function (m) {
      return '<button type="button" class="ma-llm-mode' + (m.id === mode ? ' active' : '') + '" data-ma-llm-mode="' + m.id + '" aria-pressed="' + (m.id === mode ? 'true' : 'false') + '">' +
        '<strong>' + esc(m.title) + '</strong><small>' + esc(m.desc) + '</small></button>';
    }).join('') + '</div>';
    let cardHtml = '';
    if (mode === 'local') {
      const strategyLabel = ai.local_strategy_label || '固定 Spark 1.7B Q4_K_M';
      const strategyDesc = ai.local_strategy_desc || '按显存上限自动计算上下文长度，不需要额外的上下文压缩工具。';
      const strategies = Array.isArray(ai.local_strategies) && ai.local_strategies.length
        ? ai.local_strategies
        : [{ id: 'fixed_spark_1_7b', label: strategyLabel, desc: strategyDesc }];
      const strategiesHtml = '<div class="ma-local-strategies" role="group" aria-label="本地 LLM 基座策略">' +
        '<div class="ma-local-strategy-title">本地 LLM 基座</div>' +
        strategies.map(function (s) {
          const active = (ai.local_strategy || 'fixed_spark_1_7b') === s.id;
          return '<button type="button" class="ma-local-strategy' + (active ? ' active' : '') + '" data-ma-local-strategy="' + esc(s.id) + '" aria-pressed="' + (active ? 'true' : 'false') + '">' +
            '<strong>' + esc(s.label || s.id) + '</strong><small>' + esc(s.desc || '') + '</small></button>';
        }).join('') + '</div>';
      cardHtml = '<div class="ma-settings-card ma-ai-card">' + modesHtml +
        '<div class="ma-ai-intro">本地 LLM 由本机硬件自动探测，无需填写 URL、模型名称或 API Key；它和「隐私守卫智能体」共用同一个本地模型。本系统平时只读调用已加载模型；选择基座后点「按策略加载本地基座」才会请本机 LLM 插件加载对应模型。</div>' +
        '<div class="ma-local-panel">' +
        settingsKv('本地模型', local.model || '由本地 LLM 插件自动选择') +
        settingsKv('服务地址', local.base_url || '自动探测（无需填写）') +
        settingsKv('本地状态', localLLMStatusText()) +
        '</div>' +
        strategiesHtml +
        '<div class="ma-local-note">' + esc(strategyDesc) + ' 当前策略只是偏好；点击下方按钮后才会切换到所选基座。</div>' +
        '<div class="ma-card-actions">' +
        '<button type="button" class="ma-btn primary" data-ma-apply-local="1"' + (ui.strategyApplying ? ' disabled' : '') + '>' + ic('download') + (ui.strategyApplying ? '正在加载基座…' : '按策略加载本地基座') + '</button>' +
        '<button type="button" class="ma-btn" data-ma-test-ai="1">' + ic('spark') + '测试本地连接</button></div>' +
        '<div class="ma-ai-result" id="ma-ai-result" hidden></div>' +
        '</div>';
    } else if (mode === 'api') {
      cardHtml = '<div class="ma-settings-card ma-ai-card">' + modesHtml +
        '<div class="ma-ai-intro">自由对话可接入 OpenAI 兼容接口或 Anthropic Messages 兼容接口（如 DSH 的 https://api.deepseek.com/anthropic）；Base URL 含 anthropic 时自动使用 Anthropic 协议。分析类问题仍由本地多智能体执行确定性计算，数值不交给模型编造。</div>' +
        '<label class="ma-field"><span>Base URL</span><input id="ma-ai-base" type="url" spellcheck="false" placeholder="https://api.deepseek.com/v1 或 https://api.deepseek.com/anthropic" value="' + esc(ai.base_url || '') + '"></label>' +
        '<label class="ma-field"><span>模型名称</span><input id="ma-ai-model" type="text" spellcheck="false" placeholder="deepseek-chat" value="' + esc(ai.model || '') + '"></label>' +
        '<label class="ma-field"><span>API Key</span><input id="ma-ai-key" type="password" autocomplete="off" spellcheck="false" placeholder="' + esc(keyPlaceholder) + '"></label>' +
        '<div class="ma-card-actions">' +
        '<button type="button" class="ma-btn primary" data-ma-save-ai="1">' + ic('check') + '保存配置</button>' +
        '<button type="button" class="ma-btn" data-ma-test-ai="1">' + ic('spark') + '保存并测试连接</button>' +
        (ai.source === 'settings' ? '<button type="button" class="ma-btn ma-danger-btn" data-ma-clear-ai="1">' + (ui.aiClearArmed ? '确认清除？再点一次' : '清除设置页配置') + '</button>' : '') +
        '</div>' +
        '<div class="ma-ai-result" id="ma-ai-result" hidden></div>' +
        '</div>';
    } else {
      cardHtml = '<div class="ma-settings-card ma-ai-card">' + modesHtml +
        '<div class="ma-ai-intro">已选择不调用 LLM。自由对话将由基础功能回答；数据查询、分析规划、多智能体分析与报告仍可用。</div>' +
        '<div class="ma-local-note">预测仍可用（本机有可用的预测模型 / 训练能力时）；无 LLM 时预测规划会降级为算法相似度或本地训练边界模式，依赖外部模型的步骤会明确提示不可用。</div>' +
        '<div class="ma-ai-result" id="ma-ai-result" hidden></div>' +
        '</div>';
    }
    html += cardHtml;
    let helpText;
    if (mode === 'none') {
      helpText = '当前不调用 LLM：基础功能、数据查询、分析规划与多智能体工作流仍可使用；预测在本机有模型/训练能力时仍可用。';
    } else if (mode === 'local') {
      helpText = '本地 LLM 自动根据本机硬件探测，无需填写 URL、模型名称或 API Key，并与隐私守卫共用同一本地模型。选择基座后点「按策略加载本地基座」可请本机 LLM 插件加载对应模型；本地不可用或断网时，自由对话退回基础功能，分析与预测不中断。';
    } else {
      helpText = ai.configured
        ? 'API LLM 已启用' + (verified ? '（连接正常）。' : '（尚未测试连通性，可点“保存并测试连接”验证）。') + '断网或云端不可用时自动回退本地 LLM；分析任务仍由本地多智能体执行，过程可在“轨迹”中查看。'
        : esc(ai.hint || '未配置 API LLM。可切换为本地 LLM（自动探测），或在上方填写并保存云端接口。');
    }
    html += '<div class="ma-help">' + helpText + '</div>';
    html += '<div class="ma-section-title">助手偏好</div>';
    ['autoRun', 'orbit', 'replay', 'saveHistory'].forEach(function (k) {
      html += toggleRow(k, k === 'orbit' ? 'spark' : k === 'replay' ? 'trace' : k === 'autoRun' ? 'play' : 'file', PREF_LABELS[k], PREF_DESCS[k]);
    });
    html += '<div class="ma-section-title">悬浮窗</div><div class="ma-settings-card">' +
      settingsKv('绑定方式', '会话框右下角与悬浮圆中心绑定，拖动任意一处一起移动') +
      settingsKv('默认位置', '悬浮圆位于右下角，会话框在它的左上方') +
      '<div class="ma-card-actions" style="padding:6px 2px 8px"><button type="button" class="ma-btn" data-ma-reset-dock="1">' + ic('refresh') + '重置悬浮位置</button></div>' +
      '</div>';
    html += '<div class="ma-section-title">会话数据</div><div class="ma-settings-card">' +
      settingsKv('本地会话', sessions.length + ' 个' + (prefs.saveHistory ? ' · 已开启自动保存' : ' · 仅保留在当前页面内存')) +
      '<div class="ma-card-actions" style="padding:6px 2px 10px">' +
      '<button type="button" class="ma-btn" data-ma-export="1">' + ic('download') + '导出会话 JSON</button>' +
      '<button type="button" class="ma-btn ma-danger-btn" data-ma-clear-history="1">' + (ui.clearArmed ? '确认清空？再点一次' : '清空全部会话') + '</button>' +
      '</div></div>';
    if (sys.system) {
      html += '<div class="ma-section-title">运行环境</div><div class="ma-settings-card">' +
        settingsKv('系统', sy.platform || '—') +
        settingsKv('Python', sy.python || '—') +
        settingsKv('CPU / 内存', (sy.cpu_count !== undefined ? sy.cpu_count : '—') + ' 核 / ' + (sy.memory_gb !== undefined ? sy.memory_gb : '—') + ' GB') +
        settingsKv('GPU', sy.gpu ? (sy.gpu_name || '可用') : '未检测到') +
        settingsKv('数据目录', sys.dataDir || '—') +
        '</div>';
    }
    html += '<div class="ma-help">助手的界面与会话保存在当前浏览器；数据、分析任务与报告仍由本地服务管理。本地模型由本机 LLM 插件管理（本系统平时只读调用，只有点击「按策略加载本地基座」时才请求插件加载所选模型），与隐私守卫共用同一模型；本地不可用时自动退回基础功能。</div>';
    page.innerHTML = html;
  }
  function togglePref(key) {
    if (!(key in prefs)) return;
    prefs[key] = !prefs[key];
    writeLS(STORE.prefs, prefs);
    if (key === 'saveHistory') {
      if (prefs.saveHistory) { persist(); toast('已开启会话本地保存'); }
      else { removeLS(STORE.sessions); removeLS(STORE.active); toast('已关闭会话本地保存（当前会话保留在内存）'); }
    } else {
      if (key === 'orbit' && !prefs.orbit) clearOrbit();
      toast(PREF_LABELS[key] + (prefs[key] ? '已开启' : '已关闭'));
    }
    renderCurrentView();
    if (key === 'saveHistory') updateFooter();
  }
  function setAIResult(kind, text) {
    const box = $('#ma-ai-result');
    if (!box) { if (text) toast(text); return; }
    box.hidden = false;
    box.className = 'ma-ai-result' + (kind === 'ok' ? ' is-ok' : kind === 'error' ? ' is-error' : '');
    box.textContent = String(text || '');
  }
  function readAIForm() {
    const base = $('#ma-ai-base');
    const model = $('#ma-ai-model');
    const key = $('#ma-ai-key');
    return {
      base_url: base ? String(base.value || '').trim() : '',
      model: model ? String(model.value || '').trim() : '',
      api_key: key ? String(key.value || '').trim() : ''
    };
  }
  async function handleModelMode(mode) {
    if (!AI_MODE_LABELS[mode] || mode === currentAIMode()) return;
    const prev = currentAIMode();
    ui.modelMode = mode;
    ui.aiVerified = false;
    if (ui.view === 'settings') renderSettings();
    if (mode === 'api') {
      toast('请填写 API LLM 连接信息并保存');
      return;
    }
    try {
      await api('/api/ai/config', { method: 'POST', body: JSON.stringify({ mode: mode }) });
      await loadSystem(true);
      ui.modelMode = '';
      window.dispatchEvent(new CustomEvent('met:ai-changed'));
      if (ui.view === 'settings') renderSettings();
      toast('模型来源已切换为「' + AI_MODE_LABELS[mode] + '」');
    } catch (e) {
      ui.modelMode = prev;
      if (ui.view === 'settings') renderSettings();
      toast('切换失败：' + ((e && e.message) || e));
    }
  }
  async function handleLocalStrategy(strategy) {
    const ai = sys.ai || {};
    if (!strategy || strategy === (ai.local_strategy || 'fixed_spark_1_7b')) return;
    if (ui.strategySaving) return;
    ui.strategySaving = true;
    try {
      await api('/api/ai/config', {
        method: 'POST',
        body: JSON.stringify({ mode: 'local', local_strategy: strategy })
      });
      await loadSystem(true);
      ui.modelMode = '';
      window.dispatchEvent(new CustomEvent('met:ai-changed'));
      if (ui.view === 'settings') renderSettings();
      const next = (sys.ai && sys.ai.local_strategy_label) || strategy;
      toast('基座策略已保存为「' + next + '」；点「按策略加载本地基座」后生效');
    } catch (e) {
      toast('切换基座策略失败：' + ((e && e.message) || e));
    } finally {
      ui.strategySaving = false;
    }
  }
  async function handleLocalApply() {
    if (ui.strategyApplying) return;
    const strategy = (sys.ai && sys.ai.local_strategy) || 'fixed_spark_1_7b';
    ui.strategyApplying = true;
    if (ui.view === 'settings') renderSettings();
    setAIResult('', '正在请本机 LLM 插件按策略加载基座，可能需要几十秒…');
    let kind = 'ok';
    let message = '';
    try {
      const r = await api('/api/ai/local/apply', {
        method: 'POST',
        body: JSON.stringify({ local_strategy: strategy })
      });
      await loadSystem(true);
      ui.aiVerified = false;
      const applied = (r && r.applied) || {};
      message = '已按策略加载基座：' + (applied.model || '未知模型') +
        (applied.loaded === false ? '（插件尚未完成加载）' : '（当前已加载）');
      toast('本地基座已就绪：' + (applied.model || '本地模型'));
    } catch (e) {
      kind = 'error';
      message = '加载基座失败：' + ((e && e.message) || e);
    } finally {
      ui.strategyApplying = false;
      if (ui.view === 'settings') renderSettings();
      setAIResult(kind, message);
    }
  }
  async function handleAISave(testAfter) {
    const mode = currentAIMode();
    const f = readAIForm();
    const saveBtn = $('[data-ma-save-ai]');
    const testBtn = $('[data-ma-test-ai]');
    if (saveBtn) saveBtn.disabled = true;
    if (testBtn) testBtn.disabled = true;
    ui.aiVerified = false;
    if (mode === 'none') testAfter = false;
    setAIResult('', testAfter ? '正在保存并测试连接…' : '正在保存配置…');
    try {
      const body = mode === 'api' ? Object.assign({ mode: 'api' }, f) : { mode: mode };
      await api('/api/ai/config', { method: 'POST', body: JSON.stringify(body) });
      await loadSystem(true);
      ui.modelMode = '';
      window.dispatchEvent(new CustomEvent('met:ai-changed'));
      if (ui.view === 'settings') renderSettings();
      if (testAfter && mode !== 'none') {
        try {
          const r = await api('/api/ai/test', { method: 'POST', body: '{}' });
          ui.aiVerified = true;
          const proto = mode === 'local' || r.backend === 'local' || r.protocol === 'openai-local'
            ? '本地 LLM' : r.protocol === 'anthropic' ? 'Anthropic Messages' : 'OpenAI Chat Completions';
          const text = '连接成功：' + (r.model || '') + ' · ' + proto + ' · 延迟 ' + (r.latency_ms !== undefined ? r.latency_ms + ' ms' : '—') +
            (r.reply ? ' · 回复「' + truncate(r.reply, 60) + '」' : '');
          if (ui.view === 'settings') {
            renderSettings();
            setAIResult('ok', text);
          }
          toast(mode === 'local' ? '本地模型连接成功' : '模型连接成功');
        } catch (e2) {
          if (ui.view === 'settings') renderSettings();
          setAIResult('error', '配置已保存，但连接测试失败：' + ((e2 && e2.message) || e2));
          toast('已保存配置，但测试连接失败');
        }
      } else {
        const msg = mode === 'none'
          ? '已保存，当前不调用 LLM；数据查询、分析规划与预测等基础功能仍可使用。'
          : mode === 'local'
            ? '已保存，当前使用本地 LLM（尚未测试连通性，可点「测试本地连接」）。'
            : '已保存，新的 API LLM 配置已立即生效（尚未测试连通性，可点“保存并测试连接”验证）。';
        setAIResult('ok', msg);
        toast(mode === 'none' ? '模型来源已切换为「不调用 LLM」' : '模型配置已保存');
      }
    } catch (e) {
      setAIResult('error', '保存失败：' + ((e && e.message) || e));
    } finally {
      const sb = $('[data-ma-save-ai]');
      const tb = $('[data-ma-test-ai]');
      if (sb) sb.disabled = false;
      if (tb) tb.disabled = false;
    }
  }
  async function handleAIClear() {
    if (!ui.aiClearArmed) {
      ui.aiClearArmed = true;
      renderSettings();
      toast('再点一次确认清除设置页模型配置（会回退到 .env / 环境变量）');
      setTimeout(function () {
        if (ui.aiClearArmed) {
          ui.aiClearArmed = false;
          if (ui.view === 'settings') renderSettings();
        }
      }, 4000);
      return;
    }
    ui.aiClearArmed = false;
    ui.aiVerified = false;
    ui.modelMode = '';
    try {
      await api('/api/ai/config', { method: 'DELETE' });
      await loadSystem(true);
      window.dispatchEvent(new CustomEvent('met:ai-changed'));
      renderSettings();
      const cur = sys.ai || {};
      const msg = cur.mode === 'api' ? '已清除设置页配置，当前回退到环境变量 / .env 的 API LLM。'
        : cur.mode === 'local' ? '已清除设置页配置，当前使用本地 LLM（自动探测）；本地不可用时退回基础功能。'
        : '已清除设置页配置，当前不调用 LLM。';
      setAIResult('ok', msg);
      toast('已清除设置页模型配置');
    } catch (e) {
      setAIResult('error', '清除失败：' + ((e && e.message) || e));
    }
  }
  async function refreshAll(which) {
    if (which === 'trace') {
      ui.trace = null;
      ensureTrace(currentSession().taskId);
      renderCurrentView();
      return;
    }
    try {
      await loadSystem(true);
      if (ui.view === 'chat' && ui.tab === 'trace' && currentSession().taskId) {
        ui.trace = null;
        ensureTrace(currentSession().taskId);
      }
      renderCurrentView();
      toast('已刷新');
    } catch (e) {
      toast('刷新失败：' + ((e && e.message) || e));
    }
  }
  function clearAllHistory() {
    if (!ui.clearArmed) {
      ui.clearArmed = true;
      renderSettings();
      toast('再点一次确认清空全部本地会话（4 秒内有效）');
      setTimeout(function () {
        if (ui.clearArmed) {
          ui.clearArmed = false;
          if (ui.view === 'settings') renderSettings();
        }
      }, 4000);
      return;
    }
    ui.clearArmed = false;
    sessions = [];
    const s = createSession(false);
    activeId = s.id;
    ui.trace = null;
    ui.tab = 'chat';
    ui.view = 'chat';
    removeLS(STORE.sessions);
    removeLS(STORE.active);
    if (prefs.saveHistory) persist();
    renderAll();
    toast('已清空全部会话');
  }
  function exportSessions() {
    try {
      const payload = { exportedAt: new Date().toISOString(), app: '气象数智协作系统', assistant: '悬浮智能助手', sessions: sessions };
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'met-assistant-sessions-' + new Date().toISOString().slice(0, 10) + '.json';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 1200);
      toast('已导出会话文件');
    } catch (e) { toast('导出失败：' + ((e && e.message) || e)); }
  }

  /* ----------------------------- 悬浮圆 / 协作气泡 ----------------------------- */
  function renderOrbit() {
    const box = $('#ma-sats');
    if (!box) return;
    if (!ui.orbit.length) {
      box.innerHTML = '';
      box.classList.remove('is-leaving');
      if (dockEl) dockEl.classList.remove('has-sats');
      return;
    }
    const total = Math.max(ui.orbitTotal || ui.orbit.length, ui.orbit.length, 1);
    let radius = total <= 2 ? 64 : total === 3 ? 68 : total === 4 ? 72 : 76;
    const v = viewportSize();
    const center = getDockCenter();
    const reach = radius + 28;
    const edge = 8;
    const blockRight = center.cx + reach > v.vw - edge;
    const blockLeft = center.cx - reach < edge;
    const blockBottom = center.cy + reach + 20 > v.vh - edge;
    const blockTop = center.cy - reach < edge;
    let start = -Math.PI / 2;
    let span = Math.PI * 2;
    if (blockRight && blockBottom) { start = Math.PI; span = Math.PI / 2; }
    else if (blockLeft && blockBottom) { start = Math.PI * 1.5; span = Math.PI / 2; }
    else if (blockRight && blockTop) { start = Math.PI / 2; span = Math.PI / 2; }
    else if (blockLeft && blockTop) { start = 0; span = Math.PI / 2; }
    else if (blockRight) { start = Math.PI / 2; span = Math.PI; }
    else if (blockLeft) { start = -Math.PI / 2; span = Math.PI; }
    else if (blockBottom) { start = Math.PI; span = Math.PI; }
    else if (blockTop) { start = 0; span = Math.PI; }
    else if (blockLeft && blockRight) { start = blockTop ? Math.PI / 2 : -Math.PI / 2; span = Math.PI; }
    else if (blockTop && blockBottom) { start = blockLeft ? 0 : Math.PI; span = Math.PI; }
    if (span < Math.PI * 2) radius = Math.round(radius * (span <= Math.PI / 2 + 0.01 ? 1.6 : 1.3));
    // 只有一个协作气泡时，放到图标左下侧（面板下方），避免压住输入区。
    if (total === 1) { start = Math.PI * 0.8; span = 0; radius = 50; }
    let html = '';
    ui.orbit.forEach(function (a, idx) {
      const slot = a.index !== undefined ? a.index : idx;
      const angle = start + ((slot + 0.5) / total) * span;
      const dx = Math.cos(angle) * radius;
      const dy = Math.sin(angle) * radius;
      const cls = a.status === 'done' ? ' is-done' : (a.status === 'error' ? ' is-error' : '');
      const label = ROLE_META[a.role] ? ROLE_META[a.role].name : (a.name || a.role || '');
      const inner = a.status === 'done' || a.status === 'error'
        ? '<span class="ma-sat-check">' + ic(a.status === 'error' ? 'x' : 'check') + '</span>'
        : '<span class="ma-sat-dots"><i></i><i></i><i></i></span>';
      html += '<div class="ma-sat' + cls + '" title="' + esc(label) + '" aria-label="' + esc(label) + '" style="--dx:' + dx.toFixed(1) + 'px;--dy:' + dy.toFixed(1) + 'px">' +
        '<div class="ma-sat-dot">' + inner + '</div></div>';
    });
    box.innerHTML = html;
    box.classList.remove('is-leaving');
    if (dockEl) dockEl.classList.add('has-sats');
  }
  function clearOrbit() {
    if (ui.replaying) return;
    ui.orbit = [];
    ui.orbitTotal = 0;
    ui.liveKey = '';
    renderOrbit();
  }
  function setLiveOrbit(roles) {
    if (!prefs.orbit) return;
    const key = roles.join('|');
    if (ui.liveKey === key && ui.orbit.length) return;
    ui.liveKey = key;
    ui.orbitTotal = roles.length;
    ui.orbit = roles.map(function (role, i) {
      return { role: role, index: i, total: roles.length, status: 'running' };
    });
    renderOrbit();
  }
  function clearLiveOrbit() {
    ui.liveKey = '';
    if (ui.replaying) return;
    if (ui.orbit.length) { ui.orbit = []; ui.orbitTotal = 0; renderOrbit(); }
  }
  async function playCollaboration(detail) {
    if (!prefs.orbit) return;
    ui.replaying = true;
    try {
      const agents = (detail && detail.agents) || [];
      let roles = CALL_ORDER.filter(function (r) { return agents.some(function (a) { return a.role === r; }); });
      if (!roles.length) roles = CALL_ORDER.slice();
      ui.liveKey = '';
      ui.orbit = [];
      ui.orbitTotal = 1;
      renderOrbit();
      const stepMs = prefs.replay ? 760 : 140;
      for (let i = 0; i < roles.length; i++) {
        const role = roles[i];
        const meta = ROLE_META[role] || { name: role };
        // 顺序执行：同一时刻只显示当前正在调用的智能体气泡。
        ui.orbit = [{ role: role, index: 0, total: 1, status: 'running' }];
        ui.orbitTotal = 1;
        renderOrbit();
        setWorkingText('正在调用「' + meta.name + '」智能体…');
        await sleep(stepMs);
        const cur = ui.orbit[0];
        if (cur) cur.status = 'done';
        renderOrbit();
        await sleep(220);
      }
      await sleep(650);
      const box = $('#ma-sats');
      if (box) box.classList.add('is-leaving');
      await sleep(300);
    } finally {
      ui.replaying = false;
      ui.orbit = [];
      ui.orbitTotal = 0;
      ui.liveKey = '';
      renderOrbit();
    }
  }

  /* ----------------------------- 对话逻辑 ----------------------------- */
  function setWorkingText(text) {
    ui.workingText = text || '正在处理…';
    const el = document.getElementById('ma-working-text');
    if (el) el.textContent = ui.workingText;
  }
  function setWorkingDetail(html) {
    ui.workingDetail = html || '';
    const el = document.getElementById('ma-working-detail');
    if (el) el.innerHTML = ui.workingDetail;
    const box = $('#ma-messages');
    if (box) box.scrollTop = box.scrollHeight;
  }
  function updateComposerState() {
    if (!rootEl) return;
    const send = $('#ma-send');
    const input = $('#ma-input');
    if (send) {
      if (ui.busy) {
        send.disabled = true;
        send.innerHTML = '<span class="ma-send-dots"><i></i><i></i><i></i></span>';
      } else {
        send.disabled = !input || !String(input.value || '').trim();
        send.innerHTML = ic('arrowUp');
      }
    }
    syncComposerStatus();
  }
  function syncComposerStatus() {
    const ai = sys.ai || {};
    const mode = currentAIMode();
    const local = localLLMState();
    const localReady = localLLMReady();
    const modelChip = $('#ma-model-chip');
    const modelText = $('#ma-model-text');
    let chipText = '本地规则';
    let isLocal = true;
    let chipTitle = '';
    if (mode === 'none') {
      chipText = '不调用 LLM';
      chipTitle = '当前不调用 LLM：使用基础功能与多智能体工作流';
    } else if (mode === 'local') {
      chipText = localReady ? ('本地 LLM' + (local.model ? ' · ' + local.model : '')) : '本地 LLM 不可用';
      chipTitle = localReady ? ('本地模型：' + (local.model || '自动探测') + (local.base_url ? ' · ' + local.base_url : '')) : '本机本地 LLM 未加载或未启动；自由对话将使用基础功能';
    } else if (ai.configured) {
      chipText = ai.model || 'API LLM';
      isLocal = false;
      chipTitle = 'API 模型：' + (ai.model || '') + (ai.base_url ? ' · ' + ai.base_url : '');
    } else {
      chipText = 'API LLM 未配置';
      chipTitle = 'API LLM 未配置；断网或不可用时会回退本地 LLM，本地也不可用则使用基础功能';
    }
    if (modelText) modelText.textContent = chipText;
    if (modelChip) {
      modelChip.classList.toggle('is-local', isLocal);
      modelChip.title = chipTitle;
    }
    const ok = $('#ma-status-ok');
    const info = $('#ma-status-info');
    if (ok) {
      ok.textContent = sys.backendOk ? '就绪' : (sys.loading ? '连接中…' : '离线');
      ok.style.color = sys.backendOk ? '' : '#c14a4a';
    }
    if (info) {
      info.textContent = !sys.backendOk
        ? (sys.loading ? '正在连接本地服务…' : (sys.error || '无法连接本地服务'))
        : mode === 'none' ? '不调用 LLM · 基础功能与多智能体协作可用'
        : mode === 'local' ? (localReady ? ((ui.aiVerified ? '本地 LLM 可用（已测试）' : '本地 LLM 可用（未测试）') + (local.model ? ' · ' + local.model : '')) : '本地 LLM 不可用 · 基础功能可用')
        : (ai.configured ? ((ui.aiVerified ? 'API LLM 已配置（已测试）' : 'API LLM 已配置（未测试）') + ' · ' + (ai.model || '')) : 'API LLM 未配置 · 可回退本地 LLM 或基础功能');
    }
  }
  function isWorkingNow() {
    return !!(ui.busy || (ui.externalBusy && Object.keys(ui.externalBusy).length));
  }
  function workingLabel() {
    if (ui.busy) return ui.workingText || '运行中…';
    const keys = ui.externalBusy ? Object.keys(ui.externalBusy) : [];
    if (!keys.length) return '';
    return (ui.externalBusy[keys[keys.length - 1]] && ui.externalBusy[keys[keys.length - 1]].text) || '运行中…';
  }
  function hasDoneAlert() { return !!(ui.doneAlert || ui.doneAlertPage); }
  function refreshAvatarMeta() {
    const av = $('#ma-avatar') || avatarEl;
    const runLabel = $('#ma-run-label');
    const working = isWorkingNow();
    if (runLabel) runLabel.textContent = working ? (workingLabel() || '运行中…') : '运行中…';
    if (!av) return;
    if (working) {
      const label = workingLabel() || '运行中…';
      av.setAttribute('aria-label', '气象智能助手，运行中：' + label);
      av.title = '气象智能助手 · 运行中：' + label;
    } else if (ui.doneAlert) {
      av.setAttribute('aria-label', '助手任务已完成，打开气象智能助手');
      av.title = '助手任务已完成，点击打开智能助手查看';
    } else if (ui.doneAlertPage) {
      av.setAttribute('aria-label', '页面任务已完成，点击对应结果查看');
      av.title = '页面任务已完成，点击对应结果框解除提示';
    } else {
      av.setAttribute('aria-label', '打开气象智能助手');
      av.title = '气象智能助手';
    }
  }
  function syncWorkingVisual() {
    const working = isWorkingNow();
    if (dockEl) dockEl.classList.toggle('is-working', working);
    if (avatarEl) avatarEl.classList.toggle('is-busy', working);
    refreshAvatarMeta();
    return working;
  }
  function setBusy(busy, text) {
    const wasBusy = !!ui.busy;
    ui.busy = busy;
    ui.workingText = text || '';
    ui.workingDetail = '';
    if (busy && ui.doneAlert) setDoneAlert(false);
    syncWorkingVisual();
    updateComposerState();
    if (wasBusy && !ui.busy && !ui.open) setDoneAlert(true);
  }
  // 系统页面（分析工作台 / 未来预测等）调用助手能力时，用按 key 计数的外部运行态，
  // 与助手自身 ui.busy 取并集；多个动作并行也不会互相误关。
  function beginExternalTask(key, text) {
    if (!key) key = 'external';
    if (!ui.externalBusy) ui.externalBusy = {};
    const hadExternal = Object.keys(ui.externalBusy).length > 0;
    ui.externalBusy[key] = { text: text || '运行中…' };
    if (!hadExternal && ui.doneAlertPage) setPageDoneAlert(false);
    syncWorkingVisual();
  }
  function endExternalTask(key) {
    if (!ui.externalBusy || !ui.externalBusy[key]) return;
    const hadExternal = Object.keys(ui.externalBusy).length > 0;
    delete ui.externalBusy[key];
    syncWorkingVisual();
    if (hadExternal && !Object.keys(ui.externalBusy).length) setPageDoneAlert(true);
  }
  function setDoneAlert(on) {
    ui.doneAlert = !!on;
    refreshDoneAlert();
  }
  function setPageDoneAlert(on) {
    ui.doneAlertPage = !!on;
    refreshDoneAlert();
  }
  function refreshDoneAlert() {
    if (!rootEl) return;
    rootEl.classList.toggle('has-done-alert', hasDoneAlert());
    rootEl.classList.toggle('has-done-alert-internal', !!ui.doneAlert);
    rootEl.classList.toggle('has-done-alert-page', !!ui.doneAlertPage);
    refreshAvatarMeta();
  }
  function classify(q) {
    const s = String(q || '').trim();
    if (/^(你好|您好|嗨|hello|hi|在吗)[!！。.,，\s]*$/i.test(s) ||
        /(你能做什么|有什么功能|怎么用|使用说明|帮助我?$|^帮助$|^help$)/i.test(s)) return 'help';
    if (/(智能体|编队|角色|成员|架构|分工)/.test(s) && !/(分析|预测|统计)/.test(s)) return 'crew';
    if (/数据(目录|资产|清单|列表|质量|情况|状态|概览)|(有哪些|哪些|多少|列出).{0,12}(数据|数据集)|系统(状态|信息|配置)|运行环境|硬件|显卡|内存|cpu/i.test(s) ||
        (/质量/.test(s) && /(数据|如何|怎么样|怎样)/.test(s))) return 'data';
    if (/预测|预报|明天|后天|未来|下周|今晚|明早|会不会|会下雨|气温会/.test(s)) return 'forecast';
    if (/分析|统计|趋势|诊断|过程|高温|低温|强降水|降水|气温|温度|风速|湿度|气压|天气/.test(s)) return 'analysis';
    return 'general';
  }
  function helpText() {
    return [
      '**我可以帮你做这些：**',
      '- **数据分析**：识别变量、时段与数据集，自动规划并调度 数据管家 → 气象分析 → 图表 → 报告 → 审校。',
      '- **未来预测**：调研并选择预测模型、本地训练/复用模型、联网对齐最新观测，输出逐日/逐小时预测数据与报告。',
      '- **自由问答**：数据目录、系统状态、质量概况直接回答；可在设置里选择本地 LLM、API LLM 或不调用 LLM。',
      '- **过程可见**：点击「轨迹」看每个智能体的步骤，点击「上下文」看数据目录，点击「编队」看角色分工。',
      '- **会话历史**：左侧历史保存在本浏览器，支持新建、切换和删除。',
      '- **悬浮交互**：右下角机器人圆可拖动；会话框与它绑定移动；点击圆即可打开或收起。',
      '',
      '试试问我：**预测武汉未来3天气温**、**分析 2024 年武汉气温变化** 或 **当前有哪些数据？**'
    ].join('\n');
  }
  function fallbackText(aiError, mode) {
    const m = mode || currentAIMode();
    const head = m === 'none'
      ? '当前设置为不调用 LLM，我使用基础功能回答，自由对话能力有限。'
      : m === 'local'
        ? (aiError ? '本地 LLM 暂时不可用，我先用基础功能回答。' : '本机本地 LLM 当前不可用，我先用基础功能回答。')
        : (aiError ? 'API LLM 暂时不可用，我先用基础功能回答。' : '当前没有配置 API LLM，我先用基础功能回答，自由对话能力有限。');
    const tail = m === 'local'
      ? '本地 LLM 会自动根据本机硬件探测，无需填写 URL / 模型 / API Key；请到「设置 → 模型与连接」查看本地状态，或切换为 API LLM。'
      : m === 'none'
        ? '如需更开放的自由对话，可在「设置 → 模型与连接」切换为本地 LLM 或 API LLM；数据查询、分析规划与多智能体工作流仍可用。'
        : 'API LLM 的配置可在「设置 → 模型与连接」修改；断网或云端不可用时会自动回退本地 LLM。也可以切换到本地 LLM 或“不调用 LLM”（仅基础功能）。';
    return [
      head,
      '',
      '可以试试这些：',
      '- 分析 2024 年武汉气温变化',
      '- 预测武汉未来3天气温',
      '- 2025 年 4 月湖北强降水过程',
      '- 当前有哪些数据？',
      '- 数据质量如何？',
      '- 展示智能体编队',
      '',
      tail
    ].join('\n');
  }
  async function crewAnswer() {
    if (!sys.loaded) await loadSystem();
    const ai = sys.agents && sys.agents.length ? sys.agents : FALLBACK_AGENTS;
    const lines = ['**气象智能助手的协作方式是：** 先理解你的问题、匹配数据并制定方案，再把任务交给共享黑板上的专业角色：'];
    ai.forEach(function (a) {
      const meta = ROLE_META[a.role];
      const name = a.name || (meta && meta.name) || a.role;
      lines.push('- **' + name + '**：' + (a.duty || ''));
    });
    lines.push('');
    lines.push('当前系统负责任务编排、历史诊断与 **预测规划/本地推理**；**隐私守卫** 已上线（本地模型裁决放行/遮盖/拒绝并留痕）。点击上方「编队」标签可以看到完整视图。');
    return lines.join('\n');
  }
  function qualityAnswer(ov) {
    const q = ov || {};
    const counts = q.issue_counts || {};
    const rows = sys.datasets || [];
    const low = rows.slice().sort(function (a, b) { return Number(a.quality_score || 0) - Number(b.quality_score || 0); }).slice(0, 3);
    const lines = [
      '**数据质量概况**',
      '- 数据集：' + sys.datasets.length + ' 套；总行数：' + fmtNum(q.rows) + ' 行',
      '- 平均质量分：**' + fmtNum(q.avg_quality, 1) + '**',
      '- 待处理质量问题：**' + fmtNum(q.open_issues, 0) + '** 个（高 ' + fmtNum(counts.high, 0) + ' / 中 ' + fmtNum(counts.medium, 0) + ' / 低 ' + fmtNum(counts.low, 0) + '）'
    ];
    if (low.length && low.some(d => Number(d.quality_score) < 80)) {
      lines.push('', '**质量分偏低的数据集：**');
      low.forEach(function (d) { lines.push('- ' + (d.name || d.id) + '：' + (d.quality_score === null || d.quality_score === undefined ? '—' : d.quality_score) + ' 分'); });
    }
    lines.push('', '可以到主系统的「数据目录」查看问题单并运行质量治理。');
    return lines.join('\n');
  }
  async function dataAnswer(q) {
    if (!sys.loaded) await loadSystem();
    if (!sys.backendOk) return '我暂时连接不上本地服务（' + (sys.error || '未知错误') + '），所以查不到数据目录和系统信息。请确认服务已启动后重试。';
    const s = String(q || '');
    const ai = sys.ai || {};
    const mode = currentAIMode();
    const local = localLLMState();
    const dialogueModel = mode === 'local'
      ? ('本地 LLM' + (localLLMReady() ? ('（可用' + (local.model ? ' · ' + local.model : '') + '）') : '（当前不可用，使用基础功能）'))
      : mode === 'none' ? '不调用 LLM（基础功能）'
      : (ai.configured ? ('API LLM · ' + (ai.model || '已配置') + '（断网时回退本地 LLM）') : 'API LLM 未配置（断网/不可用时回退本地 LLM 或基础功能）');
    if (/系统|硬件|显卡|配置|内存|cpu|版本|运行环境|设备/i.test(s)) {
      const sy = sys.system || {};
      return ['**当前运行环境**',
        '- 平台：' + (sy.platform || '—'),
        '- Python：' + (sy.python || '—'),
        '- CPU / 内存：' + (sy.cpu_count !== undefined ? sy.cpu_count : '—') + ' 核 / ' + (sy.memory_gb !== undefined ? sy.memory_gb : '—') + ' GB',
        '- GPU：' + (sy.gpu ? (sy.gpu_name || '可用') : '未检测到'),
        '- 本地服务：' + (sys.backendOk ? '在线' : '离线'),
        '- 对话模型：' + dialogueModel
      ].join('\n');
    }
    if (/质量|问题|异常|缺失|治理/.test(s) && !/有哪些|哪些数据|目录|清单/.test(s)) return qualityAnswer(sys.overview || {});
    const rows = sys.datasets || [];
    if (!rows.length) return '当前还没有接入数据集。你可以到主系统的「数据目录」扫描或上传数据。';
    const lines = ['**当前已接入 ' + rows.length + ' 套数据：**'];
    rows.forEach(function (d) {
      lines.push('- **' + (d.name || d.id) + '**（' + String(d.format || '未知格式').toUpperCase() + '）— ' + fmtNum(d.rows) + ' 行 · 质量分 ' + (d.quality_score === null || d.quality_score === undefined ? '—' : d.quality_score) + ' · ' + rangeText(d));
    });
    lines.push('', '数据目录会随扫描或上传而更新；点击上方「上下文」可以查看完整列表。');
    return lines.join('\n');
  }
  function buildAIHistory(excludeId) {
    return currentSession().messages.filter(function (m) {
      return m.id !== excludeId && (m.role === 'user' || m.role === 'assistant') && m.kind !== 'greeting' && typeof m.content === 'string' && m.content.trim();
    }).slice(-8).map(function (m) { return { role: m.role, content: m.content }; });
  }
  async function generalAnswer(q, userId) {
    if (!sys.loaded) await loadSystem();
    const ai = sys.ai || {};
    const mode = currentAIMode();
    if (mode === 'none') { appendAssistant(fallbackText(false, 'none'), { kind: 'text' }); return; }
    if (mode === 'local' && !localLLMReady()) { appendAssistant(fallbackText(false, 'local'), { kind: 'text' }); return; }
    setWorkingText('正在思考…');
    const history = buildAIHistory(userId);
    try {
      const payload = { message: q, history: history, mode: mode === 'local' ? 'local' : 'auto' };
      const r = await api('/api/ai/chat', { method: 'POST', body: JSON.stringify(payload) });
      let text = String((r && r.reply) || '（模型未返回内容）');
      if (r && r.fallback === 'local_offline') text += '\n\n> 云端网络不可达，已回退本地 LLM。';
      appendAssistant(text, { kind: 'text' });
    } catch (e) {
      appendAssistant(fallbackText(true, mode) + '\n\n> AI 接口错误：' + ((e && e.message) || e), { kind: 'text' });
    }
  }
  function forecastUnsupportedText(plan) {
    const parts = ['暂时没能生成预测方案——请检查服务端预测模块是否可用。'];
    if (plan && Array.isArray(plan.reasons) && plan.reasons.length) {
      parts.push('**规划器提示**\n' + plan.reasons.slice(0, 3).map(function (r) { return '- ' + r; }).join('\n'));
    }
    parts.push('你可以换成更明确的问题，例如「预测武汉未来3天气温」或「武汉未来24小时降水」。');
    return parts.join('\n\n');
  }
  function unmatchedText(plan) {
    const parts = ['暂时没有找到能支持这个问题的数据集或变量。'];
    if (plan && Array.isArray(plan.reasons) && plan.reasons.length) parts.push('**原因**\n' + plan.reasons.slice(0, 3).map(function (r) { return '- ' + r; }).join('\n'));
    if (plan && Array.isArray(plan.warnings) && plan.warnings.length) parts.push('**提示**\n' + plan.warnings.slice(0, 3).map(function (w) { return '- ' + w; }).join('\n'));
    parts.push('可以换成更明确的问题，例如：**分析 2024 年武汉气温变化** 或 **2025 年 4 月湖北强降水过程**。');
    return parts.join('\n\n');
  }
  function planText(plan) {
    const ds = plan.dataset || {};
    const vm = plan.variable_meta || {};
    const parts = [];
    parts.push('我匹配到了 **' + (ds.name || plan.dataset_id) + '**，变量 **' + (vm.name || plan.variable || '自动') + '**' + (vm.unit ? '（' + vm.unit + '）' : '') + '，范围 ' + rangeFrom(plan.start, plan.end) + '。');
    if (Array.isArray(plan.reasons) && plan.reasons.length) {
      parts.push('**选择依据**\n' + plan.reasons.slice(0, 3).map(function (r) { return '- ' + r; }).join('\n'));
    }
    if (Array.isArray(plan.warnings) && plan.warnings.length) {
      parts.push('**注意**\n' + plan.warnings.slice(0, 3).map(function (w) { return '- ' + w; }).join('\n'));
    }
    parts.push(prefs.autoRun
      ? '将自动调度智能体执行分析；执行过程中，右下角悬浮圆周围会出现协作气泡。'
      : '请确认方案后点击「开始分析」，我会调度多智能体执行。');
    return parts.join('\n\n');
  }
  async function planAndAnswer(q, forecastOnly) {
    let plan = null;
    try {
      plan = await api('/api/analysis/plan', { method: 'POST', body: JSON.stringify({ question: q }) });
    } catch (e) {
      if (forecastOnly) { appendAssistant(forecastUnsupportedText(null), { kind: 'text' }); return; }
      throw e;
    }
    if (forecastOnly || (plan && plan.forecast_requested)) {
      await planForecastAndAnswer(q);
      return;
    }
    if (!plan || plan.supported === false || !plan.dataset_id) {
      appendAssistant(unmatchedText(plan), { kind: 'text' });
      return;
    }
    const s = currentSession();
    s.datasetId = plan.dataset_id;
    const msg = appendAssistant(planText(plan), { kind: 'plan', plan: plan, question: q });
    if (prefs.autoRun) {
      msg.plan.ran = true;
      persist();
      renderMessages();
      renderHeader();
      await executePlan(plan, msg.id, q);
    } else {
      persist();
      renderMessages();
      renderHeader();
    }
  }
  function buildResult(detail, plan) {
    const task = (detail && detail.task) || {};
    const r = task.result || {};
    const ds = (plan && plan.dataset) || {};
    return {
      taskId: task.id || (plan && plan.taskId) || currentSession().taskId,
      reportId: r.report_id || null,
      datasetId: r.dataset_id || (plan && plan.dataset_id) || null,
      datasetName: r.dataset_name || ds.name || '数据集',
      variable: r.variable || (plan && plan.variable) || null,
      start: r.start || (plan && plan.start) || null,
      end: r.end || (plan && plan.end) || null,
      quality: r.quality_score !== undefined ? r.quality_score : (plan && plan.quality_score),
      stats: r.stats || {},
      review: r.review || {},
      summary: r.summary || '',
      agents: ((detail && detail.agents) || []).length || 0
    };
  }
  async function waitForTask(taskId) {
    let detail = null;
    for (let i = 0; i < 240; i++) {
      detail = await api('/api/tasks/' + encodeURIComponent(taskId));
      const task = detail && detail.task;
      if (!task) throw new Error('任务返回格式异常');
      if (task.status === 'completed' || task.status === 'failed') return detail;
      const running = [];
      (detail.agents || []).forEach(function (a) {
        if (a.status === 'running' && a.role !== 'orchestrator' && running.indexOf(a.role) < 0) running.push(a.role);
      });
      if (running.length) {
        setWorkingText('正在调用：' + running.map(function (r) { return (ROLE_META[r] && ROLE_META[r].name) || r; }).join('、'));
        setLiveOrbit(running);
      } else {
        setWorkingText('多智能体协作中…');
        clearLiveOrbit();
      }
      await sleep(300);
    }
    throw new Error('任务等待超时，请稍后在分析工作台查看任务状态。');
  }
  async function executePlan(plan, msgId, question) {
    const s = currentSession();
    setWorkingText('正在创建分析任务…');
    const body = { question: question || plan.question || s.title };
    if (plan.dataset_id) body.dataset_id = plan.dataset_id;
    if (plan.variable) body.variable = plan.variable;
    if (plan.start) body.start = String(plan.start).slice(0, 10);
    if (plan.end) body.end = String(plan.end).slice(0, 10);
    const run = await api('/api/analysis/run', { method: 'POST', body: JSON.stringify(body) });
    if (!run || !run.task_id) throw new Error('任务创建失败：未返回任务编号');
    s.taskId = run.task_id;
    s.datasetId = plan.dataset_id || s.datasetId;
    s.updatedAt = Date.now();
    persist();
    renderHeader();
    setWorkingText('正在调度智能体…');
    const detail = await waitForTask(run.task_id);
    const task = detail.task || {};
    clearLiveOrbit();
    if (task.status === 'failed') throw new Error(task.error || '任务执行失败');
    if (prefs.orbit && prefs.replay) await playCollaboration(detail);
    else clearOrbit();
    setWorkingText('正在整理分析结果…');
    const result = buildResult(detail, plan);
    const passed = !(result.review && result.review.passed === false);
    let content = '已调度 **' + (result.agents || 6) + ' 个智能体** 完成「' + result.datasetName + '」的分析' + (passed ? '，并经过审校复算。' : '；审校发现需要人工复核的事项。');
    if (result.summary) content += '\n\n' + result.summary;
    if (result.review && result.review.verdict) content += '\n\n**审校意见：** ' + result.review.verdict;
    appendAssistant(content, { kind: 'result', result: result });
    s.updatedAt = Date.now();
    persist();
    renderMessages();
    renderHeader();
    updateFooter();
  }
  async function handleSend(text) {
    if (ui.busy) return;
    const q = String(text || '').trim();
    if (!q) return;
    const s = currentSession();
    const userMsg = appendMessage('user', q);
    updateTitleFromQuestion(q);
    persist();
    renderSidebar();
    setBusy(true, '正在匹配数据与方案…');
    renderMessages();
    updateComposerState();
    try {
      const intent = classify(q);
      if (intent === 'help') {
        appendAssistant(helpText(), { kind: 'text' });
      } else if (intent === 'crew') {
        appendAssistant(await crewAnswer(), { kind: 'text' });
      } else if (intent === 'data') {
        appendAssistant(await dataAnswer(q), { kind: 'text' });
      } else if (intent === 'forecast') {
        await planForecastAndAnswer(q);
      } else if (intent === 'analysis') {
        await planAndAnswer(q, false);
      } else {
        await generalAnswer(q, userMsg.id);
      }
    } catch (e) {
      appendAssistant('处理失败：' + ((e && e.message) || e), { kind: 'error' });
    } finally {
      setBusy(false);
      clearOrbit();
      updateComposerState();
      renderMessages();
      renderSidebar();
      persist();
    }
  }
  async function confirmPlan(msgId) {
    if (ui.busy) return;
    const s = currentSession();
    const msg = s.messages.find(function (m) { return m.id === msgId; });
    if (!msg || !msg.plan || msg.plan.ran) return;
    msg.plan.ran = true;
    s.datasetId = msg.plan.dataset_id || s.datasetId;
    persist();
    setBusy(true, '正在创建分析任务…');
    renderMessages();
    updateComposerState();
    try {
      await executePlan(msg.plan, msgId, msg.question || s.title);
    } catch (e) {
      appendAssistant('多智能体任务未完成：' + ((e && e.message) || e), { kind: 'error' });
    } finally {
      setBusy(false);
      clearOrbit();
      updateComposerState();
      renderMessages();
      renderSidebar();
      persist();
    }
  }
  function editPlan(msgId) {
    const msg = currentSession().messages.find(function (m) { return m.id === msgId; });
    if (!msg || !msg.plan) return;
    const input = $('#ma-input');
    if (!input) return;
    switchTab('chat');
    const q = msg.plan.question || msg.question || currentSession().title || '';
    input.value = q;
    autoSizeInput();
    updateComposerState();
    input.focus();
    try { input.setSelectionRange(input.value.length, input.value.length); } catch (e) { /* ignore */ }
    toast('已把问题填入输入框，修改后重新发送即可');
  }
  function forecastEstimateText(seconds) {
    const s = Number(seconds);
    if (!Number.isFinite(s) || s <= 0) return '视训练/推理情况而定';
    return s < 60 ? '约 ' + Math.max(1, Math.round(s)) + ' 秒' : '约 ' + (s / 60).toFixed(1) + ' 分钟';
  }
  function forecastPlanText(p) {
    const lines = ['**预测方案已生成：' + (p.title || '未来预测') + '**'];
    const quick = p.mode && p.mode.id === 'quick';
    // 注意事项由紧随其后的预测方案卡统一展示，避免正文与卡片重复。
    lines.push('', (quick ? '大模型预测需要读取历史相似曲线并对齐最新观测，' : '训练和推理需要时间，') + '预计 **' + forecastEstimateText(p.estimated_seconds) + '**（以实际运行时间为准）。',
      '请先核对下方方案中的数据、模型、硬件与覆盖范围；点击「开始预测」后才会真正启动，完成后我会给出预测结果和简要报告。');
    return lines.join('\n');
  }
  async function planForecastAndAnswer(q) {
    let plan = null;
    const mode = prefs.forecastMode === 'quick' ? 'quick' : 'train';
    try {
      plan = await api('/api/predictions/plan', { method: 'POST', body: JSON.stringify({ question: q, params: { mode: mode } }) });
    } catch (e) {
      appendAssistant('预测方案生成失败：' + ((e && e.message) || e), { kind: 'error' });
      return;
    }
    if (!plan) { appendAssistant(forecastUnsupportedText(null), { kind: 'text' }); return; }
    appendAssistant(forecastPlanText(plan), { kind: 'forecast-plan', forecast: plan, question: q });
    persist();
    renderMessages();
    renderHeader();
  }
  function buildForecastResult(detail) {
    const row = detail || {};
    const r = row.result || {};
    const sm = r.summary || {};
    const target = r.target || {};
    const full = r.forecast_full || r.forecast || {};
    const seq = full.rows || (r.forecast && r.forecast.rows) || [];
    const targetSeq = (r.forecast && r.forecast.rows) || [];
    const modeLabel = (r.mode && (r.mode.label || r.mode.id)) || (r.mode === 'quick' ? '大模型预测' : (r.model && r.model.mode === 'quick' ? '大模型预测' : '模型训练'));
    return {
      id: row.id,
      title: row.title || '未来预测',
      question: row.question || '',
      headline: sm.headline || r.headline || '',
      bullets: sm.bullets || [],
      sequence: seq,
      columns: full.columns || (r.forecast && r.forecast.columns) || [],
      chartData: r.chart_data || null,
      targetKey: target.key || target.variable || '',
      targetUnit: target.unit || '',
      freq: target.freq || (r.chart_data && r.chart_data.freq) || 'hour',
      historyEnd: (r.chart_data && r.chart_data.history_end) || (r.data && r.data.history_end) || '',
      windowStart: (r.chart_data && r.chart_data.window_start) || null,
      targetSteps: targetSeq.length,
      lead: Number((r.lead && r.lead.steps) || full.lead_steps || 0) || 0,
      modeLabel: modeLabel,
      targetLabel: target.label || target.variable || '',
      report_url: row.report_url || r.report_url || '',
      chart_url: row.chart_url || r.chart_url || '',
      review: r.review || {},
      generatedAt: r.generated_at || '',
      warnings: r.warnings || [],
      corrections: r.corrections || []
    };
  }
  function forecastResultText(r) {
    const lines = ['预测完成（' + (r.modeLabel || '预测') + '）：**' + (r.headline || r.title || '未来预测') + '**'];
    lines.push('', '完整序列共 ' + (r.sequence || []).length + ' 步' + (r.lead ? '（含衔接 ' + r.lead + ' 步）' : '') + '，目标窗口 ' + (r.targetSteps || 0) + ' 步；完整序列、曲线、纠错说明与审校结论见下方卡片，点击「查看完整预测报告」可查看全部内容。');
    return lines.join('\n');
  }
  async function waitForPrediction(predId, quick) {
    for (let i = 0; i < 1200; i++) {
      const st = await api('/api/predictions/' + encodeURIComponent(predId) + '/steps');
      if (st.status === 'completed') return await api('/api/predictions/' + encodeURIComponent(predId));
      if (st.status === 'failed') throw new Error(st.error || '预测任务失败');
      const prog = Number(st.progress);
      const progText = Number.isFinite(prog) ? ' ' + Math.round(prog) + '%' : '';
      const steps = st.steps || [];
      const trainStep = steps.find(function (s) { return s.key === 'train'; });
      const quickMode = !!quick || /大模型预测/.test((trainStep && trainStep.message) || '') || /大模型预测/.test(st.stage || '');
      if (!quickMode && trainStep && trainStep.status === 'running') {
        const t = trainStep.train || {};
        const pct = Number.isFinite(Number(t.percent)) ? Math.round(Number(t.percent)) : prog;
        const tip = Number.isFinite(pct) ? ' · 训练进度 ' + pct + '%' : '';
        setWorkingText('正在模型训练' + tip);
        const hero = window.MetPredictions && typeof window.MetPredictions.trainingHero === 'function'
          ? window.MetPredictions.trainingHero(trainStep, false) : '';
        setWorkingDetail(hero);
      } else {
        setWorkingDetail('');
        setWorkingText((quickMode ? '正在大模型预测' : (st.stage || '预测进行中')) + progText + '…');
      }
      if (prefs.orbit) setLiveOrbit(['forecast-planner']);
      await sleep(400);
    }
    throw new Error('预测等待超时，请稍后在「未来预测」页面查看结果。');
  }
  async function confirmForecast(msgId) {
    if (ui.busy) return;
    const s = currentSession();
    const msg = s.messages.find(function (m) { return m.id === msgId; });
    if (!msg || !msg.forecast || msg.ran) return;
    msg.ran = true;
    persist();
    renderMessages();
    setBusy(true, '正在提交预测任务…');
    updateComposerState();
    try {
      const planMode = msg.forecast && msg.forecast.mode && msg.forecast.mode.id;
      const quickMode = planMode === 'quick';
      const run = await api('/api/predictions/run', { method: 'POST', body: JSON.stringify({ question: msg.question || s.title, params: planMode ? { mode: planMode } : {} }) });
      if (!run || !run.id) throw new Error('预测任务创建失败：未返回任务编号');
      s.predictionId = run.id;
      s.updatedAt = Date.now();
      persist();
      renderHeader();
      setWorkingText(quickMode ? '正在启动大模型预测…' : '正在启动模型训练…');
      const detail = await waitForPrediction(run.id, quickMode);
      setWorkingText('正在整理预测报告…');
      const res = buildForecastResult(detail);
      appendAssistant(forecastResultText(res), { kind: 'forecast-result', forecastResult: res });
      s.updatedAt = Date.now();
      persist();
      renderMessages();
      renderHeader();
    } catch (e) {
      appendAssistant('预测未完成：' + ((e && e.message) || e), { kind: 'error' });
    } finally {
      setBusy(false);
      clearOrbit();
      updateComposerState();
      renderMessages();
      renderSidebar();
      persist();
    }
  }
  function goToPrediction(predId) {
    if (!predId) return;
    closePanel();
    const hash = '#/predictions?id=' + encodeURIComponent(predId);
    if (window.location.hash === hash) window.dispatchEvent(new HashChangeEvent('hashchange'));
    else window.location.hash = hash;
  }
  function editForecastPlan(msgId) {
    const msg = currentSession().messages.find(function (m) { return m.id === msgId; });
    if (!msg || !msg.forecast) return;
    const input = $('#ma-input');
    if (!input) return;
    switchTab('chat');
    const q = msg.question || msg.forecast.question || currentSession().title || '';
    const modeId = msg.forecast.mode && msg.forecast.mode.id;
    if (modeId === 'quick' || modeId === 'train') {
      prefs.forecastMode = modeId;
      writeLS(STORE.prefs, prefs);
      syncForecastModePicker();
    }
    input.value = q;
    autoSizeInput();
    updateComposerState();
    input.focus();
    try { input.setSelectionRange(input.value.length, input.value.length); } catch (e) { /* ignore */ }
    toast('已把问题填入输入框，修改后重新发送即可');
  }
  function openTrace(taskId) {
    if (!taskId) return;
    const s = currentSession();
    s.taskId = taskId;
    persist();
    ui.trace = null;
    ui.tab = 'trace';
    ui.view = 'chat';
    rootEl.classList.remove('ma-sidebar-open');
    ensureTrace(taskId);
    renderCurrentView();
  }
  function goToTask(taskId) {
    if (!taskId) return;
    closePanel();
    const hash = '#/analysis?task=' + encodeURIComponent(taskId);
    if (window.location.hash === hash) window.dispatchEvent(new HashChangeEvent('hashchange'));
    else window.location.hash = hash;
  }
  function copyText(text, okMsg) {
    const t = String(text === null || text === undefined ? '' : text);
    const done = function () { toast(okMsg || '已复制'); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(t).then(done).catch(function () { fallbackCopy(t, done); });
    } else fallbackCopy(t, done);
  }
  function fallbackCopy(text, done) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      done();
    } catch (e) { toast('复制失败'); }
  }
  function copyMessage(id) {
    const msg = currentSession().messages.find(function (m) { return m.id === id; });
    if (!msg) return;
    copyText(typeof msg.content === 'string' ? msg.content : '', '已复制消息');
  }
  async function handlePrompt(value) {
    const v = String(value || '');
    if (v.indexOf('tab:') === 0) {
      const key = v.slice(4);
      if (key === 'plugins' || key === 'settings') switchView(key);
      else switchTab(key);
      return;
    }
    if (ui.busy) { toast('当前任务还在协作中，请等待完成'); return; }
    if (ui.view !== 'chat' || ui.tab !== 'chat') { ui.view = 'chat'; ui.tab = 'chat'; renderCurrentView(); }
    const input = $('#ma-input');
    if (input) { input.value = ''; autoSizeInput(); }
    await handleSend(v);
  }

  /* ----------------------------- 事件 ----------------------------- */
  function switchTab(tab) {
    if (TABS.indexOf(tab) < 0) return;
    ui.view = 'chat';
    ui.tab = tab;
    if (rootEl) rootEl.classList.remove('ma-sidebar-open');
    if ((tab === 'context' || tab === 'crew') && !sys.loaded && !sys.loading) loadSystem();
    if (tab === 'trace') ensureTrace(currentSession().taskId);
    renderCurrentView();
  }
  function switchView(view) {
    if (VIEW_KEYS.indexOf(view) < 0) return;
    ui.view = view;
    if (rootEl) rootEl.classList.remove('ma-sidebar-open');
    if ((view === 'plugins' || view === 'settings') && !sys.loaded && !sys.loading) loadSystem();
    renderCurrentView();
    if (view === 'chat') setInputFocus();
  }
  function forecastModeId() {
    return prefs.forecastMode === 'quick' ? 'quick' : 'train';
  }
  function closeModeMenu() {
    const pick = $('#ma-mode-pick');
    if (!pick) return;
    pick.classList.remove('is-open');
    const btn = $('#ma-forecast-mode', pick);
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }
  function syncForecastModePicker() {
    const pick = $('#ma-mode-pick');
    if (!pick) return;
    const mode = forecastModeId();
    const label = $('#ma-forecast-mode-text', pick);
    if (label) label.textContent = mode === 'quick' ? '大模型预测' : '模型训练';
    $$('.ma-mode-option', pick).forEach(function (opt) {
      opt.setAttribute('aria-selected', opt.dataset.maMode === mode ? 'true' : 'false');
    });
  }
  function toggleModeMenu() {
    const pick = $('#ma-mode-pick');
    if (!pick) return;
    const open = !pick.classList.contains('is-open');
    const menu = $('#ma-menu');
    if (menu) menu.classList.remove('is-open');
    pick.classList.toggle('is-open', open);
    const btn = $('#ma-forecast-mode', pick);
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) syncForecastModePicker();
  }
  function setForecastMode(modeId) {
    prefs.forecastMode = modeId === 'quick' ? 'quick' : 'train';
    writeLS(STORE.prefs, prefs);
    syncForecastModePicker();
    toast(prefs.forecastMode === 'quick' ? '预测方式：大模型预测（不训练）' : '预测方式：模型训练');
  }
  function findForecastResult(predId) {
    const msgs = currentSession().messages || [];
    for (let i = msgs.length - 1; i >= 0; i--) {
      const m = msgs[i];
      if (m && m.kind === 'forecast-result' && m.forecastResult && String(m.forecastResult.id) === String(predId)) return m.forecastResult;
      if (m && m.kind === 'report' && m.report && m.report.kind === 'forecast' &&
          String(m.report.predId) === String(predId) && m.report.forecastResult) return m.report.forecastResult;
    }
    return null;
  }
  async function openEmbeddedReport(kind, id, btn) {
    if (!id) return;
    const key = kind + ':' + id;
    if (ui.reportPending[key]) return;
    ui.reportPending[key] = true;
    const oldHtml = btn ? btn.innerHTML : '';
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '正在读取报告…';
    }
    try {
      let report;
      let answer;
      if (kind === 'forecast') {
        const payload = await api('/api/predictions/' + encodeURIComponent(id) + '/report');
        const markdown = (payload && payload.report_body) || '';
        if (!markdown) throw new Error('该预测还没有生成完整报告');
        const title = (payload && payload.title) || '完整预测报告';
        report = {
          kind: 'forecast',
          title: title,
          predId: id,
          markdown: markdown,
          downloadUrl: (payload && payload.report_url) || ('/api/predictions/' + encodeURIComponent(id) + '/report/download'),
          forecastResult: findForecastResult(id)
        };
        answer = '已读取已生成的完整预测报告：**' + title + '**（直接展示，未调用大模型）。';
      } else {
        const task = await api('/api/tasks/' + encodeURIComponent(id));
        const reports = Array.isArray(task && task.reports) ? task.reports : [];
        const reportRow = reports[reports.length - 1];
        if (!reportRow || !reportRow.id) throw new Error('该任务还没有生成报告');
        const detail = await api('/api/reports/' + encodeURIComponent(reportRow.id));
        const title = (detail && detail.report && detail.report.title) || reportRow.title || '完整分析报告';
        report = {
          kind: 'analysis',
          title: title,
          taskId: id,
          reportId: reportRow.id,
          html: (detail && detail.html) || '',
          markdown: (detail && detail.markdown) || '',
          downloadUrl: '/api/reports/' + encodeURIComponent(reportRow.id) + '/download'
        };
        answer = '已读取已生成的完整分析报告：**' + title + '**（直接展示，未调用大模型）。';
      }
      ui.view = 'chat';
      ui.tab = 'chat';
      const reportMsg = appendAssistant(answer, { kind: 'report', report: report });
      persist();
      renderMessages({ anchor: reportMsg.id });
      renderHeader();
      renderSidebar();
    } catch (e) {
      const errMsg = appendAssistant('报告读取失败：' + ((e && e.message) || e), { kind: 'error' });
      persist();
      renderMessages({ anchor: errMsg.id });
    } finally {
      delete ui.reportPending[key];
      if (btn && btn.isConnected) {
        btn.disabled = false;
        btn.innerHTML = oldHtml;
      }
    }
  }
  function onRootClick(e) {
    const t = e.target instanceof Element ? e.target : null;
    if (!t) return;
    const menu = $('#ma-menu');
    if (t.closest('#ma-forecast-mode')) { toggleModeMenu(); return; }
    const modeOpt = t.closest('.ma-mode-option');
    if (modeOpt) { closeModeMenu(); setForecastMode(modeOpt.dataset.maMode); return; }
    if (t.closest('#ma-plus')) {
      closeModeMenu();
      if (menu) menu.classList.toggle('is-open');
      return;
    }
    if (menu && menu.classList.contains('is-open')) menu.classList.remove('is-open');
    closeModeMenu();
    if (isCompact() && rootEl.classList.contains('ma-sidebar-open') && t.closest('.ma-main')) rootEl.classList.remove('ma-sidebar-open');

    if (t.closest('#ma-close')) { closePanel(); return; }
    if (t.closest('[data-ma-new-chat]')) { newChat(); return; }
    if (t.closest('#ma-mobile-menu')) { rootEl.classList.toggle('ma-sidebar-open'); return; }
    if (t.closest('#ma-review-chip')) { toast('审校智能体自动开启：独立复算关键统计量并检查产物完整性'); return; }
    if (t.closest('[data-ma-copy]')) { copyMessage(t.closest('[data-ma-copy]').dataset.maCopy); return; }

    const delSession = t.closest('[data-ma-del-session]');
    if (delSession) { deleteSession(delSession.dataset.maDelSession); return; }
    const openSession = t.closest('[data-ma-open-session]');
    if (openSession) { switchSession(openSession.dataset.maOpenSession); return; }
    const tabBtn = t.closest('[data-ma-tab]');
    if (tabBtn) { switchTab(tabBtn.dataset.maTab); return; }
    const viewBtn = t.closest('[data-ma-view]');
    if (viewBtn) { switchView(viewBtn.dataset.maView); return; }
    const promptBtn = t.closest('[data-ma-prompt]');
    if (promptBtn) { handlePrompt(promptBtn.dataset.maPrompt); return; }
    const runPlanBtn = t.closest('[data-ma-run-plan]');
    if (runPlanBtn) { confirmPlan(runPlanBtn.dataset.maRunPlan); return; }
    const editPlanBtn = t.closest('[data-ma-edit-plan]');
    if (editPlanBtn) { editPlan(editPlanBtn.dataset.maEditPlan); return; }
    const runForecastBtn = t.closest('[data-ma-run-forecast]');
    if (runForecastBtn) { confirmForecast(runForecastBtn.dataset.maRunForecast); return; }
    const editForecastBtn = t.closest('[data-ma-edit-forecast]');
    if (editForecastBtn) { editForecastPlan(editForecastBtn.dataset.maEditForecast); return; }
    const openForecastBtn = t.closest('[data-ma-open-forecast]');
    if (openForecastBtn) { openEmbeddedReport('forecast', openForecastBtn.dataset.maOpenForecast, openForecastBtn); return; }
    const traceBtn = t.closest('[data-ma-trace]');
    if (traceBtn) { openTrace(traceBtn.dataset.maTrace); return; }
    const reportBtn = t.closest('[data-ma-open-report]');
    if (reportBtn) { openEmbeddedReport('analysis', reportBtn.dataset.maOpenReport, reportBtn); return; }
    const reportToggle = t.closest('[data-ma-report-toggle]');
    if (reportToggle) {
      const id = reportToggle.dataset.maReportToggle || '';
      if (!id) return;
      if (ui.reportOpen[id]) delete ui.reportOpen[id];
      else ui.reportOpen[id] = true;
      renderMessages({ anchor: id });
      return;
    }
    const toggleBtn = t.closest('[data-ma-toggle]');
    if (toggleBtn) { togglePref(toggleBtn.dataset.maToggle); return; }
    const refreshBtn = t.closest('[data-ma-refresh]');
    if (refreshBtn) { refreshAll(refreshBtn.dataset.maRefresh); return; }
    const modeBtn = t.closest('[data-ma-llm-mode]');
    if (modeBtn) { handleModelMode(modeBtn.dataset.maLlmMode); return; }
    const strategyBtn = t.closest('[data-ma-local-strategy]');
    if (strategyBtn) { handleLocalStrategy(strategyBtn.dataset.maLocalStrategy); return; }
    if (t.closest('[data-ma-apply-local]')) { handleLocalApply(); return; }
    if (t.closest('[data-ma-save-ai]')) { handleAISave(false); return; }
    if (t.closest('[data-ma-test-ai]')) { handleAISave(true); return; }
    if (t.closest('[data-ma-clear-ai]')) { handleAIClear(); return; }
    if (t.closest('[data-ma-reset-dock]')) { resetDock(); return; }
    if (t.closest('[data-ma-export]')) { exportSessions(); return; }
    if (t.closest('[data-ma-clear-history]')) { clearAllHistory(); return; }
  }
  function onDocClick(e) {
    const outside = rootEl && !rootEl.contains(e.target);
    const menu = $('#ma-menu');
    if (menu && menu.classList.contains('is-open') && outside) menu.classList.remove('is-open');
    const pick = $('#ma-mode-pick');
    if (pick && pick.classList.contains('is-open') && outside) closeModeMenu();
  }
  function onDocPointerDown(e) {
    if (!ui.open || !rootEl) return;
    const t = e.target;
    if (!(t instanceof Node)) return;
    if (rootEl.contains(t)) return;
    if (t instanceof Element && t.closest('#open-assistant, [data-open-assistant]')) return;
    closePanel();
  }
  function onDocKeydown(e) {
    if (e.key !== 'Escape') return;
    const pick = $('#ma-mode-pick');
    if (pick && pick.classList.contains('is-open')) {
      closeModeMenu();
      const btn = $('#ma-forecast-mode', pick);
      if (btn) btn.focus();
      return;
    }
    const menu = $('#ma-menu');
    if (menu && menu.classList.contains('is-open')) { menu.classList.remove('is-open'); return; }
    if (isCompact() && rootEl && rootEl.classList.contains('ma-sidebar-open')) { rootEl.classList.remove('ma-sidebar-open'); return; }
    if (ui.open) { closePanel(); return; }
  }
  function autoSizeInput() {
    const input = $('#ma-input');
    if (!input) return;
    const maxH = Math.round((window.innerHeight || 800) * 0.2);
    input.style.height = 'auto';
    input.style.height = Math.min(maxH, Math.max(36, input.scrollHeight)) + 'px';
  }
  function setInputFocus() {
    if (isCompact()) return;
    const input = $('#ma-input');
    if (input) setTimeout(function () { try { input.focus({ preventScroll: true }); } catch (e) { input.focus(); } }, 60);
  }
  function submitInput() {
    if (ui.busy) return;
    const input = $('#ma-input');
    if (!input) return;
    const q = String(input.value || '').trim();
    if (!q) return;
    input.value = '';
    autoSizeInput();
    updateComposerState();
    handleSend(q);
  }
  function toggleMenu() {
    const menu = $('#ma-menu');
    if (menu) menu.classList.toggle('is-open');
  }

  /* ----------------------------- 悬浮位置 / 拖动 ----------------------------- */
  function viewportSize() { return { vw: window.innerWidth || document.documentElement.clientWidth || 1280, vh: window.innerHeight || document.documentElement.clientHeight || 800 }; }
  function isCompact() { const v = viewportSize(); return v.vw <= 760 || v.vh <= 560; }
  function defaultDockCenter() {
    const v = viewportSize();
    return {
      cx: v.vw - Math.max(40, v.vw * 0.045),
      cy: v.vh - Math.max(40, v.vh * 0.069)
    };
  }
  function compactDockCenter() {
    const v = viewportSize();
    return {
      cx: v.vw * 0.89,
      cy: v.vh * 0.88
    };
  }
  function getDockCenter() {
    if (isCompact()) return compactDockCenter();
    return { cx: dock.cx, cy: dock.cy };
  }
  function clampCenter(cx, cy, open) {
    const v = viewportSize();
    if (isCompact()) return compactDockCenter();
    const w = panelEl ? panelEl.offsetWidth : v.vw * 0.86;
    const h = panelEl ? panelEl.offsetHeight : v.vh * 0.86;
    if (open) {
      return {
        cx: clamp(cx, w + v.vw * 0.01, Math.max(w + v.vw * 0.01, v.vw * 0.958)),
        cy: clamp(cy, h + v.vh * 0.012, Math.max(h + v.vh * 0.012, v.vh * 0.936))
      };
    }
    return {
      cx: clamp(cx, v.vw * 0.035, Math.max(v.vw * 0.035, v.vw * 0.958)),
      cy: clamp(cy, v.vh * 0.054, Math.max(v.vh * 0.054, v.vh * 0.936))
    };
  }
  function applyDock() {
    if (!rootEl || !dockEl || !panelEl) return;
    const compact = isCompact();
    rootEl.classList.toggle('is-compact', compact);
    if (!compact) rootEl.classList.remove('ma-sidebar-open');
    if (compact) {
      const v = viewportSize();
      const c = compactDockCenter();
      dockEl.style.left = (c.cx - 34) + 'px';
      dockEl.style.top = (c.cy - 34) + 'px';
      panelEl.style.left = (v.vw * 0.02) + 'px';
      panelEl.style.top = (v.vh * 0.02) + 'px';
      return;
    }
    const v = viewportSize();
    if (Number.isFinite(dock.rx) && Number.isFinite(dock.ry)) {
      dock.cx = v.vw * dock.rx;
      dock.cy = v.vh * dock.ry;
    } else if (!Number.isFinite(dock.cx) || !Number.isFinite(dock.cy)) {
      const d = defaultDockCenter();
      dock.cx = d.cx;
      dock.cy = d.cy;
    }
    const c = clampCenter(dock.cx, dock.cy, ui.open);
    dock.cx = c.cx;
    dock.cy = c.cy;
    dock.rx = c.cx / v.vw;
    dock.ry = c.cy / v.vh;
    dockEl.style.left = (c.cx - 34) + 'px';
    dockEl.style.top = (c.cy - 34) + 'px';
    panelEl.style.left = (c.cx - panelEl.offsetWidth) + 'px';
    panelEl.style.top = (c.cy - panelEl.offsetHeight) + 'px';
  }
  function initDock() {
    if (!Number.isFinite(dock.cx) || !Number.isFinite(dock.cy)) {
      const d = defaultDockCenter();
      dock.cx = d.cx;
      dock.cy = d.cy;
    }
    applyDock();
    if (!isCompact()) saveDock();
  }
  function resetDock() {
    const d = defaultDockCenter();
    dock.cx = d.cx;
    dock.cy = d.cy;
    const v = viewportSize();
    dock.rx = d.cx / v.vw;
    dock.ry = d.cy / v.vh;
    saveDock();
    applyDock();
    toast('悬浮位置已重置到右下角');
  }
  function startDrag(e, source) {
    if (isCompact()) return;
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const start = getDockCenter();
    let moved = false;
    const onMove = function (ev) {
      const dx = ev.clientX - e.clientX;
      const dy = ev.clientY - e.clientY;
      if (!moved && Math.sqrt(dx * dx + dy * dy) < 4) return;
      moved = true;
      rootEl.classList.add('is-dragging');
      if (ev.cancelable) ev.preventDefault();
      const c = clampCenter(start.cx + dx, start.cy + dy, ui.open);
      const v = viewportSize();
      dock.cx = c.cx;
      dock.cy = c.cy;
      dock.rx = c.cx / v.vw;
      dock.ry = c.cy / v.vh;
      applyDock();
    };
    const onUp = function () {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      rootEl.classList.remove('is-dragging');
      if (source === 'avatar' && !moved) togglePanel();
      else if (moved) saveDock();
    };
    window.addEventListener('pointermove', onMove, { passive: false });
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
  }
  function onAvatarPointerDown(e) {
    if (isCompact()) return;
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    e.preventDefault();
    startDrag(e, 'avatar');
  }
  function onAvatarClick(e) {
    // 键盘 Enter/Space 触发 detail=0；紧凑模式下鼠标点击直接切换
    if (e.detail === 0 || isCompact()) togglePanel();
  }
  function onPanelPointerDown(e) {
    if (isCompact()) return;
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const t = e.target instanceof Element ? e.target : null;
    if (!t) return;
    if (t.closest('button, a, input, textarea, select, label, [contenteditable="true"]')) return;
    if (t.closest('[data-ma-drag]')) { e.preventDefault(); startDrag(e, 'panel'); return; }
    if (t.closest('.ma-body, .ma-composer, .ma-history, .ma-side-title, .ma-side-foot, .ma-panel .ma-menu')) return;
    if (t.closest('.ma-panel')) { e.preventDefault(); startDrag(e, 'panel'); }
  }

  /* ----------------------------- 打开 / 关闭 ----------------------------- */
  function setOpen(next) {
    if (!rootEl) return;
    ui.open = !!next;
    rootEl.classList.toggle('is-open', ui.open);
    if (ui.open) {
      if (ui.doneAlert) setDoneAlert(false);
      rootEl.classList.remove('ma-sidebar-open');
      applyDock();
      updateComposerState();
      if (ui.view === 'chat' && ui.tab === 'chat') setInputFocus();
    } else {
      rootEl.classList.remove('ma-sidebar-open');
      applyDock();
      if (!isCompact()) saveDock();
    }
  }
  function openAssistant() {
    if (!mounted) init();
    ui.view = 'chat';
    ui.tab = 'chat';
    ui.clearArmed = false;
    setOpen(true);
    renderAll();
  }
  function closePanel() {
    if (!rootEl) return;
    const menu = $('#ma-menu');
    if (menu) menu.classList.remove('is-open');
    setOpen(false);
  }
  function togglePanel() {
    if (ui.open) closePanel(); else openAssistant();
  }

  /* ----------------------------- Toast ----------------------------- */
  function toast(msg) {
    if (!rootEl) return;
    const old = $('.ma-toast', rootEl);
    if (old) old.remove();
    const el = document.createElement('div');
    el.className = 'ma-toast';
    el.textContent = String(msg || '');
    rootEl.appendChild(el);
    setTimeout(function () {
      el.classList.add('is-out');
      setTimeout(function () { el.remove(); }, 260);
    }, 2300);
  }

  /* ----------------------------- 模板与挂载 ----------------------------- */
  function template() {
    return '<div class="ma-root" id="ma-root">' +
      '<section class="ma-panel" id="ma-panel" aria-label="气象智能助手">' +
      '<div class="ma-shell">' +
      '<aside class="ma-sidebar">' +
      '<div class="ma-brand" data-ma-drag="1"><span class="ma-brand-logo">' + ic('logo') + '</span><span class="ma-brand-name">气象助手</span><span class="ma-brand-tag">MET</span></div>' +
      '<button type="button" class="ma-new-chat" data-ma-new-chat="1">' + ic('plus') + '<span>新会话</span></button>' +
      '<div class="ma-side-title"><span>会话历史</span><small id="ma-history-count"></small></div>' +
      '<div class="ma-history" id="ma-history"></div>' +
      '<div class="ma-side-foot">' +
      '<button type="button" class="ma-side-link" data-ma-view="plugins">' + ic('grid') + '<span>插件栏</span><span class="ma-side-link-tag">4 项</span></button>' +
      '<button type="button" class="ma-side-link" data-ma-view="settings">' + ic('sliders') + '<span>设置</span></button>' +
      '<div class="ma-foot-meta"><span id="ma-foot-service" class="ma-online">● 本地服务</span><span id="ma-foot-version"></span></div>' +
      '</div></aside>' +
      '<section class="ma-main">' +
      '<header class="ma-topbar" data-ma-drag="1">' +
      '<div class="ma-topbar-row">' +
      '<button type="button" class="ma-icon-btn ma-mobile-menu" id="ma-mobile-menu" aria-label="会话历史" title="会话历史">' + ic('menu') + '</button>' +
      '<div class="ma-title-wrap"><button type="button" class="ma-icon-btn ma-back-btn" id="ma-back-chat" data-ma-tab="chat" aria-label="返回对话" title="返回对话" hidden>' + ic('chevronLeft') + '</button>' +
      '<span class="ma-session-title" id="ma-session-title">新会话</span>' +
      '<span class="ma-mode-chip is-blue" id="ma-mode-chip">多智能体协作</span>' +
      '<span class="ma-mode-chip ma-hide-mobile" id="ma-mode-chip2">6 角色</span></div>' +
      '<div class="ma-topbar-actions">' +
      '<button type="button" class="ma-task-chip" id="ma-task-chip" data-ma-tab="trace" hidden><span class="ma-mini-dots"><i></i><i></i><i></i></span>查看任务</button>' +
      '<button type="button" class="ma-icon-btn" data-ma-new-chat="1" aria-label="新会话" title="新会话">' + ic('plus') + '</button>' +
      '<button type="button" class="ma-icon-btn" id="ma-close" aria-label="收起助手" title="收起">' + ic('x') + '</button>' +
      '</div></div>' +
      '<div class="ma-tabs" id="ma-tabs">' +
      '<button type="button" class="ma-tab" data-ma-tab="chat">对话</button>' +
      '<button type="button" class="ma-tab" data-ma-tab="trace">轨迹</button>' +
      '<button type="button" class="ma-tab" data-ma-tab="context">上下文</button>' +
      '<button type="button" class="ma-tab" data-ma-tab="crew">编队</button>' +
      '<span class="ma-tabs-spacer"></span>' +
      '<span class="ma-head-status" id="ma-head-status"><span class="ma-dot"></span><span id="ma-head-status-text">本地服务</span></span>' +
      '</div></header>' +
      '<div class="ma-body">' +
      '<div class="ma-pane is-active" id="ma-pane-chat">' +
      '<div class="ma-messages" id="ma-messages"></div>' +
      '<div class="ma-composer">' +
      '<form class="ma-composer-box" id="ma-form" autocomplete="off">' +
      '<textarea class="ma-input" id="ma-input" rows="1" placeholder="问点什么，比如：分析 2024 年武汉气温变化 / 当前有哪些数据？"></textarea>' +
      '<div class="ma-composer-row">' +
      '<button type="button" class="ma-plus" id="ma-plus" aria-label="快捷入口" title="快捷入口">' + ic('plus') + '</button>' +
      '<button type="button" class="ma-chip" id="ma-review-chip" title="审校说明">' + ic('shield') + '自动审查</button>' +
      '<div class="ma-mode-pick" id="ma-mode-pick">' +
      '<button type="button" class="ma-pred-mode" id="ma-forecast-mode" aria-haspopup="listbox" aria-expanded="false" aria-label="预测方式" title="未来预测使用的方式：模型训练 / 大模型预测"><span id="ma-forecast-mode-text">模型训练</span>' + ic('chevronDown', 'ma-pred-chev') + '</button>' +
      '<div class="ma-mode-menu" id="ma-mode-menu" role="listbox" aria-label="预测方式">' +
      '<button type="button" class="ma-mode-option" role="option" data-ma-mode="train" aria-selected="true"><span>模型训练</span><span class="ma-mode-option-check">' + ic('check') + '</span></button>' +
      '<button type="button" class="ma-mode-option" role="option" data-ma-mode="quick" aria-selected="false"><span>大模型预测</span><span class="ma-mode-option-check">' + ic('check') + '</span></button>' +
      '</div>' +
      '</div>' +
      '<span class="ma-composer-spacer"></span>' +
      '<span class="ma-model-chip is-local" id="ma-model-chip" title="当前对话模型"><span class="ma-model-dot"></span><span id="ma-model-text">本地规则</span></span>' +
      '<button type="submit" class="ma-send" id="ma-send" aria-label="发送" title="发送">' + ic('arrowUp') + '</button>' +
      '</div>' +
      '<div class="ma-menu" id="ma-menu">' +
      '<button type="button" class="ma-menu-item" data-ma-tab="context">' + ic('layers') + '查看数据上下文</button>' +
      '<button type="button" class="ma-menu-item" data-ma-tab="crew">' + ic('users') + '查看智能体编队</button>' +
      '<button type="button" class="ma-menu-item" data-ma-view="plugins">' + ic('grid') + '插件栏</button>' +
      '<button type="button" class="ma-menu-item" data-ma-view="settings">' + ic('sliders') + '设置</button>' +
      '</div>' +
      '</form>' +
      '<div class="ma-statusline"><span class="ma-status-left"><span class="ma-status-ok" id="ma-status-ok">就绪</span><span class="ma-status-sep">·</span><span id="ma-status-info">正在连接本地服务…</span></span><span class="ma-status-right">悬浮助手</span></div>' +
      '</div></div>' +
      '<div class="ma-pane" id="ma-pane-trace"><div class="ma-page" id="ma-trace-page"></div></div>' +
      '<div class="ma-pane" id="ma-pane-context"><div class="ma-page" id="ma-context-page"></div></div>' +
      '<div class="ma-pane" id="ma-pane-crew"><div class="ma-page" id="ma-crew-page"></div></div>' +
      '<div class="ma-pane" id="ma-pane-plugins"><div class="ma-page" id="ma-plugins-page"></div></div>' +
      '<div class="ma-pane" id="ma-pane-settings"><div class="ma-page" id="ma-settings-page"></div></div>' +
      '</div>' +
      '</section></div></section>' +
      '<div class="ma-dock" id="ma-dock">' +
      '<span class="ma-run-label" id="ma-run-label" aria-hidden="true">运行中…</span>' +
      '<div class="ma-sats" id="ma-sats"></div>' +
      '<button type="button" class="ma-avatar" id="ma-avatar" aria-label="打开气象智能助手" title="气象智能助手">' +
      '<span class="ma-avatar-ring"></span><span class="ma-avatar-ring ma-ring-2"></span>' + ROBOT_SVG +
      '<span class="ma-avatar-status"></span><span class="ma-done-bang" aria-hidden="true">!</span></button>' +
      '</div></div>';
  }
  function mount() {
    hostEl = document.getElementById('assistant-root');
    if (!hostEl) {
      hostEl = document.createElement('div');
      hostEl.id = 'assistant-root';
      document.body.appendChild(hostEl);
    }
    hostEl.innerHTML = template();
    rootEl = $('#ma-root', hostEl);
    panelEl = $('#ma-panel', hostEl);
    dockEl = $('#ma-dock', hostEl);
    avatarEl = $('#ma-avatar', hostEl);
    rootEl.addEventListener('click', onRootClick);
    panelEl.addEventListener('pointerdown', onPanelPointerDown);
    avatarEl.addEventListener('pointerdown', onAvatarPointerDown);
    avatarEl.addEventListener('click', onAvatarClick);
    const form = $('#ma-form', rootEl);
    if (form) form.addEventListener('submit', function (e) { e.preventDefault(); submitInput(); });
    const input = $('#ma-input', rootEl);
    if (input) {
      input.addEventListener('input', function () { autoSizeInput(); updateComposerState(); });
      input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey) {
          if (e.isComposing || e.keyCode === 229) return;
          e.preventDefault();
          submitInput();
        }
      });
    }
    syncForecastModePicker();
    document.addEventListener('click', onDocClick);
    document.addEventListener('pointerdown', onDocPointerDown, true);
    document.addEventListener('keydown', onDocKeydown);
    window.addEventListener('resize', function () {
      if (window.requestAnimationFrame) window.requestAnimationFrame(applyDock); else applyDock();
    });
    renderAll();
    initDock();
    syncWorkingVisual();
    if (hasDoneAlert()) refreshDoneAlert();
  }
  function bindNav() {
    const navBtn = document.getElementById('open-assistant');
    if (navBtn) navBtn.addEventListener('click', function (e) { e.preventDefault(); openAssistant(); });
  }
  function init() {
    if (mounted) return;
    mounted = true;
    mount();
    bindNav();
    loadSystem();
    const h = window.location.hash || '';
    if (h === '#/assistant' || h.indexOf('#/assistant?') === 0) openAssistant();
  }
  function boot() {
    initState();
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
    else init();
  }

  window.MetAssistant = {
    open: openAssistant,
    close: closePanel,
    toggle: togglePanel,
    isOpen: function () { return ui.open; },
    beginTask: function (key, text) { beginExternalTask(key, text); },
    endTask: function (key) { endExternalTask(key); },
    setExternalBusy: function (key, busy, text) { if (busy) beginExternalTask(key, text); else endExternalTask(key); },
    clearPageDone: function () { setPageDoneAlert(false); },
    isBusy: function () { return isWorkingNow(); }
  };
  boot();
})();
