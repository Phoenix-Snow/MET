/* 全局自定义下拉弹层
 * 原生 <select> 仍作为表单控件与触发器（保持取值、禁用态、change 语义不变），
 * 但鼠标/键盘打开时不再使用浏览器原生弹出列表，而是渲染统一的圆角深色弹层。
 * 事件全部挂在 document 上，因此之后动态渲染出来的 select 也会自动生效。
 */
(function () {
  'use strict';
  if (window.__cvDropdown) return;
  window.__cvDropdown = true;

  var popup = null;
  var openSel = null;
  var activeIndex = -1;
  var items = [];
  var rafId = 0;

  function ensurePopup() {
    if (popup) return popup;
    popup = document.createElement('div');
    popup.className = 'cv-popup';
    popup.setAttribute('role', 'listbox');
    popup.hidden = true;
    document.body.appendChild(popup);
    // 保持 select 焦点，避免点击选项时触发 blur 关闭
    popup.addEventListener('mousedown', function (e) { e.preventDefault(); });
    return popup;
  }

  function close() {
    if (openSel) {
      openSel.setAttribute('aria-expanded', 'false');
      openSel.removeAttribute('aria-activedescendant');
    }
    openSel = null;
    activeIndex = -1;
    items = [];
    if (popup) {
      popup.hidden = true;
      popup.innerHTML = '';
    }
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
  }

  function enabledIndexes(sel) {
    var out = [];
    for (var i = 0; i < sel.options.length; i++) if (!sel.options[i].disabled) out.push(i);
    return out;
  }

  function position() {
    if (!openSel || !popup) return;
    var rect = openSel.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0 && !openSel.isConnected) { close(); return; }
    // 用文档可视区尺寸，与 getBoundingClientRect 使用同一套布局坐标
    var vw = document.documentElement.clientWidth || window.innerWidth;
    var vh = document.documentElement.clientHeight || window.innerHeight;
    var width = Math.min(Math.max(rect.width, 180), vw - 16);
    popup.style.width = width + 'px';
    popup.style.maxHeight = Math.max(120, Math.min(320, vh - 16)) + 'px';
    var h = popup.offsetHeight;
    var top = rect.bottom + 6;
    if (top + h > vh - 8 && rect.top - 6 - h > 8) top = rect.top - 6 - h;
    var left = Math.min(Math.max(rect.left, 8), vw - width - 8);
    popup.style.left = Math.round(left) + 'px';
    popup.style.top = Math.round(Math.max(8, Math.min(top, vh - h - 8))) + 'px';
  }

  function schedulePosition() {
    if (rafId) return;
    rafId = requestAnimationFrame(function () {
      rafId = 0;
      position();
    });
  }

  function setActive(i, scroll) {
    if (!items.length) return;
    activeIndex = i;
    for (var k = 0; k < items.length; k++) items[k].classList.toggle('is-active', k === activeIndex);
    if (scroll && items[activeIndex]) {
      items[activeIndex].scrollIntoView({ block: 'nearest' });
    }
    if (openSel && items[activeIndex]) {
      var id = 'cv-opt-' + activeIndex;
      items[activeIndex].id = id;
      openSel.setAttribute('aria-activedescendant', id);
    }
  }

  function firstEnabled(sel) {
    var idx = enabledIndexes(sel);
    return idx.length ? idx[0] : -1;
  }

  function open(sel) {
    if (!sel || sel.disabled || sel.multiple) return;
    if (openSel === sel) { close(); return; }
    close();
    var pop = ensurePopup();
    openSel = sel;
    sel.setAttribute('aria-haspopup', 'listbox');
    sel.setAttribute('aria-expanded', 'true');
    pop.innerHTML = '';
    items = [];

    for (var i = 0; i < sel.options.length; i++) {
      (function (i) {
        var opt = sel.options[i];
        var item = document.createElement('button');
        item.type = 'button';
        item.className = 'cv-option';
        item.setAttribute('role', 'option');
        item.dataset.index = String(i);
        var text = document.createElement('span');
        text.className = 'cv-option-text';
        var raw = String(opt.textContent || '').replace(/\s+/g, ' ').trim();
        text.textContent = raw || '\u00a0';
        item.appendChild(text);
        item.title = raw;
        if (opt.disabled) {
          item.disabled = true;
          item.classList.add('is-disabled');
        }
        if (i === sel.selectedIndex) {
          item.classList.add('is-selected');
          item.setAttribute('aria-selected', 'true');
        }
        item.addEventListener('mouseenter', function () {
          if (!opt.disabled) setActive(i, false);
        });
        item.addEventListener('click', function (e) {
          e.preventDefault();
          e.stopPropagation();
          choose(i);
        });
        pop.appendChild(item);
        items.push(item);
      })(i);
    }

    if (!items.length) { close(); return; }

    var start = sel.selectedIndex;
    if (start < 0 || (sel.options[start] && sel.options[start].disabled)) start = firstEnabled(sel);
    if (start < 0) { close(); return; }

    pop.hidden = false;
    position();
    setActive(start, true);
  }

  function onViewportChange() {
    if (!openSel) return;
    schedulePosition();
  }

  function choose(i) {
    var sel = openSel;
    if (!sel) return;
    if (!sel.isConnected) { close(); return; }
    var opt = sel.options[i];
    if (!opt || opt.disabled) return;
    close();
    if (sel.selectedIndex !== i) {
      sel.selectedIndex = i;
      sel.dispatchEvent(new Event('input', { bubbles: true }));
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    }
    try { sel.focus({ preventScroll: true }); } catch (err) { sel.focus(); }
  }

  function move(dir) {
    if (!items.length) return;
    var list = enabledIndexes(openSel);
    if (!list.length) return;
    var pos = list.indexOf(activeIndex);
    if (pos === -1) pos = 0;
    pos = (pos + dir + list.length) % list.length;
    setActive(list[pos], true);
  }

  function triggerKey(e) {
    return e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter' ||
      e.key === ' ' || e.key === 'Spacebar' || e.key === 'Alt+ArrowDown' ||
      (e.altKey && (e.key === 'ArrowDown' || e.key === 'ArrowUp'));
  }

  // 鼠标：拦截原生下拉，改为自定义弹层
  document.addEventListener('mousedown', function (e) {
    if (e.button !== 0) return;
    var sel = e.target && e.target.closest ? e.target.closest('select') : null;
    if (sel) {
      e.preventDefault();
      if (!sel.disabled) {
        try { sel.focus({ preventScroll: true }); } catch (err) { sel.focus(); }
        open(sel);
      }
      return;
    }
    if (openSel && popup && !popup.contains(e.target)) close();
  }, true);

  document.addEventListener('click', function (e) {
    var sel = e.target && e.target.closest ? e.target.closest('select') : null;
    if (sel) { e.preventDefault(); return; }
    if (openSel && popup && !popup.contains(e.target)) close();
  }, true);

  // 点击 <label for="..."> 时同样打开自定义弹层
  document.addEventListener('click', function (e) {
    var label = e.target && e.target.closest ? e.target.closest('label[for]') : null;
    if (!label) return;
    var ctl = document.getElementById(label.getAttribute('for'));
    if (ctl && ctl.tagName === 'SELECT' && !ctl.disabled) {
      e.preventDefault();
      try { ctl.focus({ preventScroll: true }); } catch (err) { ctl.focus(); }
      open(ctl);
    }
  }, true);

  // 键盘：拦截原生打开并支持弹层内导航
  document.addEventListener('keydown', function (e) {
    var sel = e.target && e.target.tagName === 'SELECT' ? e.target : null;
    if (!openSel) {
      if (!sel || sel.disabled) return;
      if (triggerKey(e)) {
        e.preventDefault();
        open(sel);
      }
      return;
    }
    if (sel && sel !== openSel) { close(); return; }
    switch (e.key) {
      case 'ArrowDown': e.preventDefault(); move(1); break;
      case 'ArrowUp': e.preventDefault(); move(-1); break;
      case 'Home': e.preventDefault();
        if (enabledIndexes(openSel).length) setActive(enabledIndexes(openSel)[0], true);
        break;
      case 'End': e.preventDefault();
        if (enabledIndexes(openSel).length) {
          var arr = enabledIndexes(openSel);
          setActive(arr[arr.length - 1], true);
        }
        break;
      case 'Enter': case ' ': case 'Spacebar':
        e.preventDefault();
        if (activeIndex >= 0) choose(activeIndex);
        break;
      case 'Escape': e.preventDefault(); close(); break;
      case 'Tab': close(); break;
      default: break;
    }
  }, true);

  window.addEventListener('resize', onViewportChange);
  window.addEventListener('scroll', onViewportChange, true);
  window.addEventListener('blur', onViewportChange);
})();
