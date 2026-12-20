"""界面缓存的回归检查：新版脚本/样式不应被旧缓存或标题栏遮住。"""
from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "backend" / "frontend"


def test_drawer_overlay_respects_titlebar_with_safe_fallback() -> None:
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    match = re.search(r"\.overlay\[data-drawer-overlay\]\s*\{([^}]+)\}", css)
    assert match is not None
    body = re.sub(r"\s+", " ", match.group(1)).strip()
    assert body == "top: var(--titlebar-h, 46px);"


def test_changed_frontend_assets_are_cache_busted() -> None:
    index = (FRONTEND / "index.html").read_text(encoding="utf-8")
    expected_min = {
        "styles.css": 51,
        "v06.css": 7,
        "v06.js": 13,
        "app.js": 50,
    }
    for name, minimum in expected_min.items():
        match = re.search(rf"/static/{re.escape(name)}\?v=(\d+)", index)
        assert match is not None, name
        assert int(match.group(1)) >= minimum, name


def test_main_service_revalidates_static_assets() -> None:
    main = (ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert 'request.url.path.startswith("/static/")' in main
    assert 'response.headers["Cache-Control"] = "no-cache, max-age=0, must-revalidate"' in main
