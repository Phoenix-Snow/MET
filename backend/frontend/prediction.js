/* =========================================================
 * v0.5 未来预测 · 独立页面组件
 * 依赖后端 /api/predictions/*；不依赖 app.js 内部状态。
 * 对 app.js 暴露 window.MetPredictions.show()。
 * ========================================================= */
(function () {
  'use strict';

  const state = {
    plan: null,
    question: '',
    mode: 'train',
    running: false,
    currentId: null,
    history: [],
    catalog: [],
    abort: null,
    pollTimer: null,
    pollToken: 0,
    runBusyKey: null,
    result: null,
    report: null
  };

  const STATUS_TEXT = {
    queued: '排队中', running: '预测中', completed: '已完成', failed: '失败',
    pending: '等待', done: '完成', error: '失败', skipped: '跳过'
  };

  function $(sel) { return document.querySelector(sel); }
  function esc(v) {
    return String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function num(v, digits) {
    if (v === null || v === undefined || v === '' || !Number.isFinite(Number(v))) return '—';
    const d = digits === undefined ? 1 : digits;
    return Number(v).toLocaleString('zh-CN', { maximumFractionDigits: d, minimumFractionDigits: 0 });
  }
  function fmtTime(s) {
    if (!s) return '—';
    const d = new Date(s);
    if (!Number.isFinite(d.getTime())) return String(s);
    return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
  }
  function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
  function assistantBegin(key, text) {
    const m = window.MetAssistant;
    if (!m) return;
    if (typeof m.beginTask === 'function') m.beginTask(key, text);
    else if (typeof m.setExternalBusy === 'function') m.setExternalBusy(key, true, text);
  }
  function assistantEnd(key) {
    const m = window.MetAssistant;
    if (!m) return;
    if (typeof m.endTask === 'function') m.endTask(key);
    else if (typeof m.setExternalBusy === 'function') m.setExternalBusy(key, false);
  }
  function uniqueKey(prefix) {
    return prefix + ':' + Date.now() + ':' + Math.random().toString(36).slice(2, 8);
  }
  function beginRunBusy(label) {
    if (!state.runBusyKey) state.runBusyKey = uniqueKey('prediction-run');
    assistantBegin(state.runBusyKey, label || '预测运行中…');
  }
  function endRunBusy() {
    if (!state.runBusyKey) return;
    assistantEnd(state.runBusyKey);
    state.runBusyKey = null;
  }
  function assistantClearPageDone() {
    const m = window.MetAssistant;
    if (m && typeof m.clearPageDone === 'function') m.clearPageDone();
  }
  function badge(status) {
    const t = STATUS_TEXT[status] || status || '—';
    const cls = status === 'completed' ? 'green' : status === 'failed' ? 'red' : status === 'running' ? 'blue' : status === 'queued' ? 'amber' : 'gray';
    return '<span class="badge ' + cls + '">' + esc(t) + '</span>';
  }
  function pickedMode() {
    const el = document.querySelector('input[name="pred-mode"]:checked');
    return el && el.value === 'quick' ? 'quick' : 'train';
  }
  async function api(path, opts) {
    const o = Object.assign({ headers: { 'Accept': 'application/json' } }, opts || {});
    if (o.body && !o.headers['Content-Type']) o.headers['Content-Type'] = 'application/json';
    const res = await fetch(path, o);
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
    if (!res.ok) {
      let msg = (data && (data.detail || data.error || data.message)) || text || ('HTTP ' + res.status);
      if (typeof msg !== 'string') msg = JSON.stringify(msg);
      throw new Error(msg);
    }
    return data;
  }
  function toast(msg) {
    if (window.MetAssistant && window.MetAssistant.toast) { window.MetAssistant.toast(msg); return; }
    let root = $('#toast-root');
    if (!root) { root = document.createElement('div'); root.id = 'toast-root'; document.body.appendChild(root); }
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = msg;
    root.appendChild(el);
    setTimeout(() => el.remove(), 2400);
  }

  /* ---------------- Markdown（报告展示，轻量且安全） ---------------- */
  function inlineMd(text) {
    let s = esc(text);
    s = s.replace(/`([^`]+)`/g, function (_, code) { return '<code>' + code + '</code>'; });
    s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, function (_, alt, href) {
      if (!/^(https?:\/\/|\/)/.test(href)) return alt;
      return '<img src="' + href + '" alt="' + alt + '" style="max-width:100%;border-radius:10px">';
    });
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, function (_, label, href) {
      if (!/^(https?:\/\/|\/|#)/.test(href)) return label;
      return '<a href="' + href + '" target="_blank" rel="noopener" style="color:#8fd9ff">' + label + '</a>';
    });
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*])\*([^*]+)\*(?!\*)/g, '$1<em>$2</em>');
    return s;
  }
  function mdToHtml(src) {
    const lines = String(src || '').replace(/\r\n?/g, '\n').split('\n');
    const out = [];
    let i = 0;
    const isTableSep = l => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(l);
    const splitRow = l => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
    while (i < lines.length) {
      const line = lines[i];
      if (/^```/.test(line)) {
        const buf = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i])) { buf.push(lines[i]); i++; }
        i++;
        out.push('<pre><code>' + esc(buf.join('\n')) + '</code></pre>');
        continue;
      }
      if (/^\s*$/.test(line)) { i++; continue; }
      const h = /^(#{1,4})\s+(.*)$/.exec(line);
      if (h) { const lv = h[1].length; out.push('<h' + lv + '>' + inlineMd(h[2]) + '</h' + lv + '>'); i++; continue; }
      if (/^\s*([-*_])\s*(\1\s*){2,}$/.test(line)) { out.push('<hr>'); i++; continue; }
      if (line.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
        const head = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].includes('|') && !/^\s*$/.test(lines[i])) { rows.push(splitRow(lines[i])); i++; }
        out.push('<table><thead><tr>' + head.map(c => '<th>' + inlineMd(c) + '</th>').join('') + '</tr></thead><tbody>' +
          rows.map(r => '<tr>' + r.map(c => '<td>' + inlineMd(c) + '</td>').join('') + '</tr>').join('') + '</tbody></table>');
        continue;
      }
      if (/^\s*>\s?/.test(line)) {
        const buf = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) { buf.push(lines[i].replace(/^\s*>\s?/, '')); i++; }
        out.push('<blockquote>' + buf.map(inlineMd).join('<br>') + '</blockquote>');
        continue;
      }
      if (/^\s*([-*+]\s+|\d+\.\s+)/.test(line)) {
        const ordered = /^\s*\d+\.\s+/.test(line);
        const items = [];
        while (i < lines.length && /^\s*([-*+]\s+|\d+\.\s+)/.test(lines[i])) {
          items.push(lines[i].replace(/^\s*([-*+]\s+|\d+\.\s+)/, ''));
          i++;
        }
        const tag = ordered ? 'ol' : 'ul';
        out.push('<' + tag + '>' + items.map(it => '<li>' + inlineMd(it) + '</li>').join('') + '</' + tag + '>');
        continue;
      }
      const buf = [];
      while (i < lines.length && !/^\s*$/.test(lines[i]) && !/^(#{1,4})\s+/.test(lines[i]) && !/^```/.test(lines[i]) &&
        !/^\s*([-*+]\s+|\d+\.\s+)/.test(lines[i]) && !/^\s*>\s?/.test(lines[i]) &&
        !(lines[i].includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1]))) {
        buf.push(lines[i]); i++;
      }
      out.push('<p>' + inlineMd(buf.join(' ')) + '</p>');
    }
    return out.join('');
  }

  /* ---------------- 骨架 ---------------- */
  function shell() {
    return '<div class="page-head">' +
        '<div><div class="eyebrow">FORECAST · MULTI-AGENT</div>' +
        '<h1>未来预测</h1>' +
        '<p>在运行前先看清数据、模型、硬件与预计耗时；本地训练、优先复用已训练模型，预测时自动对齐最新观测，并由审校智能体独立复算后生成未来预测报告。</p></div>' +
      '</div>' +
      '<div class="flex flex-wrap small muted" style="margin-top:14px;gap:14px">' +
        '<span><b class="mono" style="color:#d9ecfb" id="pred-stat-total">—</b> 历史预测</span>' +
        '<span><b class="mono" style="color:#d9ecfb" id="pred-stat-ok">—</b> 已完成</span>' +
        '<span><b class="mono" style="color:#d9ecfb" id="pred-stat-cat">—</b> 已调研模型</span>' +
      '</div>' +
      '<div class="pred-wrap" style="margin-top:18px">' +
      '<div class="pred-layout">' +
        '<div class="pred-left">' +
          '<section class="pred-card pred-card-pad pred-form">' +
            '<div class="pred-card-head"><div><h2>发起一次未来预测</h2><p>用一句话说明地点、时间范围与气象要素；没有指定天数时，会先预测并截取覆盖未来几日的部分。</p></div></div>' +
            '<div class="pred-mode-pick" role="radiogroup" aria-label="预测方式">' +
              '<label class="pred-mode-opt"><input type="radio" name="pred-mode" value="train" checked><span><b>模型训练</b><em>真实训练 DLinear/NLinear · 自动早停 · 复用同源模型</em></span></label>' +
              '<label class="pred-mode-opt"><input type="radio" name="pred-mode" value="quick"><span><b>大模型预测</b><em>凭大模型经验从历史同日期 ±3 月挑选相似曲线，不训练模型参数</em></span></label>' +
            '</div>' +
            '<label class="small muted" for="pred-question">预测需求</label>' +
            '<textarea id="pred-question" placeholder="例如：预测武汉未来 3 天气温 / 武汉未来 24 小时降水 / 预测武汉未来 7 天的最高气温"></textarea>' +
            '<div class="pred-form-foot">' +
              '<div class="pred-foot-main">' +
                '<div class="hint">训练与推理需要时间；点击「生成预测方案」后，先确认数据、模型与预计耗时，再开始运行。</div>' +
                '<div class="pred-chips">' +
                  '<button type="button" class="pred-chip" data-pred-chip="预测武汉未来3天气温">预测武汉未来3天气温</button>' +
                  '<button type="button" class="pred-chip" data-pred-chip="武汉未来24小时降水">武汉未来24小时降水</button>' +
                  '<button type="button" class="pred-chip" data-pred-chip="预测武汉未来7天气温">预测武汉未来7天气温</button>' +
                '</div>' +
              '</div>' +
              '<button type="button" class="btn primary" id="pred-plan-btn">生成预测方案</button>' +
            '</div>' +
          '</section>' +
          '<div id="pred-plan"></div>' +
          '<div id="pred-progress"></div>' +
        '</div>' +
        '<aside class="pred-card pred-card-pad">' +
          '<div class="pred-card-head"><div><h2>最近预测</h2><p>点击查看已生成的报告与结果</p></div>' +
            '<button type="button" class="btn sm ghost" id="pred-refresh">刷新</button></div>' +
          '<div class="pred-history" id="pred-history-list"><div class="pred-empty">正在读取历史预测…</div></div>' +
        '</aside>' +
      '</div>' +
      '<div id="pred-result"></div>' +
      '<section class="pred-card pred-card-pad">' +
        '<div class="pred-card-head"><div><h2>模型与文献目录</h2><p>看过的论文按模型名、输入输出格式、必要备注与查询时间保存；下次可跳过旧论文，直接找更新的模型。</p></div>' +
          '<span class="badge blue" id="pred-cat-count">—</span></div>' +
        '<div class="pred-catalog-grid" id="pred-catalog-grid"><div class="pred-empty">正在读取模型目录…</div></div>' +
      '</section>' +
    '</div>';
  }

  /* ---------------- 数据加载 ---------------- */
  async function loadHistory() {
    try {
      const data = await api('/api/predictions?limit=30');
      state.history = (data && data.items) || [];
    } catch (e) {
      state.history = [];
      toast('历史预测读取失败：' + e.message);
    }
    renderHistory();
    const total = $('#pred-stat-total');
    if (total) total.textContent = state.history.length;
    const ok = $('#pred-stat-ok');
    if (ok) ok.textContent = state.history.filter(p => p.status === 'completed').length;
  }
  async function loadCatalog() {
    try {
      const data = await api('/api/predictions/catalog');
      state.catalog = (data && data.items) || [];
    } catch (e) {
      state.catalog = [];
    }
    renderCatalog();
    const n = $('#pred-stat-cat');
    if (n) n.textContent = state.catalog.length;
  }
  function renderHistory() {
    const box = $('#pred-history-list');
    if (!box) return;
    if (!state.history.length) {
      box.innerHTML = '<div class="pred-empty">还没有预测记录。输入一个需求，生成方案并运行第一条预测吧。</div>';
      return;
    }
    box.innerHTML = state.history.map(function (p) {
      const rs = p.result_summary || {};
      const meta = [];
      if (rs.model) meta.push(rs.model === 'Analog' ? '大模型预测' : rs.model);
      if (rs.steps) meta.push(rs.steps + ' 步');
      if (rs.freq) meta.push(rs.freq === 'day' ? '日尺度' : '小时尺度');
      meta.push(fmtTime(p.created_at));
      return '<button type="button" class="pred-history-item' + (p.id === state.currentId ? ' active' : '') + '" data-pred-id="' + esc(p.id) + '">' +
        '<div class="pred-history-top"><span class="pred-history-title">' + esc(p.title || p.question || p.id) + '</span>' + badge(p.status) + '</div>' +
        '<div class="pred-history-meta">' + meta.map(esc).join('<span>·</span>') + '</div></button>';
    }).join('');
  }
  function renderCatalog() {
    const box = $('#pred-catalog-grid');
    if (!box) return;
    const n = $('#pred-cat-count');
    if (n) n.textContent = state.catalog.length + ' 个模型';
    if (!state.catalog.length) { box.innerHTML = '<div class="pred-empty">模型目录为空。</div>'; return; }
    box.innerHTML = state.catalog.map(function (e) {
      const st = e.status || 'reviewed';
      const cls = st === 'selected' ? 'green' : st === 'rejected' ? 'red' : 'gray';
      const links = [];
      if (e.paper_url) links.push('<a href="' + esc(e.paper_url) + '" target="_blank" rel="noopener">论文</a>');
      if (e.code_url) links.push('<a href="' + esc(e.code_url) + '" target="_blank" rel="noopener">源码</a>');
      const io = [];
      if (e.input_format) io.push('输入：' + e.input_format);
      if (e.output_format) io.push('输出：' + e.output_format);
      return '<div class="pred-cat">' +
        '<div class="pred-cat-top"><span class="pred-cat-name">' + esc(e.model_name || e.id) + '</span><span class="badge ' + cls + '">' + esc(st === 'selected' ? '当前选用' : st === 'rejected' ? '不选用' : '候选') + '</span></div>' +
        '<div class="pred-cat-paper">' + esc(e.paper_title || '') + (e.year ? ' · ' + esc(e.year) : '') + (e.venue ? ' · ' + esc(e.venue) : '') + '</div>' +
        (io.length ? '<div class="pred-cat-io">' + io.map(esc).join('<br>') + '</div>' : '') +
        (e.notes ? '<div class="pred-cat-io" title="' + esc(e.notes) + '">备注：' + esc(String(e.notes).slice(0, 110)) + (String(e.notes).length > 110 ? '…' : '') + '</div>' : '') +
        (links.length ? '<div class="pred-cat-links">' + links.join('') + '</div>' : '') +
        '<div class="pred-cat-io">查询于 ' + esc(e.query_time || '—') + (e.license ? ' · ' + esc(String(e.license).slice(0, 36)) : '') + '</div>' +
      '</div>';
    }).join('');
  }

  /* ---------------- 方案 ---------------- */
  function planError(msg) {
    const box = $('#pred-plan');
    if (!box) return;
    box.innerHTML = '<section class="pred-card pred-card-pad"><div class="pred-note err">' + esc(msg) + '</div></section>';
  }
  function renderPlan(plan) {
    const box = $('#pred-plan');
    if (!box) return;
    const ds = plan.dataset || {};
    const target = plan.target || {};
    const win = plan.window || {};
    const model = plan.model || {};
    const hw = plan.hardware || {};
    const online = plan.online || {};
    const coverage = plan.coverage || {};
    const cat = model.catalog || {};
    const est = Number(plan.estimated_seconds);
    const estText = Number.isFinite(est) ? '约 ' + (est < 60 ? Math.max(1, Math.round(est)) + ' 秒' : (est / 60).toFixed(1) + ' 分钟') : '时间取决于训练/推理';
    const hwOk = hw.supported !== false;
    const hwText = hwOk
      ? (hw.need_training === false ? 'CPU 推理即可' : (hw.gpu ? 'GPU 可用 · CPU 亦可' : 'CPU 可运行')) + (hw.device ? ' · ' + hw.device : '')
      : '硬件不支持本地训练，请改用大模型预测';
    const modeId = (plan.mode && plan.mode.id) || model.mode || 'train';
    const modeLabel = (plan.mode && plan.mode.label) || (modeId === 'quick' ? '大模型预测' : '模型训练');
    const modelMode = model.reuse ? '复用已训练模型'
      : (modeId === 'quick' ? '不训练模型参数' : (model.force_retrain ? '强制重新训练' : '本地训练新模型'));
    const modelDisplay = modeId === 'quick' ? '大模型预测（凭经验相似，不训练）' : ((model.architecture || '—') + ' · ' + modelMode);
    const parts = [];
    if (coverage.ok === false) parts.push('<div class="pred-note err">' + esc(coverage.note || '当前模型与数据无法覆盖目标区间。') + '</div>');
  const warns = Array.from(new Set([].concat(plan.warnings || [], hw.warnings || []).filter(Boolean)));
    if (warns.length) parts.push('<div class="pred-note warn">' + warns.map(w => '· ' + esc(w)).join('<br>') + '</div>');
    if (coverage.note) parts.push('<div class="pred-note">' + esc(coverage.note) + '</div>');
    if (hw.fallback_reason) parts.push('<div class="pred-note warn">' + esc(hw.fallback_reason) + '</div>');
    box.innerHTML = '<section class="pred-card pred-card-pad">' +
      '<div class="pred-plan-title"><div><h3>' + esc(plan.title || '预测方案') + '</h3>' +
        '<div class="pred-plan-sub">数据：' + esc(ds.name || '—') + ' · 共 ' + esc(num(ds.rows, 0)) + ' 行</div></div>' +
        '<span class="badge blue">方案 · 待确认</span></div>' +
      '<div class="pred-plan" style="margin-top:12px">' +
        '<div class="pred-plan-grid">' +
          '<div class="pred-kv"><span>目标与变量</span><b>' + esc((target.label || '—') + '（' + (target.unit || '') + '） · ' + (plan.variables || []).join(' / ')) + '</b></div>' +
          '<div class="pred-kv"><span>预测范围</span><b>' + esc((plan.requested && plan.requested.display) || '—') + ' · ' + esc(String(plan.frequency === 'hour' ? '小时尺度' : '日尺度')) + '</b></div>' +
          '<div class="pred-kv"><span>预测方式</span><b class="' + (modeId === 'quick' ? 'warn' : 'ok') + '">' + esc(modeLabel) + '</b></div>' +
          '<div class="pred-kv"><span>模型</span><b>' + esc(modelDisplay) + '</b></div>' +
          '<div class="pred-kv"><span>输入格式</span><b>' + esc(modeId === 'quick' ? '历史窗口序列 + 同日期 ±90 天相似片段' : (cat.input_shape || cat.input_format || '历史窗口序列')) + '</b></div>' +
          '<div class="pred-kv"><span>输出格式</span><b>' + esc(modeId === 'quick' ? '未来 H 步加权相似轨迹' : (cat.output_shape || cat.output_format || '未来 H 步序列')) + '</b></div>' +
          '<div class="pred-kv"><span>硬件判断</span><b class="' + (hwOk ? 'ok' : 'warn') + '">' + esc(hwText) + '</b></div>' +
          '<div class="pred-kv"><span>推理数据</span><b>' + esc(online.enabled ? ('优先联网拉取最新观测（' + (online.provider || 'Open-Meteo') + '）') : '使用系统内保存的数据') + '</b></div>' +
          '<div class="pred-kv"><span>同源数据窗口</span><b>' + esc(String(win.training_effective_end || ds.time_end || '—').slice(0, 10) + ' · ' + num(win.training_rows, 0) + ' 行') + '</b></div>' +
          '<div class="pred-kv"><span>完整序列</span><b>' + esc('共 ' + num(coverage.total_steps_from_history, 0) + ' 步 · 其中衔接 ' + num(coverage.lead_steps, 0) + ' 步') + '</b></div>' +
        '</div>' +
        '<div class="pred-note">预测方式：<b>' + esc(modeLabel) + '</b>' + (plan.mode && plan.mode.description ? ' — ' + esc(plan.mode.description) : '') + '</div>' +
        (modeId === 'quick' ? '<div class="pred-note">大模型预测不绑定单一论文模型，由已配置的大模型凭经验从历史同日期 ±90 天的相似曲线中挑选并加权；不训练模型参数。</div>' : (cat.paper_title ? '<div class="pred-note">来源：<b>' + esc(cat.paper_title) + '</b>' + (cat.authors ? ' · ' + esc(cat.authors) : '') + (cat.year ? ' · ' + esc(cat.year) : '') +
          (cat.paper_url ? ' · <a href="' + esc(cat.paper_url) + '" target="_blank" rel="noopener" style="color:#8fd9ff">论文</a>' : '') +
          (cat.code_url ? ' · <a href="' + esc(cat.code_url) + '" target="_blank" rel="noopener" style="color:#8fd9ff">源码</a>' : '') + '</div>' : '')) +
        parts.join('') +
        '<div class="pred-actions">' +
          '<button type="button" class="btn primary" id="pred-run-btn"' + (coverage.ok === false || state.running ? ' disabled' : '') + '>开始预测' + (Number.isFinite(est) ? '（' + esc(estText) + '）' : '') + '</button>' +
          '<button type="button" class="btn ghost" id="pred-edit-question">调整问题</button>' +
          '<span class="pred-time">运行前请确认：' + esc(modeId === 'quick' ? '大模型预测需要读取历史相似曲线并对齐最新观测' : '训练与推理需要时间') + '，预计 ' + esc(estText) + '；' + esc(modeId === 'quick' ? '不训练模型参数。' : '可复用已训练模型时会优先复用。') + '</span>' +
        '</div>' +
      '</div>' +
    '</section>';
  }

  function trainingHero(step, quick) {
    if (!step || step.status !== 'running') return '';
    const t = step.train || {};
    if (quick || /大模型预测/.test(step.message || '')) return '';
    const has = t && t.total != null;
    const total = Math.max(1, Number(t.total) || 0);
    const cand = Math.min(total, Math.max(1, Number(t.candidate) || 1));
    const maxE = Math.max(1, Number(t.max_epochs) || 0);
    const epoch = Math.max(0, Math.min(maxE, Number(t.epoch) || 0));
    const overall = ((cand - 1) + (maxE ? epoch / maxE : 0)) / total;
    const rawPct = has && Number.isFinite(Number(t.percent)) ? Number(t.percent) : overall * 100;
    const trainPct = Math.max(0, Math.min(99, Math.round(rawPct)));
    const parts = [];
    if (has) {
      parts.push('候选 ' + cand + '/' + total);
      if (t.architecture) parts.push(String(t.architecture));
      if (t.lookback) parts.push('lookback ' + t.lookback);
      if (t.kernel && t.architecture === 'DLinear') parts.push('kernel ' + t.kernel);
      parts.push('第 ' + epoch + '/' + maxE + ' 轮');
    }
    const sub = parts.length ? parts.join(' · ') : '正在检查可复用模型，未命中则进入网格搜索训练';
    const val = has && t.val_mae_z != null ? '验证 MAE ' + num(t.val_mae_z, 4) : '早停监控中';
    const best = has && t.best_epoch ? '最佳第 ' + t.best_epoch + ' 轮' : '等待首轮验证';
    const totalPct = Number.isFinite(Number(step.progress)) ? Math.round(Number(step.progress)) : 0;
    return '<div class="train-hero" role="status" aria-live="polite">' +
      '<div class="train-mascot" aria-hidden="true">' +
        '<span class="train-ring"></span><span class="train-ring r2"></span>' +
        '<svg class="train-bot" viewBox="0 0 120 126">' +
          '<defs>' +
            '<linearGradient id="tr-bot" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#8de9ff"/><stop offset=".55" stop-color="#6f8bff"/><stop offset="1" stop-color="#8b5cf6"/></linearGradient>' +
            '<linearGradient id="tr-band" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#ffd166"/><stop offset="1" stop-color="#ff9f6e"/></linearGradient>' +
            '<radialGradient id="tr-glow" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#7ff3ff" stop-opacity=".7"/><stop offset="1" stop-color="#7ff3ff" stop-opacity="0"/></radialGradient>' +
          '</defs>' +
          '<ellipse cx="60" cy="117" rx="30" ry="5" fill="url(#tr-glow)"/>' +
          '<g class="train-bot-float">' +
            '<line x1="60" y1="22" x2="60" y2="9" stroke="#9eecff" stroke-width="3" stroke-linecap="round"/>' +
            '<circle class="train-bot-antenna" cx="60" cy="7" r="4.6" fill="#ffe08a"/>' +
            '<circle cx="20" cy="55" r="8" fill="#6d7bff"/><circle cx="100" cy="55" r="8" fill="#6d7bff"/>' +
            '<rect x="18" y="24" width="84" height="68" rx="27" fill="url(#tr-bot)" stroke="#c5f2ff" stroke-opacity=".55" stroke-width="1.6"/>' +
            '<rect x="26" y="40" width="68" height="40" rx="17" fill="#0a1026"/>' +
            '<rect class="train-bot-band" x="22" y="29" width="76" height="9" rx="4.5" fill="url(#tr-band)"/>' +
            '<g class="train-bot-eyes"><ellipse cx="46" cy="58" rx="5.3" ry="7.4" fill="#95f7e8"/><ellipse cx="74" cy="58" rx="5.3" ry="7.4" fill="#95f7e8"/><circle cx="48" cy="55" r="1.9" fill="#fff"/><circle cx="76" cy="55" r="1.9" fill="#fff"/></g>' +
            '<path class="train-bot-mouth" d="M54 69 Q60 75 66 69" fill="none" stroke="#95f7e8" stroke-width="2.4" stroke-linecap="round"/>' +
            '<circle cx="37" cy="69" r="3.2" fill="#ff9db5" opacity=".65"/><circle cx="83" cy="69" r="3.2" fill="#ff9db5" opacity=".65"/>' +
            '<path class="train-spark s1" d="M12 16 l2.6 6.2 6.2 2.6 -6.2 2.6 -2.6 6.2 -2.6 -6.2 -6.2 -2.6 6.2 -2.6z" fill="#ffe28a"/>' +
            '<path class="train-spark s2" d="M108 8 l2 4.8 4.8 2 -4.8 2 -2 4.8 -2 -4.8 -4.8 -2 4.8 -2z" fill="#9fe8ff"/>' +
            '<path class="train-spark s3" d="M104 92 l1.8 4.2 4.2 1.8 -4.2 1.8 -1.8 4.2 -1.8 -4.2 -4.2 -1.8 4.2 -1.8z" fill="#ffb2c8"/>' +
          '</g>' +
        '</svg>' +
      '</div>' +
      '<div class="train-info">' +
        '<div class="train-kicker">TRAINING LOOP · 真实的迭代训练</div>' +
        '<div class="train-title">正在模型训练<span class="train-dots"><i></i><i></i><i></i></span></div>' +
        '<div class="train-sub">' + esc(sub) + '</div>' +
        '<div class="train-bar"><i style="width:' + trainPct + '%"></i></div>' +
        '<div class="train-foot"><b>训练进度 ' + trainPct + '%</b><span>' + esc(val) + ' · ' + esc(best) + ' · 总进度 ' + totalPct + '%</span></div>' +
      '</div>' +
    '</div>';
  }

  function renderProgress(status, detail, error) {
    const box = $('#pred-progress');
    if (!box) return;
    const steps = (status && status.steps) || [];
    const pct = Number(status && status.progress);
    const title = (detail && detail.title) || (status && status.title) || (state.plan && state.plan.title) || '预测任务';
    const st = (status && status.status) || (detail && detail.status) || 'running';
    const err = error || (status && status.error) || (detail && detail.error);
    if (st === 'completed') { box.innerHTML = ''; return; }
    const trainStep = steps.find(function (s) { return s.key === 'train'; });
    const quick = !!((state.plan && state.plan.mode && state.plan.mode.id === 'quick') ||
      /大模型预测/.test((trainStep && trainStep.message) || '') ||
      /大模型预测/.test((status && status.stage) || ''));
    const hero = trainingHero(trainStep, quick);
    box.innerHTML = '<section class="pred-card pred-card-pad">' +
      '<div class="pred-plan-title"><div><h3>' + esc(title) + '</h3><div class="pred-plan-sub">' + esc(status && status.stage || (st === 'completed' ? '预测完成' : '正在执行预测流程')) + '</div></div>' + badge(st) + '</div>' +
      '<div class="pred-progressbar"><i style="width:' + (Number.isFinite(pct) ? Math.max(0, Math.min(100, pct)) : 12) + '%"></i></div>' +
      (hero ? '<div class="pred-train-hero">' + hero + '</div>' : '') +
      (steps.length ? '<div class="pred-steps">' + steps.map(function (s) {
        const sr = s.status || 'pending';
        return '<div class="pred-step ' + esc(sr) + '"><span class="pred-step-dot"></span><div><div class="pred-step-name">' + esc(s.name || s.key || '步骤') + '</div>' +
          (s.message ? '<div class="pred-step-msg">' + esc(s.message) + '</div>' : '') + '</div><span class="pred-step-state">' + esc(STATUS_TEXT[sr] || sr) + '</span></div>';
      }).join('') + '</div>' : '<div class="pred-empty">任务已提交，正在等待步骤信息…</div>') +
      (err ? '<div class="pred-note err" style="margin-top:10px">' + esc(err) + '</div>' : '') +
    '</section>';
  }

  function resetRunButton() {
    state.running = false;
    const b = $('#pred-run-btn');
    if (!b) return;
    const est = Number(state.plan && state.plan.estimated_seconds);
    const estText = Number.isFinite(est) && est > 0
      ? '（' + (est < 60 ? Math.max(1, Math.round(est)) + ' 秒' : (est / 60).toFixed(1) + ' 分钟') + '）'
      : '';
    b.disabled = !(state.plan && state.plan.coverage && state.plan.coverage.ok !== false);
    b.textContent = '开始预测' + estText;
  }

  /* ---------------- 运行与轮询 ---------------- */
  async function planRequest(question) {
    const btn = $('#pred-plan-btn');
    if (!question) { toast('请先输入预测需求'); return; }
    const busyKey = uniqueKey('prediction-plan');
    assistantBegin(busyKey, '正在生成预测方案…');
    state.mode = pickedMode();
    if (btn) { btn.disabled = true; btn.textContent = '正在生成方案…'; }
    state.plan = null;
    renderPlan({}); /* 清空旧方案以便展示加载态 */
    const box = $('#pred-plan');
    if (box) box.innerHTML = '<section class="pred-card pred-card-pad"><div class="pred-empty">正在匹配数据、模型与硬件条件…</div></section>';
    try {
      const plan = await api('/api/predictions/plan', { method: 'POST', body: JSON.stringify({ question: question, params: { mode: state.mode } }) });
      state.plan = plan;
      state.question = question;
      renderPlan(plan);
    } catch (e) {
      planError('预测方案生成失败：' + e.message);
    } finally {
      assistantEnd(busyKey);
      if (btn) { btn.disabled = false; btn.textContent = '生成预测方案'; }
    }
  }
  async function runRequest() {
    if (state.running || !state.question) return;
    state.running = true;
    beginRunBusy('预测运行中…');
    state.currentId = null;
    state.result = null;
    const runBtn = $('#pred-run-btn');
    if (runBtn) { runBtn.disabled = true; runBtn.textContent = '正在提交预测任务…'; }
    const resultBox = $('#pred-result');
    if (resultBox) resultBox.innerHTML = '';
    const planBox = $('#pred-plan');
    if (planBox) planBox.innerHTML = '';
    renderProgress({ status: 'queued', stage: '正在提交预测任务', progress: 2, steps: [] }, { title: state.question || '预测任务' });
    window.scrollTo({ top: 0, behavior: 'instant' });
    try {
      const planMode = (state.plan && state.plan.mode && state.plan.mode.id) || state.mode;
      const run = await api('/api/predictions/run', { method: 'POST', body: JSON.stringify({ question: state.question, params: { mode: planMode } }) });
      if (!run || !run.id) throw new Error('后端没有返回预测任务编号');
      state.currentId = run.id;
      renderProgress({ status: 'queued', stage: '排队中', progress: 2, steps: [] }, { title: run.title || state.question });
      renderHistory();
      await poll(run.id);
    } catch (e) {
      endRunBusy();
      renderProgress({ status: 'failed', progress: 0, steps: [] }, null, '预测任务提交或执行失败：' + e.message);
      resetRunButton();
    }
  }
  function cancelPoll() {
    if (state.pollTimer) { clearTimeout(state.pollTimer); state.pollTimer = null; }
    state.pollToken++;
  }
  function stopPoll() {
    cancelPoll();
    endRunBusy();
  }
  async function poll(id) {
    cancelPoll();
    const token = state.pollToken;
    beginRunBusy('预测运行中…');
    try {
      for (let i = 0; i < 1200; i++) {
        if (token !== state.pollToken) return;
        let s = null;
        try {
          s = await api('/api/predictions/' + encodeURIComponent(id) + '/steps');
        } catch (e) {
          renderProgress({ status: 'running', progress: 5, steps: [] }, null, '读取预测进度失败：' + e.message);
        }
        if (token !== state.pollToken) return;
        if (s) {
          renderProgress(s);
          if (s.status === 'completed') {
            resetRunButton();
            await loadHistory();
            await loadPrediction(id);
            return;
          }
          if (s.status === 'failed') {
            resetRunButton();
            await loadHistory();
            return;
          }
        }
        await sleep(400);
      }
      resetRunButton();
      renderProgress({ status: 'running', progress: 10, steps: [] }, null, '等待超时，请点刷新查看任务状态。');
    } finally {
      if (token === state.pollToken) endRunBusy();
    }
  }

  /* ---------------- 结果 ---------------- */
  async function loadPrediction(id) {
    state.currentId = id;
    const planBox = $('#pred-plan');
    if (planBox) planBox.innerHTML = '';
    try {
      const row = await api('/api/predictions/' + encodeURIComponent(id));
      state.result = row;
      let report = null;
      if (row.status === 'completed') {
        try { report = await api('/api/predictions/' + encodeURIComponent(id) + '/report'); } catch (e) { report = null; }
      }
      state.report = report;
      renderProgress({ status: row.status, stage: row.stage, progress: row.progress, steps: row.steps || [], error: row.error }, row);
      renderResult(row, report);
      renderHistory();
      if (row.status === 'queued' || row.status === 'running') {
        state.running = true;
        await poll(id);
      } else {
        state.running = false;
      }
    } catch (e) {
      const box = $('#pred-result');
      if (box) box.innerHTML = '<section class="pred-card pred-card-pad"><div class="pred-note err">读取预测结果失败：' + esc(e.message) + '</div></section>';
    }
  }
  function renderResult(row, report) {
    const box = $('#pred-result');
    if (!box) return;
    if (!row) { box.innerHTML = ''; return; }
    if (row.status !== 'completed' || !row.result) {
      box.innerHTML = '<section class="pred-card pred-card-pad"><div class="pred-card-head"><div><h2>' + esc(row.title || '预测任务') + '</h2><p>' + esc(row.question || '') + '</p></div>' + badge(row.status) + '</div>' +
        '<div class="pred-empty">' + esc(row.status === 'failed' ? (row.error || '预测任务失败') : '预测任务执行中或尚未完成，完成后会自动展示结果。') + '</div></section>';
      return;
    }
    const r = row.result;
    const summary = r.summary || {};
    const review = r.review || {};
    const checks = review.checks || [];
    const full = r.forecast_full || r.forecast || {};
    const cols = full.columns || (r.forecast && r.forecast.columns) || [];
    const rows = full.rows || (r.forecast && r.forecast.rows) || [];
    const targetRows = (r.forecast && r.forecast.rows) || [];
    const lead = Number((r.lead && r.lead.steps) || full.lead_steps || 0) || 0;
    const model = r.model || {};
    const modeId = (r.mode && r.mode.id) || (model.mode === 'quick' ? 'quick' : 'train');
    const modeLabel = (r.mode && (r.mode.label || r.mode.id)) || (modeId === 'quick' ? '大模型预测' : '模型训练');
    const modelLine = modeId === 'quick' ? '大模型预测（凭经验相似，不训练）' : ((model.architecture || '—') + ' · ' + (model.mode || ''));
    const cat = model.catalog || {};
    const dataMeta = r.data || {};
    const target = r.target || {};
    const reviewOk = review.passed !== false;
    const reportHtml = report && report.report_body ? mdToHtml(report.report_body) : '<div class="pred-muted">报告尚未生成或读取失败。</div>';
    const bullets = summary.bullets || [];
    const warns = Array.from(new Set([].concat(r.warnings || [], dataMeta.warnings || []).filter(Boolean)));
    const corr = r.corrections || [];
    const table = cols.length ? '<div class="pred-table-wrap"><table class="table"><thead><tr><th>时间</th>' + cols.map(c => '<th class="num">' + esc((c.label || c.key) + (c.unit ? '（' + c.unit + '）' : '')) + '</th>').join('') + '</tr></thead><tbody>' +
      rows.map(function (rw) {
        const isLead = rw.phase === 'lead';
        const tag = lead > 0 ? ' <span class="pred-phase ' + (isLead ? 'lead' : 'target') + '">' + (isLead ? '衔接' : '目标') + '</span>' : '';
        return '<tr class="' + (isLead ? 'pred-row-lead' : '') + '"><td class="nowrap">' + esc(String(rw.time || '').replace('T', ' ').slice(0, 16)) + tag + '</td>' +
          cols.map(c => '<td class="num">' + esc(num(rw.values ? rw.values[c.key] : null, 2)) + '</td>').join('') + '</tr>';
      }).join('') + '</tbody></table></div>' : '<div class="pred-muted">暂无逐时/逐日明细。</div>';
    box.innerHTML = '<section class="pred-card pred-card-pad pred-result">' +
      '<div class="pred-card-head"><div><h2>' + esc(row.title || r.title || '未来预测') + '</h2>' +
        '<p>' + esc(row.question || '') + ' · 生成于 ' + esc(fmtTime(r.generated_at || row.finished_at)) + '</p></div>' +
        '<div class="pred-actions">' + (reviewOk ? '<span class="badge green">审校通过 ' + esc(review.passed_count || checks.length) + '/' + esc(review.total || checks.length) + '</span>' : '<span class="badge red">需人工复核</span>') + '</div></div>' +
      '<div class="pred-headline">' + esc(r.headline || summary.headline || '预测已完成') + '</div>' +
      (bullets.length ? '<ul class="pred-bullets">' + bullets.map(b => '<li>' + esc(b) + '</li>').join('') + '</ul>' : '') +
      '<div class="pred-result-grid">' +
        '<div>' +
          ((r.chart_url || r.chart_data) ? '<div class="pred-chart" data-pred-chart="' + esc(row.id || '') + '"></div>' : '<div class="pred-note warn">本次没有生成图表：' + esc(r.chart_error || '未知原因') + '</div>') +
          '<div class="section-head" style="margin:16px 0 8px"><h2>完整预测序列（' + rows.length + ' 步' + (lead > 0 ? '，含衔接 ' + lead + ' 步' : '') + '）</h2><div class="hint">目标窗口：' + targetRows.length + ' 步 · ' + esc(target.label || '—') + ' · ' + esc(target.unit || '') + '</div></div>' +
          table +
        '</div>' +
        '<div>' +
          '<div class="pred-card-head" style="margin-bottom:8px"><h2>模型与数据</h2></div>' +
          '<div class="pred-meta-list">' +
            '<div class="pred-meta-row"><span>预测方式</span><b>' + esc(modeLabel) + '</b></div>' +
            '<div class="pred-meta-row"><span>模型</span><b>' + esc(modelLine) + '</b></div>' +
            '<div class="pred-meta-row"><span>训练/复用</span><b>' + esc(modeId === 'quick' ? '不训练模型参数（大模型经验相似）' : ((model.trained ? '已训练' : '未重新训练') + ' · ' + num(model.params, 0) + ' 参数')) + '</b></div>' +
            '<div class="pred-meta-row"><span>训练数据</span><b>' + esc(dataMeta.training_source || '—') + '</b></div>' +
            '<div class="pred-meta-row"><span>推理上下文</span><b>' + esc((dataMeta.inference_source || '—') + ' · ' + String(dataMeta.history_end || '').replace('T', ' ')) + '</b></div>' +
            '<div class="pred-meta-row"><span>耗时</span><b>' + esc(num((r.timings || {}).total_seconds, 2) + ' 秒' + (modeId === 'quick' ? '（大模型选择与推理）' : '（训练 ' + num((r.timings || {}).training_seconds, 2) + ' 秒）')) + '</b></div>' +
            (model.val_metrics && model.val_metrics.mae !== undefined ? '<div class="pred-meta-row"><span>验证集 MAE</span><b>' + esc(num(model.val_metrics.mae, 3)) + '</b></div>' : '') +
            (cat.paper_title ? '<div class="pred-meta-row"><span>论文</span><b>' + esc(cat.paper_title) + '</b></div>' : '') +
          '</div>' +
          (r.coverage && r.coverage.message ? '<div class="pred-note" style="margin-top:8px">' + esc(r.coverage.message) + '</div>' : '') +
          (dataMeta.online_note ? '<div class="pred-note" style="margin-top:10px">' + esc(dataMeta.online_note) + '</div>' : '') +
          (warns.length ? '<div class="pred-note warn" style="margin-top:8px">' + warns.map(w => '· ' + esc(w)).join('<br>') + '</div>' : '') +
          (corr.length ? '<div class="pred-note" style="margin-top:8px"><b>分析纠错</b><br>' + corr.map(c => '· ' + esc(c.variable || '') + '：' + esc(c.issue || '') + '（' + esc(c.count || c.corrections || 1) + ' 项）').join('<br>') + '</div>' : '') +
        '</div>' +
      '</div>' +
      (checks.length ? '<div class="section-head" style="margin:14px 0 8px"><h2>独立审校</h2><div class="hint">' + esc(review.summary || '') + '</div></div>' +
        '<div class="pred-review">' + checks.map(c => '<div class="pred-check' + (c.passed === false ? ' bad' : '') + '"><i>' + (c.passed === false ? '!' : '✓') + '</i><div><b>' + esc(c.name || '检查项') + '</b><br>' + esc(c.note || '') + '</div></div>').join('') + '</div>' : '') +
      '<div class="pred-actions" style="margin-top:14px">' +
        (row.report_url || r.report_url ? '<a class="btn primary sm" href="/api/predictions/' + encodeURIComponent(row.id) + '/report/download" target="_blank" rel="noopener">下载 Markdown 报告</a>' : '') +
        '<a class="btn sm" href="/api/predictions/' + encodeURIComponent(row.id) + '/csv" target="_blank" rel="noopener">下载 CSV</a>' +
        '<a class="btn sm" href="/api/predictions/' + encodeURIComponent(row.id) + '/json" target="_blank" rel="noopener">下载 JSON</a>' +
        '<a class="btn sm ghost" href="' + esc(r.chart_url || '#') + '" target="_blank" rel="noopener">打开图表</a>' +
      '</div>' +
      '<div class="section-head" style="margin:20px 0 8px"><h2>未来预测报告</h2><div class="hint">由报告智能体生成，审校智能体独立复算</div></div>' +
      '<div class="pred-md">' + reportHtml + '</div>' +
    '</section>';
    mountResultChart(box, row, r);
    mountReportChart(box, row, r);
  }

  function mountResultChart(box, row, r) {
    const host = box.querySelector('.pred-chart[data-pred-chart]');
    if (!host) return;
    mountChartHost(host, row, r, row.title || r.title || '预测曲线');
  }

  function mountReportChart(box, row, r) {
    const images = box.querySelectorAll('.pred-md img');
    for (let i = 0; i < images.length; i++) {
      const img = images[i];
      const src = img.getAttribute('src') || '';
      if (src.indexOf('/api/predictions/') !== 0 || src.indexOf('/chart') === -1) continue;
      const host = document.createElement('div');
      host.className = 'pred-chart pred-report-chart';
      host.setAttribute('data-pred-report-chart', '');
      const parentP = img.closest('p');
      if (parentP && !parentP.textContent.trim()) parentP.replaceWith(host);
      else img.replaceWith(host);
      mountChartHost(host, row, r, '预测曲线');
    }
  }

  function mountChartHost(host, row, r, title) {
    if (!window.MetChart || !window.MetChart.mountForecast) return;
    const full = r.forecast_full || r.forecast || {};
    const rows = full.rows || (r.forecast && r.forecast.rows) || [];
    const cols = full.columns || (r.forecast && r.forecast.columns) || [];
    const target = r.target || {};
    const cd = r.chart_data || null;
    const histEnd = (cd && cd.history_end) || (r.data && r.data.history_end) || '';
    let subtitle = '目标：' + (target.label || target.variable || '—');
    if (target.unit) subtitle += '（' + target.unit + '）';
    if (histEnd) subtitle += ' · 历史截至 ' + String(histEnd).replace('T', ' ').slice(0, 16);
    subtitle += ' · 预测 ' + rows.length + ' 步';
    window.MetChart.mountForecast(host, {
      id: row.id || r.id || '',
      chartData: cd,
      rows: rows,
      columns: cols,
      targetKey: (cd && cd.target) || target.key || target.variable || '',
      label: (cd && cd.label) || target.label || target.variable || '',
      unit: (cd && cd.unit !== undefined) ? cd.unit : (target.unit || ''),
      freq: (cd && cd.freq) || target.freq || 'hour',
      windowStart: (cd && cd.window_start) || null,
      title: title || '预测曲线',
      subtitle: subtitle,
      fallbackUrl: r.chart_url || ''
    });
  }

  /* ---------------- 路由与事件 ---------------- */
  async function show() {
    stopPoll();
    if (state.abort) state.abort.abort();
    state.abort = new AbortController();
    state.plan = null;
    state.currentId = null;
    state.running = false;
    state.result = null;
    state.report = null;
    const view = $('#view');
    if (!view) return;
    view.innerHTML = shell();
    const input = $('#pred-question');
    if (input) {
      input.addEventListener('keydown', function (ev) {
        if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') { ev.preventDefault(); planRequest(input.value.trim()); }
      }, { signal: state.abort.signal });
    }
    view.querySelectorAll('input[name="pred-mode"]').forEach(function (el) {
      el.checked = el.value === state.mode;
      el.addEventListener('change', function () {
        if (state.running) { el.checked = el.value === state.mode; return; }
        state.mode = pickedMode();
        state.plan = null;
        const planBox = $('#pred-plan');
        if (planBox) planBox.innerHTML = '';
      }, { signal: state.abort.signal });
    });
    view.addEventListener('click', onClick, { signal: state.abort.signal });
    await Promise.all([loadHistory(), loadCatalog()]);
    const openId = new URLSearchParams((location.hash.split('?')[1] || '')).get('id');
    if (openId) await loadPrediction(openId);
  }
  function onClick(ev) {
    const t = ev.target instanceof Element ? ev.target : null;
    if (!t) return;
    if (t.closest('#pred-result, #pred-plan, #pred-progress, [data-pred-id]')) assistantClearPageDone();
    const chip = t.closest('[data-pred-chip]');
    if (chip) {
      const input = $('#pred-question');
      if (input) input.value = chip.dataset.predChip;
      planRequest(chip.dataset.predChip);
      return;
    }
    if (t.closest('#pred-plan-btn')) {
      const input = $('#pred-question');
      planRequest((input && input.value || '').trim());
      return;
    }
    if (t.closest('#pred-run-btn')) { runRequest(); return; }
    if (t.closest('#pred-edit-question')) {
      const input2 = $('#pred-question');
      if (input2) { input2.focus(); input2.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
      return;
    }
    if (t.closest('#pred-refresh')) { loadHistory(); loadCatalog(); toast('已刷新预测记录'); return; }
    const item = t.closest('[data-pred-id]');
    if (item) { stopPoll(); state.running = false; loadPrediction(item.dataset.predId); return; }
  }

  window.addEventListener('hashchange', function () {
    const hash = location.hash || '';
    if (!/^#\/predictions/.test(hash)) {
      stopPoll();
      if (state.abort) { state.abort.abort(); state.abort = null; }
      state.running = false;
    }
  });

  window.MetPredictions = { show: show, stop: function () { stopPoll(); state.running = false; }, trainingHero: trainingHero, mdToHtml: mdToHtml };
})();
