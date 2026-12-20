'use strict';

/* =========================================================
 * v0.6 本地模型 · 数据集标签/备注/URL 可见性 · 隐私守卫 · GPU 仲裁
 * 知识库已独立为「知识库」页面（kb.js）
 * 依赖 app.js 暴露的全局 $, $$, esc, icon, api, toast, shortTime, fmtNum, fmtBytes
 * ========================================================= */
(function () {
  let st = { tab: 'local', local: null, gpu: null, calls: [], datasets: [], dsId: '', dsInfo: null,
             privacy: null, audits: [], grants: [], plan: null };

  const TABS = [
    ['local', '本地模型 / 硬件仲裁'],
    ['tags', '数据集标签（公开 / 私有）'],
    ['privacy', '隐私守卫智能体'],
  ];

  function body() { return document.getElementById('v06-body'); }
  function renderTabs() {
    return `<div class="tabs" style="margin:14px 0 14px">${TABS.map(([k, label]) =>
      `<button class="tab ${st.tab === k ? 'active' : ''}" data-v06-tab="${k}">${label}</button>`).join('')}</div>`;
  }
  function renderShell() {
    document.getElementById('view').innerHTML = `
      <div class="page-head">
        <div>
          <div class="eyebrow">LOCAL · PRIVACY · GPU</div>
          <h1>本地LLM与隐私守卫智能体</h1>
          <p>本地 LLM 只读探测 · GPU 轮次仲裁 · 数据集标签/备注/URL 可见性 · 隐私守卫与授权审计</p>
        </div>
      </div>
      ${renderTabs()}
      <div id="v06-body"><div class="empty"><span class="spinner"></span><b>正在加载能力…</b></div></div>`;
  }

  async function show() {
    renderShell();
    renderBody();
    await loadCurrent();
  }

  async function loadCurrent() {
    try {
      if (st.tab === 'local') await loadLocal();
      else if (st.tab === 'tags') await loadTags();
      else if (st.tab === 'privacy') await loadPrivacy();
    } catch (e) {
      const el = body();
      if (el) el.innerHTML = `<div class="card card-pad"><b>加载失败：</b>${esc(e.message)}</div>`;
    }
  }

  async function loadLocal() {
    const [loc, gpu, calls] = await Promise.all([
      api('/api/local-llm/status'), api('/api/gpu/status'), api('/api/local-llm/calls?limit=12'),
    ]);
    st.local = loc; st.gpu = gpu; st.calls = calls.items || [];
    renderBody();
  }
  async function loadTags() {
    const ds = await api('/api/datasets');
    st.datasets = ds.items || ds || [];
    if (!st.datasets.some(d => d.id === st.dsId)) st.dsId = st.datasets.length ? st.datasets[0].id : '';
    await loadDatasetInfo(st.dsId);
    renderBody();
  }
  async function loadDatasetInfo(id) {
    if (!id) { st.dsInfo = null; return; }
    try {
      const r = await api('/api/datasets/' + encodeURIComponent(id));
      st.dsInfo = r.dataset || null;
    } catch (e) {
      st.dsInfo = null;
    }
  }
  async function loadPrivacy() {
    const [p, a, g] = await Promise.all([
      api('/api/privacy/status'), api('/api/privacy/audits?limit=30'), api('/api/privacy/grants'),
    ]);
    st.privacy = p; st.audits = a.items || []; st.grants = g.items || [];
    renderBody();
  }

  function renderBody() {
    const el = body();
    if (!el) return;
    if (st.tab === 'local') el.innerHTML = viewLocal();
    else if (st.tab === 'tags') el.innerHTML = viewTags();
    else el.innerHTML = viewPrivacy();
    if (st.tab === 'local' && st.plan) {
      const pbox = document.getElementById('v06-plan-result');
      if (pbox) pbox.innerHTML = st.plan;
    }
  }

  /* ---------------- 本地模型 / 硬件仲裁 ---------------- */
  function holderLabel(gpu) {
    const mode = String((gpu && gpu.mode) || '').toLowerCase();
    if (mode === 'prediction') return '预测模型 · ' + ((gpu && gpu.prediction_task) || '独占租约');
    if (mode === 'llm') return '本地 LLM · 调用中' + (gpu && gpu.llm_active ? ' ×' + gpu.llm_active : '');
    return '空闲';
  }
  function viewLocal() {
    const loc = st.local || {};
    const llm = (loc.local_llm && loc.local_llm.local) || loc.local_llm || {};
    const gpu = loc.gpu || st.gpu || {};
    const sch = loc.scheduler || {};
    const g = st.gpu || llm.gpu || {};
    const server = llm.server || {};
    const stateCls = llm.available ? 'green' : (llm.reachable ? 'amber' : 'red');
    const stateLabel = llm.available ? '可用' : (llm.reachable ? '已连接·未加载' : '不可用');
    const budgets = llm.budget || {};
    const callsRows = (st.calls || []).map(c => `<tr>
      <td>${esc(c.ts || '')}</td><td>${esc(c.task || '')}</td><td>${esc(c.backend || '')}</td>
      <td>${esc(c.model || '—')}</td><td>${c.sensitive ? '私有' : '公开'}</td>
      <td><span class="badge ${c.ok ? 'green' : 'red'}">${c.ok ? '成功' : '失败'}</span></td>
      <td class="num">${c.latency_ms || 0} ms</td><td>${esc((c.error || c.fallback || '').slice(0, 80))}</td></tr>`).join('');
    const planRounds = st.plan ? st.plan : '';
    return `
      <div class="v06-grid">
        <div class="card card-pad">
          <div class="v06-card-title">${icon('cpu')} 本地 LLM 状态</div>
          <div class="v06-kv"><span>状态</span><b><span class="badge ${stateCls}">${stateLabel}</span></b></div>
          <div class="v06-kv"><span>服务地址</span><b class="mono">${esc(llm.base_url || '—')}</b></div>
          <div class="v06-kv"><span>已加载模型</span><b>${esc(llm.model || '—')}</b></div>
          <div class="v06-kv"><span>可用模型</span><b>${esc((llm.models || []).join(' / ') || '—')}</b></div>
          <div class="v06-kv"><span>服务进程</span><b>${esc(server.status || '—')} · 端口 ${esc(server.port || '—')}</b></div>
          <div class="v06-kv"><span>上次加载耗时</span><b>${(server.loadMs || server.load_ms) ? ((server.loadMs || server.load_ms) / 1000).toFixed(1) + ' s' : (llm.load_seconds_estimate || '—') + ' s（估算）'}</b></div>
          <div class="v06-kv"><span>显存估算</span><b>${llm.vram_mb_estimate ? Math.round(llm.vram_mb_estimate) + ' MB' : '—'}</b></div>
          <div class="v06-kv"><span>预算</span><b>${budgets.vramBudgetMb ? budgets.vramBudgetMb + ' MB' : '自动'}</b></div>
          <div class="v06-kv"><span>用途约束</span><b>${esc(llm.purpose || 'private_data_only')}</b></div>
          <div class="flex" style="gap:8px;margin-top:12px;flex-wrap:wrap">
            <button class="btn sm primary" data-v06-action="refresh">${icon('refresh')}刷新状态</button>
          </div>
          <div class="form-hint" style="margin-top:10px">本系统平时只读探测并调用“已经加载好”的本地模型，<b>不自动启动、加载或卸载本机 LLM 插件/模型</b>（由本地 LLM 插件自行管理，避免与预测模型抢 GPU）；只有用户在智能助手设置里点击「按策略加载本地基座」时，才会请求插件加载所选模型。私有数据只走本地模型；本地模型未加载或不可用时自动回退到抽取式/算法式结果，不因模型不可用中断任务。</div>
        </div>

        <div class="card card-pad">
          <div class="v06-card-title">${icon('layers')} GPU 与轮次仲裁</div>
          <div class="v06-kv"><span>GPU</span><b>${esc(g.gpu_name || g.name || '—')}</b></div>
          <div class="v06-kv"><span>显存 已用 / 空闲 / 总量</span><b>${(g.used_vram_mb ?? g.usedMb ?? 0)} / ${(g.free_vram_mb ?? g.freeMb ?? 0)} / ${(g.total_vram_mb ?? g.totalMb ?? 0)} MB</b></div>
          <div class="v06-kv"><span>利用率</span><b>${(g.gpu_util ?? g.util) === undefined || (g.gpu_util ?? g.util) === null ? '—' : (g.gpu_util ?? g.util) + '%'}</b></div>
          <div class="v06-kv"><span>当前持卡方</span><b>${esc(holderLabel(gpu))}</b></div>
          <div class="v06-kv"><span>切换成本</span><b>装载 ${sch.defaults ? sch.defaults.load_seconds : '—'} s · 卸载 ${sch.defaults ? sch.defaults.unload_seconds : '—'} s</b></div>
          <div class="v06-kv"><span>决策规则</span><b>优先级 + 紧急度 + 剩余轮次，对比切换时间与任务收益</b></div>
          <div class="form-hint" style="margin-top:8px"><b>当前持卡方</b>指此刻占用 GPU 的租约持有者：预测模型（独占租约）、本地 LLM（共享租约）或空闲。同一时间只允许一类任务持卡，另一类按优先级、等待成本与切换耗时排队。本系统不自动启停、卸载或装回本地 LLM 插件；如果外部本地模型已在运行并占用显存，预测会在结果中给出显存提示，由你决定是否手动释放。</div>
          <div class="field" style="margin-top:10px"><label for="v06-plan-input">轮次规划：任务清单（JSON）</label>
            <textarea id="v06-plan-input" style="min-height:84px;font-family:monospace;font-size:11.5px">[{"id":"pred-1","kind":"prediction","priority":8,"vram_mb":1200,"est_seconds":180,"urgency":"normal"},{"id":"llm-1","kind":"llm","priority":7,"vram_mb":6500,"est_seconds":30,"urgency":"immediate"}]</textarea></div>
          <button class="btn sm primary" data-v06-action="gpu-plan">${icon('play')}计算本轮调度顺序</button>
          <div id="v06-plan-result" style="margin-top:10px">${planRounds}</div>
        </div>
      </div>

      <div class="card card-pad" style="margin-top:14px">
        <div class="v06-card-title">${icon('clock')} 最近的模型调用（local / cloud / fallback）</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>时间</th><th>任务</th><th>后端</th><th>模型</th><th>数据</th><th>结果</th><th class="num">耗时</th><th>说明</th></tr></thead>
          <tbody>${callsRows || '<tr><td colspan="8" style="color:var(--muted)">暂无调用记录</td></tr>'}</tbody>
        </table></div>
      </div>`;
  }

  function renderPlanHtml(r) {
    if (!r || !r.rounds) return `<span class="small muted">${esc(JSON.stringify(r))}</span>`;
    const rows = r.rounds.map(x => `<tr>
      <td>${x.index}</td><td>${esc(x.kind || x.model || '')}</td><td>${esc((x.task_ids || []).join(', '))}</td>
      <td class="num">${x.switch_seconds === undefined ? '—' : Number(x.switch_seconds).toFixed(1) + ' s'}</td>
      <td>${esc(x.reason || x.note || '')}</td></tr>`).join('');
    return `<div class="table-wrap"><table class="table">
      <thead><tr><th>轮次</th><th>模型类型</th><th>任务</th><th class="num">切换代价</th><th>原因</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
      <div class="xsmall muted" style="margin-top:6px">模型当前的加载状态（取 plan 输出 ${esc(String(r.mode || ''))}）会改变切换代价与首轮选择。</div>`;
  }

  /* ---------------- 标签 / 数据集信息 ---------------- */
  function renderDatasetEditor(ds) {
    const picker = `<div class="field" style="max-width:460px;margin-bottom:0"><label for="v06-ds-id">选择数据集</label>
      <select id="v06-ds-id">${st.datasets.map(d => `<option value="${esc(d.id)}" ${d.id === st.dsId ? 'selected' : ''}>${esc(d.name || d.id)}</option>`).join('') || '<option value="">暂无数据集</option>'}</select></div>`;
    if (!ds) {
      return `<div class="card card-pad">
        <div class="v06-card-title">${icon('database')} 数据集信息</div>
        ${picker}
        <div class="empty" style="padding:18px 0"><b>暂无数据集</b></div>
      </div>`;
    }
    let vars = [];
    try { vars = Array.isArray(ds.variables) ? ds.variables : JSON.parse(ds.variables_json || '[]'); } catch (e) { vars = []; }
    const tagVis = ds.sensitivity === 'public' ? 'public' : 'private';
    const urlVis = ds.url_visibility === 'public' ? 'public' : 'private';
    const infoRows = [
      ['名称', esc(ds.name || '—')],
      ['ID', `<span class="mono" style="font-size:11px;word-break:break-all">${esc(ds.id || '—')}</span>`],
      ['状态', esc(ds.status || '—')],
      ['格式', esc(ds.format || '—')],
      ['适配器', `<span class="mono">${esc(ds.adapter || '—')}</span>`],
      ['来源', esc(ds.source || '—')],
      ['许可证', esc(ds.license || 'unknown')],
      ['数据行数', ds.rows === null || ds.rows === undefined ? '归档' : fmtNum(ds.rows) + ' 行'],
      ['大小', fmtBytes(ds.size_bytes || 0)],
      ['字段数', vars.length + ' 个'],
      ['时间覆盖', esc((ds.time_start || '—') + ' ~ ' + (ds.time_end || '—'))],
      ['质量分', ds.quality_score === null || ds.quality_score === undefined ? '—' : Number(ds.quality_score).toFixed(1)],
      ['创建时间', esc(shortTime(ds.created_at))],
      ['更新时间', esc(shortTime(ds.updated_at))],
      ['SHA-256', `<span class="mono" style="font-size:10.5px;word-break:break-all">${esc(ds.sha256 || '—')}</span>`],
    ].map(([k, v]) => `<div class="v06-kv${k === 'SHA-256' ? ' v06-kv-wide' : ''}"><span>${k}</span><b>${v}</b></div>`).join('');
    return `
      <div class="card card-pad">
        <div class="v06-card-title">${icon('database')} 数据集信息</div>
        ${picker}
        <div class="v06-ds-info">${infoRows}</div>
        <div class="v06-card-title" style="margin-top:16px;margin-bottom:10px">${icon('file')} 可修改信息</div>
        <div class="v06-ds-edit">
          <div class="field v06-ds-tag-field"><label for="v06-ds-tag">标签</label><select id="v06-ds-tag">
            <option value="public" ${tagVis === 'public' ? 'selected' : ''}>公开 · 可被其他智能体使用</option>
            <option value="private" ${tagVis === 'private' ? 'selected' : ''}>私有（仅本地模型可用）</option>
          </select></div>
          <div class="field"><label for="v06-ds-note">备注</label><textarea id="v06-ds-note" placeholder="数据内容、时间范围、用途等" style="min-height:60px">${esc(ds.description || '')}</textarea></div>
          <div class="v06-ds-inline">
            <div class="field v06-ds-vis-field"><label for="v06-ds-url-vis">URL 可见性</label><select id="v06-ds-url-vis">
              <option value="public" ${urlVis === 'public' ? 'selected' : ''}>公开（可随公开信息展示）</option>
              <option value="private" ${urlVis === 'private' ? 'selected' : ''}>私有（仅本机可见）</option>
            </select></div>
            <div class="field v06-ds-url-field"><label for="v06-ds-url">URL</label><input id="v06-ds-url" placeholder="https://..." value="${esc(ds.source_url || '')}"></div>
          </div>
          <div class="v06-ds-actions">
            <button type="button" class="btn sm primary" data-v06-action="ds-save">${icon('check')}保存修改</button>
            <button type="button" class="btn sm danger" data-v06-action="ds-delete" data-id="${esc(ds.id)}" data-name="${esc(ds.name || ds.id)}" data-source="${esc(ds.source || '')}" title="从数据目录删除此数据集">${icon('trash')}删除数据集</button>
          </div>
        </div>
        <div class="form-hint" style="margin-top:8px">保存后立即更新：标签（公开/私有）、备注、URL 与 URL 可见性；标签变更会同步影响私有数据访问与公开信息中的显示。</div>
      </div>`;
  }

  function viewTags() {
    const ds = st.dsInfo || st.datasets.find(d => d.id === st.dsId) || null;
    return renderDatasetEditor(ds);
  }

  /* ---------------- 隐私守卫 ---------------- */
  function viewPrivacy() {
    const p = st.privacy || {};
    const pv = p.privacy || {};
    const counts = pv.counts || {};
    const auditRows = (st.audits || []).map(a => `<tr>
      <td>${esc(shortTime(a.created_at || a.ts))}</td><td>${esc(a.requester || '')}</td>
      <td>${esc((a.resource_type || '') + ':' + (a.resource_id || ''))}</td><td>${esc(a.action || '')}</td>
      <td><span class="badge ${a.decision === 'allow' ? 'green' : (a.decision === 'mask' ? 'amber' : 'red')}">${esc(a.decision || '')}</span></td>
      <td>${esc(a.policy || '')}</td><td>${esc(a.model_used || '—')}</td><td>${esc((a.reason || '').slice(0, 90))}</td></tr>`).join('');
    const grantRows = (st.grants || []).map(g => `<tr>
      <td>${esc(g.agent || '')}</td><td>${esc((g.resource_type || '') + ':' + (g.resource_id || ''))}</td>
      <td>${esc(g.mode || '')}</td><td>${esc(g.expires_at || '永久')}</td>
      <td><button class="btn sm danger" data-v06-action="revoke" data-agent="${esc(g.agent)}"
        data-rtype="${esc(g.resource_type)}" data-rid="${esc(g.resource_id)}">撤销</button></td></tr>`).join('');
    return `
      <div class="v06-grid">
        <div class="card card-pad">
          <div class="v06-card-title">${icon('shield')} 隐私守卫状态</div>
          <div class="v06-kv"><span>本地模型</span><b><span class="badge ${pv.local_llm_available ? 'green' : 'amber'}">${pv.local_llm_available ? '可用' : '不可用（回退策略）'}</span></b></div>
          <div class="v06-kv"><span>私有数据集</span><b>${pv.private_datasets || 0}</b></div>
          <div class="v06-kv"><span>有效授权</span><b>${pv.active_grants || 0}</b></div>
          <div class="v06-kv"><span>历史决策</span><b>${Object.keys(counts).map(k => esc(k) + ':' + counts[k]).join(' · ') || '—'}</b></div>
          <div class="form-hint" style="margin-top:8px">${esc(pv.policy || '')}</div>
          <div class="form-hint">隐私守卫是常驻裁决服务：其他智能体请求私有资源时，护卫生成裁决并写审计；可读则只下发遮盖后的统一标识/公开标签版本。无需配置即可生效，仅在选择“遮盖后可见/完整可见”并需要临时放开时，在此授予授权。</div>
          <div class="flex" style="gap:8px;margin-top:10px;flex-wrap:wrap">
            <button class="btn sm" data-v06-action="pv-refresh">${icon('refresh')}刷新状态</button>
          </div>
        </div>
        <div class="card card-pad">
          <div class="v06-card-title">${icon('check')} 授予 / 撤销临时授权</div>
          <div class="field-row">
            <div class="field"><label for="v06-g-agent">智能体</label><input id="v06-g-agent" placeholder="analyst-other"></div>
            <div class="field"><label for="v06-g-rtype">资源类型</label><select id="v06-g-rtype"><option value="dataset">dataset</option><option value="kb">kb</option><option value="task">task</option></select></div>
            <div class="field"><label for="v06-g-rid">资源 ID</label><input id="v06-g-rid"></div>
            <div class="field"><label for="v06-g-mode">模式</label><select id="v06-g-mode"><option value="mask">mask · 遮盖后可见</option><option value="full">full · 完整可见</option></select></div>
          </div>
          <button class="btn sm" data-v06-action="grant">${icon('plus')}授予</button>
          <div class="form-hint" style="margin-top:8px">默认策略：公开资源放行；所有者放行；含云端外发的请求拒绝；无授权时私有资源仅下发遮盖后的统一标识/公开标签版本。授权可在下方“当前授权”中随时撤销。</div>
        </div>
      </div>

      <div class="card card-pad" style="margin-top:14px">
        <div class="v06-card-title">${icon('clock')} 隐私审计记录（最近 30 条）</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>时间</th><th>请求方</th><th>资源</th><th>动作</th><th>裁决</th><th>策略</th><th>模型</th><th>原因</th></tr></thead>
          <tbody>${auditRows || '<tr><td colspan="8" style="color:var(--muted)">暂无审计记录</td></tr>'}</tbody>
        </table></div>
      </div>
      <div class="card card-pad" style="margin-top:14px">
        <div class="v06-card-title">${icon('check')} 当前授权</div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>智能体</th><th>资源</th><th>模式</th><th>到期</th><th>操作</th></tr></thead>
          <tbody>${grantRows || '<tr><td colspan="5" style="color:var(--muted)">暂无授权</td></tr>'}</tbody>
        </table></div>
      </div>`;
  }

  /* ---------------- 事件 ---------------- */
  document.addEventListener('click', function (e) {
    const tab = e.target.closest('[data-v06-tab]');
    if (tab) {
      st.tab = tab.dataset.v06Tab;
      st.plan = null;
      renderShell();
      renderTabsIndicator();
      renderBody();
      loadCurrent();
      return;
    }
    const btn = e.target.closest('[data-v06-action]');
    if (!btn) return;
    const act = btn.dataset.v06Action;
    if (act === 'refresh') loadLocal();
    else if (act === 'gpu-plan') gpuPlan();
    else if (act === 'ds-save') dsSave(btn);
    else if (act === 'ds-delete' && window.MetDeleteDataset) {
      window.MetDeleteDataset({ id: btn.dataset.id || '', name: btn.dataset.name || '', source: btn.dataset.source || '' });
    }
    else if (act === 'pv-refresh') loadPrivacy();
    else if (act === 'grant') grantCreate(btn);
    else if (act === 'revoke') { revokeGrant(btn.dataset.agent, btn.dataset.rtype, btn.dataset.rid); }
  });

  document.addEventListener('change', function (e) {
    if (e.target && e.target.id === 'v06-ds-id') {
      st.dsId = e.target.value || '';
      loadDatasetInfo(st.dsId).then(renderBody);
    }
  });

  function renderTabsIndicator() {
    $$('[data-v06-tab]').forEach(b => b.classList.toggle('active', b.dataset.v06Tab === st.tab));
  }
  function val(id) { const el = document.getElementById(id); return el ? (el.value || '').trim() : ''; }
  function busy(btn, on, label) {
    if (!btn) return;
    btn.disabled = on;
    if (on) { btn.dataset.old = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span> ' + esc(label || '处理中…'); }
    else if (btn.dataset.old) { btn.innerHTML = btn.dataset.old; }
  }

  async function gpuPlan() {
    const box = document.getElementById('v06-plan-result');
    let tasks;
    try { tasks = JSON.parse(val('v06-plan-input') || '[]'); }
    catch (e) { toast('任务清单不是合法 JSON', 'err'); return; }
    try {
      const r = await api('/api/gpu/plan', { method: 'POST', body: JSON.stringify({ tasks }) });
      st.plan = renderPlanHtml(r);
      if (box) box.innerHTML = st.plan;
    } catch (e) { toast('规划失败：' + e.message, 'err'); }
  }

  async function dsSave(btn) {
    const id = st.dsId || val('v06-ds-id');
    if (!id) { toast('请选择数据集', 'err'); return; }
    busy(btn, true, '保存中…');
    try {
      await api('/api/datasets/' + encodeURIComponent(id) + '/meta', { method: 'PATCH', body: JSON.stringify({
        tag: val('v06-ds-tag') || 'private',
        note: val('v06-ds-note'),
        url: val('v06-ds-url'),
        url_visibility: val('v06-ds-url-vis') || 'private',
      }) });
      toast('数据集信息已保存', 'ok');
      await loadTags();
    } catch (e) { toast('保存失败：' + e.message, 'err'); busy(btn, false); }
  }

  async function grantCreate(btn) {
    const agent = val('v06-g-agent'); const rid = val('v06-g-rid');
    if (!agent || !rid) { toast('请填写智能体与资源 ID', 'err'); return; }
    busy(btn, true, '授权中…');
    try {
      await api('/api/privacy/grants', { method: 'POST', body: JSON.stringify({ agent, resource_type: val('v06-g-rtype') || 'dataset', resource_id: rid, mode: val('v06-g-mode') || 'mask' }) });
      toast('已授权', 'ok'); await loadPrivacy();
    } catch (e) { toast('授权失败：' + e.message, 'err'); busy(btn, false); }
  }
  async function revokeGrant(agent, rtype, rid) {
    try { await api('/api/privacy/revoke', { method: 'POST', body: JSON.stringify({ agent, resource_type: rtype, resource_id: rid }) }); toast('已撤销授权', 'ok'); await loadPrivacy(); }
    catch (e) { toast('撤销失败：' + e.message, 'err'); }
  }

  window.MetV06 = { show };
})();
