'use strict';

/* =========================================================
 * 气象大数据多智能体协作系统 · 前端应用（零依赖）
 * ========================================================= */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const ICON_PATHS = {
  overview: '<rect x="3" y="3" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="2"/>',
  database: '<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v6c0 1.66 3.58 3 8 3s8-1.34 8-3v-6"/><path d="M4 11.5v6c0 1.66 3.58 3 8 3s8-1.34 8-3v-6"/>',
  workflow: '<circle cx="5.5" cy="6" r="2.2"/><circle cx="18.5" cy="6" r="2.2"/><circle cx="12" cy="18" r="2.2"/><path d="M7.7 6h8.6M6.7 7.9l4.1 8M17.3 7.9l-4.1 8"/>',
  sparkles: '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  upload: '<path d="M12 16V4"/><path d="M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3"/>',
  scan: '<path d="M4 8V5a1 1 0 011-1h3M16 4h3a1 1 0 011 1v3M20 16v3a1 1 0 01-1 1h-3M8 20H5a1 1 0 01-1-1v-3"/><circle cx="12" cy="12" r="3.2"/>',
  play: '<path d="M8 5.5l11 6.5-11 6.5z"/>',
  check: '<path d="M20 6L9 17l-5-5"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  alert: '<path d="M12 3l9.5 17h-19z"/><path d="M12 9v5M12 17.2v.3"/>',
  download: '<path d="M12 4v12M7 11l5 5 5-5"/><path d="M4 20h16"/>',
  refresh: '<path d="M20 11a8 8 0 10-2.3 6.3"/><path d="M20 4v7h-7"/>',
  chevron: '<path d="M9 6l6 6-6 6"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v5h4"/>',
  json: '<path d="M8 4c-2 0-2 2-2 3v2c0 1-1 2-2 3 1 1 2 2 2 3v2c0 1 0 3 2 3M16 4c2 0 2 2 2 3v2c0 1 1 2 2 3-1 1-2 2-2 3v2c0 1 0 3-2 3"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.6"/><path d="M4 17l5-4 3 2.2 3.5-3L20 17"/>',
  report: '<path d="M6 3h12v18H6z"/><path d="M9 8h6M9 12h6M9 16h4"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.6-3.6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  send: '<path d="M21 3L10.5 13.5"/><path d="M21 3l-6.5 18-4-7.5L3 9.5z"/>',
  layers: '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9"/><path d="M10 6H5a1 1 0 00-1 1v12a1 1 0 001 1h12a1 1 0 001-1v-5"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13"/>',
  power: '<path d="M12 3v9"/><path d="M6.4 6.4a8 8 0 1011.2 0"/>'
};
function icon(name, cls = '') {
  return `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICON_PATHS[name] || ICON_PATHS.file}</svg>`;
}

/* ---------- 基础工具 ---------- */
function esc(v) {
  if (v === null || v === undefined) return '';
  return String(v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function fmtNum(n, digits = 1) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return '—';
  const v = Number(n);
  if (Math.abs(v) >= 1e8) return (v / 1e8).toFixed(2) + ' 亿';
  if (Math.abs(v) >= 1e4) return (v / 1e4).toFixed(2) + ' 万';
  return v.toLocaleString('zh-CN', { maximumFractionDigits: digits });
}
function fmtBytes(b) {
  if (b === null || b === undefined) return '—';
  const n = Number(b);
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
  if (n < 1024 * 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
  return (n / 1024 / 1024 / 1024).toFixed(2) + ' GB';
}
function shortDate(s) {
  if (!s) return '—';
  return String(s).replace('T', ' ').slice(0, 10);
}
function shortTime(s) {
  if (!s) return '—';
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return String(s).slice(0, 16);
  return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
}
function clockTime(s) {
  if (!s) return '--:--';
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return '--:--';
  return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
}
function pct(v, digits = 0) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  return (Number(v) * 100).toFixed(digits) + '%';
}
function truncate(s, n = 80) {
  s = String(s || '');
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}
function aiConfigured() {
  return !!(state.ai && state.ai.configured);
}
function aiMode() {
  const ai = state.ai || {};
  const mode = ai.mode || (ai.configured ? 'api' : 'local');
  return ['local', 'api', 'none'].includes(mode) ? mode : 'local';
}
function localReady() {
  const raw = state.local || {};
  const l = raw.local || raw;
  return !!(l.available || (l.loaded && l.model));
}
function localInfo() {
  const raw = state.local || {};
  return raw.local || raw;
}
function aiChatAvailable() {
  const mode = aiMode();
  if (mode === 'none') return false;
  if (mode === 'local') return localReady();
  return aiConfigured() || localReady();
}
function aiModeLabel() {
  const mode = aiMode();
  if (mode === 'none') return '不调用 LLM';
  if (mode === 'local') return localReady() ? '本地 LLM' : '本地 LLM 不可用';
  return aiConfigured() ? 'API LLM' : 'API LLM 未配置';
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  const isForm = opts.body instanceof FormData;
  if (!isForm && opts.body !== undefined && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, { ...opts, headers });
  const ct = res.headers.get('content-type') || '';
  let data;
  if (ct.includes('application/json')) {
    data = await res.json();
  } else {
    data = await res.text();
  }
  if (!res.ok) {
    let msg = '请求失败';
    if (data && typeof data === 'object') {
      if (typeof data.detail === 'string') msg = data.detail;
      else if (Array.isArray(data.detail)) msg = data.detail.map(x => x.msg || JSON.stringify(x)).join('；');
      else msg = data.error || JSON.stringify(data);
    } else if (typeof data === 'string' && data) msg = data;
    throw new Error(msg);
  }
  return data;
}

function toast(msg, type = '') {
  const root = $('#toast-root');
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translateY(6px)'; el.style.transition = 'all .25s'; }, 3800);
  setTimeout(() => el.remove(), 4200);
}

const STATUS = {
  queued: { label: '排队中', cls: 'gray' },
  running: { label: '协作中', cls: 'amber' },
  completed: { label: '已完成', cls: 'green' },
  failed: { label: '失败', cls: 'red' }
};
const AGENT_STATUS = {
  pending: { label: '待命', cls: 'gray' },
  running: { label: '执行中', cls: 'amber' },
  done: { label: '完成', cls: 'green' },
  error: { label: '出错', cls: 'red' }
};
const SEV = {
  high: { label: '高', cls: 'red' },
  medium: { label: '中', cls: 'amber' },
  low: { label: '低', cls: 'gray' },
  info: { label: '提示', cls: 'blue' },
  critical: { label: '严重', cls: 'red' }
};
const ISSUE_STATUS = {
  open: { label: '开放', cls: 'amber' },
  resolved: { label: '已解决', cls: 'green' },
  ignored: { label: '已忽略', cls: 'gray' },
  acknowledged: { label: '已知悉', cls: 'blue' }
};
const STAGE_LABELS = {
  queued: '排队', orchestrating: '指挥调度', 'data-steward': '数据管家', 'met-analyst': '气象分析',
  'chart-artist': '图表生成', 'report-writer': '报告撰写', reviewer: '独立审校', completed: '完成', failed: '失败'
};
const AGENT_META = {
  orchestrator: { short: '指', name: '指挥调度智能体', role: '编排 / 汇总' },
  'data-steward': { short: '数', name: '数据管家智能体', role: '数据 / 质量' },
  'met-analyst': { short: '析', name: '气象分析智能体', role: '统计 / 诊断' },
  'chart-artist': { short: '图', name: '图表智能体', role: '可视化' },
  'report-writer': { short: '报', name: '报告智能体', role: '报告' },
  reviewer: { short: '审', name: '审校智能体', role: '复算 / 审校' },
  'forecast-planner': { short: '预', name: '预测规划智能体', role: '预测' },
  'privacy-guard': { short: '隐', name: '隐私守卫智能体', role: '隐私守卫' }
};
const ROLE_ORDER = ['orchestrator', 'data-steward', 'met-analyst', 'chart-artist', 'report-writer', 'reviewer'];
/* 仅用于首帧立即画出“协作流水线”，后台请求失败时界面仍然可读。 */
const OVERVIEW_AGENT_FALLBACK = [
  { role: 'orchestrator', name: '指挥调度智能体', duty: '拆解任务、生成计划、分派角色、跟踪任务板并汇总裁决', status: 'online' },
  { role: 'data-steward', name: '数据管家智能体', duty: '数据接入、目录检索、公开/私有标签维护、质量巡检与问题单', status: 'online' },
  { role: 'met-analyst', name: '气象分析智能体', duty: '描述统计、阈值诊断、天气过程识别与证据整理', status: 'online' },
  { role: 'chart-artist', name: '图表智能体', duty: '根据分析结论生成逐日过程图与月尺度图', status: 'online' },
  { role: 'report-writer', name: '报告智能体', duty: '整合数据质量、统计结论与图表，生成结论报告', status: 'online' },
  { role: 'reviewer', name: '审校智能体', duty: '从黑板读取产物，独立复算关键统计量并审校完整性', status: 'online' },
  { role: 'forecast-planner', name: '预测规划智能体', duty: '识别预测范围、对齐同源最新观测，支持模型训练与大模型预测并输出预测报告', status: 'online' },
  { role: 'local-llm', name: '本地模型智能体', duty: '私有数据预测权重、私有数据问答、报告摘要、私有知识库、历史任务相似检索、离线继续工作', status: 'online' },
  { role: 'privacy-guard', name: '隐私守卫智能体', duty: '用本地模型分析其他智能体的数据请求：拒绝隐私请求，或遮盖为统一标识/公开标签后下发；所有裁决留痕', status: 'online' },
  { role: 'gpu-scheduler', name: '硬件仲裁调度器', duty: '评估预测模型与本地 LLM 的显存/加载时间与任务紧急度，决定每轮先跑哪个模型，避免抢 GPU', status: 'online' },
];

const state = {
  route: { view: 'overview', params: new URLSearchParams() },
  datasets: [],
  tasks: [],
  overview: null,
  overviewReady: false,
  overviewTasksReady: false,
  overviewTasksFailed: false,
  overviewAssets: null,
  overviewAssetsFailed: false,
  overviewSeq: 0,
  ai: null,
  local: null,
  selectedTaskId: null,
  taskDetail: null,
  taskTab: 'report',
  taskReport: null,
  taskReportId: null,
  taskCharts: [],
  taskAnalysisCache: {},
  stream: null,
  taskRefreshBusy: false,
  taskRefreshQueued: false,
  datasetDetail: null,
  datasetTab: 'overview',
  datasetPreview: null,
  datasetSeries: null,
  datasetSeriesLoading: false,
  datasetSeriesVariable: '',
  datasetSeriesCache: {},
  datasetSeriesChart: null,
  datasetSeriesSeq: 0,
  analysisPrefill: null,
  plan: null,
  planBusy: false,
  chat: [],
  chatBusy: false
};

/* ---------- 系统页面动作与智能助手运行态联动 ---------- */
const analysisTaskWatchers = {};
let assistantBusyKeySeq = 0;

function nextAssistantKey(prefix) {
  assistantBusyKeySeq += 1;
  return (prefix || 'page-task') + '-' + Date.now() + '-' + assistantBusyKeySeq;
}
function assistantBegin(key, text) {
  const apiRef = window.MetAssistant;
  if (!apiRef || !key) return;
  if (apiRef.beginTask) apiRef.beginTask(key, text);
  else if (apiRef.setExternalBusy) apiRef.setExternalBusy(key, true, text);
}
function assistantEnd(key) {
  const apiRef = window.MetAssistant;
  if (!apiRef || !key) return;
  if (apiRef.endTask) apiRef.endTask(key);
  else if (apiRef.setExternalBusy) apiRef.setExternalBusy(key, false);
}
function watchAnalysisTask(taskId) {
  if (!taskId || analysisTaskWatchers[taskId]) return;
  if (!window.MetAssistant) return;
  const id = String(taskId);
  const key = 'analysis-task:' + id;
  const watcher = { stopped: false, timer: null };
  analysisTaskWatchers[id] = watcher;
  assistantBegin(key, '多智能体协作运行中…');
  const stop = function () {
    if (watcher.stopped) return;
    watcher.stopped = true;
    if (watcher.timer) { clearTimeout(watcher.timer); watcher.timer = null; }
    delete analysisTaskWatchers[id];
    assistantEnd(key);
  };
  watcher.stop = stop;
  const check = async function () {
    if (watcher.stopped) return;
    let status = '';
    try {
      const d = await api('/api/tasks/' + encodeURIComponent(id));
      status = d && d.task && d.task.status ? String(d.task.status) : '';
    } catch (e) {
      const msg = String((e && e.message) || '');
      if (/404|not found|不存在/i.test(msg)) { stop(); return; }
    }
    if (watcher.stopped) return;
    if (status && status !== 'queued' && status !== 'running') { stop(); return; }
    watcher.timer = setTimeout(check, 1500);
  };
  check();
}
async function watchExistingAnalysisTasks() {
  if (!window.MetAssistant) return;
  try {
    const res = await api('/api/tasks?limit=40');
    (res.items || []).forEach(function (t) {
      if (t && (t.status === 'queued' || t.status === 'running')) watchAnalysisTask(t.id);
    });
  } catch (e) { /* 列表加载失败不阻塞页面 */ }
}

/* ---------- 路由 ---------- */
function parseHash() {
  const raw = (location.hash || '#/overview').replace(/^#\/?/, '');
  const [viewRaw, qs] = raw.split('?');
  const view = ['overview', 'datasets', 'analysis', 'predictions', 'assistant', 'local', 'kb'].includes(viewRaw) ? viewRaw : 'overview';
  return { view, params: new URLSearchParams(qs || '') };
}
function navigate(hash) {
  if (location.hash === hash) handleRoute();
  else location.hash = hash;
}
function setTopbar(view) {
  const meta = {
    overview: ['总览', '气象数智协作系统'],
    datasets: ['数据目录', '多源异构数据接入 · 质量巡检 · 问题单'],
    analysis: ['分析工作台', '多智能体协作 · 共享黑板 · 可复现证据链'],
    predictions: ['未来预测', '文献选型 · 本地训练 · 最新观测推理 · 预测报告'],
    assistant: ['智能助手', '对话问答 · 分析规划 · 人工确认后执行'],
    local: ['本地与隐私', '本地模型 · 公开/私有标签 · 隐私守卫 · GPU 仲裁'],
    kb: ['知识库', '公开/私有知识文档 · 上传与可见性管理 · 问答 · 摘要 · 相似任务']
  }[view];
  $('#top-title').textContent = meta[0];
  $('#top-sub').textContent = meta[1];
  $$('#nav .nav-link').forEach(a => a.classList.toggle('active', a.dataset.view === view));
}

async function handleRoute() {
  closeStream();
  const { view, params } = parseHash();
  if (view === 'assistant' && window.MetAssistant) {
    window.MetAssistant.open();
    history.replaceState(null, '', '#/overview');
    state.route = { view: 'overview', params: new URLSearchParams() };
    setTopbar('overview');
    $('#sidebar').classList.remove('open');
    window.scrollTo({ top: 0, behavior: 'instant' });
    await showOverview();
    return;
  }
  state.route = { view, params };
  setTopbar(view);
  $('#sidebar').classList.remove('open');
  window.scrollTo({ top: 0, behavior: 'instant' });
  if (view === 'overview') await showOverview();
  else if (view === 'datasets') await showDatasets();
  else if (view === 'analysis') await showAnalysis();
  else if (view === 'predictions' && window.MetPredictions) await window.MetPredictions.show();
  else if (view === 'assistant') await showAssistant();
  else if (view === 'local' && window.MetV06) await window.MetV06.show();
  else if (view === 'kb' && window.MetKB) await window.MetKB.show();
}

/* =========================================================
 * 总览
 * ========================================================= */
function showOverview() {
  const seq = ++state.overviewSeq;
  // 先用静态结构/上一次数据立即画出完整页面，核心数据与次要的资产状态各自异步刷新。
  // 资产自愈卡较慢时不再挡住 KPI、流水线和任务区。
  renderOverviewView(state.overview || {}, state.tasks || [], state.overviewAssets);
  const current = () => seq === state.overviewSeq && state.route.view === 'overview';

  const core = (async () => {
    try {
      const [ov, tasks] = await Promise.all([api('/api/overview'), api('/api/tasks?limit=6')]);
      if (!current()) return;
      state.overview = ov;
      state.overviewReady = true;
      state.tasks = tasks.items || [];
      state.overviewTasksReady = true;
      state.overviewTasksFailed = false;
      applyAIStatus(ov.ai);
      renderOverviewView(ov, state.tasks, state.overviewAssets);
    } catch (e) {
      if (!current()) return;
      if (!state.overviewReady) $('#view').innerHTML = errorState('总览加载失败', e.message);
      else {
        state.overviewTasksFailed = true;
        renderOverviewView(state.overview, state.tasks || [], state.overviewAssets);
        toast('部分总览数据刷新失败，已保留可用内容：' + e.message, 'err');
      }
    }
  })();

  const assets = (async () => {
    try {
      const assetState = await api('/api/assets/status');
      if (!current()) return;
      state.overviewAssets = assetState;
      state.overviewAssetsFailed = false;
      updateOverviewAssets(assetState, false);
    } catch (e) {
      if (!current()) return;
      state.overviewAssetsFailed = true;
      updateOverviewAssets(null, true);
    }
  })();
  return Promise.allSettled([core, assets]);
}

function updateOverviewAssets(assetState, failed = false) {
  const present = $('[data-asset-present]');
  const active = $('[data-asset-active]');
  if (present) {
    present.textContent = failed || !assetState ? '暂不可用'
      : `${assetState.models?.present ?? 0} 个可用${assetState.models?.missing ? ` · ${assetState.models.missing} 个缺失` : ''}`;
  }
  if (active) {
    active.textContent = failed || !assetState ? '—'
      : `${assetState.active ?? 0} 项 · 上限 ${assetState.queue_limit ?? 200}`;
  }
}

function renderOverviewView(ov, tasks, assetState = null) {
  // 先交付完整静态框架；只有依赖接口数据的位置显示旋转等待，到达后原位替换。
  const corePending = !state.overviewReady;
  const tasksPending = !state.overviewTasksReady && !state.overviewTasksFailed;
  const waiting = '<span class="spinner" role="status" aria-label="数据加载中" title="数据加载中"></span>';
  const sys = ov.system || {};
  const issues = ov.recent_issues || [];
  const agents = ov.agents && ov.agents.length ? ov.agents : OVERVIEW_AGENT_FALLBACK;
  const onlineCount = agents.filter(a => a.status === 'online').length;
  const gpuTxt = sys.gpu ? (sys.gpu_name || '可用') : '未检测到';
  const tools = sys.tools || {};
  const toolBadges = Object.keys(tools).map(k => `<span class="chip">${esc(k)} ${tools[k] ? '✓' : '—'}</span>`).join('');
  const ai = ov.ai || {};
  const kpis = [
    ['database', '', '数据资产', (ov.datasets ?? '—') + ' 套', `累计 ${fmtNum(ov.rows)} 行`],
    ['layers', 'g', '数据规模', fmtBytes(ov.size_bytes), '标准化文件 + 原始文件'],
    ['alert', 'a', '开放质量问题', ov.open_issues ?? 0, `高 ${ov.issue_counts?.high || 0} · 中 ${ov.issue_counts?.medium || 0} · 低 ${ov.issue_counts?.low || 0}`],
    ['shield', 'p', '平均质量分', ov.avg_quality === null || ov.avg_quality === undefined ? '待巡检' : Number(ov.avg_quality).toFixed(1), ov.last_governance ? '最近巡检 ' + shortTime(ov.last_governance.finished_at || ov.last_governance.started_at) : '尚未执行全量巡检']
  ];
  const kpiHtml = corePending ? kpis.map(([ic, cls, lab]) => `
    <div class="card kpi">
      <div class="kpi-icon ${cls}">${icon(ic)}</div>
      <div><div class="kpi-val">${waiting}</div><div class="kpi-lab">${esc(lab)} · 正在读取…</div></div>
    </div>`).join('') : kpis.map(([ic, cls, lab, val, sub]) => `
    <div class="card kpi">
      <div class="kpi-icon ${cls}">${icon(ic)}</div>
      <div><div class="kpi-val">${esc(val)}</div><div class="kpi-lab">${esc(lab)} · ${esc(sub)}</div></div>
    </div>`).join('');

  const pipelineHtml = agents.map((a, i) => {
    const iface = a.status === 'interface';
    return `<div class="agent-step ${iface ? 'interface' : ''}">
      <div class="step-top"><span class="step-num">${String(i + 1).padStart(2, '0')}</span><span class="role">${esc(a.name)}</span><span class="status-dot"></span></div>
      <div class="duty">${esc(a.duty)}</div>
    </div>`;
  }).join('');

  const issueHtml = corePending ? `<div class="empty"><span class="spinner"></span><b>正在读取质量问题…</b><span>框架已就绪，问题列表到达后自动显示。</span></div>` : issues.length ? issues.map(it => {
    const sev = SEV[it.severity] || { label: it.severity || '—', cls: 'gray' };
    return `<div class="issue-item">
      <span class="badge ${sev.cls}" style="flex:none;height:fit-content">${esc(sev.label)}</span>
      <div class="issue-main">
        <div class="issue-title">${esc(it.message)}</div>
        <div class="issue-meta"><span>${esc(it.dataset_name || it.dataset_id || '未知数据集')}</span><span class="mono">${esc(it.code || '')}</span></div>
      </div>
      <button class="btn sm soft" data-open-dataset="${esc(it.dataset_id || '')}">查看</button>
    </div>`;
  }).join('') : `<div class="empty">${icon('shield')}<b>暂无开放质量问题</b><span>运行一次质量巡检后，问题会在这里汇总。</span><button class="btn soft sm" data-action="run-gov">${icon('scan')}运行全量巡检</button></div>`;

  const taskHtml = tasksPending ? `<div class="empty"><span class="spinner"></span><b>正在读取最近任务…</b><span>任务列表到达后自动显示。</span></div>` : state.overviewTasksFailed && !tasks.length ? `<div class="empty">${icon('alert')}<b>最近任务暂未读取</b><span>其他数据仍可使用，可稍后刷新或前往分析工作台。</span></div>` : tasks.length ? tasks.map(t => {
    const st = STATUS[t.status] || { label: t.status, cls: 'gray' };
    return `<a class="task-row" href="#/analysis?task=${esc(t.id)}" data-open-task="${esc(t.id)}">
      <div class="grow"><div class="task-title">${esc(t.title || '未命名任务')}</div>
        <div class="task-meta">${esc(shortTime(t.created_at))} · ${esc(t.stage || '')} · ${esc((t.result && t.result.dataset_name) || '')}</div></div>
      <span class="badge ${st.cls}">${esc(st.label)}</span>
      <div class="task-prog"><i style="width:${Math.max(0, Math.min(100, Number(t.progress) || 0))}%"></i></div>
    </a>`;
  }).join('') : `<div class="empty">${icon('workflow')}<b>还没有分析任务</b><span>从一个问题开始，让多个智能体协作完成诊断。</span><a class="btn primary sm" href="#/analysis">${icon('plus')}新建分析</a></div>`;

  const view = $('#view');
  view.innerHTML = `
    <section class="hero">
      <div>
        <div class="eyebrow">MET-OPS · MULTI-AGENT COLLABORATION</div>
        <h1>让气象大数据，在<em>多个智能体</em>的协作中变成结论</h1>
        <p>数据管家、气象分析、图表、报告与审校智能体各司其职，通过任务黑板共享产物与证据链；指挥调度智能体负责拆解与汇总裁决。每一步可追溯、可复现，最终仍需人工复核。</p>
        <div class="hero-actions">
          <a class="btn primary" href="#/analysis">${icon('sparkles')}新建分析任务</a>
          <a class="btn" href="#/datasets">${icon('database')}浏览数据资产</a>
          <button class="btn ghost" data-action="run-gov">${icon('scan')}运行全量质量巡检</button>
        </div>
      </div>
      <div class="hero-orbit" aria-hidden="true">
        <div class="orbit-ring r1"></div><div class="orbit-ring r2"></div><div class="orbit-ring r3"></div>
        <span class="orbit-sat s1"></span><span class="orbit-sat s2"></span><span class="orbit-sat s3"></span>
        <div class="orbit-core"><div class="num">${onlineCount}</div><div class="lab">ONLINE AGENTS</div></div>
      </div>
    </section>

    <div class="kpi-grid">${kpiHtml}</div>

    <div class="section-head"><div><h2>协作流水线</h2><div class="hint">共享任务板 · 产物目录 · 证据链；预测规划已接入，隐私守卫已上线（本地模型裁决 + 留痕）</div></div></div>
    <div class="pipeline-grid">${pipelineHtml}</div>

    <div class="section-head"><div><h2>质量与任务</h2><div class="hint">先看数据是否可信，再看分析是否可复算</div></div><div class="actions"><button class="btn sm ghost" data-action="run-gov">${icon('refresh')}巡检</button><a class="btn sm ghost" href="#/analysis">全部任务 ${icon('arrow')}</a></div></div>
    <div class="overview-cols">
      <div class="card card-pad">
        <div class="flex-between" style="margin-bottom:6px"><b style="font-size:13px">开放质量问题</b><span class="badge amber">${corePending ? waiting : esc(ov.open_issues ?? 0) + ' 条'}</span></div>
        ${issueHtml}
      </div>
      <div class="card card-pad">
        <div class="flex-between" style="margin-bottom:6px"><b style="font-size:13px">最近分析任务</b><span class="badge blue">${tasksPending ? waiting : state.overviewTasksFailed ? '—' : esc(tasks.length) + ' 条'}</span></div>
        ${taskHtml}
      </div>
    </div>

    <div class="section-head"><div><h2>运行环境与适配</h2><div class="hint">硬件由智能助手按实际环境判断；跨电脑迁移无需改代码</div></div></div>
    <div class="env-grid">
      <div class="card env-card">
        <h4>${icon('cpu')}本机硬件</h4>
        <div class="env-line"><span>操作系统</span><b>${corePending ? waiting : esc(sys.platform || '—')}</b></div>
        <div class="env-line"><span>Python</span><b>${corePending ? waiting : esc(sys.python || '—')}</b></div>
        <div class="env-line"><span>CPU</span><b>${corePending ? waiting : esc(sys.cpu_count || '—') + ' 线程'}</b></div>
        <div class="env-line"><span>内存</span><b>${corePending ? waiting : sys.memory_gb ? esc(sys.memory_gb) + ' GB' : '—'}</b></div>
        <div class="env-line"><span>GPU</span><b>${corePending ? waiting : esc(gpuTxt)}</b></div>
      </div>
      <div class="card env-card">
        <h4>${icon('layers')}分析工具链</h4>
        <div class="env-line"><span>数据查询</span><b>DuckDB + Parquet</b></div>
        <div class="env-line"><span>网格读取</span><b>xarray / netCDF / cfgrib</b></div>
        <div class="env-line"><span>可用依赖</span><b style="max-width:220px">${corePending ? waiting : toolBadges || '—'}</b></div>
        <div class="env-line"><span>运行方式</span><b>独立 FastAPI 服务</b></div>
      </div>
      <div class="card env-card">
        <h4>${icon('sparkles')}AI 助手</h4>
        <div class="env-line"><span>状态</span><b>${corePending ? waiting : esc(aiModeLabel())}</b></div>
        <div class="env-line"><span>模型</span><b>${corePending ? waiting : esc(aiMode() === 'local' ? (localInfo().model || (localReady() ? '自动探测' : '—')) : aiMode() === 'api' && aiConfigured() ? ai.model : '—')}</b></div>
        <div class="env-line"><span>接口</span><b style="max-width:220px">${corePending ? waiting : esc(aiMode() === 'local' ? (localInfo().base_url || '自动探测（无需填写）') : aiMode() === 'api' && aiConfigured() ? (ai.base_url || 'OpenAI 兼容') : aiMode() === 'none' ? '不调用 LLM' : '未配置')}</b></div>
        <div class="env-line"><span>边界</span><b>历史诊断 + 未来预测</b></div>
      </div>
      <div class="card env-card" data-asset-card>
        <h4>${icon('shield')}资产自愈</h4>
        <div class="env-line"><span>已登记模型</span><b data-asset-present>${assetState ? esc(`${assetState.models?.present ?? 0} 个可用${assetState.models?.missing ? ` · ${assetState.models.missing} 个缺失` : ''}`) : (state.overviewAssetsFailed ? '暂不可用' : waiting)}</b></div>
        <div class="env-line"><span>缺失队列</span><b data-asset-active>${assetState ? esc(`${assetState.active ?? 0} 项 · 上限 ${assetState.queue_limit ?? 200}`) : (state.overviewAssetsFailed ? '—' : waiting)}</b></div>
        <div class="env-line"><span>引用策略</span><b>仅 @project/ 相对引用</b></div>
        <div class="env-line"><span>恢复原则</span><b>内容哈希匹配才自动恢复，不删台账、不回滚数据库</b></div>
        <button class="btn sm soft" data-action="reconcile-assets" style="margin-top:8px">${icon('refresh')}立即对账</button>
      </div>
    </div>
  `;
}

function errorState(title, msg, retryAction = 'reload') {
  return `<div class="empty"><div style="color:var(--danger)">${icon('alert')}</div><b>${esc(title)}</b><span>${esc(msg)}</span><button class="btn soft sm" data-action="${retryAction}">${icon('refresh')}重试</button></div>`;
}

function applyAIStatus(ai) {
  state.ai = ai;
  const mode = aiMode();
  const side = $('#side-ai');
  if (side) {
    side.textContent = mode === 'none' ? '不调用 LLM'
      : mode === 'local' ? (localReady() ? ('本地 · ' + (localInfo().model || '自动探测')) : '本地不可用')
      : ai && ai.configured ? (ai.model || '已配置') : 'API 未配置';
  }
  const pill = $('#status-pill');
  if (pill) pill.classList.remove('offline');
  const sideSvc = $('#side-service');
  if (sideSvc) sideSvc.innerHTML = '<span class="dot pulse" style="color:var(--ok)"></span> 在线';
}
function applyLocalStatus(lc) {
  const raw = lc && (lc.local_llm && lc.local_llm.local ? lc.local_llm.local : lc.local);
  state.local = raw || {};
}

/* =========================================================
 * 数据目录
 * ========================================================= */
async function showDatasets() {
  $('#view').innerHTML = `<div class="empty"><span class="spinner"></span><b>正在读取数据目录…</b></div>`;
  try {
    const res = await api('/api/datasets');
    state.datasets = res.items || [];
    renderDatasetsView();
    const openId = state.route.params.get('open');
    if (openId) openDataset(openId);
  } catch (e) {
    $('#view').innerHTML = errorState('数据目录加载失败', e.message);
  }
}

function renderDatasetsView() {
  const items = state.datasets;
  const totalRows = items.reduce((s, d) => s + (Number(d.rows) || 0), 0);
  $('#view').innerHTML = `
    <div class="page-head">
      <div>
        <div class="eyebrow">DATA CATALOG</div>
        <h1>数据目录</h1>
        <p>接入多源异构气象数据，自动识别格式、标准化为 Parquet/网格索引，并生成质量评分与问题单。点开任意数据集可预览、追溯来源与查看时序曲线。</p>
      </div>
      <div class="page-actions">
        <div class="search-box">${icon('search')}<input id="ds-search" placeholder="搜索名称 / 字段 / 标签" autocomplete="off"></div>
        <button class="btn" data-action="scan">${icon('scan')}扫描 data 目录</button>
        <button class="btn primary" data-action="open-upload">${icon('upload')}上传数据</button>
      </div>
    </div>
    <div class="flex flex-wrap small muted" style="margin-top:14px;gap:14px">
      <span><b class="mono" style="color:#d9ecfb">${items.length}</b> 套数据集</span>
      <span>共 <b class="mono" style="color:#d9ecfb">${fmtNum(totalRows)}</b> 行</span>
      <span>支持 CSV / JSON / Excel / Parquet / NetCDF / GRIB / HDF5</span>
    </div>
    <div class="dataset-grid" id="dataset-grid"></div>
  `;
  renderDatasetGrid(items);
  const input = $('#ds-search');
  if (input) {
    input.addEventListener('input', () => {
      const q = input.value.trim().toLowerCase();
      const filtered = !q ? items : items.filter(d => {
        const hay = [d.name, d.description, d.id, d.format, ...(d.tags || []), ...((d.variables || []).map(v => v.name))].join(' ').toLowerCase();
        return hay.includes(q);
      });
      renderDatasetGrid(filtered);
    });
  }
}

function renderDatasetGrid(items) {
  const grid = $('#dataset-grid');
  if (!grid) return;
  if (!items.length) {
    grid.innerHTML = `<div class="card empty" style="grid-column:1/-1">${icon('database')}<b>没有匹配的数据集</b><span>点击「扫描 data 目录」接入内置公开样例，或上传自己的数据文件。</span><button class="btn soft sm" data-action="scan">${icon('scan')}扫描 data 目录</button></div>`;
    grid.style.display = 'block';
    return;
  }
  grid.style.display = '';
  grid.innerHTML = items.map(d => {
    const q = d.quality_score;
    const qv = q === null || q === undefined ? 0 : Math.max(0, Math.min(100, Number(q)));
    const fmt = d.format || d.adapter || '—';
    const vars = (d.variables || []).map(v => `<span class="chip">${esc(v.name)}${v.unit ? ' · ' + esc(v.unit) : ''}</span>`).join('') + ((d.variables || []).length > 4 ? `<span class="chip">+${d.variables.length - 4}</span>` : '');
    const tags = (d.tags || []).slice(0, 3).map(t => `<span class="badge gray">${esc(t)}</span>`).join('');
    return `<article class="card ds-card" data-open-dataset="${esc(d.id)}">
      <div class="ds-top">
        <div class="grow">
          <div class="flex" style="gap:6px;margin-bottom:5px"><span class="badge blue">${esc(fmt.toUpperCase())}</span>${tags}</div>
          <div class="ds-name">${esc(d.name || d.id)}</div>
        </div>
        <div class="ring" style="--v:${qv}" title="质量分 ${q === null || q === undefined ? '未巡检' : q}"><i></i><span>${q === null || q === undefined ? '—' : Number(q).toFixed(0)}</span></div>
      </div>
      <div class="ds-desc">${esc(d.description || '暂无描述')}</div>
      <div class="ds-stats">
        <div class="ds-stat"><div class="v">${d.rows === null || d.rows === undefined ? '归档' : fmtNum(d.rows)}</div><div class="k">数据行数</div></div>
        <div class="ds-stat"><div class="v">${esc(shortDate(d.time_start))}</div><div class="k">起始日期</div></div>
        <div class="ds-stat"><div class="v">${esc(shortDate(d.time_end))}</div><div class="k">结束日期</div></div>
      </div>
      <div class="ds-vars">${vars || '<span class="chip">无字段</span>'}</div>
      <div class="ds-foot">
        <span>${esc(d.source || 'local')} · ${esc(d.license || 'unknown')}</span>
        <div class="ds-card-tools">
          <button type="button" class="btn sm danger ds-delete-btn" data-action="delete-dataset" data-id="${esc(d.id)}" data-name="${esc(d.name || d.id)}" data-source="${esc(d.source || '')}" title="从数据目录删除此数据集">${icon('trash')}删除</button>
          <span class="go">详情 ${icon('chevron', '')}</span>
        </div>
      </div>
    </article>`;
  }).join('');
}

/* ---------- 数据集抽屉 ---------- */
async function openDataset(id) {
  if (!id) return;
  destroyDatasetSeriesChart();
  state.datasetTab = 'overview';
  state.datasetPreview = null;
  state.datasetSeries = null;
  state.datasetSeriesLoading = false;
  state.datasetSeriesVariable = '';
  state.datasetSeriesCache = {};
  state.datasetSeriesSeq += 1;
  state.datasetDetail = null;
  const root = $('#drawer-root');
  root.innerHTML = `<div class="overlay" data-drawer-overlay><div class="drawer"><div class="empty"><span class="spinner"></span><b>正在读取数据集详情…</b></div></div></div>`;
  try {
    const res = await api(`/api/datasets/${encodeURIComponent(id)}`);
    state.datasetDetail = res.dataset;
    renderDrawer();
  } catch (e) {
    root.innerHTML = `<div class="overlay" data-drawer-overlay><div class="drawer"><div class="empty">${icon('alert')}<b>加载失败</b><span>${esc(e.message)}</span><button class="btn" data-action="close-drawer">关闭</button></div></div></div>`;
  }
}

function renderDrawer() {
  const ds = state.datasetDetail;
  const root = $('#drawer-root');
  if (!ds) return;
  destroyDatasetSeriesChart();
  const tab = state.datasetTab;
  const tabIds = ['overview', 'preview', 'issues', 'chart'];
  const tabs = [
    ['overview', '概览'], ['preview', '数据预览'], ['issues', `质量问题${ds.issues && ds.issues.length ? ' · ' + ds.issues.length : ''}`], ['chart', '趋势图']
  ].map(([k, label]) => `<button class="tab ${tab === k ? 'active' : ''}" data-ds-tab="${k}">${label}</button>`).join('');
  let body = '';
  if (tab === 'overview') body = renderDatasetOverview(ds);
  else if (tab === 'preview') body = renderDatasetPreview();
  else if (tab === 'issues') body = renderDatasetIssues(ds);
  else body = renderDatasetChart(ds);
  let drawer = root.querySelector(`[data-ds-drawer="${ds.id}"]`);
  if (!drawer) {
    // 只在首次打开时创建抽屉外壳；此后切换页签/异步加载数据都只更新内部面板，
    // 不重建 overlay/drawer，因此入场动画、页面滚动位置不会反复重播或跳动。
    root.innerHTML = `<div class="overlay" data-drawer-overlay>
      <div class="drawer" data-ds-drawer="${esc(ds.id)}">
        <div data-ds-head></div>
        <div class="drawer-body">
          <div class="tabs" data-ds-tabs></div>
          <div data-ds-panels>${tabIds.map(k => `<div data-ds-panel="${k}" hidden></div>`).join('')}</div>
        </div>
      </div>
    </div>`;
    drawer = root.querySelector('[data-ds-drawer]');
  }
  drawer.querySelector('[data-ds-head]').innerHTML = `<div class="drawer-head">
      <div class="grow">
        <div class="eyebrow">DATASET DETAIL</div>
        <h2>${esc(ds.name || ds.id)}</h2>
        <div class="flex flex-wrap" style="gap:6px">
          <span class="badge blue">${esc((ds.format || ds.adapter || '').toUpperCase())}</span>
          <span class="badge ${ds.status === 'ready' ? 'green' : 'amber'}">${esc(ds.status === 'ready' ? '已就绪' : ds.status === 'archived' ? '仅归档' : ds.status || '—')}</span>
          <span class="badge ${ds.quality_score === null || ds.quality_score === undefined ? 'amber' : 'green'}">质量分 ${ds.quality_score === null || ds.quality_score === undefined ? '未巡检' : Number(ds.quality_score).toFixed(1)}</span>
          <span class="badge gray mono">${esc(ds.id)}</span>
        </div>
      </div>
      <div class="drawer-head-actions">
        <button type="button" class="btn sm danger" data-action="delete-dataset" data-id="${esc(ds.id)}" data-name="${esc(ds.name || ds.id)}" data-source="${esc(ds.source || '')}">${icon('trash')}删除</button>
        <button class="icon-btn" data-action="close-drawer" aria-label="关闭">${icon('x')}</button>
      </div>
    </div>`;
  drawer.querySelector('[data-ds-tabs]').innerHTML = tabs;
  for (const k of tabIds) {
    const panel = drawer.querySelector(`[data-ds-panel="${k}"]`);
    if (!panel) continue;
    panel.hidden = k !== tab;
    if (k === tab) panel.innerHTML = body;
  }
  if (tab === 'preview' && !state.datasetPreview && ds.status !== 'archived') loadDatasetPreview(ds.id);
  if (tab === 'chart' && !state.datasetSeries && !state.datasetSeriesLoading) loadDatasetSeries(ds);
  else if (tab === 'chart' && state.datasetSeries && !state.datasetSeriesLoading) mountDatasetSeriesChart();
}

function renderDatasetOverview(ds) {
  const q = ds.quality_score;
  const qv = q === null || q === undefined ? 0 : Math.max(0, Math.min(100, Number(q)));
  const vars = ds.variables || [];
  const varRows = vars.map(v => `<tr>
    <td class="mono">${esc(v.name)}</td><td>${esc(v.kind || v.dtype || '—')}</td><td>${esc(v.unit || '—')}</td>
    <td class="num">${v.missing_rate === null || v.missing_rate === undefined ? '—' : pct(v.missing_rate, 2)}</td>
    <td class="num">${v.min === undefined || v.min === null ? '—' : fmtNum(v.min, 2)}</td>
    <td class="num">${v.max === undefined || v.max === null ? '—' : fmtNum(v.max, 2)}</td>
    <td class="num">${v.mean === undefined || v.mean === null ? '—' : fmtNum(v.mean, 2)}</td>
    <td>${esc(v.description || '—')}</td>
  </tr>`).join('');
  return `
    <div class="flex-between" style="margin-bottom:12px;gap:12px;flex-wrap:wrap">
      <div class="grow" style="font-size:12.5px;line-height:1.75;color:#c2d7e9">${esc(ds.description || '暂无描述')}</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn sm" data-action="governance-dataset" data-id="${esc(ds.id)}">${icon('scan')}运行巡检</button>
        <button class="btn sm primary" data-action="analyze-dataset" data-id="${esc(ds.id)}">${icon('sparkles')}用此数据开始分析</button>
      </div>
    </div>
    <div class="card card-pad" style="padding:14px 15px;margin-bottom:14px;display:flex;align-items:center;gap:16px;box-shadow:none">
      <div class="ring" style="--v:${qv};width:64px;height:64px"><i style="width:52px;height:52px"></i><span style="font-size:14px">${q === null || q === undefined ? '—' : Number(q).toFixed(0)}</span></div>
      <div class="grow">
        <div style="font-size:12.5px;font-weight:600;color:#d5e8f7">数据质量总览</div>
        <div class="small muted" style="margin-top:3px">开放问题 ${(ds.issues || []).filter(i => i.status === 'open').length} 条 · 共 ${(ds.issues || []).length} 条记录 · 质量分由完整性、缺测、范围与元数据规则综合计算</div>
        <div style="height:5px;border-radius:5px;background:rgba(255,255,255,.07);margin-top:8px;overflow:hidden"><i style="display:block;height:100%;width:${qv}%;background:linear-gradient(90deg,var(--accent),var(--accent-2))"></i></div>
      </div>
    </div>
    <div class="meta-grid" style="margin-bottom:16px">
      <div class="meta-item"><div class="k">来源</div><div class="v">${ds.source_url ? `<a href="${esc(ds.source_url)}" target="_blank" rel="noopener" style="color:#7fdcff">${esc(ds.source || ds.source_url)}</a>` : esc(ds.source || '—')}</div></div>
      <div class="meta-item"><div class="k">许可证</div><div class="v">${esc(ds.license || 'unknown')}</div></div>
      <div class="meta-item"><div class="k">数据行数 / 大小</div><div class="v">${ds.rows === null || ds.rows === undefined ? '归档' : fmtNum(ds.rows) + ' 行'} · ${fmtBytes(ds.size_bytes)}</div></div>
      <div class="meta-item"><div class="k">时间覆盖</div><div class="v">${esc(ds.time_start || '—')} ~ ${esc(ds.time_end || '—')}</div></div>
      <div class="meta-item"><div class="k">适配器</div><div class="v mono">${esc(ds.adapter || '—')}</div></div>
      <div class="meta-item"><div class="k">标签</div><div class="v">${ds.sensitivity === 'public' ? '公开' : '私有'}</div></div>
      <div class="meta-item" style="grid-column:1/-1"><div class="k">SHA-256</div><div class="v mono" style="font-size:10.5px">${esc(ds.sha256 || '—')}</div></div>
    </div>
    <div class="flex-between" style="margin-bottom:7px"><b style="font-size:12.5px">字段清单</b><span class="xsmall muted">${vars.length} 个字段</span></div>
    <div class="table-wrap"><table class="table">
      <thead><tr><th>字段</th><th>类型</th><th>单位</th><th class="num">缺测率</th><th class="num">最小</th><th class="num">最大</th><th class="num">均值</th><th>说明</th></tr></thead>
      <tbody>${varRows || '<tr><td colspan="8" style="color:var(--muted)">暂无字段信息</td></tr>'}</tbody>
    </table></div>
  `;
}

function renderDatasetPreview() {
  const ds = state.datasetDetail;
  if (ds.status === 'archived') return `<div class="info-box">该数据集仅归档登记，暂无标准化 Parquet 可供预览；可查看质量问题进行后续接入。</div>`;
  const p = state.datasetPreview;
  if (!p) return `<div class="empty"><span class="spinner"></span><b>正在读取前 50 行…</b></div>`;
  if (p.error) return `<div class="error-box">${esc(p.error)}</div>`;
  if (!p.columns || !p.columns.length) return `<div class="info-box">该数据暂无表格预览。${p.message ? ' ' + esc(p.message) : ''}</div>`;
  const head = p.columns.map(c => `<th>${esc(c)}</th>`).join('');
  const rows = (p.rows || []).map(r => `<tr>${r.map(x => `<td>${esc(x === null || x === undefined ? '—' : x)}</td>`).join('')}</tr>`).join('');
  return `<div class="table-wrap preview-table-wrap" role="region" tabindex="0" aria-label="数据预览表格，可横向滚动或按住拖动查看全部列"><table class="table preview-table"><thead><tr>${head}</tr></thead><tbody>${rows || '<tr><td style="color:var(--muted)">无数据</td></tr>'}</tbody></table></div>
    <div class="preview-note">显示前 ${(p.rows || []).length} 行 / 共 ${fmtNum(p.total ?? '—')} 行（标准化表格） · 单元格不换行，可按住表格拖动，或拖动底部横向滚动条查看其余 ${p.columns.length} 列。</div>`;
}

function renderDatasetIssues(ds) {
  const issues = ds.issues || [];
  if (!issues.length) return `<div class="empty">${icon('shield')}<b>暂无质量问题</b><span>可点击「概览」页的运行巡检重新检查。</span></div>`;
  return issues.map(it => {
    const sev = SEV[it.severity] || { label: it.severity, cls: 'gray' };
    const st = ISSUE_STATUS[it.status] || { label: it.status, cls: 'gray' };
    const actions = it.status === 'open' ? `<div class="flex" style="gap:6px;flex:none"><button class="btn sm" data-action="issue-status" data-id="${it.id}" data-status="resolved">标记解决</button><button class="btn sm ghost" data-action="issue-status" data-id="${it.id}" data-status="ignored">忽略</button></div>` : '';
    return `<div class="issue-item" style="align-items:flex-start">
      <span class="badge ${sev.cls}" style="flex:none">${esc(sev.label)}</span>
      <div class="issue-main"><div class="issue-title">${esc(it.message)}</div>
        <div class="issue-meta"><span class="mono">${esc(it.code)}</span><span>${esc(it.status ? st.label : '')}</span><span>${esc(shortTime(it.created_at))}</span></div>
      </div>${actions}</div>`;
  }).join('');
}

function datasetPlottableVariables(ds) {
  const geo = /^(lat|latitude|lon|long|longitude|elevation|altitude|height|station|station_id|stn|wmo|year|month|day|hour)$/;
  const temporal = /(^|_)(date|time|datetime|timestamp|year|month|day|hour|weekday|doy)(_|$)/;
  return (ds.variables || []).filter(v => {
    if (!v || !v.name) return false;
    const name = String(v.name).toLowerCase();
    const kind = String(v.kind || '').toLowerCase();
    const dtype = String(v.dtype || '').toLowerCase();
    if (['datetime', 'time', 'date', 'string', 'text', 'bool', 'boolean', 'object', 'category'].includes(kind)) return false;
    if (dtype && !/(int|float|double|decimal|number|real)/.test(dtype)) return false;
    if (geo.test(name) || temporal.test(name)) return false;
    return true;
  });
}

function renderDatasetChart(ds) {
  if (ds.status === 'archived') return `<div class="info-box">归档数据集暂不支持数值时序图。</div>`;
  const vars = datasetPlottableVariables(ds);
  if (!vars.length) return `<div class="info-box">该数据集没有可绘制数值趋势的特征。</div>`;
  const selected = state.datasetSeriesVariable || '';
  // 与分析工作台的变量下拉共用同一格式：字段名 · 单位，描述留在图表标题中展示。
  const options = vars.map(v => `<option value="${esc(v.name)}" ${v.name === selected ? 'selected' : ''}>${esc(variableOptionLabel(v))}</option>`).join('');
  // 特征选择器始终位于图表区域顶部；加载或出错时只替换下面的图表区，不清空选项。
  const picker = `<div class="card card-pad" style="padding:12px 14px;box-shadow:none;margin-bottom:12px">
      <div class="flex-between" style="gap:12px;flex-wrap:wrap">
        <div class="field" style="max-width:420px;width:100%;margin-bottom:0">
          <label for="ds-series-variable">变量</label>
          <select id="ds-series-variable" ${state.datasetSeriesLoading ? 'disabled' : ''}>${options}</select>
        </div>
        <button class="btn sm ghost" data-action="refresh-series" ${state.datasetSeriesLoading ? 'disabled' : ''}>${icon('refresh')}刷新</button>
      </div>
    </div>`;
  if (state.datasetSeriesLoading) return `${picker}<div class="empty"><span class="spinner"></span><b>正在聚合 ${esc(selected || vars[0].name)} 的时序数据…</b></div>`;
  const s = state.datasetSeries;
  if (!s) return `${picker}<div class="empty"><span class="spinner"></span><b>准备趋势图…</b></div>`;
  if (s.error) return `${picker}<div class="error-box">${esc(s.error)}</div>`;
  if (!s.points || !s.points.length) return `${picker}<div class="info-box">特征「${esc(s.variable || selected)}」没有可绘制的数据点，请切换其他特征。</div>`;
  const bar = String(s.variable || '').toLowerCase().includes('precip') || String(s.variable || '').toLowerCase().includes('prcp') || String(s.variable || '').toLowerCase().includes('rain');
  return `${picker}
    <div class="flex-between" style="margin-bottom:10px;flex-wrap:wrap;gap:8px">
      <div><b style="font-size:13px">${esc(s.variable)}${s.description ? ' · ' + esc(s.description) : ''}</b><div class="xsmall muted" style="margin-top:3px">${esc(s.freq || '')} 聚合 · ${esc(s.agg || '')} · ${s.count || s.points.length} 点${s.unit ? ' · 单位 ' + esc(s.unit) : ''}</div></div>
    </div>
    <div class="card card-pad" style="padding:12px 10px;box-shadow:none;background:rgba(4,13,24,.5)"><div id="ds-series-chart"></div></div>
    <div class="preview-note">图表基于标准化 Parquet 聚合；悬停查看时间与数值，点击图表可放大查看，切换变量后按新特征重新绘制。</div>`;
}

function destroyDatasetSeriesChart() {
  const chart = state.datasetSeriesChart;
  state.datasetSeriesChart = null;
  if (chart && typeof chart.destroy === 'function') {
    try { chart.destroy(); } catch (err) { /* 已随抽屉移除的实例无需再次销毁 */ }
  }
}

function mountDatasetSeriesChart() {
  const s = state.datasetSeries;
  const host = $('#ds-series-chart');
  if (!host || !s || s.error || state.datasetSeriesLoading || !Array.isArray(s.points) || !s.points.length) return;
  if (!window.MetChart || typeof window.MetChart.mount !== 'function') {
    host.innerHTML = '<div class="error-box">动态图表组件未加载，请刷新页面后重试。</div>';
    return;
  }
  const variable = s.variable || state.datasetSeriesVariable;
  const unit = s.unit || '';
  const lower = String(variable).toLowerCase();
  const bar = lower.includes('precip') || lower.includes('prcp') || lower.includes('rain');
  state.datasetSeriesChart = window.MetChart.mount(host, {
    seriesMode: true,
    bar,
    history: s.points.map(p => ({ time: p.t, value: p.v })),
    rows: [],
    columns: [{ key: variable, label: variable, unit }],
    targetKey: variable,
    label: variable,
    unit,
    freq: s.freq || 'day',
    title: `${variable}${s.description ? ' · ' + s.description : ''}趋势图`,
    subtitle: `${s.freq || 'day'} · ${s.agg || 'mean'} 聚合 · ${s.count || s.points.length} 个聚合点${unit ? ' · 单位 ' + unit : ''}`,
    height: 360
  });
}

async function loadDatasetPreview(id) {
  try {
    const p = await api(`/api/datasets/${encodeURIComponent(id)}/preview?limit=50`);
    state.datasetPreview = p;
  } catch (e) {
    state.datasetPreview = { error: e.message };
  }
  if (state.datasetDetail && state.datasetDetail.id === id && state.datasetTab === 'preview') renderDrawer();
}

async function loadDatasetSeries(ds, variable = '', force = false) {
  if (!ds) return;
  const vars = datasetPlottableVariables(ds);
  if (!vars.length) return;
  const name = vars.some(v => v.name === variable) ? variable : (state.datasetSeriesVariable || vars[0].name);
  state.datasetSeriesVariable = name;
  if (!force && state.datasetSeriesCache[name]) {
    state.datasetSeries = state.datasetSeriesCache[name];
    state.datasetSeriesLoading = false;
    state.datasetSeriesSeq += 1;
    renderDrawer();
    return;
  }
  const seq = ++state.datasetSeriesSeq;
  state.datasetSeriesLoading = true;
  state.datasetSeries = null;
  renderDrawer();
  try {
    const s = await api(`/api/datasets/${encodeURIComponent(ds.id)}/series?variable=${encodeURIComponent(name)}&limit=1200`);
    if (seq !== state.datasetSeriesSeq || !state.datasetDetail || state.datasetDetail.id !== ds.id) return;
    state.datasetSeriesCache[name] = s;
    state.datasetSeries = s;
  } catch (e) {
    if (seq !== state.datasetSeriesSeq) return;
    state.datasetSeries = { error: e.message, variable: name };
  }
  if (seq !== state.datasetSeriesSeq) return;
  state.datasetSeriesLoading = false;
  if (state.datasetDetail && state.datasetDetail.id === ds.id && state.datasetTab === 'chart') renderDrawer();
}

/* ---------- 轻量 SVG 图表 ---------- */
function buildChart(points, opts = {}) {
  const W = 820, H = 260, pad = { l: 52, r: 16, t: 20, b: 34 };
  const data = (points || []).map(p => ({ t: p.t, v: p.v === null || p.v === undefined ? null : Number(p.v) })).filter(p => p.v !== null && Number.isFinite(p.v));
  if (!data.length) return `<div class="empty">${icon('image')}<b>没有可绘制的数据点</b></div>`;
  let min = Math.min(...data.map(p => p.v));
  let max = Math.max(...data.map(p => p.v));
  if (min === max) { min -= 1; max += 1; }
  const span = max - min;
  // 柱状图用于表示降水量等非负量，纵轴从 0 起，避免出现“负降水”刻度。
  if (opts.bar && min >= 0) { min = 0; max += span * 0.08; }
  else { min -= span * 0.08; max += span * 0.08; }
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const x = i => data.length === 1 ? pad.l + iw / 2 : pad.l + i * iw / (data.length - 1);
  const y = v => pad.t + (1 - (v - min) / (max - min)) * ih;
  const ticks = 4;
  let grid = '';
  for (let k = 0; k <= ticks; k++) {
    const val = min + (max - min) * k / ticks;
    const yy = y(val);
    grid += `<line x1="${pad.l}" y1="${yy}" x2="${W - pad.r}" y2="${yy}" stroke="rgba(140,180,220,.14)" stroke-width="1"/>`;
    grid += `<text x="${pad.l - 8}" y="${yy + 3.5}" text-anchor="end" font-size="10" fill="#7f9ab5">${esc(fmtAxis(val))}</text>`;
  }
  const xTickCount = Math.min(5, data.length);
  for (let k = 0; k < xTickCount; k++) {
    const idx = xTickCount === 1 ? 0 : Math.round(k * (data.length - 1) / (xTickCount - 1));
    const label = shortDate(data[idx].t);
    const anchor = k === 0 ? 'start' : k === xTickCount - 1 ? 'end' : 'middle';
    grid += `<text x="${x(idx)}" y="${H - 10}" text-anchor="${anchor}" font-size="10" fill="#7f9ab5">${esc(label)}</text>`;
  }
  let plot = '';
  if (opts.bar) {
    const bw = Math.max(1.2, Math.min(14, iw / data.length * 0.6));
    plot = data.map((p, i) => {
      const xx = x(i) - bw / 2;
      const yy = y(p.v);
      const h = Math.max(0, pad.t + ih - yy);
      return `<rect x="${xx.toFixed(2)}" y="${yy.toFixed(2)}" width="${bw.toFixed(2)}" height="${h.toFixed(2)}" rx="${Math.min(2, bw / 2)}" fill="rgba(62,198,255,.62)"><title>${esc(p.t)}：${esc(fmtAxis(p.v))}${opts.unit ? ' ' + esc(opts.unit) : ''}</title></rect>`;
    }).join('');
  } else {
    const pts = data.map((p, i) => `${x(i).toFixed(2)},${y(p.v).toFixed(2)}`).join(' ');
    const area = `M ${x(0).toFixed(2)} ${(pad.t + ih).toFixed(2)} L ` + data.map((p, i) => `${x(i).toFixed(2)} ${y(p.v).toFixed(2)}`).join(' L ') + ` L ${x(data.length - 1).toFixed(2)} ${(pad.t + ih).toFixed(2)} Z`;
    plot = `<path d="${area}" fill="rgba(62,198,255,.10)"/><polyline points="${pts}" fill="none" stroke="#3ec6ff" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
    const step = Math.max(1, Math.floor(data.length / 70));
    plot += data.filter((_, i) => i % step === 0 || i === data.length - 1).map((p, i) => {
      const idx = data.indexOf(p);
      return `<circle cx="${x(idx).toFixed(2)}" cy="${y(p.v).toFixed(2)}" r="2.4" fill="#07111e" stroke="#2de3b0" stroke-width="1.6"><title>${esc(p.t)}：${esc(fmtAxis(p.v))}${opts.unit ? ' ' + esc(opts.unit) : ''}</title></circle>`;
    }).join('');
  }
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="时序图" style="width:100%;height:auto;display:block">${grid}${plot}</svg>`;
}
function fmtAxis(v) {
  const a = Math.abs(v);
  if (a >= 1000) return v.toFixed(0);
  if (a >= 100) return v.toFixed(1);
  return v.toFixed(2).replace(/\.?0+$/, '') || '0';
}
/* =========================================================
 * 分析工作台
 * ========================================================= */
function closeStream() {
  if (state.stream) {
    try { state.stream.close(); } catch (e) { /* ignore */ }
    state.stream = null;
  }
}

async function showAnalysis() {
  const params = state.route.params;
  state.analysisPrefill = null;
  if (params.get('dataset') || params.get('variable') || params.get('question') || params.get('start') || params.get('end')) {
    state.analysisPrefill = {
      dataset: params.get('dataset') || '',
      variable: params.get('variable') || '',
      question: params.get('question') || '',
      start: params.get('start') || '',
      end: params.get('end') || ''
    };
  }
  $('#view').innerHTML = `<div class="empty"><span class="spinner"></span><b>正在载入分析工作台…</b></div>`;
  try {
    const [dsRes, taskRes] = await Promise.all([api('/api/datasets'), api('/api/tasks?limit=40')]);
    state.datasets = dsRes.items || [];
    state.tasks = taskRes.items || [];
    const wanted = params.get('task');
    if (wanted && !state.tasks.some(t => t.id === wanted)) {
      try {
        const d = await api(`/api/tasks/${encodeURIComponent(wanted)}`);
        if (d.task) state.tasks.unshift(d.task);
      } catch (e) { /* 任务可能已删除，下面会处理 */ }
    }
    if (wanted) state.selectedTaskId = wanted;
    else if (!state.selectedTaskId || !state.tasks.some(t => t.id === state.selectedTaskId)) {
      state.selectedTaskId = state.tasks[0] ? state.tasks[0].id : null;
      state.taskDetail = null;
    }
    state.taskTab = state.taskTab || 'report';
    renderAnalysisShell();
    if (state.selectedTaskId) {
      await loadTaskDetail(state.selectedTaskId);
      renderTaskMain();
      attachStream(state.selectedTaskId);
    } else {
      renderTaskMain();
    }
  } catch (e) {
    $('#view').innerHTML = errorState('分析工作台加载失败', e.message);
  }
}

function variableOptionLabel(v) {
  return `${v.name}${v.unit ? ' · ' + v.unit : ''}`;
}

function variableOptions(ds, selected = '') {
  const vars = ds ? (ds.variables || []).filter(v => v.name !== ds.time_column && v.kind !== 'datetime') : [];
  return `<option value="">自动选择（推荐）</option>` + vars.map(v => `<option value="${esc(v.name)}" ${v.name === selected ? 'selected' : ''}>${esc(variableOptionLabel(v))}</option>`).join('');
}

function renderAnalysisShell() {
  const pf = state.analysisPrefill || {};
  const preselectName = pf.dataset || '';
  const ds = state.datasets.find(d => d.id === preselectName) || null;
  const dsOptions = `<option value="">自动选择（推荐）</option>` + state.datasets.map(d => `<option value="${esc(d.id)}" ${d.id === preselectName ? 'selected' : ''}>${esc(d.name || d.id)} · ${esc((d.format || '').toUpperCase())}</option>`).join('');
  const samples = [
    '分析 2024 年 6—8 月武汉强降水过程',
    '分析 2024 年 6—8 月武汉高温过程',
    '分析 2014—2024 年武汉气温变化趋势'
  ].map(q => `<span class="sample-chip" data-action="sample-question" data-target="f-question" data-text="${esc(q)}">${esc(q)}</span>`).join('');
  $('#view').innerHTML = `
    <div class="page-head">
      <div>
        <div class="eyebrow">ANALYSIS WORKBENCH</div>
        <h1>分析工作台</h1>
        <p>用一句自然语言描述要分析的气象过程，指挥调度智能体会选择数据、字段与时段，并调度数据管家、气象分析、图表、报告与审校智能体协作，产出可复现的图表、报告与证据链。</p>
      </div>
    </div>
    <div class="analysis-layout">
      <aside class="analysis-side">
        <div class="card card-pad">
          <div class="flex-between"><span class="eyebrow">NEW TASK</span><span class="badge green"><span class="dot"></span>6 个智能体在线</span></div>
          <h2 style="margin:8px 0 5px;font-size:17px;font-weight:680">发起一次诊断分析</h2>
          <p class="small muted" style="margin:0 0 13px;line-height:1.65">用一句自然语言描述你要看的天气过程，指挥调度智能体会选择数据、字段与时段，并调度智能体协作。</p>
          <form id="analysis-form" autocomplete="off">
            <div class="field">
              <label for="f-question">分析问题</label>
              <textarea id="f-question" placeholder="例如：分析 2024 年 6—8 月武汉强降水过程">${esc(pf.question || '')}</textarea>
              <div class="sample-chips">${samples}</div>
            </div>
            <div class="field">
              <label for="f-dataset">数据集 <span class="muted xsmall">（可选，留空自动选）</span></label>
              <select id="f-dataset">${dsOptions}</select>
            </div>
            <div class="field-row">
              <div class="field"><label for="f-var">变量</label><select id="f-var" ${ds ? '' : 'disabled'}>${variableOptions(ds, pf.variable || '')}</select></div>
              <div class="field"><label for="f-start">开始日期</label><input type="text" id="f-start" placeholder="yyyy/mm/dd" inputmode="numeric" maxlength="10" autocomplete="off" value="${esc(dateToSlash(pf.start))}"></div>
            </div>
            <div class="field-row">
              <div class="field"><label for="f-end">结束日期</label><input type="text" id="f-end" placeholder="yyyy/mm/dd" inputmode="numeric" maxlength="10" autocomplete="off" value="${esc(dateToSlash(pf.end))}"></div>
              <div class="field"><label>&nbsp;</label><div class="form-hint" style="margin:8px 0 0">不填时间默认用字段完整时段</div></div>
            </div>
            <div class="form-hint">历史诊断与未来预测已接入：预测会先给出方案（数据、模型、硬件、预计耗时），确认后才运行；支持「模型训练」与「大模型预测」两种方式。</div>
            <button class="btn primary" type="submit" id="f-submit" style="width:100%">${icon('sparkles')}启动多智能体协作</button>
          </form>
        </div>
        <div class="card">
          <div class="flex-between" style="padding:14px 16px 8px">
            <div><b style="font-size:12.5px">任务历史</b><div class="xsmall muted" style="margin-top:2px">点击切换 · 每次协作都有共享黑板</div></div>
            <button class="btn sm ghost icon-only" data-action="refresh-tasks" title="刷新任务">${icon('refresh')}</button>
          </div>
          <div class="task-history" id="task-list">${renderTaskListHtml()}</div>
        </div>
      </aside>
      <section class="task-main" id="task-main"></section>
    </div>`;
}

function renderTaskListHtml() {
  if (!state.tasks.length) return `<div class="empty">${icon('workflow')}<b>暂无任务</b><span>左侧填写问题并启动。</span></div>`;
  return state.tasks.map(t => {
    const st = STATUS[t.status] || { label: t.status, cls: 'gray' };
    return `<a class="history-item ${t.id === state.selectedTaskId ? 'active' : ''}" href="#/analysis?task=${encodeURIComponent(t.id)}" data-open-task="${esc(t.id)}">
      <div class="h-title">${esc(t.title || '未命名任务')}</div>
      <div class="h-meta"><span class="badge ${st.cls}">${esc(st.label)}</span><span>${esc(shortTime(t.created_at))}</span></div>
    </a>`;
  }).join('');
}
function updateTaskList() {
  const el = $('#task-list');
  if (el) el.innerHTML = renderTaskListHtml();
}

async function loadTaskDetail(id, opts = {}) {
  if (!id) return;
  try {
    const d = await api(`/api/tasks/${encodeURIComponent(id)}`);
    state.taskDetail = d;
    if (d.task && ['queued', 'running'].includes(d.task.status)) watchAnalysisTask(id);
    if (opts.select) state.selectedTaskId = id;
    const idx = state.tasks.findIndex(t => t.id === id);
    if (idx >= 0 && d.task) state.tasks[idx] = d.task;
  } catch (e) {
    state.taskDetail = null;
    if (!opts.silent) toast('任务详情加载失败：' + e.message, 'err');
  }
}

function attachStream(id) {
  closeStream();
  const d = state.taskDetail;
  if (!d || !d.task || !['queued', 'running'].includes(d.task.status)) return;
  const es = new EventSource(`/api/tasks/${encodeURIComponent(id)}/stream`);
  state.stream = es;
  es.addEventListener('update', () => { scheduleTaskRefresh(id); });
  es.addEventListener('end', async () => {
    closeStream();
    await loadTaskDetail(id, { silent: true });
    if (state.selectedTaskId === id) { renderTaskMain(); updateTaskList(); }
    try {
      const res = await api('/api/tasks?limit=40');
      state.tasks = res.items || [];
      updateTaskList();
    } catch (e) { /* ignore */ }
  });
  es.addEventListener('error', (ev) => {
    if (ev && ev.data) { try { toast('任务流异常：' + (JSON.parse(ev.data).detail || '未知错误'), 'err'); } catch (e) { /* ignore */ } }
  });
}

async function scheduleTaskRefresh(id) {
  if (state.taskRefreshBusy) { state.taskRefreshQueued = true; return; }
  state.taskRefreshBusy = true;
  try {
    await loadTaskDetail(id, { silent: true, select: true });
    if (state.selectedTaskId === id) { renderTaskMain(); updateTaskList(); }
  } finally {
    state.taskRefreshBusy = false;
    if (state.taskRefreshQueued) {
      state.taskRefreshQueued = false;
      scheduleTaskRefresh(id);
    }
  }
}

function renderTaskMain() {
  const root = $('#task-main');
  if (!root) return;
  destroyTaskCharts();
  const id = state.selectedTaskId;
  if (!id) {
    root.innerHTML = `<div class="card" style="padding:48px 24px"><div class="empty">
      <div style="color:var(--accent);transform:scale(1.3)">${icon('workflow')}</div>
      <b>从左侧发起一次分析，或选择一个历史任务</b>
      <span>指挥调度 → 数据管家 → 气象分析 → 图表 → 报告 → 独立审校。<br>所有中间产物都会进入共享黑板，可查看、可下载、可追溯。</span>
    </div></div>`;
    return;
  }
  const d = state.taskDetail;
  if (!d || !d.task || d.task.id !== id) {
    root.innerHTML = `<div class="card"><div class="empty"><span class="spinner"></span><b>正在加载任务…</b></div></div>`;
    return;
  }
  const t = d.task;
  const result = t.result || {};
  const st = STATUS[t.status] || { label: t.status, cls: 'gray' };
  const progress = Math.max(0, Math.min(100, Number(t.progress) || 0));
  const stage = STAGE_LABELS[t.stage] || t.stage || '—';
  const images = (d.artifacts || []).filter(a => a.type === 'image' || /\.(png|jpe?g)$/i.test(a.name || ''));
  const tab = state.taskTab || 'report';
  const tabs = [
    ['report', '结论与报告', ''],
    ['charts', '图表', images.length ? String(images.length) : ''],
    ['board', '共享黑板', String((d.artifacts || []).length)],
    ['events', '过程记录', String((d.events || []).length)]
  ].map(([k, label, n]) => `<button class="tab ${tab === k ? 'active' : ''}" data-task-tab="${k}">${label}${n ? ' · ' + n : ''}</button>`).join('');
  let body = '';
  if (tab === 'report') body = renderReportTab(d);
  else if (tab === 'charts') body = renderChartsTab(d);
  else if (tab === 'board') body = renderBoardTab(d);
  else body = renderEventsTab(d);

  root.innerHTML = `<div class="card task-card">
    <div class="task-head">
      <div class="grow">
        <div class="flex flex-wrap" style="gap:7px;margin-bottom:7px">
          <span class="badge ${st.cls}">${t.status === 'running' ? '<span class="dot pulse"></span>' : ''}${esc(st.label)}</span>
          ${result.dataset_name ? `<span class="badge blue">${esc(result.dataset_name)}</span>` : ''}
          ${result.variable ? `<span class="badge purple">${esc(result.variable)}</span>` : ''}
        </div>
        <h2>${esc(t.title || '未命名任务')}</h2>
        <div class="tid">任务 ${esc(t.id)}${result.start ? ` · 时段 ${esc(String(result.start).slice(0, 16))} ~ ${esc(String(result.end).slice(0, 16))}` : ''}</div>
      </div>
      <div class="flex" style="gap:6px">
        <button class="btn sm ghost icon-only" data-action="refresh-task" title="刷新任务">${icon('refresh')}</button>
      </div>
    </div>
    <div class="progress-line"><i style="width:${progress}%"></i></div>
    <div class="stage-row"><span>当前阶段：${esc(stage)}</span><span>${progress}% · ${(d.steps || []).length} 步 · ${(d.artifacts || []).length} 个产物</span></div>
    ${t.status === 'failed' ? `<div class="error-box">${esc(t.error || '任务执行失败')}</div>` : ''}
    <div class="agents-live">${renderAgentCards(d)}</div>
    <div class="task-body">
      <div class="tabs">${tabs}</div>
      <div class="tab-panel">${body}</div>
    </div>
  </div>`;
  if (tab === 'report') ensureTaskReport();
  if (tab === 'report') mountReportCharts();
  else if (tab === 'charts') mountTaskCharts();
}

function renderAgentCards(d) {
  let agents = d.agents || [];
  if (!agents.length) {
    agents = ROLE_ORDER.map((role, i) => ({
      role,
      status: (d.task.status === 'running' && i === 0) ? 'running' : 'pending',
      summary: ''
    }));
  }
  return agents.map(a => {
    const meta = AGENT_META[a.role] || { short: '智', name: a.name || a.role, role: '' };
    const st = AGENT_STATUS[a.status] || { label: a.status || '—', cls: 'gray' };
    return `<div class="agent-live ${esc(a.status || 'pending')}">
      <div class="avatar">${esc(meta.short)}</div>
      <div class="grow">
        <div class="flex" style="gap:6px">
          <span class="a-name">${esc(meta.name)}</span>
          <span class="status-text ${esc(a.status || '')}">${a.status === 'running' ? '<span class="dot pulse" style="color:var(--warn)"></span> ' : ''}${esc(st.label)}</span>
        </div>
        <div class="a-role">${esc(meta.role)}</div>
        <div class="a-sum" title="${esc(a.summary || '')}">${esc(a.summary || '等待上游产物…')}</div>
      </div>
    </div>`;
  }).join('');
}

function renderReportTab(d) {
  const t = d.task;
  if (['queued', 'running'].includes(t.status)) {
    return `<div class="info-box"><b>协作进行中：</b>当前阶段「${esc(STAGE_LABELS[t.stage] || t.stage || '—')}」。智能体正在共享黑板上传递产物；完成后本页会自动载入结论与完整报告，无需刷新。你在配置了 AI 模型后，也可以到「智能助手」页问答，或继续使用分析规划能力。</div>
      <div class="report-body" style="margin-top:12px"><p class="muted">等待报告生成…</p></div>`;
  }
  if (t.status === 'failed') return `<div class="error-box">任务失败：${esc(t.error || '未知错误')}</div>`;
  const result = t.result || {};
  const report = (d.reports || [])[0];
  const review = result.review || {};
  const checks = Array.isArray(review.checks) ? review.checks : [];
  const passed = review.verdict === 'pass' || review.verdict === 'passed' || review.ok === true;
  const checksHtml = checks.map(c => {
    const ok = c.passed === true || c.status === 'pass' || c.status === 'ok' || c.status === 'passed';
    return `<div class="check-item ${ok ? 'pass' : 'fail'}">${icon(ok ? 'check' : 'alert')}<span><b>${esc(c.name || c.check || c.id || '检查项')}</b>：${esc(c.detail || c.message || c.note || '')}</span></div>`;
  }).join('');
  return `
    <div class="summary-box"><div class="lbl">AUTO SUMMARY</div>${esc(result.summary || '本次任务未生成摘要。')}</div>
    ${checks.length ? `<div class="review-box ${passed ? 'pass' : 'fail'}">
      <h4>${icon('shield')}独立审校结论 <span class="badge ${passed ? 'green' : 'amber'}">${passed ? '复核通过' : esc(review.verdict || '待确认')}</span></h4>
      ${checksHtml}
      ${review.note || review.summary ? `<div class="small muted" style="margin-top:6px">${esc(review.note || review.summary)}</div>` : ''}
    </div>` : ''}
    <div class="report-toolbar">
      <div><b style="font-size:13px">分析报告</b><span class="xsmall muted" style="margin-left:8px">${report ? esc(report.title || '') : '未生成'}</span></div>
      <div class="flex" style="gap:6px">
        ${report ? `<a class="btn sm ghost" href="/api/reports/${encodeURIComponent(report.id)}/download">${icon('download')}下载 Markdown</a>` : ''}
      </div>
    </div>
    ${report ? `<div class="report-body" id="report-html">${state.taskReport && state.taskReport.report && state.taskReport.report.id === report.id ? state.taskReport.html : '<div class="empty"><span class="spinner"></span><b>正在渲染报告…</b></div>'}</div>` : `<div class="info-box">已生成结论摘要，但尚未生成 Markdown 报告文件。</div>`}`;
}

function ensureTaskReport() {
  const d = state.taskDetail;
  if (!d || !d.task) return;
  const report = (d.reports || [])[0];
  if (!report) return;
  if (state.taskReport && state.taskReport.report && state.taskReport.report.id === report.id) return;
  if (state.taskReportLoadingId === report.id) return;
  state.taskReportLoadingId = report.id;
  const taskId = d.task.id;
  api(`/api/reports/${encodeURIComponent(report.id)}`).then(r => {
    state.taskReportLoadingId = null;
    state.taskReport = r;
    if (state.selectedTaskId === taskId && state.taskDetail && state.taskDetail.task.id === taskId && state.taskTab === 'report') {
      const el = $('#report-html');
      if (el) el.innerHTML = r.html || '';
      mountReportCharts();
    }
  }).catch(err => {
    state.taskReportLoadingId = null;
    if (state.selectedTaskId === taskId) {
      const el = $('#report-html');
      if (el) el.innerHTML = `<div class="error-box">报告加载失败：${esc(err.message)}</div>`;
    }
  });
}

function artifactIcon(a) {
  const n = (a.name || '').toLowerCase();
  if (a.type === 'image' || /\.(png|jpe?g|webp)$/.test(n)) return 'image';
  if (/\.json$/.test(n)) return 'json';
  if (/\.md$/.test(n)) return 'report';
  return 'file';
}

function analysisArtifactForTask(d) {
  return ((d && d.artifacts) || []).find(a => /(?:^|[\\/])analysis\.json$/i.test(String(a.path || '')) || /(?:^|[\\/])analysis\.json$/i.test(String(a.name || ''))) || null;
}

function taskChartKind(a) {
  const name = String((a && a.name) || '');
  const path = String((a && a.path) || '');
  if (name === '逐日变化图' || /_series\.png$/i.test(path)) return 'daily';
  if (name === '月尺度汇总图' || /_monthly\.png$/i.test(path)) return 'monthly';
  return '';
}

function destroyTaskCharts() {
  const list = state.taskCharts || [];
  state.taskCharts = [];
  list.forEach(chart => {
    if (chart && typeof chart.destroy === 'function') {
      try { chart.destroy(); } catch (e) { /* 图表宿主已随重绘移除 */ }
    }
  });
}

function loadTaskAnalysis(artifactId) {
  if (!state.taskAnalysisCache) state.taskAnalysisCache = {};
  const cache = state.taskAnalysisCache;
  if (!cache[artifactId]) {
    cache[artifactId] = api(`/api/artifacts/${encodeURIComponent(artifactId)}/file`).catch(err => {
      delete cache[artifactId];
      throw err;
    });
  }
  return cache[artifactId];
}

function taskChartSpec(analysis, kind) {
  if (!analysis) return null;
  const variable = analysis.variable || 'value';
  const unit = analysis.variable_unit || '';
  const isPrecip = analysis.kind === 'precipitation';
  const monthly = kind === 'monthly';
  let history = [];
  if (monthly) {
    history = (analysis.monthly || [])
      .filter(m => m && m.month && m.value !== null && m.value !== undefined && Number.isFinite(Number(m.value)))
      .map(m => ({ time: String(m.month) + '-01', value: Number(m.value) }));
  } else {
    history = (analysis.daily_points || [])
      .filter(p => p && p.t && p.v !== null && p.v !== undefined && Number.isFinite(Number(p.v)))
      .map(p => ({ time: p.t, value: Number(p.v) }));
  }
  if (!history.length) return null;
  const dataset = analysis.dataset_name || '';
  const aggText = monthly ? (isPrecip ? '月累计' : '月均值') : (isPrecip ? '日累计' : '日均值');
  const name = monthly ? '月尺度汇总图' : '逐日变化图';
  const opts = {
    seriesMode: true,
    bar: isPrecip,
    history,
    rows: [],
    columns: [{ key: variable, label: variable, unit }],
    targetKey: variable,
    label: variable,
    unit,
    freq: monthly ? 'month' : 'day',
    title: `${name} · ${variable}`,
    subtitle: `${dataset ? dataset + ' / ' : ''}${variable} · ${aggText} · ${history.length} 个聚合点${unit ? ' · 单位 ' + unit : ''}`,
    height: monthly ? 300 : 340
  };
  if (!monthly && analysis.kind === 'temperature') {
    opts.hlines = [
      { value: 35, label: '35℃ 高温线', color: '#ff8a8a' },
      { value: 0, label: '0℃ 低温线', color: '#7dd3fc' }
    ];
  }
  if (!monthly && isPrecip && Array.isArray(analysis.events)) {
    opts.bands = analysis.events.slice(0, 5).map(ev => ({ start: ev.start, end: ev.end })).filter(b => b.start && b.end);
  }
  return opts;
}

async function mountTaskChartHost(host, analysisId, taskId, kind, name, fallbackUrl) {
  if (!host) return;
  if (!window.MetChart || typeof window.MetChart.mount !== 'function') {
    host.innerHTML = '<div class="error-box">动态图表组件未加载，请刷新页面后重试。</div>';
    return;
  }
  host.innerHTML = '<div class="dchart-loading"><span></span>正在加载图表数据…</div>';
  try {
    const analysis = await loadTaskAnalysis(analysisId);
    if (!host.isConnected) return;
    if (!state.taskDetail || state.taskDetail.task.id !== taskId) return;
    const spec = taskChartSpec(analysis, kind);
    if (!spec) throw new Error('缺少可绘制的日尺度/月汇总数据');
    const card = host.closest('.task-chart-card, .report-chart-card');
    const sub = card && card.querySelector('[data-chart-sub]');
    if (sub) sub.textContent = spec.subtitle;
    const chart = window.MetChart.mount(host, spec);
    if (chart) {
      if (!state.taskCharts) state.taskCharts = [];
      state.taskCharts.push(chart);
    }
  } catch (err) {
    if (!host.isConnected) return;
    host.innerHTML = `<div class="dchart-empty">动态图表数据不可用（${esc(err.message || '加载失败')}），已回退为静态图。</div>` +
      (fallbackUrl ? `<img class="task-chart-fallback-img" src="${esc(fallbackUrl)}" alt="${esc(name || '图表')}" loading="lazy" data-action="zoom-image" data-src="${esc(fallbackUrl)}" data-caption="${esc(name || '图表')}">` : '');
  }
}

function mountTaskCharts() {
  const root = $('#task-main');
  const d = state.taskDetail;
  if (!root || !d || state.taskTab !== 'charts') return;
  const analysis = analysisArtifactForTask(d);
  if (!analysis) return;
  root.querySelectorAll('[data-task-chart]').forEach(host => {
    mountTaskChartHost(host, analysis.id, d.task.id, host.getAttribute('data-task-chart') || 'daily',
      host.getAttribute('data-chart-name') || '图表', host.getAttribute('data-fallback-src') || '');
  });
}

function mountReportCharts() {
  const d = state.taskDetail;
  const root = $('#report-html');
  if (!d || !root || state.taskTab !== 'report') return;
  const report = (d.reports || [])[0];
  if (!report || !state.taskReport || !state.taskReport.report || state.taskReport.report.id !== report.id) return;
  const analysis = analysisArtifactForTask(d);
  if (!analysis) return;
  const byId = {};
  (d.artifacts || []).forEach(a => { byId[a.id] = a; });
  Array.from(root.querySelectorAll('img')).forEach(img => {
    const m = /\/api\/artifacts\/([^/]+)\/file/.exec(img.getAttribute('src') || '');
    if (!m) return;
    const art = byId[decodeURIComponent(m[1])];
    const kind = art ? taskChartKind(art) : '';
    if (!kind) return;
    const src = `/api/artifacts/${encodeURIComponent(art.id)}/file`;
    const card = document.createElement('div');
    card.className = 'report-chart-card';
    card.innerHTML = `<div class="task-chart-head"><div><b>${esc(art.name || '图表')}</b><span class="task-chart-sub" data-chart-sub></span></div></div><div class="task-chart-host" data-report-chart="${kind}" data-chart-name="${esc(art.name || '图表')}" data-fallback-src="${esc(src)}"></div>`;
    const p = img.parentElement;
    const onlyImage = p && p.tagName === 'P' && Array.from(p.childNodes).every(n => n === img || (n.nodeType === 3 && !String(n.textContent || '').trim()));
    if (onlyImage) p.replaceWith(card); else img.replaceWith(card);
    const host = card.querySelector('[data-report-chart]');
    mountTaskChartHost(host, analysis.id, d.task.id, kind, art.name || '图表', src);
  });
}

function renderChartsTab(d) {
  const images = (d.artifacts || []).filter(a => a.type === 'image' || /\.(png|jpe?g|webp)$/i.test(a.name || ''));
  if (!images.length) return `<div class="empty">${icon('image')}<b>还没有图表</b><span>${d.task.status === 'completed' ? '本次任务未生成图表产物。' : '图表智能体会在分析完成后生成统计图。'}</span></div>`;
  const analysis = analysisArtifactForTask(d);
  const hasDynamic = images.some(a => analysis && taskChartKind(a));
  const cards = images.map(a => {
    const kind = analysis ? taskChartKind(a) : '';
    if (kind) {
      return `<div class="card task-chart-card">
        <div class="task-chart-head"><div><b>${esc(a.name || '图表')}</b><span class="task-chart-sub" data-chart-sub></span></div></div>
        <div class="task-chart-host" data-task-chart="${kind}" data-chart-name="${esc(a.name || '图表')}" data-fallback-src="/api/artifacts/${encodeURIComponent(a.id)}/file"></div>
      </div>`;
    }
    return `<div class="card artifact-img" data-action="zoom-image" data-src="/api/artifacts/${encodeURIComponent(a.id)}/file" data-caption="${esc(a.name || '图表')}">
      <img src="/api/artifacts/${encodeURIComponent(a.id)}/file" alt="${esc(a.name || '图表')}" loading="lazy">
      <div class="cap"><b>${esc(a.name || '图表')}</b><span>点击放大</span></div>
    </div>`;
  }).join('');
  const note = hasDynamic
    ? '页面图表由分析结果的日尺度/月汇总序列动态绘制：悬停查看具体数值，点击图表放大查看；报告页中的对应图表也使用同一套动态图。静态 PNG 原图与 Markdown 报告仍保存在任务产物目录，可在「共享黑板」下载。'
    : '所有图表均由实际分析结果用 matplotlib 生成，原始文件保存在任务产物目录中，可在「共享黑板」下载。';
  return `<div class="${hasDynamic ? 'task-chart-grid' : 'artifact-grid'}">${cards}</div>
    <div class="preview-note">${note}</div>`;
}

function renderBoardTab(d) {
  const agentById = {};
  (d.agents || []).forEach(a => { agentById[a.id] = a; });
  const model = (d.steps || []).map(s => ({ ...s }));
  const arts = d.artifacts || [];
  const artsHtml = arts.length ? arts.map(a => {
    const ag = agentById[a.agent_id];
    const role = AGENT_META[ag && ag.role] ? AGENT_META[ag.role].name : (ag && ag.name) || a.agent_id || '';
    return `<div class="art-row">
      <div class="art-icon">${icon(artifactIcon(a))}</div>
      <div class="grow">
        <div class="art-name">${esc(a.name || '产物')}</div>
        <div class="art-meta">${esc(a.type || 'file')}${role ? ' · ' + esc(role) : ''} · ${esc(shortTime(a.created_at))}${a.meta && a.meta.sha256 ? ' · ' + esc(String(a.meta.sha256).slice(0, 10)) : ''}</div>
      </div>
      <button class="btn sm soft" data-action="artifact-view" data-id="${esc(a.id)}" data-name="${esc(a.name || '产物')}">${icon('file')}查看</button>
      <a class="btn sm ghost" href="/api/artifacts/${encodeURIComponent(a.id)}/file" download="${esc(a.name || 'artifact')}">${icon('download')}</a>
    </div>`;
  }).join('') : `<div class="empty">${icon('file')}<b>黑板还没有产物</b><span>分析完成后，报告、图表、指标 JSON 会出现在这里。</span></div>`;

  const stepsHtml = model.length ? `<div class="step-timeline">${model.map(s => {
    const ag = agentById[s.agent_id];
    const role = AGENT_META[ag && ag.role] ? AGENT_META[ag.role].name : (ag && ag.name) || s.agent_id || '';
    const input = s.input && Object.keys(s.input).length ? JSON.stringify(s.input, null, 2) : '';
    const output = s.output && Object.keys(s.output).length ? JSON.stringify(s.output, null, 2) : '';
    const evidence = Array.isArray(s.evidence) && s.evidence.length ? JSON.stringify(s.evidence, null, 2) : '';
    return `<div class="step-item">
      <div class="s-head"><b>${esc(s.name || '步骤')}</b><span class="badge ${s.status === 'done' ? 'green' : s.status === 'error' ? 'red' : 'blue'}">${esc(s.status || '—')}</span><span class="s-agent">${esc(role)} · ${esc(shortTime(s.started_at || s.finished_at))}</span></div>
      ${(input || output || evidence) ? `<details><summary>查看输入 / 输出 / 证据</summary>${input ? `<pre>输入\n${esc(input)}</pre>` : ''}${output ? `<pre>输出\n${esc(output)}</pre>` : ''}${evidence ? `<pre>证据\n${esc(evidence)}</pre>` : ''}</details>` : ''}
    </div>`;
  }).join('')}</div>` : `<div class="empty">${icon('layers')}<b>暂无步骤记录</b></div>`;

  return `<div class="flex-between" style="margin-bottom:6px"><b style="font-size:12.5px">产物目录</b><span class="xsmall muted">${arts.length} 个产物 · 共享给所有智能体与审校</span></div>
    ${artsHtml}
    <div class="flex-between" style="margin:18px 0 8px"><b style="font-size:12.5px">步骤与证据链</b><span class="xsmall muted">${model.length} 步</span></div>
    ${stepsHtml}`;
}

function renderEventsTab(d) {
  const events = (d.events || []).slice().reverse();
  if (!events.length) return `<div class="empty">${icon('clock')}<b>暂无过程事件</b><span>任务启动后，协调、取数、分析、报告、审校会逐步记录在这里。</span></div>`;
  return events.map(e => `<div class="event-item">
    <span class="e-time">${esc(clockTime(e.ts))}</span>
    <div class="grow"><span class="e-type">${esc(e.type || 'event')}</span><span class="e-msg">${esc(e.message || '')}</span></div>
  </div>`).join('');
}

/* ---------- 表单提交 ---------- */
function dateToSlash(v) {
  const s = String(v || '').trim().slice(0, 10);
  return s ? s.replace(/[-.]/g, '/') : '';
}

function parseUserDate(v) {
  const s = String(v || '').trim();
  if (!s) return { ok: true, iso: '' };
  const m = s.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/);
  if (!m) return { ok: false };
  const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
  const dt = new Date(y, mo - 1, d);
  if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) return { ok: false };
  return { ok: true, iso: `${y}-${String(mo).padStart(2, '0')}-${String(d).padStart(2, '0')}` };
}

async function handleAnalysisForm(form) {
  const qEl = $('#f-question');
  const q = (qEl.value || '').trim();
  if (!q) { toast('请写下要分析的问题', 'err'); qEl.focus(); return; }
  const body = { question: q };
  const ds = $('#f-dataset').value;
  const v = $('#f-var').value;
  const sRes = parseUserDate($('#f-start').value);
  const eRes = parseUserDate($('#f-end').value);
  if (!sRes.ok) { toast('开始日期格式应为 yyyy/mm/dd，例如 2024/06/01', 'err'); $('#f-start').focus(); return; }
  if (!eRes.ok) { toast('结束日期格式应为 yyyy/mm/dd，例如 2024/08/31', 'err'); $('#f-end').focus(); return; }
  if (sRes.iso && eRes.iso && sRes.iso > eRes.iso) { toast('结束日期不能早于开始日期', 'err'); $('#f-end').focus(); return; }
  const s = sRes.iso;
  const e = eRes.iso;
  if (ds) body.dataset_id = ds;
  if (v) body.variable = v;
  if (s) body.start = s;
  if (e) body.end = e;
  const btn = $('#f-submit');
  if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spinner"></span> 正在创建协作任务…`; }
  const tempKey = nextAssistantKey('analysis-run');
  assistantBegin(tempKey, '多智能体协作运行中…');
  try {
    const r = await api('/api/analysis/run', { method: 'POST', body: JSON.stringify(body) });
    if (r && r.task_id) watchAnalysisTask(r.task_id);
    toast('任务已创建，智能体开始协作', 'ok');
    state.analysisPrefill = null;
    state.taskReport = null;
    state.taskReportId = null;
    state.selectedTaskId = r.task_id;
    state.taskDetail = null;
    state.taskTab = 'report';
    navigate('#/analysis?task=' + encodeURIComponent(r.task_id));
  } catch (err) {
    toast('创建失败：' + err.message, 'err');
    if (btn) { btn.disabled = false; btn.innerHTML = `${icon('sparkles')}启动多智能体协作`; }
  } finally {
    assistantEnd(tempKey);
  }
}

function fillVariableOptions(datasetId) {
  const sel = $('#f-var');
  if (!sel) return;
  const ds = state.datasets.find(d => d.id === datasetId);
  sel.innerHTML = variableOptions(ds, '');
  sel.disabled = !ds;
}

/* =========================================================
 * 智能助手
 * ========================================================= */
async function showAssistant() {
  $('#view').innerHTML = `<div class="empty"><span class="spinner"></span><b>正在准备规划台与问答…</b></div>`;
  try {
    const [ov, dsRes, lc] = await Promise.all([api('/api/overview'), api('/api/datasets'), api('/api/local-llm/status').catch(() => null)]);
    state.overview = ov;
    state.datasets = dsRes.items || [];
    applyLocalStatus(lc);
    applyAIStatus(ov.ai);
    renderAssistantView();
  } catch (e) {
    $('#view').innerHTML = errorState('智能助手加载失败', e.message);
  }
}

function renderAssistantView() {
  const mode = aiMode();
  const local = localInfo();
  const chatOk = aiChatAvailable();
  const badgeText = aiModeLabel() + (mode === 'local' && localReady() && local.model ? ' · ' + local.model : (mode === 'api' && aiConfigured() && state.ai.model ? ' · ' + state.ai.model : ''));
  let warn = '';
  if (mode === 'none') {
    warn = '当前设置为不调用 LLM：右侧对话将使用基础功能回答；左侧「分析规划」与本地多智能体/预测等基础功能仍可用。';
  } else if (mode === 'local' && !localReady()) {
    warn = '本机本地 LLM 当前不可用（未加载或未启动）。本地 LLM 自动探测本机硬件，无需填写 URL、模型名称或 API Key；请启动本机模型，或在底部机器人 → 设置中切换为 API LLM / 不调用 LLM。左侧「分析规划」不依赖模型。';
  } else if (mode === 'api' && !aiConfigured() && !localReady()) {
    warn = 'API LLM 未配置，且本地 LLM 不可用。请在底部机器人 → 设置中配置 API LLM、启动本地 LLM，或切换为「不调用 LLM」（仅基础功能）。左侧「分析规划」不依赖模型。';
  } else if (mode === 'api' && !aiConfigured() && localReady()) {
    warn = 'API LLM 尚未配置；当前会回退本地 LLM 对话。可在底部机器人 → 设置中补全 API 配置，或切换为本地 LLM。';
  }
  const chatBadge = mode === 'none' ? '不调用 LLM'
    : mode === 'local' ? (localReady() ? ('本地 · ' + (local.model || '已加载')) : '本地不可用')
    : (aiConfigured() ? ((state.ai && state.ai.model) || '已连接') : (localReady() ? 'API 未配置 · 回退本地' : 'API 未配置'));
  const quick = [
    '当前有哪些数据？',
    '数据质量如何？',
    '可以分析哪些天气过程？',
    '怎样发起强降水分析？'
  ].map(q => `<span class="sample-chip" data-action="chat-quick" data-text="${esc(q)}">${esc(q)}</span>`).join('');
  $('#view').innerHTML = `
    <div class="page-head">
      <div>
        <div class="eyebrow">ASSISTANT · PLANNER</div>
        <h1>智能助手</h1>
        <p>左侧是「分析规划」：助手读取真实数据目录，给出会选哪套数据、哪个字段、哪段时段以及选择理由，由你确认后才执行。右侧是可选的 AI 对话，可在设置里选择本地 LLM、API LLM 或不调用 LLM。</p>
      </div>
      <div class="page-actions"><span class="badge ${chatOk ? 'green' : 'amber'}"><span class="dot"></span>${esc(badgeText)}</span></div>
    </div>
    <div class="assistant-layout" style="margin-top:18px">
      <div class="card card-pad">
        <div class="flex-between"><span class="eyebrow">PLAN · NOT EXECUTED</span><span class="badge blue">只规划，不执行</span></div>
        <h2 style="margin:8px 0 5px;font-size:17px;font-weight:680">分析规划</h2>
        <p class="small muted" style="margin:0 0 12px;line-height:1.65">输入一个天气问题，助手按关键词识别变量、匹配字段覆盖、参考质量评分与默认时段，返回可确认的规划。不做未来预报；若识别到预报诉求会明确提示。</p>
        <form id="plan-form" autocomplete="off">
          <div class="field">
            <textarea id="plan-question" placeholder="例如：分析 2024 年 6—8 月武汉强降水过程">${esc(state.plan ? state.plan.question : '')}</textarea>
            <div class="sample-chips">
              ${['分析 2024 年 6—8 月武汉强降水过程', '分析 2024 年 6—8 月武汉高温过程', '预测明天武汉会下雨吗'].map(q => `<span class="sample-chip" data-action="sample-question" data-target="plan-question" data-text="${esc(q)}">${esc(q)}</span>`).join('')}
            </div>
          </div>
          <button class="btn primary" type="submit" id="plan-btn">${icon('sparkles')}生成规划</button>
        </form>
        <div id="plan-result">${state.plan ? renderPlanCard(state.plan) : `<div class="plan-result"><div class="plan-card"><div class="small muted" style="line-height:1.7">还没有规划。生成后会显示：选中的数据与字段、时段、质量提示、选择理由和执行按钮；系统不会在你点击确认前启动任务。</div></div></div>`}</div>
      </div>
      <div class="card chat-card">
        <div class="chat-head">
          <h3>${icon('sparkles')}对话问答 <span class="xsmall muted" style="font-weight:400">只读上下文 · 不执行命令</span></h3>
          <span class="badge ${chatOk ? 'green' : 'gray'}">${esc(chatBadge)}</span>
        </div>
        <div class="chat-messages" id="chat-messages">${renderChatMessages()}</div>
        <div class="chat-quick">${quick}</div>
        <div class="chat-input">
          ${warn ? `<div class="warn-box" style="margin-bottom:10px">${esc(warn)}</div>` : ''}
          <form id="chat-form" autocomplete="off">
            <textarea id="chat-text" rows="2" placeholder="${chatOk ? '问数据、问质量、问能做什么…（Enter 发送，Shift+Enter 换行）' : (mode === 'none' ? '当前设置为不调用 LLM…' : '当前模型不可用…')}" ${chatOk ? '' : 'disabled'}></textarea>
            <div class="row">
              <span class="xsmall muted">回答基于当前数据目录与系统状态，不编造数值</span>
              <button class="btn primary sm" type="submit" id="chat-send" ${chatOk ? '' : 'disabled'}>${icon('send')}发送</button>
            </div>
          </form>
        </div>
      </div>
    </div>`;
  const box = $('#chat-messages');
  if (box) box.scrollTop = box.scrollHeight;
}

function renderChatMessages() {
  const mode = aiMode();
  const welcome = mode === 'none'
    ? '我是气象数智协作系统的智能助手。当前设置为不调用 LLM：右侧对话使用基础功能回答；左侧「分析规划」与本地多智能体工作流仍可用。'
    : (mode === 'local' && !localReady())
      ? '我是气象数智协作系统的智能助手。本机本地 LLM 当前不可用，右侧对话暂不可用；左侧「分析规划」仍会基于真实数据目录给出选择方案。可在底部机器人 → 设置中启动本机模型或切换模型来源。'
      : '我是气象数智协作系统的智能助手。我可以基于当前数据目录回答数据、质量与能力相关问题，并给出可填到分析页的问题与参数；不会编造数值，也不会执行命令。';
  let html = `<div class="msg"><div class="who">智</div><div class="bubble">${esc(welcome)}</div></div>`;
  state.chat.forEach(m => {
    html += `<div class="msg ${m.role === 'user' ? 'user' : ''}"><div class="who">${m.role === 'user' ? '我' : '智'}</div><div class="bubble">${esc(m.content)}</div></div>`;
  });
  if (state.chatBusy) html += `<div class="msg"><div class="who">智</div><div class="bubble cursor-blink">正在思考</div></div>`;
  return html;
}
function renderChatArea() {
  const box = $('#chat-messages');
  if (!box) return;
  box.innerHTML = renderChatMessages();
  box.scrollTop = box.scrollHeight;
}

function renderPlanCard(p) {
  const ds = p.dataset || {};
  const q = p.quality_score;
  const qv = q === null || q === undefined ? 0 : Math.max(0, Math.min(100, Number(q)));
  const reasons = (p.reasons || []).map(r => `<li>${esc(r)}</li>`).join('');
  const warnings = (p.warnings || []).map(w => `<div class="warn-box" style="margin-top:8px">${esc(w)}</div>`).join('');
  const alts = (p.alternatives || []).slice(0, 3).map(a => `<span class="chip" title="${esc(a.id)}">${esc(a.name || a.id)}</span>`).join('');
  const forecast = !!p.forecast_requested;
  return `<div class="plan-result">
    <div class="plan-card">
      <div class="flex-between" style="gap:10px;flex-wrap:wrap">
        <div class="flex" style="gap:6px;flex-wrap:wrap"><span class="badge blue">规划结果</span>${forecast ? `<span class="badge amber">检测到未来预报诉求</span>` : `<span class="badge green">历史诊断</span>`}</div>
        <span class="xsmall muted">${esc(shortTime(new Date().toISOString()))}</span>
      </div>
      <div class="flex" style="margin-top:11px;gap:12px;align-items:flex-start">
        <div class="grow">
          <div style="font-weight:650;font-size:13px;color:#e2f0fc">${esc(ds.name || p.dataset_id || '—')}</div>
          <div class="xsmall muted" style="margin-top:3px">${esc((ds.format || '').toUpperCase())} · ${esc(ds.time_start || '—')} ~ ${esc(ds.time_end || '—')} · 质量分 ${q === null || q === undefined ? '未巡检' : Number(q).toFixed(1)} · 开放问题 ${esc(p.open_issues ?? 0)}</div>
          <div class="flex flex-wrap" style="margin-top:8px;gap:5px"><span class="chip">字段 ${esc(p.variable || '—')}</span><span class="chip">时段 ${esc(shortDate(p.start))} ~ ${esc(shortDate(p.end))}</span>${ds.license ? `<span class="chip">许可 ${esc(ds.license)}</span>` : ''}</div>
        </div>
        <div class="ring" style="--v:${qv}"><i></i><span>${q === null || q === undefined ? '—' : Number(q).toFixed(0)}</span></div>
      </div>
      <ul class="plan-reasons">${reasons}</ul>
      ${warnings}
      ${alts ? `<div class="xsmall muted" style="margin-top:10px">备选数据集：</div><div class="flex flex-wrap" style="gap:5px;margin-top:4px">${alts}</div>` : ''}
      <div class="flex flex-wrap" style="margin-top:13px;gap:7px">
        <button class="btn sm primary" data-action="start-plan">${icon('play')}${forecast ? '按此规划执行历史诊断' : '按此规划启动分析'}</button>
        <button class="btn sm ghost" data-action="edit-plan">${icon('workflow')}在分析页修改</button>
        <button class="btn sm ghost" data-open-dataset="${esc(p.dataset_id || '')}">${icon('database')}查看数据</button>
      </div>
    </div>
  </div>`;
}

async function handlePlanForm(form) {
  if (state.planBusy) return;
  const ta = $('#plan-question');
  const q = (ta.value || '').trim();
  if (!q) { toast('请输入一个分析问题', 'err'); ta.focus(); return; }
  state.planBusy = true;
  const btn = $('#plan-btn');
  if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spinner"></span> 正在读取数据目录…`; }
  const tempKey = nextAssistantKey('analysis-plan');
  assistantBegin(tempKey, '正在生成分析规划…');
  try {
    const p = await api('/api/analysis/plan', { method: 'POST', body: JSON.stringify({ question: q }) });
    state.plan = p;
    const box = $('#plan-result');
    if (box) box.innerHTML = renderPlanCard(p);
  } catch (e) {
    toast('规划失败：' + e.message, 'err');
  } finally {
    assistantEnd(tempKey);
    state.planBusy = false;
    if (btn) { btn.disabled = false; btn.innerHTML = `${icon('sparkles')}生成规划`; }
  }
}

async function handleStartPlan(btn) {
  if (!state.plan || !btn) return;
  const p = state.plan;
  btn.disabled = true;
  const old = btn.innerHTML;
  btn.innerHTML = `<span class="spinner"></span> 正在创建任务…`;
  const tempKey = nextAssistantKey('analysis-plan-run');
  assistantBegin(tempKey, '多智能体协作运行中…');
  try {
    const body = { question: p.question, dataset_id: p.dataset_id, variable: p.variable, start: p.start, end: p.end };
    const r = await api('/api/analysis/run', { method: 'POST', body: JSON.stringify(body) });
    if (r && r.task_id) watchAnalysisTask(r.task_id);
    toast('已按规划创建分析任务', 'ok');
    state.selectedTaskId = r.task_id;
    state.taskDetail = null;
    state.taskReport = null;
    state.taskTab = 'report';
    navigate('#/analysis?task=' + encodeURIComponent(r.task_id));
  } catch (e) {
    toast('创建失败：' + e.message, 'err');
    btn.disabled = false;
    btn.innerHTML = old;
  } finally {
    assistantEnd(tempKey);
  }
}

function handleEditPlan() {
  if (!state.plan) return;
  const p = state.plan;
  const qs = new URLSearchParams();
  if (p.dataset_id) qs.set('dataset', p.dataset_id);
  if (p.variable) qs.set('variable', p.variable);
  if (p.question) qs.set('question', p.question);
  if (p.start) qs.set('start', String(p.start).slice(0, 10));
  if (p.end) qs.set('end', String(p.end).slice(0, 10));
  navigate('#/analysis?' + qs.toString());
}

async function sendChat(text) {
  if (state.chatBusy) return;
  const mode = aiMode();
  if (!aiChatAvailable()) {
    toast(mode === 'none' ? '当前设置为不调用 LLM，仅基础功能可用' : '模型当前不可用，请到设置中检查模型来源或启动本地 LLM', 'err');
    return;
  }
  const q = (text || '').trim();
  if (!q) return;
  const history = state.chat.slice(-8).map(m => ({ role: m.role, content: m.content }));
  state.chat.push({ role: 'user', content: q });
  state.chatBusy = true;
  renderChatArea();
  const sendBtn = $('#chat-send');
  if (sendBtn) sendBtn.disabled = true;
  const tempKey = nextAssistantKey('analysis-chat');
  assistantBegin(tempKey, '正在思考…');
  try {
    const r = await api('/api/ai/chat', { method: 'POST', body: JSON.stringify({ message: q, history, mode: mode === 'local' ? 'local' : 'auto' }) });
    let content = r.reply || '（模型未返回内容）';
    if (r.fallback === 'local_offline') content += '\n\n（云端网络不可达，已回退本地 LLM）';
    state.chat.push({ role: 'assistant', content });
  } catch (e) {
    state.chat.push({ role: 'assistant', content: '调用失败：' + e.message });
    toast('AI 调用失败', 'err');
  } finally {
    assistantEnd(tempKey);
  }
  state.chatBusy = false;
  const ta = $('#chat-text');
  if (ta) ta.value = '';
  renderChatArea();
  const sb = $('#chat-send');
  if (sb && aiChatAvailable()) sb.disabled = false;
}

async function handleChatForm(form) {
  if (!aiChatAvailable()) return;
  const ta = $('#chat-text');
  const q = (ta.value || '').trim();
  if (!q) return;
  ta.value = '';
  await sendChat(q);
}

/* =========================================================
 * 弹窗 / 抽屉 / 上传
 * ========================================================= */
function closeDrawer() {
  destroyDatasetSeriesChart();
  $('#drawer-root').innerHTML = '';
  state.datasetDetail = null;
  state.datasetPreview = null;
  state.datasetSeries = null;
  state.datasetSeriesLoading = false;
  state.datasetSeriesVariable = '';
  state.datasetSeriesCache = {};
  state.datasetSeriesSeq += 1;
}

function requestDeleteDataset(info = {}) {
  const id = info.id || '';
  if (!id) return;
  const name = info.name || id;
  const isUpload = info.source === 'upload';
  const consequence = isUpload
    ? '将删除目录条目、质量问题与该数据集上传到系统的<strong>原始件</strong>和<strong>标准分析件</strong>，删除后不能通过扫描恢复，请先确认不需要备份。'
    : '将删除目录条目、质量问题与标准化分析件；<strong>内置公开样例的原始分发文件保留</strong>在 data/public，今后可主动重新扫描接入。';
  openModal(`
    <div class="modal-head"><h3>${icon('trash')} 删除数据集</h3><button class="icon-btn" data-action="close-modal" aria-label="关闭">${icon('x')}</button></div>
    <div class="modal-body">
      <div style="font-size:13px;line-height:1.8">确定从数据目录删除「<b>${esc(name)}</b>」？</div>
      <div class="info-box" style="margin-top:10px;line-height:1.75">${consequence}<br>该数据集的历史报告、预测、任务记录与知识库归档会继续保留。</div>
      <div id="delete-dataset-error" class="form-hint" style="display:none;margin-top:10px;color:#ffb3bb"></div>
    </div>
    <div class="modal-foot">
      <button type="button" class="btn" data-action="close-modal">取消</button>
      <button type="button" class="btn danger" id="delete-dataset-confirm" data-action="confirm-delete-dataset" data-id="${esc(id)}">${icon('trash')}确认删除</button>
    </div>`);
}
window.MetDeleteDataset = requestDeleteDataset;

async function confirmDeleteDataset(btn) {
  const id = btn && btn.dataset ? btn.dataset.id : '';
  if (!id || btn.disabled) return;
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> 正在删除…';
  try {
    const res = await api('/api/datasets/' + encodeURIComponent(id), { method: 'DELETE' });
    closeModal();
    if (state.datasetDetail && state.datasetDetail.id === id) closeDrawer();
    toast(`已删除数据集「${res.name || id}」`, 'ok');
    if (state.route.view === 'datasets') {
      if (state.route.params && state.route.params.has('open')) {
        state.route.params.delete('open');
        history.replaceState(null, '', '#/datasets');
      }
      await showDatasets();
    } else if (state.route.view === 'local' && window.MetV06) {
      await window.MetV06.show();
    } else if (state.route.view === 'overview') {
      await showOverview();
    }
  } catch (e) {
    btn.disabled = false;
    btn.innerHTML = old;
    const box = $('#delete-dataset-error');
    if (box) {
      box.textContent = '删除失败：' + e.message;
      box.style.display = '';
    }
    toast('删除失败：' + e.message, 'err');
  }
}

function openModal(inner, opts = {}) {
  $('#modal-root').innerHTML = `<div class="overlay" data-modal-overlay><div class="center-modal ${opts.wide ? 'wide' : ''}">${inner}</div></div>`;
}
function closeModal() { $('#modal-root').innerHTML = ''; }

function openExitConfirm() {
  openModal(`
    <div class="modal-head"><h3>${icon('power')} 退出系统</h3><button class="icon-btn" data-action="close-modal" aria-label="关闭">${icon('x')}</button></div>
    <div class="modal-body">
      <div style="font-size:13px;line-height:1.8">退出后将<b>停止本机服务</b>并进入启动页；正在运行的分析、预测和对话任务会被中断。</div>
      <div class="form-hint" style="margin-top:10px">在启动页点击「启动服务」即可重新进入主页。</div>
    </div>
    <div class="modal-foot">
      <button type="button" class="btn" data-action="close-modal">取消</button>
      <button type="button" class="btn danger" id="exit-system-confirm" data-action="exit-confirm">${icon('power')}确认退出</button>
    </div>`);
}

function confirmExitSystem() {
  const btn = $('#exit-system-confirm');
  if (btn) { btn.disabled = true; btn.textContent = '正在返回启动页…'; }
  // 立即进入启动页的「正在停止服务」状态。停服请求由启动页异步发出，
  // 页面不必滞留在主页等接口返回，也不会在端口交接期间保持主页可见。
  window.location.replace('/static/launcher.html?leaving=1&t=' + Date.now());
}

function openUploadModal() {
  openModal(`
    <div class="modal-head"><h3>${icon('upload')} 上传并接入数据</h3><button class="icon-btn" data-action="close-modal" aria-label="关闭">${icon('x')}</button></div>
    <form id="upload-form" autocomplete="off">
      <div class="modal-body">
        <div class="dropzone" id="up-drop">
          ${icon('upload')}
          <div><b>拖入多个文件或整个文件夹</b>，或选择导入方式</div>
          <div class="xsmall" style="margin-top:4px">支持 CSV / JSON / XLSX / Parquet / NetCDF / GRIB / HDF5；单文件 ≤ 500 MB，单次最多 300 个。只预览，确认后才上传。</div>
          <div style="display:flex;gap:8px;justify-content:center;margin-top:10px">
            <button type="button" class="btn" id="up-pick-files">选择多个文件</button>
            <button type="button" class="btn" id="up-pick-folder">选择文件夹</button>
          </div>
          <div id="up-file-name" class="small" style="margin-top:8px;color:var(--accent-2)"></div>
        </div>
        <input type="file" id="up-file" hidden multiple accept=".csv,.json,.xlsx,.parquet,.nc,.nc4,.grib,.grib2,.h5,.hdf5">
        <input type="file" id="up-folder" hidden webkitdirectory multiple>
        <div id="up-preview" style="display:none;margin-top:10px;padding:10px;border:1px solid var(--border);border-radius:10px;max-height:150px;overflow:auto"></div>
        <div class="field-row" style="margin-top:14px">
          <div class="field"><label for="up-name">名称（可选，空着默认文件名）</label><input id="up-name" placeholder="留空使用文件名" autocomplete="off"></div>
          <div class="field"><label for="up-license">许可证</label><input id="up-license" placeholder="例如 CC BY 4.0 / unknown" value="unknown"></div>
        </div>
        <div class="field" style="max-width:420px"><label for="up-sens">标签</label><select id="up-sens"><option value="public">公开 · 可被其他智能体使用</option><option value="private" selected>私有（默认，仅本地模型可用）</option></select></div>
        <div class="field-row" style="grid-template-columns:240px minmax(0,1fr)">
          <div class="field"><label for="up-url-vis">URL 可见性</label><select id="up-url-vis">
            <option value="private" selected>私有（默认，仅本机可见）</option><option value="public">公开（可随公开信息展示）</option>
          </select></div>
          <div class="field"><label for="up-source">URL（可选）</label><input id="up-source" placeholder="https://... 数据来源页面"></div>
        </div>
        <div class="field"><label for="up-desc">备注（可选）</label><textarea id="up-desc" placeholder="数据内容、时间范围、用途等" style="min-height:64px"></textarea></div>
        <div class="form-hint">确认后，文件会复制到系统管理的 runtime/uploads（保持所选文件夹的相对结构），再自动识别、标准化入库。所有索引统一保存为 @project/ 相对引用，不记录盘符绝对路径，整包迁移后仍可定位。用户上传的数据默认私有，私有数据的预测、问答与摘要只走本地模型。</div>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn" data-action="close-modal">取消</button>
        <button type="submit" class="btn primary" id="up-submit">${icon('upload')}上传并接入</button>
      </div>
    </form>`);
  uploadSelection = [];
  const drop = $('#up-drop');
  const filesInput = $('#up-file');
  const folderInput = $('#up-folder');
  if (!drop || !filesInput || !folderInput) return;
  drop.addEventListener('click', e => { if (e.target === drop) filesInput.click(); });
  $('#up-pick-files').addEventListener('click', e => { e.stopPropagation(); filesInput.click(); });
  $('#up-pick-folder').addEventListener('click', e => { e.stopPropagation(); folderInput.click(); });
  filesInput.addEventListener('change', () => {
    uploadSelection = Array.from(filesInput.files || []).map(f => ({ file: f, rel: f.name }));
    renderUploadPreview();
  });
  folderInput.addEventListener('change', () => {
    uploadSelection = Array.from(folderInput.files || []).map(f => ({ file: f, rel: f.webkitRelativePath || f.name }));
    renderUploadPreview();
  });
  drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', async e => {
    e.preventDefault(); drop.classList.remove('over');
    const picked = [];
    const walk = async (entry, prefix) => {
      if (entry.isFile) {
        await new Promise(resolve => entry.file(f => { picked.push({ file: f, rel: prefix + f.name }); resolve(); }, resolve));
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        for (;;) {
          const batch = await new Promise(resolve => reader.readEntries(resolve, () => resolve([])));
          if (!batch.length) break;
          for (const child of batch) await walk(child, prefix + entry.name + '/');
        }
      }
    };
    const items = Array.from((e.dataTransfer && e.dataTransfer.items) || []);
    const entries = items.map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
    if (entries.length) { for (const en of entries) await walk(en, ''); }
    else uploadSelection = Array.from((e.dataTransfer && e.dataTransfer.files) || []).map(f => ({ file: f, rel: f.name }));
    renderUploadPreview();
  });
}
let uploadSelection = [];
const UPLOAD_EXTS = ['.csv', '.json', '.xlsx', '.parquet', '.nc', '.nc4', '.grib', '.grib2', '.h5', '.hdf5'];
function renderUploadPreview() {
  const el = $('#up-preview'), label = $('#up-file-name'), input = $('#up-name');
  if (!el || !label) return;
  const all = uploadSelection || [];
  const ok = all.filter(x => UPLOAD_EXTS.some(ext => x.rel.toLowerCase().endsWith(ext)));
  const skip = all.length - ok.length;
  label.textContent = all.length ? `已选择 ${all.length} 项：可导入 ${ok.length} 个${skip ? `，将忽略 ${skip} 个非数据文件` : ''}` : '';
  el.style.display = all.length ? 'block' : 'none';
  el.innerHTML = all.slice(0, 20).map(x => `<div class="xsmall" style="padding:2px 0">${esc(x.rel)} <span style="color:var(--muted)">· ${fmtBytes(x.file.size)}</span></div>`).join('') + (all.length > 20 ? `<div class="xsmall" style="color:var(--muted)">…另有 ${all.length - 20} 项</div>` : '');
  if (input) {
    if (all.length === 1 && (!input.value.trim() || input.dataset.autofill === '1')) {
      input.value = all[0].file.name; input.dataset.autofill = '1';
    } else if (!all.length && input.dataset.autofill === '1') { input.value = ''; input.dataset.autofill = '0'; }
    input.disabled = all.length > 1;
    input.placeholder = all.length > 1 ? '多文件导入时以各文件名命名' : '留空使用文件名';
  }
  updateUploadNameLabel();
}
function updateUploadLabel() { renderUploadPreview(); }
function updateUploadNameLabel() {
  const file = $('#up-file');
  const input = $('#up-name');
  const label = document.querySelector('label[for="up-name"]');
  if (!input || !label) return;
  const f = file && file.files && file.files[0];
  const auto = input.dataset.autofill === '1' && f && input.value.trim() === f.name;
  label.textContent = auto ? '名称' : '名称（可选，空着默认文件名）';
}

async function handleUpload(form) {
  const picked = (uploadSelection || []).filter(x => UPLOAD_EXTS.some(ext => x.rel.toLowerCase().endsWith(ext)));
  if (!picked.length) { toast('请先选择至少一个支持的数据文件或文件夹', 'err'); return; }
  if (picked.length > 300) { toast('单次最多导入 300 个文件，请分批选择', 'err'); return; }
  const fd = new FormData();
  const batch = picked.length > 1;
  if (batch) picked.forEach(x => { fd.append('files', x.file, x.file.name); fd.append('relative_paths', x.rel); });
  else fd.append('file', picked[0].file);
  const name = ($('#up-name').value || '').trim();
  if (name) fd.append('name', name);
  fd.append('description', ($('#up-desc').value || '').trim());
  fd.append('source_url', ($('#up-source').value || '').trim());
  fd.append('license', ($('#up-license').value || 'unknown').trim() || 'unknown');
  fd.append('sensitivity', $('#up-sens').value || 'private');
  fd.append('url_visibility', $('#up-url-vis') ? ($('#up-url-vis').value || 'private') : 'private');
  const btn = $('#up-submit');
  if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spinner"></span> 正在上传与接入…`; }
  try {
    const r = await api(batch ? '/api/datasets/upload-batch' : '/api/datasets/upload', { method: 'POST', body: fd });
    closeModal();
    if (batch) toast(`导入完成：成功 ${r.imported}/${r.total} 个${r.errors && r.errors.length ? `，跳过 ${r.errors.length} 个` : ''}；路径均为项目相对引用`, r.errors && r.errors.length ? 'warn' : 'ok');
    else toast(r.reused ? '该文件已存在，已复用已有数据集' : `上传成功：${r.dataset && r.dataset.name ? r.dataset.name : '数据集已接入'}`, 'ok');
    if (state.route.view === 'datasets') await showDatasets();
    else if (state.route.view === 'overview') await showOverview();
  } catch (e) {
    toast('上传失败：' + e.message, 'err');
    if (btn) { btn.disabled = false; btn.innerHTML = `${icon('upload')}上传并接入`; }
  }
}

async function openArtifactViewer(id, name) {
  openModal(`<div class="modal-head"><h3>${esc(name || '产物')}</h3><button class="icon-btn" data-action="close-modal">${icon('x')}</button></div>
    <div class="modal-body"><div class="empty"><span class="spinner"></span><b>正在读取产物…</b></div></div>
    <div class="modal-foot"><a class="btn ghost" href="/api/artifacts/${encodeURIComponent(id)}/file" download>${icon('download')}下载原文件</a><button class="btn" data-action="close-modal">关闭</button></div>`, { wide: true });
  try {
    const res = await fetch(`/api/artifacts/${encodeURIComponent(id)}/file`);
    if (!res.ok) throw new Error('读取失败（' + res.status + '）');
    const text = await res.text();
    let out = text;
    try { out = JSON.stringify(JSON.parse(text), null, 2); } catch (e) { /* 非 JSON 原样显示 */ }
    const body = $('.modal-body');
    if (body) body.innerHTML = `<pre style="margin:0;white-space:pre-wrap;word-break:break-word;font-size:11.5px;line-height:1.65;color:#c6d9ea;max-height:62vh;overflow:auto">${esc(out)}</pre>`;
  } catch (e) {
    const body = $('.modal-body');
    if (body) body.innerHTML = `<div class="error-box">${esc(e.message)}</div>`;
  }
}

function openLightbox(src, caption) {
  openModal(`<div class="modal-head"><h3>${esc(caption || '图表')}</h3><button class="icon-btn" data-action="close-modal">${icon('x')}</button></div>
    <div class="modal-body" style="background:#fff;padding:10px;text-align:center"><img src="${esc(src)}" alt="${esc(caption || '')}" style="max-width:100%;max-height:72vh;display:block;margin:auto;border-radius:8px"></div>`, { wide: true });
}

/* ---------- 质量 / 任务操作 ---------- */
async function runGovernance(datasetId, btn) {
  if (btn) btn.disabled = true;
  try {
    const body = datasetId ? { dataset_id: datasetId } : {};
    const r = await api('/api/governance/run', { method: 'POST', body: JSON.stringify(body) });
    const n = r && (r.issues_created ?? r.issues ?? r.issues_found);
    toast('质量巡检完成' + (n !== undefined ? `：发现 ${n} 个问题` : ''), 'ok');
    if (datasetId && state.datasetDetail && state.datasetDetail.id === datasetId) {
      const res = await api(`/api/datasets/${encodeURIComponent(datasetId)}`);
      state.datasetDetail = res.dataset;
      renderDrawer();
    } else if (state.route.view === 'overview') await showOverview();
    else if (state.route.view === 'datasets') await showDatasets();
  } catch (e) {
    toast('巡检失败：' + e.message, 'err');
    if (btn) btn.disabled = false;
  }
}

async function setIssueStatus(issueId, status) {
  try {
    await api(`/api/issues/${encodeURIComponent(issueId)}/status`, { method: 'POST', body: JSON.stringify({ status }) });
    toast('问题状态已更新', 'ok');
    if (state.datasetDetail) {
      const res = await api(`/api/datasets/${encodeURIComponent(state.datasetDetail.id)}`);
      state.datasetDetail = res.dataset;
      renderDrawer();
    }
  } catch (e) {
    toast('更新失败：' + e.message, 'err');
  }
}

/* =========================================================
 * 全局事件
 * ========================================================= */
async function handleAction(action, el) {
  switch (action) {
    case 'run-gov': await runGovernance(null, el); break;
    case 'reconcile-assets': {
      if (el) el.disabled = true;
      try {
        const report = await api('/api/assets/reconcile', { method: 'POST' });
        toast(`资产对账完成：检查 ${report.checked} 项，缺失 ${report.active} 项，找回 ${report.recovered.length} 项`, report.active ? 'warn' : 'ok');
        await showOverview();
      } catch (e) { toast('资产对账失败：' + e.message, 'err'); if (el) el.disabled = false; }
      break;
    }
    case 'scan': {
      if (el) el.disabled = true;
      try {
        const r = await api('/api/datasets/scan', { method: 'POST', body: JSON.stringify({ force: false }) });
        const items = r.items || [];
        const errs = items.filter(x => x.error).length;
        toast(`扫描完成：${items.length - errs} 个数据集${errs ? '，' + errs + ' 个失败' : ''}`, 'ok');
        if (state.route.view === 'datasets') await showDatasets();
        else if (state.route.view === 'overview') await showOverview();
      } catch (e) { toast('扫描失败：' + e.message, 'err'); if (el) el.disabled = false; }
      break;
    }
    case 'open-upload': openUploadModal(); break;
    case 'close-modal': closeModal(); break;
    case 'exit-system': openExitConfirm(); break;
    case 'exit-confirm': await confirmExitSystem(); break;
    case 'close-drawer': closeDrawer(); break;
    case 'delete-dataset': requestDeleteDataset({ id: el.dataset.id, name: el.dataset.name, source: el.dataset.source }); break;
    case 'confirm-delete-dataset': await confirmDeleteDataset(el); break;
    case 'governance-dataset': await runGovernance(el.dataset.id, el); break;
    case 'analyze-dataset': {
      const id = el.dataset.id;
      closeDrawer();
      navigate('#/analysis?dataset=' + encodeURIComponent(id));
      break;
    }
    case 'refresh-series': {
      if (state.datasetDetail) {
        delete state.datasetSeriesCache[state.datasetSeriesVariable];
        await loadDatasetSeries(state.datasetDetail, state.datasetSeriesVariable, true);
      }
      break;
    }
    case 'issue-status': await setIssueStatus(el.dataset.id, el.dataset.status); break;
    case 'sample-question': {
      const target = el.dataset.target === 'plan-question' ? $('#plan-question') : $('#f-question');
      if (target) { target.value = el.dataset.text || ''; target.focus(); }
      break;
    }
    case 'refresh-tasks': {
      try {
        const res = await api('/api/tasks?limit=40');
        state.tasks = res.items || [];
        updateTaskList();
        toast('任务列表已刷新');
      } catch (e) { toast('刷新失败：' + e.message, 'err'); }
      break;
    }
    case 'refresh-task': {
      if (state.selectedTaskId) {
        await loadTaskDetail(state.selectedTaskId, { silent: false });
        renderTaskMain();
        updateTaskList();
      }
      break;
    }
    case 'artifact-view': await openArtifactViewer(el.dataset.id, el.dataset.name); break;
    case 'zoom-image': openLightbox(el.dataset.src, el.dataset.caption); break;
    case 'start-plan': await handleStartPlan(el); break;
    case 'edit-plan': handleEditPlan(); break;
    case 'chat-quick': {
      await sendChat(el.dataset.text || '');
      break;
    }
    case 'reload': await handleRoute(); break;
    default: break;
  }
}

document.addEventListener('click', async (e) => {
  const target = e.target;
  if (target && target.closest && window.MetAssistant && typeof window.MetAssistant.clearPageDone === 'function') {
    if (target.closest('.task-card, [data-open-task], #chat-messages')) window.MetAssistant.clearPageDone();
  }
  // 点击遮罩关闭抽屉 / 弹窗（仅当直接点中遮罩时）
  if (target && target.hasAttribute) {
    if (target.hasAttribute('data-drawer-overlay')) { closeDrawer(); return; }
    if (target.hasAttribute('data-modal-overlay')) { closeModal(); return; }
  }
  const actionEl = target.closest ? target.closest('[data-action]') : null;
  if (actionEl) {
    const act = actionEl.dataset.action;
    if (['close-modal'].includes(act)) e.preventDefault();
    await handleAction(act, actionEl);
    return;
  }
  const dsTab = target.closest ? target.closest('[data-ds-tab]') : null;
  if (dsTab) {
    state.datasetTab = dsTab.dataset.dsTab;
    renderDrawer();
    const drawerBody = $('#drawer-root .drawer-body');
    if (drawerBody) drawerBody.scrollTop = 0;
    return;
  }
  const taskTab = target.closest ? target.closest('[data-task-tab]') : null;
  if (taskTab) { state.taskTab = taskTab.dataset.taskTab; renderTaskMain(); return; }
  const openDs = target.closest ? target.closest('[data-open-dataset]') : null;
  if (openDs) {
    e.preventDefault();
    const id = openDs.dataset.openDataset;
    if (id) openDataset(id);
    return;
  }
  const openTask = target.closest ? target.closest('[data-open-task]') : null;
  if (openTask) {
    e.preventDefault();
    if (state.route.view === 'analysis') {
      state.selectedTaskId = openTask.dataset.openTask;
      state.taskDetail = null;
      state.taskReport = null;
      state.taskTab = 'report';
      navigate('#/analysis?task=' + encodeURIComponent(openTask.dataset.openTask));
    } else {
      navigate('#/analysis?task=' + encodeURIComponent(openTask.dataset.openTask));
    }
    return;
  }
  // 点击空白处关闭移动端侧栏
  if (state.route.view && $('#sidebar').classList.contains('open') && target.closest && !target.closest('#sidebar') && !target.closest('#mobile-menu')) {
    $('#sidebar').classList.remove('open');
  }
});

document.addEventListener('submit', async (e) => {
  const form = e.target;
  if (!form || !form.id) return;
  if (form.id === 'analysis-form') { e.preventDefault(); await handleAnalysisForm(form); }
  else if (form.id === 'upload-form') { e.preventDefault(); await handleUpload(form); }
  else if (form.id === 'plan-form') { e.preventDefault(); await handlePlanForm(form); }
  else if (form.id === 'chat-form') { e.preventDefault(); await handleChatForm(form); }
});

document.addEventListener('change', (e) => {
  const t = e.target;
  if (!t) return;
  if (t.id === 'f-dataset') fillVariableOptions(t.value);
  else if (t.id === 'ds-series-variable' && state.datasetDetail) loadDatasetSeries(state.datasetDetail, t.value);
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    // 图表放大视图挂在 body 上并由 chart.js 自己响应 Esc；先让最上层浮层关闭，
    // 不要继续冒泡到数据集抽屉，否则按一次 Esc 会连抽屉一起关掉。
    if (document.querySelector('.dchart-modal')) return;
    if ($('#modal-root').innerHTML) { closeModal(); return; }
    if ($('#drawer-root').innerHTML) { closeDrawer(); return; }
    const sb = $('#sidebar');
    if (sb && sb.classList.contains('open')) sb.classList.remove('open');
  }
  if (e.key === 'Enter' && e.target && e.target.id === 'chat-text' && !e.shiftKey) {
    e.preventDefault();
    if (aiChatAvailable() && !state.chatBusy) {
      const form = $('#chat-form');
      if (form) form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
    }
  }
});

/* =========================================================
 * 启动
 * ========================================================= */
async function loadShell() {
  try {
    const [ov, lc] = await Promise.all([api('/api/overview'), api('/api/local-llm/status').catch(() => null)]);
    state.overview = ov;
    state.overviewReady = true;
    applyLocalStatus(lc);
    applyAIStatus(ov.ai);
  } catch (e) {
    const pill = $('#status-pill');
    if (pill) { pill.classList.add('offline'); pill.innerHTML = '<span class="dot"></span> 服务离线'; }
    const side = $('#side-service');
    if (side) side.innerHTML = '<span class="dot" style="color:var(--danger)"></span> 离线';
  }
}

async function init() {
  window.addEventListener('hashchange', handleRoute);
  window.addEventListener('met:ai-changed', async () => {
    try {
      const [ov, lc] = await Promise.all([api('/api/overview'), api('/api/local-llm/status').catch(() => null)]);
      state.overview = ov;
      state.overviewReady = true;
      applyLocalStatus(lc);
      applyAIStatus(ov.ai);
    } catch (e) { /* 保留上一次状态，下次路由刷新时重试 */ }
  });
  const menu = $('#mobile-menu');
  if (menu) menu.addEventListener('click', () => $('#sidebar').classList.toggle('open'));
  const tick = () => {
    const el = $('#clock');
    if (el) el.textContent = new Date().toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  };
  tick();
  setInterval(tick, 1000);
  watchLauncherTakeover();
  // 先交付当前页面，再异步补齐外壳状态（模型名称/本地状态）与后台任务监听。
  handleRoute();
  loadShell().then(() => {
    if (state.overviewReady && state.route.view === 'overview') renderOverviewView(state.overview, state.tasks || [], state.overviewAssets);
  });
  watchExistingAnalysisTasks();
}

// 主服务退出/崩溃后启动器会重新接管同一端口（/ 变成带 data-launcher-page 的启动页，
// /api/health 返回 503）。主界面若因旧缓存或断线仍停留在页面上，自动跳回启动页，
// 避免一直显示「连接中…」。只有连续两次健康检查失败且根路径确实是启动页才跳转。
function watchLauncherTakeover() {
  let misses = 0;
  const check = async () => {
    if (document.visibilityState === 'hidden') return;
    try {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 1500);
      const res = await fetch('/api/health?t=' + Date.now(), { cache: 'no-store', signal: ctrl.signal });
      clearTimeout(timer);
      if (res.ok) { misses = 0; return; }
      misses += 1;
      if (misses < 2) return;
      const page = await fetch('/?t=' + Date.now(), { cache: 'no-store' });
      if (!page.ok) return;
      const text = await page.text();
      if (text.indexOf('data-launcher-page') !== -1) {
        window.location.replace('/?t=' + Date.now());
      }
    } catch (e) {
      misses += 1;
    }
  };
  setTimeout(check, 2500);
  setInterval(check, 3000);
}

// 数据预览列很多时，除了拖动底部滚动条，也可以像抓手一样按住表格左右拖动。
// 事件挂在 document 上，抽屉局部重绘后仍对新表格生效。
const previewPan = { wrap: null, pointerId: null, startX: 0, startLeft: 0 };

function stopPreviewPan(e) {
  const wrap = previewPan.wrap;
  if (!wrap || (e && e.pointerId !== undefined && e.pointerId !== previewPan.pointerId)) return;
  wrap.classList.remove('is-dragging');
  if (e && typeof wrap.hasPointerCapture === 'function' && wrap.hasPointerCapture(e.pointerId)) {
    try { wrap.releasePointerCapture(e.pointerId); } catch (_) { /* 已由浏览器释放 */ }
  }
  previewPan.wrap = null;
  previewPan.pointerId = null;
}

document.addEventListener('pointerdown', (e) => {
  if (e.pointerType !== 'mouse' || e.button !== 0) return;
  const wrap = e.target.closest ? e.target.closest('.preview-table-wrap') : null;
  if (!wrap || !e.target.closest('.preview-table') || wrap.scrollWidth <= wrap.clientWidth + 1) return;
  previewPan.wrap = wrap;
  previewPan.pointerId = e.pointerId;
  previewPan.startX = e.clientX;
  previewPan.startLeft = wrap.scrollLeft;
  wrap.classList.add('is-dragging');
  try { wrap.setPointerCapture(e.pointerId); } catch (_) { /* 鼠标离开窗口时仍由 document 监听兜底 */ }
}, { passive: true });

document.addEventListener('pointermove', (e) => {
  if (!previewPan.wrap || e.pointerId !== previewPan.pointerId) return;
  previewPan.wrap.scrollLeft = previewPan.startLeft - (e.clientX - previewPan.startX);
}, { passive: true });

document.addEventListener('pointerup', stopPreviewPan);
document.addEventListener('pointercancel', stopPreviewPan);
document.addEventListener('lostpointercapture', () => stopPreviewPan());

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
else init();
