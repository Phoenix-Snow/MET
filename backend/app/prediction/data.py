"""预测数据加载：系统已保存数据集 + Open-Meteo 最新观测窗口（仅作推理上下文）。"""
from __future__ import annotations

import math
import re
import gzip
import time
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from .. import query as query_mod

CITY_COORDS: dict[str, tuple[float, float]] = {
    "武汉": (30.5928, 114.3055),
    "武昌": (30.546, 114.342),
    "汉口": (30.618, 114.283),
    "上海": (31.2304, 121.4737),
    "宝山": (31.4, 121.467),
    "杭州": (30.2741, 120.1551),
    "萧山": (30.17, 120.27),
    "北京": (39.9042, 116.4074),
    "广州": (23.1291, 113.2644),
    "南京": (32.0603, 118.7969),
    "成都": (30.5728, 104.0668),
    "西安": (34.3416, 108.9398),
    "深圳": (22.5431, 114.0579),
    "重庆": (29.563, 106.5516),
}

_ALIAS = {"武汉": ["武汉", "武昌", "汉口", "武汉站"], "上海": ["上海", "宝山"], "杭州": ["杭州", "萧山"],
          "北京": ["北京"], "广州": ["广州"]}

HOURLY_NAME_MAP = {
    "temperature_2m": "temperature_2m",
    "precipitation": "precipitation",
    "relative_humidity_2m": "relative_humidity_2m",
    "surface_pressure": "surface_pressure",
    "wind_speed_10m": "wind_speed_10m",
    "t2m": "temperature_2m",
}

DAILY_NAME_MAP = {
    "tavg_c": "temperature_2m_mean",
    "tmax_c": "temperature_2m_max",
    "tmin_c": "temperature_2m_min",
    "prcp_mm": "precipitation_sum",
    "snwd_mm": "snowfall_sum",
    "temperature_2m": "temperature_2m_mean",
    "precipitation": "precipitation_sum",
    "relative_humidity_2m": "relative_humidity_2m_mean",
    "surface_pressure": "surface_pressure_mean",
    "relative_humidity_2m_mean": "relative_humidity_2m_mean",
    "surface_pressure_mean": "surface_pressure_mean",
}

HOURS_PER_DAY = 24

# 同源刷新结果短缓存：计划预览与正式运行通常相隔几十秒到几分钟，
# 复用同一份刷新结果既能保证训练/推理同源，也能避免反复请求公共接口。
_SOURCE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_SOURCE_TTL_SECONDS = 300


def _get_json(url: str, params: dict[str, Any], timeout: float, retries: int = 2) -> dict[str, Any]:
    import httpx

    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = httpx.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
    assert last is not None
    raise last

GHCN_RAW_VAR_MAP: dict[str, tuple[str, float]] = {
    "tavg_c": ("TAVG", 0.1),
    "tmax_c": ("TMAX", 0.1),
    "tmin_c": ("TMIN", 0.1),
    "prcp_mm": ("PRCP", 0.1),
    "snwd_mm": ("SNWD", 1.0),
}


def subset_load(load: dict[str, Any], keep: list[str]) -> dict[str, Any]:
    """按列名子集裁剪 load（避免为过滤低覆盖变量再次联网）。"""
    cur = list(load.get("variables") or [])
    idx = [cur.index(v) for v in keep if v in cur]
    kept = [cur[i] for i in idx]
    out = dict(load)
    out["variables"] = kept
    out["values"] = np.asarray(load.get("values"))[:, idx]
    out["valid_fraction"] = {k: (load.get("valid_fraction") or {}).get(k, 0.0) for k in kept}
    out["last_valid"] = {k: (load.get("last_valid") or {}).get(k) for k in kept}
    out["variable_meta"] = {k: (load.get("variable_meta") or {}).get(k, {}) for k in kept}
    return out


def detect_city(text: str, ds: dict[str, Any] | None = None) -> str | None:
    """从问题文本/数据集名称中识别城市，返回规范城市名。"""
    hay = text or ""
    if ds:
        hay += " " + str(ds.get("name", "")) + " " + str(ds.get("description", ""))
    for city, aliases in _ALIAS.items():
        if any(a in hay for a in aliases):
            return city
    return None


def coords_for(question: str, ds: dict[str, Any]) -> tuple[float, float, str] | None:
    city = detect_city(question)
    if city:
        lat, lon = CITY_COORDS[city]
        return lat, lon, city
    ds_city = detect_city("", ds)
    if ds_city:
        lat, lon = CITY_COORDS[ds_city]
        return lat, lon, ds_city
    return None


def infer_kind(name: str, meta: dict[str, Any] | None = None) -> str:
    k = str((meta or {}).get("kind") or "").lower()
    if k in ("temperature", "precipitation", "humidity", "pressure", "wind"):
        return k
    n = (name or "").lower()
    if any(s in n for s in ("temp", "tavg", "tmax", "tmin", "t2m", "air", "气温", "温度")):
        return "temperature"
    if any(s in n for s in ("precip", "prcp", "precip", "rain", "降水", "降雨")):
        return "precipitation"
    if any(s in n for s in ("rh", "humid", "湿度")):
        return "humidity"
    if any(s in n for s in ("pressure", "slp", "气压")):
        return "pressure"
    if "wind" in n:
        return "wind"
    return k or "other"


def _freq_from_times(ts: pd.DatetimeIndex) -> str:
    if len(ts) < 3:
        return "day"
    diffs = pd.Series(ts).diff().dropna().dt.total_seconds()
    med = float(diffs.median()) if len(diffs) else 86400.0
    if 1500 <= med <= 7200:
        return "hour"
    return "day"


def load_local_series(dataset_id: str, variables: list[str] | None = None) -> dict[str, Any]:
    """读取标准化后的本地多变量序列（不做插值，仅返回原始数值与覆盖率）。"""
    ds = query_mod._get_ds(dataset_id)
    is_grid = ds.get("adapter") == "netcdf_grid"
    if is_grid:
        var_meta = {v["name"]: v for v in (ds.get("variables") or [])}
        names = [v for v in (variables or []) if v in var_meta] or list(var_meta)[:1]
        name = names[0]
        raw = query_mod.timeseries(dataset_id, name, freq="day", agg="mean", limit=5000)
        rows = raw.get("rows") or raw.get("items") or raw.get("data") or []
        if not rows:
            raise ValueError("该网格数据集没有可用的时间序列")
        df = pd.DataFrame(rows)
        tcol = "time" if "time" in df.columns else ("date" if "date" in df.columns else df.columns[0])
        vcol = "value" if "value" in df.columns else [c for c in df.columns if c != tcol][0]
        df = df[[tcol, vcol]].rename(columns={tcol: "__ts", vcol: name})
        df["__ts"] = pd.to_datetime(df["__ts"], errors="coerce")
        df[name] = pd.to_numeric(df[name], errors="coerce")
        df = df.dropna(subset=["__ts"]).sort_values("__ts").drop_duplicates("__ts", keep="last")
        ts = pd.DatetimeIndex(df["__ts"]).tz_localize(None) if getattr(df["__ts"].dt, "tz", None) else pd.DatetimeIndex(df["__ts"])
        values = df[[name]].to_numpy(dtype=float)
        return _pack_local(ds, ts, values, names, var_meta)

    var_meta = {v["name"]: v for v in (ds.get("variables") or [])}
    time_col = ds.get("time_column")
    if not time_col:
        raise ValueError("该数据集没有时间列，无法做时间序列预测")
    # 可选的数据列：排除明显非数值列
    if variables is None:
        variables = []
    names = [v for v in variables if v in var_meta]
    if not names:
        raise ValueError("没有可用于预测的数值变量")
    con = query_mod._duck(ds)
    try:
        qcol = query_mod._quote_ident(time_col)
        vcols = ", ".join(query_mod._quote_ident(v) for v in names)
        df = con.execute(f"SELECT {qcol} AS __ts, {vcols} FROM data WHERE {qcol} IS NOT NULL ORDER BY {qcol}").df()
    finally:
        con.close()
    if df.empty:
        raise ValueError("数据集为空")
    df["__ts"] = pd.to_datetime(df["__ts"], errors="coerce")
    df = df.dropna(subset=["__ts"]).sort_values("__ts").drop_duplicates("__ts", keep="last")
    for v in names:
        df[v] = pd.to_numeric(df[v], errors="coerce")
    tscol = df["__ts"]
    if getattr(tscol.dt, "tz", None):
        tscol = tscol.dt.tz_localize(None)
    ts = pd.DatetimeIndex(tscol)
    values = df[names].to_numpy(dtype=float)
    return _pack_local(ds, ts, values, names, var_meta)


def _pack_local(ds: dict[str, Any], ts: pd.DatetimeIndex, values: np.ndarray, names: list[str],
                var_meta: dict[str, Any]) -> dict[str, Any]:
    freq = _freq_from_times(ts)
    valid_frac = {}
    last_valid = {}
    for i, n in enumerate(names):
        col = values[:, i]
        valid = np.isfinite(col)
        valid_frac[n] = round(float(valid.mean()) if len(col) else 0.0, 4)
        if valid.any():
            last_valid[n] = ts[int(np.where(valid)[0][-1])].isoformat()
        else:
            last_valid[n] = None
    return {
        "dataset": ds,
        "ts": ts,
        "values": values,
        "variables": names,
        "variable_meta": {n: var_meta.get(n, {}) for n in names},
        "freq": freq,
        "valid_fraction": valid_frac,
        "last_valid": last_valid,
        "time_start": ts[0].isoformat() if len(ts) else None,
        "time_end": ts[-1].isoformat() if len(ts) else None,
    }


def pick_variables(ds: dict[str, Any], question: str, freq: str) -> dict[str, Any]:
    """按问题意图和数据可用性选择训练/预测变量，返回 names、target、target_kind。"""
    meta = {v["name"]: v for v in (ds.get("variables") or [])}
    q = question or ""
    wants_rain = bool(re.search(r"降雨|降水|下雨|雨量|落雨|雨天|暴雪|降雪|雪", q))
    wants_humidity = "湿度" in q
    wants_pressure = "气压" in q
    wants_extremes = bool(re.search(r"最高|最低|温差|最高温|最低温", q))
    wants_temp = bool(re.search(r"气温|温度|冷|热|天气|多少度|°|℃", q)) or not (wants_rain or wants_humidity or wants_pressure)
    kind_order = {"temperature": ["temperature_2m", "tavg_c", "tmax_c", "tmin_c", "air", "t2m", "temperature"],
                  "precipitation": ["precipitation", "prcp_mm", "precip"],
                  "humidity": ["relative_humidity_2m", "relative_humidity_2m_mean", "humidity", "rh"],
                  "pressure": ["surface_pressure", "surface_pressure_mean", "pressure", "slp"]}
    wanted_kinds: list[str] = []
    if wants_rain:
        wanted_kinds.append("precipitation")
    if wants_temp:
        wanted_kinds.append("temperature")
    if wants_humidity:
        wanted_kinds.append("humidity")
    if wants_pressure:
        wanted_kinds.append("pressure")
    if not wants_rain and not wants_humidity and not wants_pressure and not wants_temp:
        wanted_kinds = ["temperature", "precipitation"]
    if re.search(r"天气", q):
        wanted_kinds = ["temperature", "precipitation"]
        if freq == "hour":
            for k in ("humidity", "pressure"):
                if k not in wanted_kinds:
                    wanted_kinds.append(k)

    names: list[str] = []
    by_kind: dict[str, list[str]] = {}
    for k, prefs in kind_order.items():
        for pref in prefs:
            if pref in meta and infer_kind(pref, meta[pref]) == k:
                by_kind.setdefault(k, []).append(pref)
    for k in kind_order:
        existing = [n for n in meta if infer_kind(n, meta[n]) == k and n not in by_kind.get(k, [])]
        by_kind.setdefault(k, []).extend(existing)

    if wants_extremes and freq == "day":
        temp_prefs = ["tmax_c", "tmin_c", "tavg_c", "temperature_2m", "tmax", "tmin"]
    elif freq == "day":
        temp_prefs = ["tavg_c", "temperature_2m", "tmax_c", "tmin_c", "t2m", "air"]
    else:
        temp_prefs = ["temperature_2m", "tavg_c", "t2m", "air"]
    allowed = set(temp_prefs)

    def _add(k: str):
        cands = by_kind.get(k, [])
        if k == "temperature":
            ordered = [n for p in temp_prefs for n in cands if n == p]
            ordered += [n for n in cands if n not in ordered]
        else:
            ordered = cands
        added_for_kind = 0
        for n in ordered:
            if n in names:
                continue
            if k == "temperature" and freq == "day" and wants_extremes:
                if n not in allowed:
                    continue
                # 极端温度问题保留 tmax+tmin+tavg；一般问题只取主温度变量
                limit = 3
            elif k == "temperature":
                limit = 1
            elif k == "precipitation":
                limit = 1
            elif k in ("humidity", "pressure"):
                limit = 1 if freq == "day" else 1
            else:
                limit = 1
            if added_for_kind >= limit:
                break
            names.append(n)
            added_for_kind += 1

    for k in wanted_kinds:
        _add(k)
    if not names:
        # 兜底：任选前两个有数值的变量
        for n in list(meta):
            if infer_kind(n, meta[n]) != "other":
                names.append(n)
                if len(names) >= 2:
                    break
    if not names:
        raise ValueError("没有可用的预测变量")
    target_kind = wanted_kinds[0]
    target = None
    for n in names:
        if infer_kind(n, meta[n]) == target_kind:
            target = n
            break
    if target is None:
        target = names[0]
        target_kind = infer_kind(target, meta[target])
    # 确保 target 排在第一位，便于报告和指标读取
    names = [target] + [n for n in names if n != target]
    return {"names": names, "target": target, "target_kind": target_kind, "variable_meta": {n: meta.get(n, {}) for n in names}}


def online_variable_map(variables: list[str], freq: str) -> dict[str, str] | None:
    """训练变量名 → Open-Meteo 参数名；有任一变量无法映射时返回 None。"""
    mapping = {}
    table = DAILY_NAME_MAP if freq == "day" else HOURLY_NAME_MAP
    for v in variables:
        if v in table:
            mapping[v] = table[v]
        else:
            return None
    return mapping


def fetch_online_latest(question: str, ds: dict[str, Any], freq: str, variables: list[str],
                        now: datetime | None = None) -> dict[str, Any]:
    """获取最新观测窗口（Open-Meteo archive，失败回退 forecast）。只用于推理上下文。"""
    import httpx

    now = now or datetime.now()
    coord = coords_for(question, ds)
    if not coord:
        return {"ok": False, "error": "无法确定预测地点坐标，跳过在线最新数据；将使用本地数据末尾"}
    lat, lon, place = coord
    mapping = online_variable_map(variables, freq)
    if not mapping:
        return {"ok": False, "error": "当前变量名无对应的在线观测映射，跳过在线更新；将使用本地数据末尾"}
    lookback_days = 60 if freq == "day" else 10
    attempts: list[tuple[str, dict[str, Any]]] = []
    if freq == "day":
        start = (now - timedelta(days=lookback_days + 20)).date().isoformat()
        end = now.date().isoformat()
        base = {
            "latitude": lat, "longitude": lon, "start_date": start, "end_date": end,
            "daily": ",".join(mapping.values()), "timezone": "Asia/Shanghai",
        }
        attempts.append(("https://archive-api.open-meteo.com/v1/archive", base))
        past = min(92, lookback_days + 20)
        attempts.append(("https://api.open-meteo.com/v1/forecast",
                         {"latitude": lat, "longitude": lon, "daily": ",".join(mapping.values()),
                          "past_days": past, "forecast_days": 1, "timezone": "Asia/Shanghai"}))
    else:
        start_dt = now - timedelta(hours=168 + 72)
        start = start_dt.date().isoformat()
        end = now.date().isoformat()
        base = {
            "latitude": lat, "longitude": lon, "start_date": start, "end_date": end,
            "hourly": ",".join(mapping.values()), "timezone": "Asia/Shanghai",
        }
        attempts.append(("https://archive-api.open-meteo.com/v1/archive", base))
        past = min(92, math.ceil((168 + 72) / 24))
        attempts.append(("https://api.open-meteo.com/v1/forecast",
                         {"latitude": lat, "longitude": lon, "hourly": ",".join(mapping.values()),
                          "past_days": past, "forecast_days": 1, "timezone": "Asia/Shanghai"}))
    errors: list[str] = []
    for url, params in attempts:
        try:
            resp = httpx.get(url, params=params, timeout=20.0)
            resp.raise_for_status()
            data = resp.json()
            block = data.get("daily" if freq == "day" else "hourly") or {}
            times = block.get("time") or []
            if not times:
                errors.append(f"{url.split('//')[1].split('/')[0]}: 返回无时间字段")
                continue
            ts = pd.to_datetime(pd.Series(times), errors="coerce")
            df = pd.DataFrame({"__ts": ts})
            inverse = {v: k for k, v in mapping.items()}
            # 同一 Open-Meteo 参数名可能被多个训练变量使用（一般不会，但保留反向映射）
            for param, src_name in inverse.items():
                if param in block:
                    df[src_name] = pd.to_numeric(pd.Series(block[param]), errors="coerce")
                elif param not in block:
                    errors.append(f"返回缺少变量 {param}")
            if any(v not in df.columns for v in variables):
                errors.append(f"{url.split('//')[1].split('/')[0]}: 返回变量不全")
                continue
            df = df.dropna(subset=["__ts"]).sort_values("__ts").drop_duplicates("__ts", keep="last")
            # 防止使用未来/当日未完成值
            if freq == "day":
                cutoff = pd.Timestamp(now.date()) - pd.Timedelta(days=1)
                df = df[df["__ts"] <= cutoff]
            else:
                cutoff = pd.Timestamp(now).floor("h")
                df = df[df["__ts"] <= cutoff]
            if len(df) < 4:
                errors.append(f"{url.split('//')[1].split('/')[0]}: 可用数据不足（{len(df)} 行）")
                continue
            values = df[variables].to_numpy(dtype=float)
            return {
                "ok": True, "source": ("open-meteo-archive" if "archive" in url else "open-meteo-forecast"),
                "url": url, "place": place, "lat": lat, "lon": lon,
                "ts": pd.DatetimeIndex(df["__ts"]), "values": values, "variables": variables,
                "rows": int(len(df)), "errors": errors,
                "note": ("最新数据来自 Open-Meteo 公共归档接口（非本站观测），仅作为推理上下文；"
                         "训练仍使用系统内保存的数据集。"),
            }
        except Exception as e:  # noqa: BLE001
            errors.append(f"{url.split('//')[1].split('/')[0]}: {type(e).__name__}: {e}")
    return {"ok": False, "errors": errors,
            "error": "在线最新数据获取失败；将回退到本地数据末尾并按覆盖范围判断。"}


def _pack_external(ds: dict[str, Any], ts: pd.DatetimeIndex, values: np.ndarray, names: list[str],
                   *, source: str, source_key: str, url: str, note: str,
                   refreshed: bool, errors: list[str] | None = None,
                   cutoff: pd.Timestamp | None = None) -> dict[str, Any]:
    var_meta = {v["name"]: v for v in (ds.get("variables") or [])}
    df = pd.DataFrame(np.asarray(values, dtype=float), index=pd.DatetimeIndex(ts), columns=names)
    df = df.sort_index()
    if cutoff is not None:
        df = df[df.index <= cutoff]
    if df.empty:
        raise ValueError("同源刷新返回空数据")
    freq = "hour" if len(df.index) >= 3 and float(
        pd.Series(df.index).diff().dropna().dt.total_seconds().median() or 86400) < 7200 else "day"
    valid_frac: dict[str, float] = {}
    last_valid: dict[str, str | None] = {}
    for n in names:
        col = df[n].to_numpy(dtype=float)
        valid = np.isfinite(col)
        valid_frac[n] = round(float(valid.mean()) if len(col) else 0.0, 4)
        last_valid[n] = df.index[int(np.where(valid)[0][-1])].isoformat() if valid.any() else None
    load = {
        "dataset": ds, "ts": pd.DatetimeIndex(df.index), "values": df[names].to_numpy(dtype=float),
        "variables": names, "variable_meta": {n: var_meta.get(n, {}) for n in names},
        "freq": freq, "valid_fraction": valid_frac, "last_valid": last_valid,
        "time_start": df.index[0].isoformat() if len(df) else None,
        "time_end": df.index[-1].isoformat() if len(df) else None,
        "source": source, "source_key": source_key, "source_url": url, "source_note": note,
        "refreshed": bool(refreshed),
    }
    return {"available": True, "refreshed": bool(refreshed), "online_attempted": True,
            "source": source, "source_key": source_key, "url": url, "note": note,
            "errors": list(errors or []), "load": load}


def _ghcn_station(ds: dict[str, Any]) -> str | None:
    meta = ds.get("meta") or {}
    station = str(meta.get("station") or "").strip()
    if station:
        return station
    path = str(ds.get("path") or "")
    m = re.search(r"(?:^|[\\/])([A-Z]{2}[A-Z0-9]{9})(?:\.|$)", path)
    return m.group(1) if m else None


def _fetch_ghcn_source(question: str, ds: dict[str, Any], variables: list[str],
                       now: datetime) -> dict[str, Any]:
    import httpx

    station = _ghcn_station(ds)
    if not station:
        raise ValueError("GHCN 数据集缺少站点编号，无法同源刷新")
    bad = [v for v in variables if v not in GHCN_RAW_VAR_MAP]
    if bad:
        raise ValueError("GHCN 同源刷新不支持变量：" + "、".join(bad))
    url = f"https://www.ncei.noaa.gov/pub/data/ghcn/daily/by_station/{station}.csv.gz"
    resp = httpx.get(url, timeout=45.0)
    resp.raise_for_status()
    raw = resp.content
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    text = raw.decode("utf-8", errors="replace")
    cutoff = pd.Timestamp(now.date()) - pd.Timedelta(days=1)
    code_to_vars: dict[str, list[tuple[str, float]]] = {}
    for v in variables:
        code, factor = GHCN_RAW_VAR_MAP[v]
        code_to_vars.setdefault(code, []).append((v, factor))
    records: dict[str, dict[pd.Timestamp, float]] = {v: {} for v in variables}
    for line in text.splitlines():
        parts = line.split(",")
        if len(parts) < 8:
            continue
        code = parts[2].strip()
        if code not in code_to_vars:
            continue
        # 第 6 列 QFLAG 非空表示质量存疑，直接剔除
        if parts[5].strip():
            continue
        try:
            dt = pd.Timestamp(datetime.strptime(parts[1].strip(), "%Y%m%d"))
            raw_val = float(parts[3])
        except (ValueError, TypeError):
            continue
        if dt > cutoff:
            continue
        for v, factor in code_to_vars[code]:
            records[v][dt] = raw_val * factor
    union_dates = sorted({d for rec in records.values() for d in rec})
    if not union_dates:
        raise ValueError(f"GHCN 站点 {station} 没有返回可用的有效观测")
    full_idx = pd.date_range(union_dates[0], union_dates[-1], freq="D")
    cols = {}
    for v in variables:
        cols[v] = pd.Series(records[v], dtype="float64").reindex(full_idx)
    df = pd.DataFrame(cols, index=full_idx)
    names = list(variables)
    note = (f"同源在线刷新：NCEI GHCN-D by_station 站点 {station} 原始文件（与本地数据集同站）；"
            "温度/降水按 0.1 换算为 ℃/mm，SNWD 保持 mm；剔除 QFLAG 非空记录；"
            "训练与推理都只用这份同源数据，不使用 Open-Meteo 交叉拼接。")
    return _pack_external(ds, df.index, df[names].to_numpy(dtype=float), names,
                          source=f"NCEI GHCN-D by_station:{station}", source_key=f"ghcn:{station}",
                          url=url, note=note, refreshed=True, cutoff=cutoff)


def _open_meteo_frame(block: dict[str, Any], mapping: dict[str, str], variables: list[str]) -> pd.DataFrame:
    times = block.get("time") or []
    if not times:
        raise ValueError("Open-Meteo 返回缺少 time 字段")
    ts = pd.to_datetime(pd.Series(times), errors="coerce")
    df = pd.DataFrame({"__ts": ts})
    for v in variables:
        param = mapping[v]
        if param not in block:
            raise ValueError(f"Open-Meteo 返回缺少变量 {param}")
        series = pd.Series(block.get(param))
        if len(series) != len(df):
            raise ValueError(f"Open-Meteo 变量 {param} 长度与时间不一致")
        df[v] = pd.to_numeric(series, errors="coerce")
    df = df.dropna(subset=["__ts"]).sort_values("__ts").drop_duplicates("__ts", keep="last")
    return df.set_index("__ts")


def _fetch_open_meteo_source(question: str, ds: dict[str, Any], variables: list[str], freq: str,
                             now: datetime) -> dict[str, Any]:
    coord = coords_for(question, ds)
    if not coord:
        raise ValueError("无法确定地点坐标，无法同源刷新 Open-Meteo 数据")
    lat, lon, place = coord
    mapping = online_variable_map(variables, "hour" if freq == "hour" else "day")
    if not mapping:
        raise ValueError("变量与 Open-Meteo 参数无法一一映射，无法同源刷新")
    freq = "hour" if freq == "hour" else "day"
    cutoff = (pd.Timestamp(now).floor("h") - pd.Timedelta(hours=1)) if freq == "hour" \
        else (pd.Timestamp(now.date()) - pd.Timedelta(days=1))
    periods_back = 365 * 2 if freq == "hour" else 365 * 10
    start = cutoff - pd.Timedelta(days=periods_back)
    tz = "Asia/Shanghai"
    errors: list[str] = []
    archive: pd.DataFrame | None = None
    archive_url = "https://archive-api.open-meteo.com/v1/archive"
    try:
        params: dict[str, Any] = {
            "latitude": lat, "longitude": lon,
            "start_date": start.date().isoformat(), "end_date": now.date().isoformat(),
            "timezone": tz,
        }
        params["daily" if freq == "day" else "hourly"] = ",".join(mapping.values())
        data = _get_json(archive_url, params, 35.0)
        block = data.get("daily" if freq == "day" else "hourly") or {}
        archive = _open_meteo_frame(block, mapping, variables)
        archive = archive[archive.index <= cutoff]
        if archive.empty:
            archive = None
    except Exception as e:  # noqa: BLE001
        errors.append(f"Open-Meteo archive 失败: {type(e).__name__}: {e}")
    recent: pd.DataFrame | None = None
    try:
        fparams: dict[str, Any] = {
            "latitude": lat, "longitude": lon, "timezone": tz,
            "past_days": 7 if freq == "day" else 2, "forecast_days": 1,
        }
        fparams["daily" if freq == "day" else "hourly"] = ",".join(mapping.values())
        fdata = _get_json("https://api.open-meteo.com/v1/forecast", fparams, 25.0)
        fblock = fdata.get("daily" if freq == "day" else "hourly") or {}
        recent = _open_meteo_frame(fblock, mapping, variables)
        recent = recent[recent.index <= cutoff]
        if recent.empty:
            recent = None
    except Exception as e:  # noqa: BLE001
        errors.append(f"Open-Meteo forecast 近端刷新失败: {type(e).__name__}: {e}")
    df: pd.DataFrame
    if archive is not None:
        df = archive
        if recent is not None and len(df):
            tail = recent[recent.index > df.index[-1]]
            df = pd.concat([df, tail])
        src_note = "同源 Open-Meteo 公共接口（archive 长历史 + 近端观测补全，同一地点/变量）"
    elif recent is not None:
        # 只有近端 2-7 天窗口不能作为训练/相似曲线检索的历史；宁可回退本地完整数据并明确提示。
        raise ValueError("Open-Meteo archive 长历史不可用，仅取得近端观测窗口，无法作为同源历史数据：" + "；".join(errors))
    else:
        raise ValueError("Open-Meteo archive 与 forecast 均获取失败：" + "；".join(errors))
    if df.empty:
        raise ValueError("Open-Meteo 同源刷新返回空数据")
    df = df[~df.index.duplicated(keep="last")].sort_index()
    full_idx = pd.date_range(df.index[0], df.index[-1], freq="h" if freq == "hour" else "D")
    df = df.reindex(full_idx)
    note = (f"同源在线刷新：{src_note}；目标窗口所在日期的定义时区为 Asia/Shanghai；"
            "训练与推理都只用这份同源数据，不使用本地数据集交叉拼接。")
    return _pack_external(ds, df.index, df[variables].to_numpy(dtype=float), variables,
                          source=f"Open-Meteo 同源({lat:.2f},{lon:.2f})", source_key=f"open-meteo:{lat:.3f},{lon:.3f}:{freq}",
                          url=archive_url, note=note, refreshed=True, errors=errors, cutoff=cutoff)


def load_prediction_source(question: str, ds: dict[str, Any], variables: list[str], freq: str,
                           *, online: bool = True, now: datetime | None = None) -> dict[str, Any]:
    """加载预测用数据源；同一份返回值同时用于训练与推理。

    在线时按数据集来源做“同源刷新”：
      - ghcn_csv 且带 meta.station：NCEI GHCN-D by_station 原始站点文件；
      - open_meteo_json/csv：Open-Meteo archive 长历史 + 近端观测；
    任一步失败时回退到本地保存数据（source=local），并明确记录原因。
    """
    now = now or datetime.now()
    errors: list[str] = []
    online_attempted = bool(online)
    adapter = str(ds.get("adapter") or "").lower()
    cache_key = None
    if online and (adapter in ("open_meteo_json", "open_meteo_csv") or (adapter == "ghcn_csv" and _ghcn_station(ds))):
        stamp = pd.Timestamp(now).floor("h") if freq == "hour" else str(pd.Timestamp(now).date())
        cache_key = f"{ds.get('id')}|{','.join(variables)}|{freq}|{stamp}"
        hit = _SOURCE_CACHE.get(cache_key)
        if hit and (time.time() - hit[0]) < _SOURCE_TTL_SECONDS:
            return hit[1]

    def _remember(out: dict[str, Any]) -> dict[str, Any]:
        if cache_key and out.get("refreshed"):
            _SOURCE_CACHE[cache_key] = (time.time(), out)
        return out

    if online:
        try:
            if adapter == "ghcn_csv" and _ghcn_station(ds):
                out = _fetch_ghcn_source(question, ds, variables, now)
                load = out["load"]
                ts_arr = load.get("ts")
                last = pd.Timestamp(ts_arr[-1]) if ts_arr is not None and len(ts_arr) else None
                stale_limit = pd.Timedelta(days=3) if load["freq"] == "day" else pd.Timedelta(hours=24)
                if last is not None and (pd.Timestamp(now) - last) > stale_limit:
                    # GHCN 站点文件常滞后数月；若覆盖不了当前窗口，整份改用同站坐标的
                    # Open-Meteo 同源历史（训练与推理仍只用这一份，不与 GHCN 拼接）。
                    alt = _fetch_open_meteo_source(question, ds, variables, load["freq"], now)
                    alt_note = str(alt.get("note") or "")
                    alt["note"] = (
                        alt_note + f"（GHCN 站点最新观测仅到 {last.isoformat()}，早于当前窗口；"
                        f"已整体切换为同站坐标的 Open-Meteo 同源数据，训练与推理均不再使用 GHCN 记录。）"
                    )
                    out = alt
                return _remember(out)
            if adapter in ("open_meteo_json", "open_meteo_csv"):
                return _remember(_fetch_open_meteo_source(question, ds, variables, freq, now))
            errors.append(f"数据集适配器 {adapter or '未知'} 没有同源在线刷新通道")
        except Exception as e:  # noqa: BLE001
            errors.append(f"同源在线刷新失败（{type(e).__name__}: {e}）")
    else:
        errors.append("已关闭同源在线刷新（params.online=false）")
    local = load_local_series(ds["id"], variables)
    note = (f"同源在线刷新未成功，已回退本地数据（{ds.get('id')}）；"
            "训练与推理均使用这一份本地数据，不混入其他来源；"
            + ("原因：" + "；".join(errors[:3]) if errors else ""))
    return {"available": True, "refreshed": False, "online_attempted": online_attempted,
            "source": "local", "source_key": f"local:{ds.get('id')}", "url": None,
            "note": note, "errors": errors, "load": local}


def clean_frame(ts: pd.DatetimeIndex, values: np.ndarray, names: list[str]) -> tuple[pd.DataFrame, np.ndarray]:
    """时间排序、去重、缺失按线性插值+前后填充（用于训练/推理输入）。"""
    df = pd.DataFrame(values, columns=names, index=pd.DatetimeIndex(ts))
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.apply(pd.to_numeric, errors="coerce")
    if len(df):
        df = df.interpolate(method="time", limit_direction="both").ffill().bfill()
    return df, df.to_numpy(dtype=float)
