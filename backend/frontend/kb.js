'use strict';

/* =========================================================
 * v0.7 知识库（独立页面）
 * 公开 / 私有知识文档 · 上传与可见性管理 · 问答 · 摘要 · 相似任务 · 审计
 * 依赖 app.js 暴露的全局 $, $$, esc, icon, api, toast, shortTime
 * ========================================================= */
(function () {
  const state = {
    stats: null, docs: [], audit: [], tasks: [],
    filter: 'all', search: '',
    form: newForm(),
    ask: null, sum: null, sim: null,
    error: '',
  };

  const VIS_LABEL = { public: '公开', private: '私有' };
  const SOURCE_LABEL = { manual: '手动录入', upload: '上传文件', report: '报告归档', system: '系统' };
  const ACTION_LABEL = {
    'doc.create': '新增', 'doc.update': '编辑', 'doc.visibility': '改可见性',
    'doc.delete': '删除', 'doc.archive': '归档',
  };
  const TASK_STATUS = {
    queued: ['排队中', 'gray'], running: ['协作中', 'amber'], completed: ['已完成', 'green'],
    failed: ['失败', 'red'], created: ['已创建', 'gray'], cancelled: ['已取消', 'gray'], skipped: ['已跳过', 'gray'],
  };
  const KB_EXTS = ['.txt', '.md', '.markdown', '.csv', '.tsv', '.json', '.jsonl', '.log', '.yaml', '.yml', '.xml', '.html', '.htm'];
  const KB_MAX = 8 * 1024 * 1024;

  function newForm() { return { mode: 'create', id: '', title: '', tags: '', visibility: 'private', content: '' }; }

  function backendBadge(b) {
    const map = { local: ['本地模型', 'green'], cloud: ['云端模型', 'blue'], extractive: ['抽取式回退', 'amber'] };
    const [label, cls] = map[b] || [b || '—', 'gray'];
    return `<span class="badge ${cls}">${esc(label)}</span>`;
  }
  function routeBadge(res) {
    const sensitive = res.route === 'local_only' || res.local_only || res.sensitive;
    return sensitive ? `<span class="badge amber">仅本地 / 私有路由</span>` : `<span class="badge green">公开可云端</span>`;
  }
  function visTag(v) {
    return v === 'public' ? '<span class="badge green">公开</span>' : '<span class="badge gray">私有</span>';
  }

  function assistantTask(label) {
    const ref = window.MetAssistant;
    const key = 'kb-' + Date.now() + '-' + Math.random().toString(36).slice(2);
    if (ref && ref.beginTask) ref.beginTask(key, label);
    return function () { if (ref && ref.endTask) ref.endTask(key); };
  }

  /* ---------------- 数据加载 ---------------- */
  async function loadAll() {
    const [stats, docs, audit, tasks] = await Promise.all([
      api('/api/kb/stats'), api('/api/kb/docs?limit=300'), api('/api/kb/audit?limit=30'), api('/api/tasks?limit=12'),
    ]);
    state.stats = stats || {};
    state.docs = docs.items || [];
    state.audit = audit.items || [];
    state.tasks = tasks.items || [];
  }

  async function show() {
    // 立即交付页面：已有内容直接沿用，首次进入用空态/占位值画出完整编辑与问答界面。
    // 列表数据在后台并行加载完成后只做一次原地刷新，不再让整页停在加载提示上。
    render();
    try {
      await loadAll();
      state.error = '';
    } catch (e) {
      state.error = e.message || '请稍后重试';
    }
    if (window.state && window.state.route && window.state.route.view !== 'kb') return;
    if (!$('#view') || !$('#view').querySelector('.kb-grid')) return;
    if (state.error) {
      const current = $('#view');
      if (current && current.querySelector('.kb-grid')) {
        render();
        return;
      }
      return;
    }
    render();
  }

  async function refresh(keepScroll = true) {
    const y = window.scrollY;
    try { await loadAll(); } catch (e) { toast('刷新失败：' + e.message, 'err'); return; }
    render();
    if (keepScroll) window.scrollTo({ top: y });
  }

  /* ---------------- 页面渲染 ---------------- */
  function render() {
    const s = state.stats || {};
    $('#view').innerHTML = `
      <div class="page-head">
        <div>
          <div class="eyebrow">KNOWLEDGE BASE</div>
          <h1>知识库</h1>
          <p>公开 / 私有知识文档独立管理 · 上传文本文件 · 修改标签与可见性 · 问答与摘要 · 历史任务相似检索 · 全程审计。私有内容只走本地模型或抽取式回退，公开内容云端优先。</p>
        </div>
      </div>
      ${state.error ? `<div class="error-box" style="margin-bottom:12px">部分知识库数据暂未载入：${esc(state.error)}，可以直接重试或稍后刷新页面。</div>` : ''}

      <div class="kb-stats">
        ${statCard('文档总数', s.total, 'file', '')}
        ${statCard('公开文档', s.public, 'layers', 'green')}
        ${statCard('私有文档', s.private, 'shield', 'amber')}
        ${statCard('检索分块', s.chunks, 'database', 'blue')}
      </div>
      <div class="card card-pad kb-rule-note">
        <b>路由与可见性规则：</b>上传默认<b>私有</b>、公开需在保存或列表中显式确认；命中含私有文档（或带对话历史）的问题只走<b>本地模型</b>，本地不可用时回退<b>抽取式</b>；全部命中公开文档的问题<b>云端优先、本地兜底、最后抽取式</b>。公开文档可进入云端上下文；可见性、正文、标签的每次修改都会立即生效并写入下方审计。报告自动归档的文档默认继承来源数据集的公开/私有标签，也可在此修改。
      </div>

      <div class="kb-grid">
        <div class="card card-pad" id="kb-editor-card">
          <div class="kb-card-title">${icon('file')} <span id="kb-editor-title">${state.form.mode === 'edit' ? '编辑知识文档' : '新增知识文档'}</span></div>
          <div class="field">
            <label for="kb-file">从文件读取正文（可选）</label>
            <div class="kb-file-row">
              <input type="file" id="kb-file" accept="${KB_EXTS.join(',')}">
              <span class="xsmall muted">支持 ${KB_EXTS.join(' / ')} · 单文件 ≤ 8MB · UTF-8 / GB18030</span>
            </div>
          </div>
          <div class="field-row">
            <div class="field"><label for="kb-title">标题</label><input id="kb-title" placeholder="例如：2024 夏季高温分析笔记" value="${esc(state.form.title)}"></div>
            <div class="field"><label for="kb-vis">可见性</label><select id="kb-vis">
              <option value="private" ${state.form.visibility !== 'public' ? 'selected' : ''}>私有（仅本地模型可用，默认）</option>
              <option value="public" ${state.form.visibility === 'public' ? 'selected' : ''}>公开（允许其他智能体与云端使用）</option>
            </select></div>
          </div>
          <div class="field"><label for="kb-tags">标签（逗号分隔，可选）</label><input id="kb-tags" placeholder="例如：高温, 武汉, 2024" value="${esc(state.form.tags)}"></div>
          <div class="field"><label for="kb-content">正文</label><textarea id="kb-content" class="kb-content" placeholder="粘贴报告、笔记、业务规则等文本，或从上方选择文本文件读取…">${esc(state.form.content)}</textarea></div>
          <div class="flex" style="gap:8px;flex-wrap:wrap">
            <button class="btn sm primary" data-kb-action="save">${icon('check')}${state.form.mode === 'edit' ? '保存修改' : '存入知识库'}</button>
            ${state.form.mode === 'edit' ? `<button class="btn sm" data-kb-action="cancel-edit">取消编辑</button>` : ''}
            <button class="btn sm ghost" data-kb-action="reset">清空</button>
          </div>
          <div class="form-hint" style="margin-top:8px">修改可见性、标签、标题或正文后保存，立即对检索、问答与云端路由生效；每次变更写入审计（不记录正文）。</div>
        </div>

        <div class="card card-pad">
          <div class="kb-card-title">${icon('search')} 知识库问答</div>
          <div class="field"><label for="kb-ask-q">问题</label><input id="kb-ask-q" placeholder="例如：武汉 2024 夏季高温有什么特征？"></div>
          <div class="flex" style="gap:10px;align-items:center;flex-wrap:wrap">
            <button class="btn sm primary" data-kb-action="ask">${icon('send')}提问</button>
            <label class="kb-check"><input type="checkbox" id="kb-ask-llm" checked> 使用模型生成回答</label>
          </div>
          <div class="form-hint" style="margin-top:6px">先在知识库中检索片段；模型可用时生成回答并标注引用来源；模型不可用时回退抽取式。未勾选时直接抽取式。</div>
          <div id="kb-ask-result" class="kb-result-box">${renderAsk()}</div>
        </div>
      </div>

      <div class="kb-grid">
        <div class="card card-pad">
          <div class="kb-card-title">${icon('report')} 文档 / 文本摘要</div>
          <div class="field"><label for="kb-sum-doc">选择知识文档（可选）</label><select id="kb-sum-doc">
            <option value="">— 不使用文档，直接读取下方文本 —</option>
            ${state.docs.map(d => `<option value="${esc(d.id)}">${esc(d.title)}（${VIS_LABEL[d.visibility] || d.visibility}）</option>`).join('')}
          </select></div>
          <div class="field"><label for="kb-sum-text">文本（可选，粘贴要摘要的内容）</label><textarea id="kb-sum-text" class="kb-content" style="min-height:96px" placeholder="选择上方文档，或在这里粘贴文本"></textarea></div>
          <div class="form-hint" style="margin-bottom:8px">按文档可见性判断路由：公开文档云端优先、私有文档仅本地；本地模型不可用时回退抽取式。粘贴文本默认按私有处理。</div>
          <button class="btn sm primary" data-kb-action="summarize">${icon('sparkles')}生成摘要</button>
          <div id="kb-sum-result" class="kb-result-box">${renderSum()}</div>
        </div>

        <div class="card card-pad">
          <div class="kb-card-title">${icon('clock')} 历史任务相似检索</div>
          <div class="field"><label for="kb-sim-q">任务描述</label><input id="kb-sim-q" placeholder="例如：武汉 2024 年夏季高温过程分析"></div>
          <div class="flex" style="gap:10px;align-items:center;flex-wrap:wrap">
            <button class="btn sm primary" data-kb-action="sim">${icon('search')}检索相似历史任务</button>
            <label class="kb-check"><input type="checkbox" id="kb-sim-llm" checked> 使用本地模型总结相似性</label>
          </div>
          <div class="form-hint" style="margin-top:6px">本地词面检索最近 300 个任务；勾选后尝试用本地模型给出可复用的结论与做法（不可用时仅返回检索结果）。范围见下方「最近任务」。</div>
          <div id="kb-sim-result" class="kb-result-box">${renderSim()}</div>
        </div>
      </div>

      <div class="card card-pad" style="margin-top:14px">
        <div class="kb-card-head">
          <div class="kb-card-title" style="margin-bottom:0">${icon('file')} 文档管理</div>
          <div class="kb-filter">
            <button class="btn sm ${state.filter === 'all' ? 'primary' : 'ghost'}" data-kb-action="filter" data-filter="all">全部 ${state.docs.length}</button>
            <button class="btn sm ${state.filter === 'public' ? 'primary' : 'ghost'}" data-kb-action="filter" data-filter="public">公开 ${s.public || 0}</button>
            <button class="btn sm ${state.filter === 'private' ? 'primary' : 'ghost'}" data-kb-action="filter" data-filter="private">私有 ${s.private || 0}</button>
            <div class="search-box">${icon('search')}<input id="kb-search" placeholder="搜索标题 / 标签 / 来源" value="${esc(state.search)}" autocomplete="off"></div>
          </div>
        </div>
        <div id="kb-doc-table">${renderDocTable()}</div>
      </div>

      <div class="kb-grid" style="margin-top:14px">
        <div class="card card-pad">
          <div class="kb-card-title">${icon('layers')} 最近任务（检索范围，最近 12 条）</div>
          <div class="table-wrap">
            <table class="table">
              <thead><tr><th>任务</th><th>状态</th><th>时间</th></tr></thead>
              <tbody>${state.tasks.map(t => {
                const st = TASK_STATUS[t.status] || [t.status || '—', 'gray'];
                return `<tr><td>${esc(t.title || t.question || t.id)}</td><td><span class="badge ${st[1]}">${esc(st[0])}</span></td><td>${esc(shortTime(t.created_at))}</td></tr>`;
              }).join('') || '<tr><td colspan="3" style="color:var(--muted)">暂无任务</td></tr>'}</tbody>
            </table>
          </div>
        </div>
        <div class="card card-pad">
          <div class="kb-card-title">${icon('shield')} 知识库审计（最近 30 条）</div>
          <div class="table-wrap">
            <table class="table">
              <thead><tr><th>时间</th><th>操作者</th><th>动作</th><th>文档</th><th>可见性变化</th><th>详情</th></tr></thead>
              <tbody>${renderAuditRows()}</tbody>
            </table>
          </div>
        </div>
      </div>`;
  }

  function statCard(label, value, ico, cls) {
    return `<div class="card kb-stat"><div class="kb-stat-ico ${cls || ''}">${icon(ico)}</div>
      <div><div class="kb-stat-val">${value === null || value === undefined ? '—' : fmtNum(value, 0)}</div>
      <div class="kb-stat-label">${label}</div></div></div>`;
  }

  function renderAuditRows() {
    return state.audit.map(a => {
      const det = a.detail || {};
      const detailText = Object.keys(det).length ? JSON.stringify(det).slice(0, 120) : '';
      const change = (a.visibility_before || a.visibility_after)
        ? `${esc(VIS_LABEL[a.visibility_before] || a.visibility_before || '—')} → ${esc(VIS_LABEL[a.visibility_after] || a.visibility_after || '—')}` : '—';
      return `<tr>
        <td>${esc(shortTime(a.ts || a.created_at))}</td>
        <td>${esc(a.actor || 'user')}</td>
        <td>${esc(ACTION_LABEL[a.action] || a.action || '—')}</td>
        <td class="mono" style="font-size:11px">${esc(a.doc_id || '—')}</td>
        <td>${change}</td>
        <td class="xsmall muted">${esc(detailText)}</td>
      </tr>`;
    }).join('') || '<tr><td colspan="6" style="color:var(--muted)">暂无审计记录</td></tr>';
  }

  /* ---------------- 文档管理表 ---------------- */
  function filteredDocs() {
    const f = state.filter;
    const q = state.search.trim().toLowerCase();
    return state.docs.filter(d => {
      if (f !== 'all' && (d.visibility || 'private') !== f) return false;
      if (!q) return true;
      const tags = Array.isArray(d.tags) ? d.tags : [];
      return [d.title, d.id, d.source, d.owner, tags.join(' ')].some(x => String(x || '').toLowerCase().includes(q));
    });
  }
  function renderDocTable() {
    const rows = filteredDocs();
    if (!rows.length) return `<div class="empty" style="padding:22px 0"><b>暂无文档</b><span>用上方表单新增或上传文本文件；报告归档也会在这里出现。</span></div>`;
    return `<div class="table-wrap"><table class="table">
      <thead><tr><th>标题</th><th>可见性</th><th>标签</th><th class="num">分块</th><th>来源</th><th>更新时间</th><th>操作</th></tr></thead>
      <tbody>${rows.map(d => {
        const tags = Array.isArray(d.tags) ? d.tags : [];
        const vis = (d.visibility || 'private') === 'public' ? 'public' : 'private';
        return `<tr>
          <td><b>${esc(d.title || '未命名文档')}</b><div class="xsmall muted mono">${esc(d.id || '')}${d.dataset_id ? ' · 数据集 ' + esc(d.dataset_id) : ''}</div></td>
          <td><select class="kb-row-vis ${vis === 'public' ? 'is-public' : 'is-private'}" data-id="${esc(d.id)}" data-orig="${vis}" aria-label="可见性" title="切换后立即生效并写入审计">
            <option value="private" ${vis === 'private' ? 'selected' : ''}>私有</option>
            <option value="public" ${vis === 'public' ? 'selected' : ''}>公开</option>
          </select></td>
          <td>${tags.length ? tags.map(t => `<span class="tag">${esc(t)}</span>`).join(' ') : '<span class="muted">—</span>'}</td>
          <td class="num">${d.chunk_count ?? '—'}</td>
          <td>${esc(SOURCE_LABEL[d.source] || d.source || '—')}</td>
          <td>${esc(shortTime(d.updated_at))}</td>
          <td><div class="flex" style="gap:4px;flex-wrap:wrap">
            <button class="btn sm ghost" data-kb-action="edit" data-id="${esc(d.id)}">${icon('file')}编辑</button>
            <button class="btn sm ghost" data-kb-action="sum" data-id="${esc(d.id)}">${icon('sparkles')}摘要</button>
            <button class="btn sm danger" data-kb-action="del" data-id="${esc(d.id)}">${icon('trash')}删除</button>
          </div></td>
        </tr>`;
      }).join('')}</tbody>
    </table></div>`;
  }

  /* ---------------- 结果区 ---------------- */
  function renderAsk() {
    const r = state.ask;
    if (!r) return '';
    const sources = (r.sources || []).map(s => `<span class="kb-src">${esc(s.title || s.doc_id)} ${visTag(s.visibility)} <span class="muted xsmall">${s.score === undefined ? '' : 'score ' + s.score}</span></span>`).join('');
    return `<div class="kb-result">
      <div class="kb-badges">${backendBadge(r.backend)} ${routeBadge(r)}${r.model ? `<span class="xsmall muted">${esc(r.model)}</span>` : ''}</div>
      ${r.fallback ? `<div class="xsmall" style="color:var(--warn);margin-top:4px">${esc(r.fallback)}</div>` : ''}
      <div class="kb-answer">${esc(r.answer || '').replace(/\n/g, '<br>')}</div>
      ${sources ? `<div class="kb-srcs">引用：${sources}</div>` : '<div class="xsmall muted">未命中知识库片段，可先新增或上传文档。</div>'}
    </div>`;
  }
  function renderSum() {
    const r = state.sum;
    if (!r) return '';
    return `<div class="kb-result">
      <div class="kb-badges">${backendBadge(r.backend)} ${r.sensitive ? '<span class="badge amber">私有 / 仅本地</span>' : '<span class="badge green">公开可云端</span>'}${r.model ? `<span class="xsmall muted">${esc(r.model)}</span>` : ''}</div>
      ${r.fallback ? `<div class="xsmall" style="color:var(--warn);margin-top:4px">${esc(r.fallback)}</div>` : ''}
      <div class="kb-answer">${esc(r.summary || '').replace(/\n/g, '<br>')}</div>
    </div>`;
  }
  function renderSim() {
    const r = state.sim;
    if (!r) return '';
    const hits = (r.hits || []).map(h => `<div class="kb-hit">
      <div><b>${esc(h.title || '未命名任务')}</b> <span class="xsmall muted">${esc(h.task_id || '')} · ${esc(shortTime(h.created_at))} · score ${h.score ?? '—'}</span></div>
      <div class="xsmall muted">${esc((h.snippet || h.question || '').slice(0, 160))}</div>
    </div>`).join('');
    return `<div class="kb-result">
      <div class="kb-badges">${backendBadge(r.backend)} <span class="badge amber">仅本地 / 私有路由</span>${r.model ? `<span class="xsmall muted">${esc(r.model)}</span>` : ''}</div>
      ${r.fallback ? `<div class="xsmall" style="color:var(--warn);margin-top:4px">${esc(r.fallback)}</div>` : ''}
      ${r.summary ? `<div class="kb-answer">${esc(r.summary).replace(/\n/g, '<br>')}</div>` : ''}
      ${hits || '<div class="xsmall muted">没有找到相似历史任务。</div>'}
    </div>`;
  }

  function updateResult(id, html) {
    const el = document.getElementById(id);
    if (el) el.innerHTML = html;
  }
  function refreshList() {
    const el = document.getElementById('kb-doc-table');
    if (el) el.innerHTML = renderDocTable();
  }

  /* ---------------- 表单读写 ---------------- */
  function val(id) { const el = document.getElementById(id); return el ? (el.value || '') : ''; }
  function checked(id) { const el = document.getElementById(id); return !!(el && el.checked); }
  function splitTags(s) { return String(s || '').replace(/，/g, ',').split(',').map(x => x.trim()).filter(Boolean); }
  function busy(btn, on, label) {
    if (!btn) return;
    btn.disabled = on;
    if (on) { btn.dataset.old = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span> ' + esc(label || '处理中…'); }
    else if (btn.dataset.old) { btn.innerHTML = btn.dataset.old; }
  }

  /* ---------------- 动作 ---------------- */
  async function saveDoc(btn) {
    const content = val('kb-content');
    if (!content.trim()) { toast('请填写正文或选择文本文件', 'err'); return; }
    const visibility = val('kb-vis') === 'public' ? 'public' : 'private';
    const title = val('kb-title').trim() || '未命名文档';
    const body = { title, tags: splitTags(val('kb-tags')), visibility, content };
    busy(btn, true, '保存中…');
    try {
      if (state.form.mode === 'edit' && state.form.id) {
        await api('/api/kb/docs/' + encodeURIComponent(state.form.id), { method: 'PATCH', body: JSON.stringify(body) });
        toast('已保存修改', 'ok');
      } else {
        await api('/api/kb/docs', { method: 'POST', body: JSON.stringify(body) });
        toast('已存入知识库', 'ok');
      }
      state.form = newForm();
      await refresh(false);
    } catch (e) { toast('保存失败：' + e.message, 'err'); busy(btn, false); }
  }

  async function ask(btn) {
    const q = val('kb-ask-q').trim();
    if (!q) { toast('请输入问题', 'err'); return; }
    busy(btn, true, '检索中…');
    const useLlm = checked('kb-ask-llm');
    const endTask = useLlm ? assistantTask('知识库问答中…') : function () {};
    try {
      state.ask = await api('/api/kb/ask', { method: 'POST', body: JSON.stringify({ question: q, top_k: 5, use_llm: useLlm }) });
      updateResult('kb-ask-result', renderAsk());
      busy(btn, false);
    } catch (e) { toast('提问失败：' + e.message, 'err'); busy(btn, false); }
    finally { endTask(); }
  }

  async function summarize(btn) {
    const docId = val('kb-sum-doc');
    const text = val('kb-sum-text').trim();
    if (!docId && !text) { toast('请选择文档或粘贴文本', 'err'); return; }
    busy(btn, true, '生成中…');
    const endTask = assistantTask('正在生成摘要…');
    try {
      const body = docId ? { doc_id: docId, kind: 'note', use_llm: true } : { text, kind: 'note', use_llm: true, sensitive: true };
      state.sum = await api('/api/kb/summarize', { method: 'POST', body: JSON.stringify(body) });
      updateResult('kb-sum-result', renderSum());
      busy(btn, false);
    } catch (e) { toast('摘要失败：' + e.message, 'err'); busy(btn, false); }
    finally { endTask(); }
  }

  async function summarizeDoc(id, btn) {
    busy(btn, true, '生成中…');
    const endTask = assistantTask('正在生成摘要…');
    try {
      state.sum = await api('/api/kb/summarize', { method: 'POST', body: JSON.stringify({ doc_id: id, kind: 'note', use_llm: true }) });
      updateResult('kb-sum-result', renderSum());
      const el = document.getElementById('kb-sum-result');
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      toast('摘要已生成，见「文档 / 文本摘要」', 'ok');
      busy(btn, false);
    } catch (e) { toast('摘要失败：' + e.message, 'err'); busy(btn, false); }
    finally { endTask(); }
  }

  async function editDoc(id) {
    try {
      const { doc } = await api('/api/kb/docs/' + encodeURIComponent(id));
      const vis = (doc.visibility || 'private') === 'public' ? 'public' : 'private';
      state.form = { mode: 'edit', id: doc.id, title: doc.title || '', tags: (doc.tags || []).join(', '),
        visibility: vis, content: doc.content || '' };
      render();
      const card = document.getElementById('kb-editor-card');
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { toast('加载文档失败：' + e.message, 'err'); }
  }

  async function deleteDoc(id, btn) {
    const d = state.docs.find(x => x.id === id);
    const ok = window.confirm(`确认删除文档「${d ? d.title : id}」？\n删除后不可恢复，检索与问答将不再引用它。`);
    if (!ok) return;
    busy(btn, true, '删除中…');
    try {
      await api('/api/kb/docs/' + encodeURIComponent(id), { method: 'DELETE' });
      toast('文档已删除', 'ok');
      if (state.form.id === id) state.form = newForm();
      await refresh(false);
    } catch (e) { toast('删除失败：' + e.message, 'err'); busy(btn, false); }
  }

  async function sim(btn) {
    const q = val('kb-sim-q').trim();
    if (!q) { toast('请输入任务描述', 'err'); return; }
    busy(btn, true, '检索中…');
    const useLlm = checked('kb-sim-llm');
    const endTask = useLlm ? assistantTask('正在检索相似任务…') : function () {};
    try {
      state.sim = await api('/api/tasks/similar', { method: 'POST', body: JSON.stringify({ query: q, top_k: 5, use_llm: useLlm }) });
      updateResult('kb-sim-result', renderSim());
      busy(btn, false);
    } catch (e) { toast('检索失败：' + e.message, 'err'); busy(btn, false); }
    finally { endTask(); }
  }

  /* ---------------- 事件 ---------------- */
  document.addEventListener('click', function (e) {
    const doneBox = e.target && e.target.closest ? e.target.closest('.kb-result-box') : null;
    if (doneBox && window.MetAssistant && typeof window.MetAssistant.clearPageDone === 'function') window.MetAssistant.clearPageDone();
    const btn = e.target.closest('[data-kb-action]');
    if (!btn) return;
    const act = btn.dataset.kbAction;
    if (act === 'save') saveDoc(btn);
    else if (act === 'cancel-edit') { state.form = newForm(); render(); }
    else if (act === 'reset') { state.form = newForm(); render(); }
    else if (act === 'ask') ask(btn);
    else if (act === 'summarize') summarize(btn);
    else if (act === 'sim') sim(btn);
    else if (act === 'filter') { state.filter = btn.dataset.filter || 'all'; render(); }
    else if (act === 'edit') editDoc(btn.dataset.id);
    else if (act === 'del') deleteDoc(btn.dataset.id, btn);
    else if (act === 'sum') summarizeDoc(btn.dataset.id, btn);
  });

  document.addEventListener('change', async function (e) {
    const el = e.target;
    if (!el) return;
    if (el.id === 'kb-file') {
      const f = el.files && el.files[0];
      if (!f) return;
      const ext = ('.' + (f.name.split('.').pop() || '')).toLowerCase();
      if (!KB_EXTS.includes(ext)) { toast('仅支持文本类文件：' + KB_EXTS.join(' / '), 'err'); el.value = ''; return; }
      if (f.size > KB_MAX) { toast('文件超过 8MB 上限，请拆分或直接粘贴正文', 'err'); el.value = ''; return; }
      try {
        const buf = await f.arrayBuffer();
        let text;
        try { text = new TextDecoder('utf-8', { fatal: true }).decode(buf); }
        catch (_) { text = new TextDecoder('gb18030').decode(buf); }
        if (ext === '.html' || ext === '.htm') {
          text = text.replace(/<(script|style)[^>]*>[\s\S]*?<\/\1>/gi, ' ').replace(/<[^>]+>/g, ' ');
        }
        text = text.replace(/\u0000/g, '').trim();
        if (!text) { toast('文件内容为空或无法读取为文本', 'err'); return; }
        const titleEl = document.getElementById('kb-title');
        const contentEl = document.getElementById('kb-content');
        if (titleEl && !titleEl.value.trim()) titleEl.value = f.name.replace(/\.[^.]+$/, '');
        if (contentEl) contentEl.value = text;
        state.form.title = titleEl ? titleEl.value : state.form.title;
        state.form.content = text;
        toast(`已读取「${f.name}」（${text.length} 字符），点击「存入知识库」后入库`, 'ok');
      } catch (err) { toast('读取文件失败：' + err.message, 'err'); }
      return;
    }
    if (el.classList && el.classList.contains('kb-row-vis')) {
      const id = el.dataset.id;
      const orig = el.dataset.orig || 'private';
      const next = el.value === 'public' ? 'public' : 'private';
      if (next === orig) return;
      el.disabled = true;
      el.classList.toggle('is-public', next === 'public');
      el.classList.toggle('is-private', next !== 'public');
      try {
        await api('/api/kb/docs/' + encodeURIComponent(id), { method: 'PATCH', body: JSON.stringify({ visibility: next }) });
        toast(`可见性已改为${VIS_LABEL[next]}，已立即生效并写入审计`, 'ok');
        await refresh(false);
      } catch (err) {
        toast('修改可见性失败：' + err.message, 'err');
        el.value = orig; el.disabled = false;
        el.classList.toggle('is-public', orig === 'public');
        el.classList.toggle('is-private', orig !== 'public');
      }
    }
  });

  document.addEventListener('input', function (e) {
    const el = e.target;
    if (el && el.id === 'kb-search') {
      state.search = el.value || '';
      refreshList();
    }
  });

  window.MetKB = { show };
})();
