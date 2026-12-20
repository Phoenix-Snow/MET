"""Regression checks for the visible launcher handoff after leaving the app."""
from __future__ import annotations

from pathlib import Path


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def test_exit_switches_page_before_waiting_for_shutdown() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    start = app.index("function confirmExitSystem()")
    end = app.index("\nfunction openUploadModal()", start)
    handler = app[start:end]
    assert "window.location.replace('/static/launcher.html?leaving=1" in handler
    assert "await " not in handler
    assert "/api/system/shutdown" not in handler
    assert "waitForLauncherPage" not in app


def test_leaving_launcher_disables_buttons_then_stops_service_asynchronously() -> None:
    page = (FRONTEND / "launcher.html").read_text(encoding="utf-8")
    assert "get('leaving') === '1'" in page
    leaving_branch = page[page.index("if (leaving) {"):]
    assert "setBusy(true)" in leaving_branch
    assert "finishExitToLauncher();" in leaving_branch
    # Returning early must not attach normal launcher click handlers in this mode.
    assert leaving_branch.index("finishExitToLauncher();") < leaving_branch.index("startBtn.addEventListener")
    fn = page[page.index("async function finishExitToLauncher()"):page.index("async function exitLauncher()")]
    assert "fetch('/api/system/shutdown'" in fn
    assert "'X-Exit-Confirm': '1'" in fn
    assert "data-launcher-page" in fn
    assert "window.location.replace('/?t='" in fn
    assert "startBtn.disabled = value" in page
    assert "exitBtn.disabled = value" in page


def test_home_cache_busts_updated_exit_script() -> None:
    index = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert '<script src="/static/app.js?v=56" defer></script>' in index
    assert '<script src="/static/kb.js?v=6" defer></script>' in index


def test_launcher_has_opt_in_selfcheck_checkbox_and_busy_feedback() -> None:
    page = (FRONTEND / "launcher.html").read_text(encoding="utf-8")
    # 可选自检：复选框默认不勾选，只有用户主动打勾才执行完整自检。
    assert '<input type="checkbox" id="selfcheck-toggle">' in page
    tag_start = page.index('id="selfcheck-toggle"')
    tag_slice = page[tag_start - 3:tag_start + 60]
    assert "checked" not in tag_slice
    assert "启动前运行完整自检（可选）" in page
    assert "var wantSelfcheck = !!(selfcheckToggle && selfcheckToggle.checked);" in page
    assert "selfcheck: wantSelfcheck" in page
    assert "selfcheckToggle.disabled = value" in page
    # 防“以为卡死”：启动中有转圈动画与已用时计时。
    assert 'id="spinner"' in page
    assert "@keyframes spin" in page
    assert "已用时 " in page
    assert "window.setInterval(updateElapsed, 500)" in page
