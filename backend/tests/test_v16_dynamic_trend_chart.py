"""v0.8.2 回归：数据集趋势图复用动态图表，多变量使用统一简洁下拉。"""
from __future__ import annotations

from pathlib import Path


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def test_dataset_trend_no_longer_uses_static_svg() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    start = app.index("function renderDatasetChart(ds)")
    end = app.index("\nfunction buildChart(", start + 1)
    renderer = app[start:end]
    assert "window.MetChart.mount(host" in renderer
    assert "seriesMode: true" in renderer
    assert "history: s.points.map" in renderer
    assert "<svg" not in renderer
    assert "buildChart(s.points" not in renderer


def test_dataset_trend_cleans_up_before_rerender_and_closes() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "function destroyDatasetSeriesChart()" in app
    assert app.count("destroyDatasetSeriesChart();") >= 3
    assert "state.datasetSeriesChart = null" in app
    assert "typeof chart.destroy === 'function'" in app


def test_variable_picker_is_shared_and_omits_long_description() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "return `${v.name}${v.unit ? ' · ' + v.unit : ''}`;" in app
    assert "esc(variableOptionLabel(v))" in app
    # 特征名和单位简短显示，解释文字保留在图表标题/字段表，不挤进窄下拉。
    start = app.index("function variableOptions(")
    end = app.index("\nfunction ", start + 1)
    assert "description" not in app[start:end]


def test_chart_library_supports_dataset_series_hover_zoom_and_bars() -> None:
    chart = (FRONTEND / "chart.js").read_text(encoding="utf-8")
    assert "opts.seriesMode" in chart
    assert "opts.bar" in chart
    assert "openModal(opts)" in chart
    assert "showHover(" in chart
    index = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert '<script src="/static/chart.js?v=6" defer></script>' in index
    assert '<script src="/static/app.js?v=56" defer></script>' in index


def test_chart_modal_escape_closes_only_the_modal_not_dataset_drawer() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    start = app.index("document.addEventListener('keydown', (e) => {")
    end = app.index("if (e.key === 'Enter'", start)
    esc = app[start:end]
    assert "document.querySelector('.dchart-modal')" in esc
    assert esc.index("document.querySelector('.dchart-modal')") < esc.index("closeDrawer()")
    chart = (FRONTEND / "chart.js").read_text(encoding="utf-8")
    assert "document.addEventListener('keydown', onKey)" in chart
