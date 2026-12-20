"""v0.8.2 回归：分析工作台的逐日变化图 / 月尺度汇总图改为动态交互图表。"""
from __future__ import annotations

from pathlib import Path


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def _between(app: str, start_marker: str, end_marker: str) -> str:
    start = app.index(start_marker)
    end = app.index(end_marker, start + 1)
    return app[start:end]


def test_render_charts_tab_uses_dynamic_hosts_for_daily_and_monthly() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    renderer = _between(app, "function renderChartsTab(d)", "\nfunction renderBoardTab(")
    assert "analysisArtifactForTask(d)" in renderer
    assert "taskChartKind(a)" in renderer
    assert 'data-task-chart="${kind}"' in renderer
    helper = _between(app, "function analysisArtifactForTask(d)", "\nfunction taskChartKind(")
    # Windows 产物路径用反斜杠，匹配 analysis.json 时不能只认 '/'。
    assert r"/(?:^|[\\/])analysis\.json$/i" in helper
    # 没有 analysis.json 或图表名不匹配时仍保留静态图回退。
    assert "artifact-img" in renderer
    assert 'data-action="zoom-image"' in renderer

    spec = _between(app, "function taskChartSpec(analysis, kind)", "\nasync function mountTaskChartHost(")
    assert "seriesMode: true" in spec
    assert "window.MetChart.mount(host, spec)" in app
    assert "freq: monthly ? 'month' : 'day'" in spec
    assert "analysis.daily_points" in spec
    assert "analysis.monthly" in spec
    assert "opts.hlines" in spec
    assert "opts.bands" in spec


def test_task_charts_mount_after_render_and_clean_up_before_rerender() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    main = _between(app, "function renderTaskMain()", "\nfunction renderAgentCards(")
    assert "destroyTaskCharts();" in main
    assert "mountTaskCharts()" in main
    assert "mountReportCharts()" in main
    assert "function destroyTaskCharts()" in app
    assert "typeof chart.destroy === 'function'" in app
    assert "state.taskCharts" in app
    assert "data-fallback-src" in app


def test_report_preview_upgrades_task_chart_images_to_dynamic_charts() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    report_mount = _between(app, "function mountReportCharts()", "\nfunction renderChartsTab(")
    assert r"/\/api\/artifacts\/([^/]+)\/file/" in report_mount
    assert "report-chart-card" in report_mount
    assert "mountTaskChartHost(" in report_mount
    ensure = _between(app, "function ensureTaskReport()", "\nfunction artifactIcon(")
    assert "mountReportCharts();" in ensure


def test_chart_library_supports_month_frequency_and_reference_overlays() -> None:
    chart = (FRONTEND / "chart.js").read_text(encoding="utf-8")
    assert "if (freq === 'month') return d.getFullYear()" in chart
    assert "freq === 'month' ? 2592000000" in chart
    assert "stepMs: stepMs" in chart
    assert "dchart-band" in chart
    assert "dchart-hline" in chart
    index = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/static/styles.css?v=53">' in index
    assert '<script src="/static/chart.js?v=6" defer></script>' in index
    assert '<script src="/static/app.js?v=56" defer></script>' in index
