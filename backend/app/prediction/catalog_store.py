"""预测模型/论文目录：把看过的论文、模型、输入输出格式与查询时间持久化，便于下次跳过。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .. import config

PREDICTION_DIR = config.RUNTIME_DIR / "predictions"
CATALOG_FILE = PREDICTION_DIR / "model_catalog.json"
BUNDLED_CATALOG = config.BASE_DIR / "docs" / "research" / "model_catalog.json"

REQUIRED_FIELDS = ("paper_title", "model_name", "input_format", "output_format", "notes", "query_time")

# 内置最小目录：即使子智能体的调研文件尚未生成，预测也能给出可信的来源与输入输出约定。
DEFAULT_CATALOG: list[dict[str, Any]] = [
    {
        "id": "dlinear",
        "paper_title": "Are Transformers Effective for Time Series Forecasting?",
        "model_name": "DLinear",
        "authors": "Zeng et al.",
        "year": 2023,
        "venue": "AAAI 2023",
        "paper_url": "https://arxiv.org/abs/2205.13504",
        "code_url": "https://github.com/cure-lab/LTSF-Linear",
        "license": "Apache-2.0",
        "params_estimate": "约 2·L·H·C（我们的实现）",
        "input_format": "[batch, lookback, channels]，单变量/多变量同形状；外生变量可拼接通道",
        "output_format": "[batch, horizon, channels]，与输入同为逐通道多变量预测",
        "hardware": "纯 NumPy 实现，CPU 即可训练/推理；无需 GPU",
        "notes": "移动平均分解为趋势+季节两支，各通道线性；轻量、可解释、自带可复现基线；默认模型。",
        "query_time": "2026-12-15",
        "status": "selected",
        "tags": ["时间序列", "线性", "本地可训练", "多变量"],
    },
    {
        "id": "nlinear",
        "paper_title": "Are Transformers Effective for Time Series Forecasting?",
        "model_name": "NLinear",
        "authors": "Zeng et al.",
        "year": 2023,
        "venue": "AAAI 2023",
        "paper_url": "https://arxiv.org/abs/2205.13504",
        "code_url": "https://github.com/cure-lab/LTSF-Linear",
        "license": "Apache-2.0",
        "params_estimate": "约 L·H·C（我们的实现）",
        "input_format": "[batch, lookback, channels]；先减去序列末值",
        "output_format": "[batch, horizon, channels]",
        "hardware": "纯 NumPy 实现，CPU 即可",
        "notes": "NLinear 作为同输入格式的线性基线与候选；当重新训练时若验证误差比现有模型低 10% 以上才替换（阈值可配置）。",
        "query_time": "2026-12-15",
        "status": "candidate",
        "tags": ["时间序列", "线性基线", "本地可训练"],
    },
]


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _normalize(entry: dict[str, Any]) -> dict[str, Any]:
    e = dict(entry)
    if not e.get("id"):
        e["id"] = (str(e.get("model_name") or "model").strip().lower().replace(" ", "-")
                   + "-" + datetime.now().strftime("%Y%m%d%H%M%S"))
    for f in REQUIRED_FIELDS:
        if f not in e or e[f] is None:
            e[f] = "" if f != "query_time" else _now_iso()
    if not e.get("status"):
        e["status"] = "reviewed"
    e.setdefault("tags", [])
    return e


def _read(path: Path) -> list[dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("items") or raw.get("models") or []
        if isinstance(raw, list):
            return [_normalize(x) for x in raw if isinstance(x, dict)]
    except Exception:
        pass
    return []


def _write(items: list[dict[str, Any]]) -> None:
    CATALOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_FILE.write_text(json.dumps({"updated_at": _now_iso(), "items": items}, ensure_ascii=False, indent=2),
                            encoding="utf-8")


def ensure_catalog() -> list[dict[str, Any]]:
    """确保运行目录里有目录文件；首次从调研文档导入，并与内置最小条目合并。"""
    seeded = _read(BUNDLED_CATALOG) if BUNDLED_CATALOG.exists() else []
    merged: dict[str, dict[str, Any]] = {e["id"]: e for e in DEFAULT_CATALOG}
    for e in seeded:
        merged[e["id"]] = e
    if not CATALOG_FILE.exists():
        items = list(merged.values())
        _write(items)
        return items
    items = _read(CATALOG_FILE)
    ids = {e["id"] for e in items}
    changed = False
    for e in merged.values():
        if e["id"] not in ids:
            items.append(_normalize(e))
            ids.add(e["id"])
            changed = True
    if changed:
        _write(items)
    return items


def list_entries() -> list[dict[str, Any]]:
    return ensure_catalog()


def get_entry(entry_id: str) -> dict[str, Any] | None:
    for e in ensure_catalog():
        if e.get("id") == entry_id or e.get("model_name", "").lower() == entry_id.lower():
            return e
    return None


def selected_entry(architecture: str = "DLinear") -> dict[str, Any]:
    """返回本次选型对应的目录记录；缺失时返回内置条目。"""
    for e in ensure_catalog():
        if str(e.get("model_name", "")).lower() == architecture.lower():
            return e
    for e in DEFAULT_CATALOG:
        if e["model_name"].lower() == architecture.lower():
            return e
    return _normalize({"id": architecture.lower(), "model_name": architecture})


def upsert_entry(entry: dict[str, Any]) -> dict[str, Any]:
    items = ensure_catalog()
    e = _normalize(entry)
    replaced = False
    for i, old in enumerate(items):
        if old.get("id") == e["id"]:
            items[i] = {**old, **e}
            replaced = True
            break
    if not replaced:
        items.append(e)
    _write(items)
    return e


def stale_entries(max_age_days: int = 30) -> list[dict[str, Any]]:
    """查询时间超过 max_age_days 的条目：下次科研应先刷新这些，而不是重新查全部。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    out = []
    for e in ensure_catalog():
        qt = str(e.get("query_time") or "")
        try:
            from datetime import datetime as _dt

            t = _dt.fromisoformat(qt.replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
        except Exception:
            out.append({**e, "stale_reason": "query_time 无法解析"})
            continue
        if t < cutoff or e.get("status") == "pending":
            out.append(e)
    return out
