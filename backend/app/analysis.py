"""气象分析：数据选择、统计诊断、过程识别。"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from .catalog import list_datasets
from .db import get_conn, row_to_dict
from .query import aggregate_stats, dataset_stats, grid_stats, query_rows, timeseries

KIND_KEYWORDS = {
    "precipitation": ["降水", "降雨", "暴雨", "雨量", "prcp", "precip", "rain"],
    "temperature": ["气温", "温度", "高温", "低温", "炎热", "寒冷", "tmax", "tmin", "temperature"],
    "humidity": ["湿度", "相对湿度", "humidity"],
    "pressure": ["气压", "表面气压", "pressure"],
}

VAR_PREFERENCE = {
    "precipitation": ["precipitation", "prcp_mm"],
    "temperature": ["temperature_2m", "tavg_c", "tmax_c", "tmin_c", "t2m", "2t", "air"],
    "humidity": ["relative_humidity_2m"],
    "pressure": ["surface_pressure"],
}

# 网格/再分析变量名到语义类型的兜底映射（数据目录里没有 kind 时使用）
VAR_KIND_HINTS = {
    "air": "temperature", "t2m": "temperature", "2t": "temperature",
    "temp": "temperature", "temperature": "temperature", "temperature_2m": "temperature",
    "tp": "precipitation", "prate": "precipitation", "prcp_mm": "precipitation",
    "precipitation": "precipitation",
}


def _infer_var_kind(variable: str | None) -> str | None:
    if not variable:
        return None
    return VAR_KIND_HINTS.get(variable)


def _is_kelvin(unit: str | None, variable: str | None) -> bool:
    u = (unit or "").lower().replace(" ", "")
    if u in ("k", "kelvin", "degk", "degreek", "degrees_k"):
        return True
    return bool(variable in ("air", "t2m", "2t", "temp", "temperature") and "k" in u and "mk" not in u)


def _c_points(points: list[dict[str, Any]], offset: float = 273.15) -> list[dict[str, Any]]:
    out = []
    for p in points:
        q = dict(p)
        if q.get("v") is not None:
            q["v"] = float(q["v"]) - offset
        out.append(q)
    return out


def _infer_kind(question: str, variable: str | None = None) -> str | None:
    q = (question or "").lower()
    for kind, kws in KIND_KEYWORDS.items():
        if any(k.lower() in q for k in kws):
            return kind
    if variable:
        for ds in list_datasets():
            for v in ds.get("variables") or []:
                if v.get("name") == variable and v.get("kind"):
                    return v["kind"]
    return None


def parse_period(question: str) -> tuple[str | None, str | None]:
    q = question or ""
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月?\s*[-—~至到]\s*(\d{1,2})\s*月", q)
    if m:
        y, m1, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= m1 <= 12 and 1 <= m2 <= 12:
            start = datetime(y, m1, 1)
            end = datetime(y + (1 if m2 == 12 else 0), (1 if m2 == 12 else m2 + 1), 1) - timedelta(seconds=1)
            return start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*[-—~至到]\s*(\d{1,2})\s*月", q)
    if m:
        y, m1, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        start = datetime(y, m1, 1)
        end = datetime(y + (1 if m2 == 12 else 0), (1 if m2 == 12 else m2 + 1), 1) - timedelta(seconds=1)
        return start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", q)
    if m:
        y, m1 = int(m.group(1)), int(m.group(2))
        if 1 <= m1 <= 12:
            start = datetime(y, m1, 1)
            end = datetime(y + (1 if m1 == 12 else 0), (1 if m1 == 12 else m1 + 1), 1) - timedelta(seconds=1)
            return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
    m = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\s*[-—~至到]\s*(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", q)
    if m:
        return "-".join(m.group(i) for i in (1, 2, 3)), "-".join(m.group(i) for i in (4, 5, 6))
    return None, None


def pick_dataset(question: str, params: dict[str, Any]) -> dict[str, Any]:
    """根据问题/参数自动选择数据集和变量，返回 ds、variable、kind、start、end。"""
    kind = _infer_kind(question, params.get("variable"))
    start, end = params.get("start"), params.get("end")
    if not start and not end:
        ps, pe = parse_period(question)
        start, end = ps, pe
    explicit_id = params.get("dataset_id")
    ds_list = list_datasets()
    if explicit_id:
        ds_list = [d for d in ds_list if d["id"] == explicit_id]
        if not ds_list:
            raise ValueError(f"指定的数据集不存在: {explicit_id}")
    candidates: list[tuple[float, dict, str, str | None, str | None]] = []
    for ds in ds_list:
        if ds.get("status") != "ready" or ds.get("adapter") not in ("ghcn_csv", "open_meteo_csv", "open_meteo_json", "generic_csv", "generic_json", "excel", "parquet", "netcdf_grid"):
            continue
        if ds.get("adapter") == "netcdf_grid" and not explicit_id and not ds.get("time_column") and (start or end):
            # 无时间维的静态网格（如单时次 GFS 子集）不参与带时段的问题自动选数
            continue
        variables = ds.get("variables") or []
        if not variables:
            continue
        var = params.get("variable")
        if var and not any(v.get("name") == var for v in variables):
            var = None
        if not var:
            usable = [v for v in variables if v.get("dtype") != "datetime"
                      and v.get("name") not in ("time_bnds", "time_bounds", "bnds")]
            if kind:
                # 只选与问题语义一致的要素；网格变量 kind 为空时作为中性候选，
                # 不能把“气温”问题错配到纯降水站数据。
                pool = [v for v in usable if v.get("kind") == kind]
                if not pool:
                    pool = [v for v in usable if not v.get("kind")]
            else:
                pool = usable
            if not pool:
                continue
            if kind:
                prefs = VAR_PREFERENCE.get(kind, [])
                pool.sort(key=lambda v: (prefs.index(v["name"]) if v["name"] in prefs else 99, -(v.get("missing_rate") is None)))
                var = pool[0]["name"]
            else:
                var = pool[0]["name"]
        # 时段覆盖评分
        ds_start, ds_end = ds.get("time_start"), ds.get("time_end")
        overlap = 0.0
        score = (ds.get("quality_score") or 60) / 10.0
        if ds.get("time_start") and ds.get("time_end"):
            a0 = pd.Timestamp(start) if start else pd.Timestamp(ds_start)
            a1 = pd.Timestamp(end) if end else pd.Timestamp(ds_end)
            b0, b1 = pd.Timestamp(ds_start), pd.Timestamp(ds_end)
            left, right = max(a0, b0), min(a1, b1)
            overlap = max(0.0, (right - left).total_seconds() / 86400.0)
            score += min(overlap, 500) / 10.0
            if start and end and left <= a0 and right >= a1:
                score += 30
            span = (b1 - b0).total_seconds() / 86400.0
            want = (a1 - a0).total_seconds() / 86400.0
            if want > 0 and span > 0:
                score -= min(20.0, abs(span - want) / max(want, 1) * 5)
            if start and end and overlap <= 0:
                score -= 100
        # 站点/地名匹配
        name_blob = (ds.get("name") or "") + " " + (str(ds.get("meta") or ""))
        for place, token in {"武汉": "wuhan", "上海": "shanghai", "杭州": "hangzhou", "北京": "beijing", "广州": "guangzhou"}.items():
            if place in question and token in name_blob.lower():
                score += 20
        # 细粒度优先（小时/日），但避免严重缺测变量
        if var:
            vm = next((v for v in variables if v.get("name") == var), {})
            score -= (vm.get("missing_rate") or 0) * 10
        candidates.append((score, ds, var, ds_start, ds_end))
    if not candidates:
        raise ValueError("未找到可用于分析的数据集。请先在「数据底座」接入或扫描公开/上传数据。")
    candidates.sort(key=lambda x: x[0], reverse=True)
    _, ds, var, ds_start, ds_end = candidates[0]
    if not start:
        start = ds_start
    if not end:
        end = ds_end
    # 将请求时段裁剪到数据实际覆盖范围，并在报告里声明
    clipped = False
    if ds_start and pd.Timestamp(start) < pd.Timestamp(ds_start):
        start, clipped = ds_start, True
    if ds_end and pd.Timestamp(end) > pd.Timestamp(ds_end):
        end, clipped = ds_end, True
    return {"dataset": ds, "variable": var, "kind": kind or _var_kind(ds, var) or _infer_var_kind(var),
            "start": start, "end": end, "clipped": clipped, "auto_selected": not bool(explicit_id)}


def _var_kind(ds: dict[str, Any], variable: str) -> str | None:
    for v in ds.get("variables") or []:
        if v.get("name") == variable:
            return v.get("kind") or None
    return None


def _fmt(v: Any, digits: int = 1) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):.{digits}f}"
    except Exception:
        return str(v)


def _events_from_series(points: list[dict[str, Any]], threshold: float, key: str = "v") -> list[dict[str, Any]]:
    """连续（按日相邻）超过阈值的天气过程。"""
    events: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    prev = None
    for p in points:
        if p.get(key) is None:
            continue
        t = pd.Timestamp(p["t"]).normalize()
        if p[key] >= threshold:
            if prev is not None and (t - prev).days > 1 and cur:
                events.append(_summarize_event(cur, threshold))
                cur = []
            cur.append({"date": t.strftime("%Y-%m-%d"), "v": float(p[key])})
            prev = t
        else:
            if cur:
                events.append(_summarize_event(cur, threshold))
                cur = []
            prev = t
    if cur:
        events.append(_summarize_event(cur, threshold))
    events.sort(key=lambda e: e["total"], reverse=True)
    return events


def _summarize_event(cur: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
    return {
        "start": cur[0]["date"], "end": cur[-1]["date"], "days": len(cur),
        "total": round(sum(x["v"] for x in cur), 1),
        "max": round(max(x["v"] for x in cur), 1),
        "peak_date": max(cur, key=lambda x: x["v"])["date"],
        "threshold": threshold,
    }


def _monthly(points: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    if not points:
        return []
    df = pd.DataFrame({"t": pd.to_datetime([p["t"] for p in points]), "v": [p["v"] for p in points]})
    if df["v"].isna().all():
        return []
    df["month"] = df["t"].dt.strftime("%Y-%m")
    grouped = df.groupby("month")["v"]
    agg = grouped.sum() if mode == "sum" else grouped.mean()
    counts = grouped.count()
    mx = grouped.max()
    return [{"month": m, "value": round(float(agg[m]), 1), "count": int(counts[m]), "max": round(float(mx[m]), 1) if pd.notna(mx[m]) else None}
            for m in agg.index]


def run_analysis(resolved: dict[str, Any], question: str = "") -> dict[str, Any]:
    ds = resolved["dataset"]
    ds_id = ds["id"]
    variable = resolved["variable"]
    start, end = resolved.get("start"), resolved.get("end")
    kind = resolved.get("kind")
    if ds.get("status") == "archived":
        raise ValueError("归档数据尚不支持分析")
    stats = aggregate_stats(ds_id, variable, start, end)
    unit = stats.get("unit", "")
    # 无时间维的网格场（单时次 GRIB 等）做空间统计，不进行时间过程识别
    if ds.get("adapter") == "netcdf_grid" and not ds.get("time_column"):
        orig_unit = unit
        if kind == "temperature" and _is_kelvin(unit, variable):
            for k in ("mean", "min", "max", "p50", "p90", "p95", "sum"):
                if stats.get(k) is not None:
                    stats[k] = float(stats[k]) - 273.15
            stats["unit"] = "℃"
            stats["unit_original"] = orig_unit
            unit = "℃"
        shape = stats.get("shape") or []
        shape_txt = "×".join(str(x) for x in shape) if shape else "未知"
        summary = (
            f"该数据为单时次/无时间维的空间网格场（{shape_txt} 格点，有效格点 {stats.get('valid')} 个）；"
            f"{variable} 空间平均 {_fmt(stats.get('mean'))} {unit}，最高 {_fmt(stats.get('max'))} {unit}，"
            f"最低 {_fmt(stats.get('min'))} {unit}。数据没有时间维，故仅做空间场诊断，不做逐日趋势或事件识别。"
        )
        return {
            "dataset_id": ds_id, "dataset_name": ds.get("name"), "dataset_source": ds.get("source"),
            "dataset_license": ds.get("license"), "dataset_quality": ds.get("quality_score"),
            "variable": variable, "variable_unit": unit, "kind": kind,
            "start": start, "end": end, "question": question,
            "stats": stats, "monthly": [], "daily_points": [],
            "events": [], "threshold_hits": {}, "summary": summary,
            "method": "对网格变量全部有效格点计算空间统计（均值、极值、分位数、标准差）；温度单位为开尔文时换算为摄氏度；不做时间聚合与缺测插补。",
        }
    temp_to_c = bool(kind == "temperature" and _is_kelvin(unit, variable))
    # 日尺度序列
    daily_agg = "sum" if kind == "precipitation" else "mean"
    daily = timeseries(ds_id, variable, start, end, freq="day", agg=daily_agg, limit=5000)
    points = daily.get("points", [])
    if temp_to_c:
        points = _c_points(points)
        for k in ("mean", "min", "max", "p50", "p90", "p95", "sum"):
            if stats.get(k) is not None:
                stats[k] = float(stats[k]) - 273.15
        stats["unit"] = "℃"
        stats["unit_original"] = unit
        unit = "℃"
    monthly_mode = "sum" if kind == "precipitation" else "mean"
    monthly = _monthly(points, monthly_mode)
    result: dict[str, Any] = {
        "dataset_id": ds_id, "dataset_name": ds.get("name"), "dataset_source": ds.get("source"),
        "dataset_license": ds.get("license"), "dataset_quality": ds.get("quality_score"),
        "variable": variable, "variable_unit": unit, "kind": kind,
        "start": start, "end": end, "question": question,
        "stats": stats, "monthly": monthly, "daily_points": points,
        "events": [], "threshold_hits": {}, "summary": "", "method": "",
    }
    if not points:
        result["summary"] = "所选时段内没有可用观测值，无法形成有效分析。"
        return result
    vals = [p["v"] for p in points if p.get("v") is not None]
    if kind == "precipitation":
        total = float(sum(vals))
        mx = max(vals)
        peak_point = max(points, key=lambda p: p.get("v") or -1)
        hits = {
            "rain_days_0.1": sum(1 for v in vals if v >= 0.1),
            "rain_days_10": sum(1 for v in vals if v >= 10),
            "rain_days_25": sum(1 for v in vals if v >= 25),
            "rain_days_50": sum(1 for v in vals if v >= 50),
        }
        events = _events_from_series(points, 1.0)
        result["events"] = events[:10]
        result["threshold_hits"] = hits
        result["summary"] = (
            f"所选时段累计降水 {total:.1f} mm，日最大降水 {mx:.1f} mm（{str(peak_point['t'])[:10]}）；"
            f"小雨及以上日数（≥0.1 mm）{hits['rain_days_0.1']} 天，大雨及以上（≥25 mm）{hits['rain_days_25']} 天，"
            f"暴雨及以上（≥50 mm）{hits['rain_days_50']} 天；共识别 {len(events)} 段连续降水过程。"
        )
        result["method"] = "按日对降水量求和；以日降水量 ≥1.0 mm 且日期连续定义一次降水过程；≥25 mm 记为大雨日，≥50 mm 记为暴雨日；未做缺测插补。"
    elif kind == "temperature":
        tmax_daily = timeseries(ds_id, variable, start, end, freq="day", agg="max", limit=5000).get("points", [])
        tmin_daily = timeseries(ds_id, variable, start, end, freq="day", agg="min", limit=5000).get("points", [])
        if temp_to_c:
            tmax_daily = _c_points(tmax_daily)
            tmin_daily = _c_points(tmin_daily)
        maxv, minv = max(vals), min(vals)
        hot_days = sum(1 for p in tmax_daily if (p.get("v") or -1e9) >= 35)
        cold_days = sum(1 for p in tmin_daily if (p.get("v") or 1e9) <= 0)
        hot_events = _events_from_series(tmax_daily, 35.0)
        # 冷过程单独按 ≤0 处理
        cold_events = []
        cur = []
        prev = None
        for p in tmin_daily:
            if p.get("v") is None:
                continue
            t = pd.Timestamp(p["t"]).normalize()
            if p["v"] <= 0:
                if prev is not None and (t - prev).days > 1 and cur:
                    cold_events.append({"start": cur[0]["date"], "end": cur[-1]["date"], "days": len(cur),
                                        "total": round(sum(x["v"] for x in cur), 1), "max": round(max(x["v"] for x in cur), 1),
                                        "peak_date": min(cur, key=lambda x: x["v"])["date"], "threshold": 0.0})
                    cur = []
                cur.append({"date": t.strftime("%Y-%m-%d"), "v": float(p["v"])})
                prev = t
            else:
                if cur:
                    cold_events.append({"start": cur[0]["date"], "end": cur[-1]["date"], "days": len(cur),
                                        "total": round(sum(x["v"] for x in cur), 1), "max": round(max(x["v"] for x in cur), 1),
                                        "peak_date": min(cur, key=lambda x: x["v"])["date"], "threshold": 0.0})
                    cur = []
                prev = t
        if cur:
            cold_events.append({"start": cur[0]["date"], "end": cur[-1]["date"], "days": len(cur),
                                "total": round(sum(x["v"] for x in cur), 1), "max": round(max(x["v"] for x in cur), 1),
                                "peak_date": min(cur, key=lambda x: x["v"])["date"], "threshold": 0.0})
        result["events"] = {"hot": hot_events[:8], "cold": cold_events[:8]}
        result["threshold_hits"] = {"days_ge_35": hot_days, "days_le_0": cold_days}
        result["summary"] = (
            f"所选时段平均气温 {_fmt(stats.get('mean'))} {unit}，最高 {_fmt(stats.get('max'))} {unit}，最低 {_fmt(stats.get('min'))} {unit}；"
            f"日最高气温 ≥35℃ 的天数 {hot_days} 天，日最低气温 ≤0℃ 的天数 {cold_days} 天；"
            f"识别高温过程 {len(hot_events)} 段、低温过程 {len(cold_events)} 段。"
        )
        result["method"] = "逐日计算均值/最高/最低；日最高 ≥35℃ 识别高温过程，日最低 ≤0℃ 识别低温过程；过程按日期连续聚合；未做缺测插补。"
    else:
        result["summary"] = (
            f"所选时段 {variable} 平均 {_fmt(stats.get('mean'))} {unit}，最高 {_fmt(stats.get('max'))} {unit}，"
            f"最低 {_fmt(stats.get('min'))} {unit}，P95 为 {_fmt(stats.get('p95'))} {unit}。"
        )
        result["method"] = "按日聚合后做描述统计（均值、极值、分位数）；该要素暂不做过程事件识别。"
    # 样本量提示
    if len(vals) < 5:
        result["summary"] += f" 注意：有效日样本仅 {len(vals)} 个，统计结论不稳定。"
    if ds.get("adapter") == "netcdf_grid":
        result["summary"] += " 说明：网格数据采用全部经纬格点的空间平均，代表区域/全球平均状况，不等同于单个气象站观测。"
        result["method"] += " 网格数据先对全部空间格点取平均得到区域/全球日序列，再做日阈值与过程识别。"
    return result


def analyze_dataset_overview(dataset_id: str, question: str = "") -> dict[str, Any]:
    """数据集概览模式：不限定要素，用于“无预测基础数据处理”演示。"""
    from .governance import get_dataset

    d = get_dataset(dataset_id)
    if not d:
        raise ValueError(f"数据集不存在: {dataset_id}")
    stats = dataset_stats(dataset_id)
    return {"dataset": d, "stats": stats, "question": question}
