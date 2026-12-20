/* ============ 桌面壳自绘标题栏交互 ============ */
(function () {
  'use strict';
  var html = document.documentElement;
  var bar = document.getElementById('app-titlebar');
  if (!bar) return;

  function api() {
    return (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;
  }

  function setMaximized(flag) {
    if (flag) html.setAttribute('data-maximized', '1');
    else html.removeAttribute('data-maximized');
  }

  function refreshState() {
    var a = api();
    if (!a || typeof a.state !== 'function') return;
    Promise.resolve(a.state()).then(function (s) {
      if (s) setMaximized(!!s.maximized);
    }).catch(function () {});
  }

  function createResizeHandles() {
    if (document.querySelector('.resize-handles')) return;
    var wrap = document.createElement('div');
    wrap.className = 'resize-handles';
    ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'].forEach(function (edge) {
      var el = document.createElement('div');
      el.className = 'resize-handle rh-' + edge;
      el.setAttribute('data-edge', edge);
      wrap.appendChild(el);
    });
    document.body.appendChild(wrap);
    wrap.addEventListener('mousedown', function (e) {
      if (e.button !== 0) return;
      var target = e.target;
      if (!target || !target.closest) return;
      var el = target.closest('.resize-handle');
      if (!el) return;
      if (e.detail > 1) return;
      var a = api();
      if (!a || typeof a.start_resize !== 'function') return;
      e.preventDefault();
      e.stopPropagation();
      Promise.resolve(a.start_resize(el.getAttribute('data-edge'))).then(function () {
        refreshState();
      }).catch(function () {});
    });
  }

  function initDesktop() {
    if (html.classList.contains('desktop-shell')) { refreshState(); return; }
    html.classList.add('desktop-shell');
    createResizeHandles();
    refreshState();
  }

  if (api()) initDesktop();
  window.addEventListener('pywebviewready', initDesktop);
  var tries = 0;
  var timer = setInterval(function () {
    if (api()) { initDesktop(); clearInterval(timer); }
    else if (++tries > 40) clearInterval(timer);
  }, 250);

  var controls = bar.querySelector('.app-titlebar-controls');
  if (controls) {
    controls.addEventListener('mousedown', function (e) { e.stopPropagation(); });
  }

  var btnMin = bar.querySelector('[data-win="minimize"]');
  var btnMax = bar.querySelector('[data-win="maximize"]');
  var btnClose = bar.querySelector('[data-win="close"]');

  if (btnMin) btnMin.addEventListener('click', function () {
    var a = api();
    if (a && typeof a.minimize === 'function') a.minimize();
  });
  if (btnMax) btnMax.addEventListener('click', function () {
    var a = api();
    if (!a || typeof a.toggle_maximize !== 'function') return;
    Promise.resolve(a.toggle_maximize()).then(function (flag) {
      setMaximized(!!flag);
    }).catch(function () {});
  });
  if (btnClose) btnClose.addEventListener('click', function () {
    var a = api();
    if (a && typeof a.close === 'function') a.close();
  });

  bar.addEventListener('mousedown', function (e) {
    if (e.button !== 0) return;
    if (!html.classList.contains('desktop-shell')) return;
    var target = e.target;
    if (target && target.closest && target.closest('.app-titlebar-controls')) return;
    var a = api();
    if (!a || typeof a.start_move !== 'function') return;
    e.preventDefault();
    if (e.detail > 1) return;  /* 双击的第一下不拖动，交给 dblclick 切换最大化 */
    Promise.resolve(a.start_move()).then(function (flag) {
      setMaximized(!!flag);
    }).catch(function () {});
  });

  bar.addEventListener('dblclick', function (e) {
    if (!html.classList.contains('desktop-shell')) return;
    var target = e.target;
    if (target && target.closest && target.closest('.app-titlebar-controls')) return;
    var a = api();
    if (!a || typeof a.toggle_maximize !== 'function') return;
    Promise.resolve(a.toggle_maximize()).then(function (flag) {
      setMaximized(!!flag);
    }).catch(function () {});
  });
})();
