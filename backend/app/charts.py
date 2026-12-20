"""图表智能体：用 matplotlib 生成过程时序图与月尺度汇总图。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]


def _setup_font() -> str | None:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                font_manager.fontManager.addfont(path)
                prop = font_manager.FontProperties(fname=path)
                plt.rcParams["font.sans-serif"] = [prop.get_name()]
                plt.rcParams["axes.unicode_minus"] = False
                return prop.get_name()
            except Exception:
                continue
    plt.rcParams["axes.unicode_minus"] = False
    return None


def make_charts(task_id: str, analysis: dict[str, Any], out_dir: Path) -> list[dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    _setup_font()
    kind = analysis.get("kind")
    unit = analysis.get("variable_unit") or ""
    variable = analysis.get("variable") or "value"
    title_subject = analysis.get("question") or f"{variable} 变化"
    points = analysis.get("daily_points") or []
    charts: list[dict[str, Any]] = []
    if not points:
        return charts
    df = pd.DataFrame({"t": pd.to_datetime([p["t"] for p in points]), "v": [p["v"] for p in points]}).dropna()
    if df.empty:
        return charts

    # 图 1：日尺度过程
    fig, ax = plt.subplots(figsize=(12, 4.8), dpi=130)
    if kind == "precipitation":
        ax.bar(df["t"], df["v"], width=1.0, color="#2b7bba", alpha=0.85, label="日降水量")
        for ev in (analysis.get("events") or [])[:5]:
            try:
                ax.axvspan(pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"]) + pd.Timedelta(days=1),
                           color="#ff7f0e", alpha=0.12)
            except Exception:
                pass
        ax.set_ylabel("降水量 (mm)")
        ax.set_title("逐日降水量与主要降水过程（橙色底纹）", fontsize=13, pad=10)
    else:
        ax.plot(df["t"], df["v"], color="#2b7bba", linewidth=1.5, label="日值")
        if kind == "temperature":
            ax.axhline(35, color="#d62728", linestyle="--", linewidth=1, alpha=0.7, label="35℃ 高温线")
            ax.axhline(0, color="#1f77b4", linestyle=":", linewidth=1, alpha=0.7, label="0℃ 低温线")
        ax.set_ylabel(f"{variable} ({unit})")
        ax.set_title(f"{variable} 逐日变化", fontsize=13, pad=10)
        ax.legend(loc="best", frameon=False, fontsize=9)
    ax.set_xlabel("日期")
    ax.grid(axis="y", alpha=0.25, linestyle="--")
    if len(df) > 120:
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=10))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
    for lbl in ax.get_xticklabels():
        lbl.set_rotation(30)
        lbl.set_ha("right")
    fig.tight_layout()
    p1 = out_dir / f"{task_id}_series.png"
    fig.savefig(p1, bbox_inches="tight")
    plt.close(fig)
    charts.append({"path": str(p1), "name": "逐日变化图", "title": "逐日变化图",
                   "type": "image", "description": f"{analysis.get('dataset_name')} / {variable}"})

    # 图 2：月尺度汇总
    monthly = analysis.get("monthly") or []
    if monthly:
        mdf = pd.DataFrame(monthly)
        fig, ax = plt.subplots(figsize=(12, 4.2), dpi=130)
        label = "月累计降水 (mm)" if kind == "precipitation" else f"月均值 ({unit})"
        if kind == "precipitation":
            ax.bar(mdf["month"], mdf["value"], color="#2b7bba", alpha=0.85, label=label)
        else:
            ax.plot(mdf["month"], mdf["value"], marker="o", markersize=4, color="#2b7bba", linewidth=1.6, label=label)
        ax.set_title("月尺度汇总", fontsize=13, pad=10)
        ax.set_xlabel("月份")
        ax.set_ylabel(label)
        ax.grid(axis="y", alpha=0.25, linestyle="--")
        ax.legend(loc="best", frameon=False, fontsize=9)
        if len(mdf) > 16:
            step = max(1, len(mdf) // 12)
            ax.set_xticks(range(0, len(mdf), step))
            ax.set_xticklabels(mdf["month"].iloc[::step], rotation=30, ha="right")
        else:
            for lbl in ax.get_xticklabels():
                lbl.set_rotation(30)
                lbl.set_ha("right")
        fig.tight_layout()
        p2 = out_dir / f"{task_id}_monthly.png"
        fig.savefig(p2, bbox_inches="tight")
        plt.close(fig)
        charts.append({"path": str(p2), "name": "月尺度汇总图", "title": "月尺度汇总图",
                       "type": "image", "description": f"{analysis.get('dataset_name')} / {variable}"})
    return charts
