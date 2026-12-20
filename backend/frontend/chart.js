/* =========================================================
 * 动态交互图表（SVG，不依赖第三方库）：预测折线、数据趋势线/柱状图。
 * 用真实数据点绘制历史观测与预测曲线；悬停显示节点数值，
 * 点击打开放大视图。报告 Markdown 仍使用后端的静态 PNG。
 * ========================================================= */
(function () {
  'use strict';
  if (window.MetChart) return;

  var uid = 0;
  var active = [];
  var modal = null;

  function esc(v) {
    return String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function isNum(v) {
    return v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
  }
  function fmt(v, digits) {
    if (!isNum(v)) return '—';
    var d = digits === undefined ? 2 : digits;
    return Number(v).toLocaleString('zh-CN', { maximumFractionDigits: d, minimumFractionDigits: 0 });
  }
  function parseTime(s) {
    if (typeof s === 'number') return s;
    var t = Date.parse(String(s || ''));
    return Number.isFinite(t) ? t : null;
  }
  function pad2(n) { return String(n).padStart(2, '0'); }
  function fmtTime(ms, freq, full) {
    var d = new Date(ms);
    if (!Number.isFinite(d.getTime())) return '—';
    if (freq === 'month') return d.getFullYear() + '-' + pad2(d.getMonth() + 1);
    var date = (full ? d.getFullYear() + '-' : '') + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
    if (freq === 'day') return date;
    if (freq === 'hour') return date + ' ' + pad2(d.getHours()) + ':00';
    return date + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }
  function niceScale(min, max, count) {
    if (!Number.isFinite(min) || !Number.isFinite(max)) return { min: 0, max: 1, ticks: [0, 1] };
    if (min === max) {
      var p = Math.abs(min) || 1;
      min -= p;
      max += p;
    }
    var dataMin = min;
    var pad = (max - min) * 0.08;
    min -= pad;
    max += pad;
    var span = max - min;
    var step0 = span / Math.max(2, count - 1);
    var mag = Math.pow(10, Math.floor(Math.log10(step0)));
    var norm = step0 / mag;
    var step = (norm <= 1.2) ? mag : (norm <= 3.2) ? mag * 2 : (norm <= 7) ? mag * 5 : mag * 10;
    var start = Math.floor(min / step) * step;
    if (dataMin >= 0 && start < 0) start = 0;
    var end = Math.ceil(max / step) * step;
    var ticks = [];
    for (var v = start; v <= end + step * 0.5; v += step) ticks.push(Number(v.toFixed(10)));
    if (ticks.length > 9) {
      var stride = Math.ceil(ticks.length / 8);
      ticks = ticks.filter(function (_, i) { return i % stride === 0; });
    }
    return { min: start, max: end, ticks: ticks };
  }

  function prepare(raw) {
    var opts = raw || {};
    var columns = Array.isArray(opts.columns) ? opts.columns.slice() : [];
    var rows = Array.isArray(opts.rows) ? opts.rows : [];
    var targetKey = opts.targetKey || '';
    if (!targetKey) {
      for (var i = 0; i < columns.length; i++) { if (columns[i] && columns[i].key) { targetKey = columns[i].key; break; } }
    }
    if (!targetKey) {
      for (var r = 0; r < rows.length; r++) {
        var vals = (rows[r] && rows[r].values) || {};
        var keys = Object.keys(vals);
        if (keys.length) { targetKey = keys[0]; break; }
      }
    }
    var targetCol = null;
    for (var c = 0; c < columns.length; c++) { if (columns[c] && columns[c].key === targetKey) { targetCol = columns[c]; break; } }
    if (!targetCol) targetCol = { key: targetKey, label: opts.label || targetKey || '数值', unit: opts.unit || '' };
    var columnsMeta = columns.length ? columns : [{ key: targetKey, label: targetCol.label || targetKey, unit: targetCol.unit || '' }];
    var freq = opts.freq || 'hour';
    var stepMs = freq === 'hour' ? 3600000 : (freq === 'day' ? 86400000 : (freq === 'month' ? 2592000000 : 3600000));
    var history = [];
    (Array.isArray(opts.history) ? opts.history : []).forEach(function (p) {
      var t = parseTime(p && p.time);
      var v = p && p.value !== undefined ? p.value : (p && p.values ? p.values[targetKey] : null);
      if (t === null || !isNum(v)) return;
      history.push({ time: t, timeText: p.time, value: Number(v), phase: 'history', type: 'history', seriesLabel: '历史观测' });
    });
    var forecast = [];
    rows.forEach(function (row) {
      var t = parseTime(row && row.time);
      var values = (row && row.values) || {};
      var v = values[targetKey];
      if (t === null || !isNum(v)) return;
      forecast.push({
        time: t, timeText: row.time, value: Number(v), phase: row.phase || 'target',
        type: 'forecast', seriesLabel: row.phase === 'lead' ? '预测（衔接段）' : '预测',
        row: row, values: values
      });
    });
    // 历史与预测如果相隔多个步长（例如旧预测只能回退到过期本地数据），
    // 不把两段硬连成一张“横跨空白”的图，只展示有真实数据的那一段。
    if (history.length && forecast.length) {
      var histEnd = history[history.length - 1].time;
      var fcStart = forecast[0].time;
      if (fcStart - histEnd > stepMs * 2) history = [];
    }
    var all = history.concat(forecast);
    if (!all.length) return { empty: true, targetKey: targetKey, targetCol: targetCol, columnsMeta: columnsMeta };
    var minT = all[0].time, maxT = all[0].time, minV = all[0].value, maxV = all[0].value;
    all.forEach(function (p) {
      if (p.time < minT) minT = p.time;
      if (p.time > maxT) maxT = p.time;
      if (p.value < minV) minV = p.value;
      if (p.value > maxV) maxV = p.value;
    });
    if (minT === maxT) { minT -= stepMs; maxT += stepMs; }
    var windowStart = parseTime(opts.windowStart);
    if (windowStart !== null && windowStart < minT) windowStart = null;
    if (windowStart !== null && windowStart > maxT) windowStart = null;
    var lead = forecast.some(function (p) { return p.phase === 'lead'; });
    // 柱状图（例如降水量）从 0 起画，避免把数值高度误当成从下边界起算。
    var nice = niceScale(opts.bar === true && minV >= 0 ? 0 : minV, maxV, 5);
    return {
      empty: false, opts: opts, targetKey: targetKey, targetCol: targetCol, columnsMeta: columnsMeta,
      history: history, forecast: forecast, all: all, freq: freq, stepMs: stepMs,
      minT: minT, maxT: maxT, nice: nice,
      bar: opts.bar === true, seriesMode: opts.seriesMode === true,
      windowStart: windowStart, lead: lead
    };
  }

  function geometry(data, width, height, compact) {
    var left = compact ? 48 : 62;
    var right = 18;
    var top = 16;
    var bottom = 40;
    var plotW = Math.max(40, width - left - right);
    var plotH = Math.max(40, height - top - bottom);
    var yMin = data.nice.min, yMax = data.nice.max;
    function x(time) { return left + (time - data.minT) / (data.maxT - data.minT) * plotW; }
    function y(value) { return top + (yMax - value) / (yMax - yMin || 1) * plotH; }
    data.history.forEach(function (p) { p.x = x(p.time); p.y = y(p.value); });
    data.forecast.forEach(function (p) { p.x = x(p.time); p.y = y(p.value); });
    return { width: width, height: height, left: left, top: top, right: right, bottom: bottom,
      plotW: plotW, plotH: plotH, x: x, y: y, yMin: yMin, yMax: yMax };
  }

  function pathD(points) {
    if (!points.length) return '';
    return points.map(function (p, i) { return (i ? 'L' : 'M') + p.x.toFixed(2) + ' ' + p.y.toFixed(2); }).join(' ');
  }
  function areaD(points, baseY) {
    if (!points.length) return '';
    var d = pathD(points);
    var last = points[points.length - 1], first = points[0];
    return d + ' L' + last.x.toFixed(2) + ' ' + baseY.toFixed(2) + ' L' + first.x.toFixed(2) + ' ' + baseY.toFixed(2) + ' Z';
  }

  function tooltipHtml(point, data, geom) {
    var col = data.targetCol;
    var unit = col.unit ? ' ' + col.unit : '';
    var label = col.label || col.key || '数值';
    var phase = data.seriesMode ? '所选变量' : (point.type === 'history' ? '历史观测' : (point.phase === 'lead' ? '衔接段（目标窗口前）' : '目标窗口'));
    var color = point.type === 'history' ? '#7dd3fc' : (point.phase === 'lead' ? '#fbbf24' : '#2ee6c5');
    var pointLabel = data.seriesMode ? '聚合值' : (point.seriesLabel || '预测');
    var others = [];
    if (point.row && point.values) {
      data.columnsMeta.forEach(function (c) {
        if (!c || c.key === data.targetKey) return;
        var v = point.values[c.key];
        if (!isNum(v)) return;
        others.push('<div class="dchart-tip-var"><span>' + esc(c.label || c.key) + '</span><b>' + esc(fmt(v)) + (c.unit ? ' ' + esc(c.unit) : '') + '</b></div>');
      });
      if (!others.length) {
        Object.keys(point.values).forEach(function (k) {
          if (k === data.targetKey || !isNum(point.values[k])) return;
          others.push('<div class="dchart-tip-var"><span>' + esc(k) + '</span><b>' + esc(fmt(point.values[k])) + '</b></div>');
        });
      }
    }
    return '<div class="dchart-tip-head"><span>' + esc(fmtTime(point.time, data.freq, true)) + '</span><em>' + esc(phase) + '</em></div>' +
      '<div class="dchart-tip-main"><i style="background:' + color + '"></i><span>' + esc(pointLabel) + '</span><b>' + esc(fmt(point.value)) + esc(unit) + '</b></div>' +
      '<div class="dchart-tip-axis"><div><span>横轴（时间）</span><b>' + esc(fmtTime(point.time, data.freq, true)) + '</b></div>' +
      '<div><span>纵轴（' + esc(label) + '）</span><b>' + esc(fmt(point.value)) + esc(unit) + '</b></div></div>' +
      (others.length ? '<div class="dchart-tip-section"><div class="dchart-tip-title">同节点其他数据</div>' + others.join('') + '</div>' : '') +
      '<div class="dchart-tip-foot">' + esc(label) + (col.unit ? '（' + esc(col.unit) + '）' : '') + ' · ' + (data.seriesMode ? '真实数据的聚合点' : '真实数据点') + '</div>';
  }

  function render(inst) {
    var host = inst.host;
    if (!host || !host.isConnected && inst.inModal !== true) {
      instancesRemove(inst);
      return;
    }
    var data = prepare(inst.opts);
    var width = Math.max(280, Math.round(host.clientWidth || 620));
    var height = inst.height || inst.opts.height || (width < 520 ? 250 : 330);
    var compact = width < 430;
    if (data.empty) {
      host.innerHTML = '<div class="dchart-empty">暂无可用数据，无法绘制曲线。</div>';
      return;
    }
    var geom = geometry(data, width, height, compact);
    var id = ++uid;
    var hist = data.history, fc = data.forecast;
    var col = data.targetCol;
    var isBar = data.bar === true;
    var isSeries = data.seriesMode === true;
    var barW = 0;
    var chartName = isBar ? '柱状图' : '折线图';
    var yTicks = data.nice.ticks;
    // 横轴刻度取真实数据点的时间，避免短序列在等距插值后出现重复日期（如 12-15、12-15、12-16）。
    var timeline = [];
    var seenTime = {};
    data.all.forEach(function (p) {
      if (!seenTime[p.time]) { seenTime[p.time] = true; timeline.push(p.time); }
    });
    timeline.sort(function (a, b) { return a - b; });
    var xCount = width < 380 ? 3 : (width < 600 ? 4 : 6);
    var xTicks = [];
    if (timeline.length <= xCount) {
      xTicks = timeline.slice();
    } else {
      for (var i = 0; i < xCount; i++) {
        var idx = Math.round(i * (timeline.length - 1) / (xCount - 1));
        if (xTicks.indexOf(timeline[idx]) === -1) xTicks.push(timeline[idx]);
      }
    }
    var svg = [];
    svg.push('<svg class="dchart-svg" width="' + width + '" height="' + height + '" viewBox="0 0 ' + width + ' ' + height + '" style="display:block;width:100%;height:' + height + 'px" role="img" aria-label="' + esc(col.label || '预测') + chartName + '">');
    svg.push('<defs>' +
      '<linearGradient id="dchartHistArea' + id + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7dd3fc" stop-opacity="0.22"/><stop offset="1" stop-color="#7dd3fc" stop-opacity="0"/></linearGradient>' +
      '<linearGradient id="dchartFcArea' + id + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2ee6c5" stop-opacity="0.24"/><stop offset="1" stop-color="#2ee6c5" stop-opacity="0"/></linearGradient>' +
      '<linearGradient id="dchartFcLine' + id + '" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#8ff2ff"/><stop offset="0.55" stop-color="#2ee6c5"/><stop offset="1" stop-color="#b7ff8f"/></linearGradient>' +
      (isBar ? '<linearGradient id="dchartBar' + id + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#62d7ff"/><stop offset="1" stop-color="#247dad" stop-opacity="0.8"/></linearGradient>' : '') +
      '</defs>');
    // 横向网格与纵轴刻度
    yTicks.forEach(function (tick) {
      var yy = geom.top + (geom.yMax - tick) / (geom.yMax - geom.yMin || 1) * geom.plotH;
      svg.push('<line class="dchart-grid" x1="' + geom.left + '" y1="' + yy.toFixed(2) + '" x2="' + (geom.left + geom.plotW) + '" y2="' + yy.toFixed(2) + '" stroke="rgba(148,163,184,0.13)" stroke-width="1"/>');
      svg.push('<text class="dchart-axis-text" x="' + (geom.left - 8) + '" y="' + (yy + 3.5).toFixed(2) + '" text-anchor="end" fill="#9db2c7" font-size="10.5">' + esc(fmt(tick, 2)) + '</text>');
    });
    // 纵向网格与横轴刻度
    xTicks.forEach(function (t) {
      var xx = geom.x(t);
      svg.push('<line class="dchart-grid dchart-grid-v" x1="' + xx.toFixed(2) + '" y1="' + geom.top + '" x2="' + xx.toFixed(2) + '" y2="' + (geom.top + geom.plotH) + '" stroke="rgba(148,163,184,0.08)" stroke-width="1"/>');
      svg.push('<text class="dchart-axis-text" x="' + xx.toFixed(2) + '" y="' + (geom.top + geom.plotH + 17) + '" text-anchor="middle" fill="#8ea7bd" font-size="10.5">' + esc(fmtTime(t, data.freq, false)) + '</text>');
    });
    // 轴标题
    svg.push('<text class="dchart-axis-title" x="' + (geom.left - (compact ? 42 : 54)) + '" y="' + (geom.top + geom.plotH / 2) + '" text-anchor="middle" fill="#8fa8bf" font-size="10.5" transform="rotate(-90 ' + (geom.left - (compact ? 42 : 54)) + ' ' + (geom.top + geom.plotH / 2) + ')">' + esc((col.label || '数值') + (col.unit ? '（' + col.unit + '）' : '')) + '</text>');
    svg.push('<text class="dchart-axis-title" x="' + (geom.left + geom.plotW / 2) + '" y="' + (height - 5) + '" text-anchor="middle" fill="#8fa8bf" font-size="10.5">时间</text>');
    // 目标窗口前的衔接段
    if (data.windowStart !== null) {
      var wx = geom.x(data.windowStart);
      if (wx > geom.left + 1) {
        svg.push('<rect class="dchart-window-band" x="' + geom.left + '" y="' + geom.top + '" width="' + (wx - geom.left).toFixed(2) + '" height="' + geom.plotH + '" fill="#fbbf24" fill-opacity="0.07"/>');
      }
      svg.push('<line class="dchart-window-line" x1="' + wx.toFixed(2) + '" y1="' + geom.top + '" x2="' + wx.toFixed(2) + '" y2="' + (geom.top + geom.plotH) + '" stroke="rgba(251,191,36,0.55)" stroke-width="1" stroke-dasharray="4 4"/>');
      svg.push('<text class="dchart-window-label" x="' + (wx + 5).toFixed(2) + '" y="' + (geom.top + 12) + '" fill="rgba(251,191,36,0.85)" font-size="10">目标窗口</text>');
    }
    // 可选：事件时段底纹（如主要降水过程），铺在数据系列之下。
    var bands = Array.isArray(data.opts && data.opts.bands) ? data.opts.bands : [];
    bands.forEach(function (b) {
      if (!b) return;
      var bs = parseTime(b.start), be = parseTime(b.end);
      if (bs === null || be === null) return;
      be += (data.stepMs || 86400000);
      if (be < data.minT || bs > data.maxT) return;
      var left = Math.max(geom.left, geom.x(Math.max(bs, data.minT)));
      var right = Math.min(geom.left + geom.plotW, geom.x(Math.min(be, data.maxT)));
      if (right <= left) return;
      svg.push('<rect class="dchart-band" x="' + left.toFixed(2) + '" y="' + geom.top + '" width="' + (right - left).toFixed(2) + '" height="' + geom.plotH + '" fill="rgba(255,127,14,0.16)"/>');
    });
    // 可选：阈值参考线（如 35℃ 高温线）；只在阈值位于当前纵轴范围内时绘制。
    var hlines = Array.isArray(data.opts && data.opts.hlines) ? data.opts.hlines : [];
    hlines.forEach(function (hl) {
      if (!hl || !isNum(hl.value)) return;
      var hy = geom.y(Number(hl.value));
      if (hy < geom.top - 1 || hy > geom.top + geom.plotH + 1) return;
      var hcolor = hl.color || '#ff7f7f';
      svg.push('<line class="dchart-hline" x1="' + geom.left + '" y1="' + hy.toFixed(2) + '" x2="' + (geom.left + geom.plotW) + '" y2="' + hy.toFixed(2) + '" stroke="' + esc(hcolor) + '" stroke-width="1" stroke-dasharray="5 4" stroke-opacity="0.85"/>');
      if (hl.label) {
        svg.push('<text class="dchart-hline-label" x="' + (geom.left + geom.plotW - 4) + '" y="' + (hy - 4).toFixed(2) + '" text-anchor="end" fill="' + esc(hcolor) + '" font-size="10">' + esc(hl.label) + '</text>');
      }
    });
    if (isBar) {
      // 柱状图：柱宽随横轴密度自适应；柱体与悬停准星共用时间坐标。
      var gaps = [];
      for (var gi = 1; gi < data.all.length; gi++) {
        var gap = data.all[gi].x - data.all[gi - 1].x;
        if (gap > 0) gaps.push(gap);
      }
      var minGap = gaps.length ? Math.min.apply(null, gaps) : geom.plotW;
      barW = Math.max(2, Math.min(22, minGap * 0.68));
      var zeroY = geom.y(Math.min(Math.max(0, geom.yMin), geom.yMax));
      data.all.forEach(function (p) {
        var bx = Math.max(geom.left, Math.min(geom.left + geom.plotW - barW, p.x - barW / 2));
        var by = Math.min(p.y, zeroY);
        var bh = Math.max(1, Math.abs(zeroY - p.y));
        svg.push('<rect class="dchart-series-bar" x="' + bx.toFixed(2) + '" y="' + by.toFixed(2) + '" width="' + barW.toFixed(2) + '" height="' + bh.toFixed(2) + '" rx="' + Math.min(2.5, barW / 2).toFixed(2) + '" fill="url(#dchartBar' + id + ')"/>');
      });
    } else {
      // 面积与折线
      if (hist.length > 1) {
        svg.push('<path class="dchart-hist-area" d="' + areaD(hist, geom.top + geom.plotH) + '" fill="url(#dchartHistArea' + id + ')"/>');
        svg.push('<path class="dchart-hist-line" d="' + pathD(hist) + '" fill="none" stroke="#7dd3fc" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>');
      }
      if (fc.length > 1) {
        svg.push('<path class="dchart-fc-area" d="' + areaD(fc, geom.top + geom.plotH) + '" fill="url(#dchartFcArea' + id + ')"/>');
        svg.push('<path class="dchart-fc-line" d="' + pathD(fc) + '" fill="none" stroke="url(#dchartFcLine' + id + ')" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>');
      }
      // 历史最后一点到预测第一点的衔接
      if (hist.length && fc.length) {
        var a = hist[hist.length - 1], b = fc[0];
        svg.push('<line x1="' + a.x.toFixed(2) + '" y1="' + a.y.toFixed(2) + '" x2="' + b.x.toFixed(2) + '" y2="' + b.y.toFixed(2) + '" stroke="rgba(125,211,252,0.45)" stroke-width="1.2" stroke-dasharray="3 4"/>');
      }
      // 节点圆点（数据少时直接显示，数据多时由悬停高亮）
      if (hist.length <= 80) {
        hist.forEach(function (p) { svg.push('<circle cx="' + p.x.toFixed(2) + '" cy="' + p.y.toFixed(2) + '" r="1.6" fill="#7dd3fc" fill-opacity="0.55"/>'); });
      }
      if (fc.length <= 90) {
        fc.forEach(function (p) { svg.push('<circle cx="' + p.x.toFixed(2) + '" cy="' + p.y.toFixed(2) + '" r="2.2" fill="' + (p.phase === 'lead' ? '#fbbf24' : '#2ee6c5') + '" fill-opacity="0.9"/>'); });
      }
    }
    svg.push('<g class="dchart-hover-layer"></g>');
    svg.push('</svg>');
    var head = '<div class="dchart-head"><div class="dchart-legend">' +
      (isSeries ? '<span><i style="background:#7dd3fc"></i>' + (isBar ? '聚合值（柱）' : '聚合走势') + '</span>' :
        ((hist.length ? '<span><i style="background:#7dd3fc"></i>历史观测</span>' : '') +
        '<span><i style="background:#2ee6c5"></i>预测</span>' +
        (data.lead ? '<span><i style="background:#fbbf24"></i>衔接段</span>' : ''))) +
      '</div><div class="dchart-tools"><span class="dchart-metric">' + esc(col.label || '数值') + (col.unit ? ' · ' + esc(col.unit) : '') + '</span>' +
      '<span class="dchart-hint">' + (inst.inModal ? '悬停节点查看数值' : '悬停看数值 · 点击放大') + '</span>' +
      (inst.inModal ? '' : '<span class="dchart-expand" aria-hidden="true">⤢</span>') +
      '</div></div>';
    host.innerHTML = '<div class="dchart' + (inst.inModal ? ' dchart-in-modal' : '') + '" tabindex="' + (inst.inModal ? '-1' : '0') + '" role="' + (inst.inModal ? 'img' : 'button') + '" aria-label="' + esc((col.label || '预测') + chartName + '，悬停查看数值，点击放大') + '">' +
      head + '<div class="dchart-plot" style="height:' + height + 'px">' + svg.join('') + '<div class="dchart-tip" aria-hidden="true"></div></div></div>';

    var wrap = host.querySelector('.dchart');
    var plot = host.querySelector('.dchart-plot');
    var svgEl = host.querySelector('svg');
    var tip = host.querySelector('.dchart-tip');
    var hoverLayer = host.querySelector('.dchart-hover-layer');
    if (!wrap || !plot || !svgEl || !tip || !hoverLayer) return;
    inst.refs = { wrap: wrap, plot: plot, svg: svgEl, tip: tip, hover: hoverLayer };

    function hideHover() {
      hoverLayer.innerHTML = '';
      tip.classList.remove('is-visible');
      tip.setAttribute('aria-hidden', 'true');
    }
    var barBaseY = geom.y(Math.min(Math.max(0, geom.yMin), geom.yMax));
    function showHover(ev) {
      var rect = plot.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      var px = (ev.clientX - rect.left) * (geom.width / rect.width);
      var py = (ev.clientY - rect.top) * (geom.height / rect.height);
      if (px < geom.left - 4 || px > geom.left + geom.plotW + 4 || py < geom.top - 8 || py > geom.top + geom.plotH + 8) {
        hideHover();
        return;
      }
      var best = null, bestD = Infinity;
      data.all.forEach(function (p) {
        var d = Math.abs(p.x - px);
        if (d < bestD) { bestD = d; best = p; }
      });
      if (!best) { hideHover(); return; }
      var color = best.type === 'history' ? '#7dd3fc' : (best.phase === 'lead' ? '#fbbf24' : '#2ee6c5');
      var ns = 'http://www.w3.org/2000/svg';
      hoverLayer.innerHTML = '';
      var vline = document.createElementNS(ns, 'line');
      vline.setAttribute('x1', best.x.toFixed(2)); vline.setAttribute('x2', best.x.toFixed(2));
      vline.setAttribute('y1', geom.top); vline.setAttribute('y2', geom.top + geom.plotH);
      vline.setAttribute('stroke', 'rgba(226,244,255,0.32)'); vline.setAttribute('stroke-width', '1'); vline.setAttribute('stroke-dasharray', '3 4');
      hoverLayer.appendChild(vline);
      if (isBar) {
        // 柱状图直接把命中的柱体点亮，数值仍由同一套浮层展示。
        var hb = document.createElementNS(ns, 'rect');
        var hx = Math.max(geom.left, Math.min(geom.left + geom.plotW - barW, best.x - barW / 2));
        hb.setAttribute('x', hx.toFixed(2));
        hb.setAttribute('y', Math.min(best.y, barBaseY).toFixed(2));
        hb.setAttribute('width', barW.toFixed(2));
        hb.setAttribute('height', Math.max(1, Math.abs(barBaseY - best.y)).toFixed(2));
        hb.setAttribute('rx', Math.min(2.5, barW / 2).toFixed(2));
        hb.setAttribute('fill', 'rgba(142,233,255,0.38)');
        hb.setAttribute('stroke', '#a5efff'); hb.setAttribute('stroke-width', '1.2');
        hoverLayer.appendChild(hb);
      } else {
        var hline = document.createElementNS(ns, 'line');
        hline.setAttribute('x1', geom.left); hline.setAttribute('x2', geom.left + geom.plotW);
        hline.setAttribute('y1', best.y.toFixed(2)); hline.setAttribute('y2', best.y.toFixed(2));
        hline.setAttribute('stroke', 'rgba(226,244,255,0.14)'); hline.setAttribute('stroke-width', '1'); hline.setAttribute('stroke-dasharray', '2 5');
        hoverLayer.appendChild(hline);
        var glow = document.createElementNS(ns, 'circle');
        glow.setAttribute('cx', best.x.toFixed(2)); glow.setAttribute('cy', best.y.toFixed(2)); glow.setAttribute('r', '9');
        glow.setAttribute('fill', color); glow.setAttribute('fill-opacity', '0.16');
        hoverLayer.appendChild(glow);
        var dot = document.createElementNS(ns, 'circle');
        dot.setAttribute('cx', best.x.toFixed(2)); dot.setAttribute('cy', best.y.toFixed(2)); dot.setAttribute('r', '4.2');
        dot.setAttribute('fill', color); dot.setAttribute('stroke', '#071828'); dot.setAttribute('stroke-width', '2');
        hoverLayer.appendChild(dot);
      }
      tip.innerHTML = tooltipHtml(best, data, geom);
      tip.classList.add('is-visible');
      tip.setAttribute('aria-hidden', 'false');
      var tw = tip.offsetWidth || 210, th = tip.offsetHeight || 120;
      var left = best.x + 14;
      if (left + tw > geom.width - 8) left = best.x - tw - 14;
      if (left < 8) left = 8;
      var top = best.y - th - 14;
      if (top < 6) top = best.y + 16;
      if (top + th > geom.height - 6) top = Math.max(6, geom.height - th - 6);
      tip.style.left = left.toFixed(1) + 'px';
      tip.style.top = top.toFixed(1) + 'px';
    }
    plot.addEventListener('mousemove', showHover);
    plot.addEventListener('mouseleave', hideHover);
    plot.addEventListener('pointerdown', function (ev) { if (ev.pointerType === 'touch') showHover(ev); });
    if (!inst.inModal) {
      wrap.addEventListener('click', function () { openModal(inst.opts); });
      wrap.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); openModal(inst.opts); }
      });
    }
  }

  function instancesRemove(inst) {
    var idx = active.indexOf(inst);
    if (idx >= 0) active.splice(idx, 1);
  }

  function mount(host, opts) {
    if (!host) return null;
    if (host.__metChart && typeof host.__metChart.destroy === 'function') {
      host.__metChart.destroy();
    }
    var inst = {
      host: host, opts: opts || {}, inModal: !!(opts && opts.inModal),
      height: opts && opts.height, ro: null, frame: 0
    };
    active.push(inst);
    var lastWidth = 0;
    render(inst);
    if (typeof ResizeObserver === 'function') {
      inst.ro = new ResizeObserver(function () {
        if (inst.frame) return;
        inst.frame = requestAnimationFrame(function () {
          inst.frame = 0;
          if (!host.isConnected) { instancesRemove(inst); return; }
          var w = Math.round(host.clientWidth || 0);
          if (!w || Math.abs(w - lastWidth) < 2) return;
          lastWidth = w;
          render(inst);
        });
      });
      lastWidth = Math.round(host.clientWidth || 0);
      inst.ro.observe(host);
    }
    var controller = {
      host: host,
      destroy: function () {
        instancesRemove(inst);
        if (inst.ro) { try { inst.ro.disconnect(); } catch (e) {} inst.ro = null; }
        if (inst.frame) { cancelAnimationFrame(inst.frame); inst.frame = 0; }
        if (host.__metChart === controller) delete host.__metChart;
      }
    };
    host.__metChart = controller;
    return controller;
  }

  /**
   * 预测结果图表挂载：
   * spec = { id, chartData, rows, columns, targetKey, label, unit, freq,
   *          historyEnd, windowStart, title, subtitle, fallbackUrl }
   * 新预测直接使用 result.chart_data；旧预测缺少历史点时向后端补取。
   */
  function mountForecast(host, spec) {
    if (!host) return null;
    spec = spec || {};
    function mountWith(cd, cols) {
      if (!host.isConnected) return;
      var rows = spec.rows || [];
      var history = (cd && Array.isArray(cd.history)) ? cd.history : [];
      if (!rows.length && !history.length) {
        if (spec.fallbackUrl) {
          host.innerHTML = '<div class="dchart-fallback"><img src="' + esc(spec.fallbackUrl) + '" alt="预测曲线" loading="lazy"></div>';
        } else {
          host.innerHTML = '<div class="dchart-empty">暂无可用曲线数据。</div>';
        }
        return;
      }
      var targetKey = (cd && cd.target) || spec.targetKey || '';
      var label = (cd && cd.label) || spec.label || '';
      var unit = (cd && cd.unit !== undefined && cd.unit !== null) ? cd.unit : (spec.unit || '');
      var freq = (cd && cd.freq) || spec.freq || 'hour';
      var opts = {
        title: spec.title || '预测曲线',
        subtitle: spec.subtitle || '',
        history: history,
        rows: rows,
        columns: cols || [],
        targetKey: targetKey,
        label: label,
        unit: unit,
        freq: freq,
        windowStart: (cd && cd.window_start) || spec.windowStart || null,
        height: spec.height,
        compact: spec.compact
      };
      return mount(host, opts);
    }
    var cd = spec.chartData;
    var cols = spec.columns || [];
    if (cd && cd.target && Array.isArray(cd.history)) {
      mountWith(cd, cols);
      return null;
    }
    if (spec.id && window.fetch) {
      host.innerHTML = '<div class="dchart-loading"><span></span>正在加载历史与预测数据…</div>';
      fetch('/api/predictions/' + encodeURIComponent(spec.id) + '/chart-data', { headers: { 'Accept': 'application/json' } })
        .then(function (resp) {
          if (!resp.ok) throw new Error('HTTP ' + resp.status);
          return resp.json();
        })
        .then(function (payload) {
          if (!host.isConnected) return;
          mountWith((payload && payload.chart_data) || {}, cols.length ? cols : ((payload && payload.columns) || []));
        })
        .catch(function () {
          if (!host.isConnected) return;
          mountWith({}, cols);
        });
      return null;
    }
    mountWith({}, cols);
    return null;
  }

  function closeModal() {
    if (!modal) return;
    var m = modal;
    modal = null;
    if (m.controller && typeof m.controller.destroy === 'function') { try { m.controller.destroy(); } catch (e) {} }
    if (m.el && m.el.parentNode) m.el.parentNode.removeChild(m.el);
    document.body.classList.remove('dchart-modal-open');
    if (m.onKey) document.removeEventListener('keydown', m.onKey);
    if (m.prevFocus && typeof m.prevFocus.focus === 'function') { try { m.prevFocus.focus(); } catch (e) {} }
  }

  function openModal(opts) {
    if (!opts) return;
    closeModal();
    var el = document.createElement('div');
    el.className = 'dchart-modal';
    var title = opts.title || ((opts.label || opts.targetKey || '预测') + ' 折线图');
    var subtitle = opts.subtitle || '';
    el.innerHTML = '<div class="dchart-modal-card" role="dialog" aria-modal="true" aria-label="' + esc(title) + '">' +
      '<div class="dchart-modal-head"><div><div class="dchart-modal-title">' + esc(title) + '</div>' +
      (subtitle ? '<div class="dchart-modal-sub">' + esc(subtitle) + '</div>' : '') + '</div>' +
      '<button type="button" class="dchart-modal-close" aria-label="关闭图表放大视图">×</button></div>' +
      '<div class="dchart-modal-body"></div>' +
      '<div class="dchart-modal-foot">悬停任意节点查看具体数值 · 点击空白处或按 Esc 关闭</div></div>';
    document.body.appendChild(el);
    document.body.classList.add('dchart-modal-open');
    var onKey = function (ev) { if (ev.key === 'Escape') closeModal(); };
    document.addEventListener('keydown', onKey);
    modal = { el: el, onKey: onKey, controller: null, prevFocus: document.activeElement };
    var closeBtn = el.querySelector('.dchart-modal-close');
    if (closeBtn) closeBtn.addEventListener('click', closeModal);
    el.addEventListener('click', function (ev) { if (ev.target === el) closeModal(); });
    requestAnimationFrame(function () {
      if (!modal || modal.el !== el) return;
      var host = el.querySelector('.dchart-modal-body');
      var h = Math.max(360, Math.min(560, Math.round((window.innerHeight || 800) * 0.56)));
      var ctrl = mount(host, Object.assign({}, opts, { inModal: true, height: h }));
      if (modal && modal.el === el) modal.controller = ctrl;
    });
  }

  window.addEventListener('resize', function () {
    active.slice().forEach(function (inst) {
      if (!inst.host || !inst.host.isConnected) { instancesRemove(inst); return; }
      var w = Math.round(inst.host.clientWidth || 0);
      if (w && Math.abs(w - (inst.lastW || 0)) >= 2) { inst.lastW = w; render(inst); }
    });
  });
  window.addEventListener('hashchange', function () { closeModal(); });

  window.MetChart = {
    mount: mount,
    mountForecast: mountForecast,
    open: openModal,
    close: closeModal,
    prepare: prepare,
    version: 1
  };
})();
