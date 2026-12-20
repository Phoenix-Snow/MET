"""v0.8.2 回归：宽表拖动预览；知识库可见性下拉样式与免确认即时生效。"""
from __future__ import annotations

from pathlib import Path


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def test_preview_table_has_dedicated_nowrap_horizontal_scroller() -> None:
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    assert ".preview-table-wrap {" in css
    assert "overflow-x: auto" in css
    assert "::-webkit-scrollbar { height: 12px; }" in css
    assert ".preview-table { width: max-content; min-width: 100%;" in css
    assert "white-space: nowrap; word-break: normal; overflow-wrap: normal;" in css
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert 'class="table-wrap preview-table-wrap" role="region" tabindex="0"' in app
    assert 'table class="table preview-table"' in app
    assert "其余 ${p.columns.length} 列" in app


def test_preview_can_be_dragged_horizontally_with_mouse() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "const previewPan =" in app
    assert "previewPan.wrap.scrollLeft = previewPan.startLeft - (e.clientX - previewPan.startX);" in app
    assert "wrap.setPointerCapture(e.pointerId)" in app
    assert "document.addEventListener('pointerup', stopPreviewPan)" in app
    assert "document.addEventListener('pointercancel', stopPreviewPan)" in app
    assert "wrap.scrollWidth <= wrap.clientWidth + 1" in app


def test_kb_visibility_has_styled_compact_control_and_no_confirmation() -> None:
    kb = (FRONTEND / "kb.js").read_text(encoding="utf-8")
    assert 'class="kb-row-vis ${vis === \'public\' ? \'is-public\' : \'is-private\'}"' in kb
    # 仅删除文档保留确认；可见性切换和保存不再弹 confirm，立即 PATCH 并写入审计。
    assert kb.count("window.confirm") == 1
    assert "确认将该文档改为公开" not in kb
    assert "确认将这篇文档设为公开" not in kb
    assert "method: 'PATCH', body: JSON.stringify({ visibility: next })" in kb
    assert "已立即生效并写入审计" in kb
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    assert "appearance: none; -webkit-appearance: none;" in css
    assert ".kb-row-vis.is-public" in css and ".kb-row-vis.is-private" in css
    assert ".kb-row-vis:focus-visible" in css
