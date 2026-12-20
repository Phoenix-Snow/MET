"""数据接入：格式识别、标准化、写入 Parquet、登记数据目录。"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .config import DATA_DIR, WAREHOUSE_DIR, ensure_runtime_dirs
from .db import get_conn, new_id, row_to_dict, utcnow
from .paths import PATH_MODES, encode_path, path_mode, resolve_path_ref

TIME_CANDIDATES = ["time", "date", "datetime", "timestamp", "dt", "时间", "日期"]
LAT_CANDIDATES = ["latitude", "lat", "lat_deg", "纬度"]
LON_CANDIDATES = ["longitude", "lon", "lng", "lon_deg", "经度"]

VARIABLE_META: dict[str, dict[str, str]] = {
    "temperature_2m": {"unit": "°C", "description": "2 米气温", "kind": "temperature"},
    "tmax_c": {"unit": "°C", "description": "日最高气温", "kind": "temperature"},
    "tmin_c": {"unit": "°C", "description": "日最低气温", "kind": "temperature"},
    "tavg_c": {"unit": "°C", "description": "日平均气温", "kind": "temperature"},
    "air": {"unit": "K", "description": "近地面气温（NCEP 再分析）", "kind": "temperature"},
    "precipitation": {"unit": "mm", "description": "降水量", "kind": "precipitation"},
    "prcp_mm": {"unit": "mm", "description": "日降水量", "kind": "precipitation"},
    "relative_humidity_2m": {"unit": "%", "description": "2 米相对湿度", "kind": "humidity"},
    "surface_pressure": {"unit": "hPa", "description": "地面气压", "kind": "pressure"},
    "snwd_mm": {"unit": "mm", "description": "积雪深度", "kind": "precipitation"},
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _slug(text: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()
    return text[:40] or "dataset"


def _clean_col(name: str) -> str:
    name = str(name).strip().strip('"')
    name = re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", name).strip()
    name = name.replace(" ", "_").replace("-", "_")
    return name.lower()


def _unit_from_col(name: str) -> str | None:
    m = re.search(r"[（(]([^）)]+)[）)]", str(name))
    return m.group(1).strip() if m else None


def _parse_open_meteo_csv(path: Path) -> tuple[pd.DataFrame, dict[str, str], dict[str, Any]]:
    raw_lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    meta: dict[str, Any] = {}
    header_idx = None
    for i, line in enumerate(raw_lines):
        if not line.strip():
            continue
        cells = next(csv.reader([line]))
        if cells and _clean_col(cells[0]) == "time":
            header_idx = i
            break
        if len(cells) >= 2 and i == 0:
            meta_fields = cells
        elif len(cells) >= 2 and "meta_fields" in locals() and len(cells) == len(meta_fields):
            for k, v in zip(meta_fields, cells):
                try:
                    meta[_clean_col(k)] = float(v) if "." in v or v.lstrip("-").isdigit() else v
                except Exception:
                    meta[_clean_col(k)] = v
    if header_idx is None:
        raise ValueError("Open-Meteo CSV 中未找到 time 表头")
    header_cells = next(csv.reader([raw_lines[header_idx]]))
    header_clean = [_clean_col(c) for c in header_cells]
    units = {_clean_col(c): _unit_from_col(c) or "" for c in header_cells}
    body = "\n".join(raw_lines[header_idx:])
    df = pd.read_csv(io.StringIO(body))
    df.columns = header_clean
    if "time" in df.columns:
        df["time"] = pd.to_datetime(df["time"], errors="coerce")
    for c in df.columns:
        if c != "time":
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df, units, meta


def _parse_ghcn(path: Path) -> tuple[pd.DataFrame, dict[str, str], dict[str, Any]]:
    df = pd.read_csv(path, dtype=str, keep_default_na=True)
    df.columns = [str(c).strip().upper() for c in df.columns]
    if "DATE" in df.columns:
        df["DATE"] = pd.to_datetime(df["DATE"], errors="coerce")
    rename = {
        "STATION": "station",
        "DATE": "date",
        "LATITUDE": "latitude",
        "LONGITUDE": "longitude",
        "ELEVATION": "elevation",
        "NAME": "station_name",
    }
    for src, dst in rename.items():
        if src in df.columns:
            df.rename(columns={src: dst}, inplace=True)
    units: dict[str, str] = {}
    for src, dst, scale, unit in [
        ("PRCP", "prcp_mm", 10.0, "mm"),
        ("SNWD", "snwd_mm", 10.0, "mm"),
        ("TMAX", "tmax_c", 10.0, "°C"),
        ("TMIN", "tmin_c", 10.0, "°C"),
        ("TAVG", "tavg_c", 10.0, "°C"),
    ]:
        if src in df.columns:
            vals = pd.to_numeric(df[src].astype(str).str.strip(), errors="coerce") / scale
            vals = vals.mask(vals <= -900)  # GHCN 缺测标记 -9999
            df[dst] = vals
            units[dst] = unit
    for c in ["latitude", "longitude", "elevation"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    # 丢弃原始属性列与未识别值列，保留可分析字段
    keep = [c for c in ["station", "date", "latitude", "longitude", "elevation", "station_name",
                        "prcp_mm", "snwd_mm", "tmax_c", "tmin_c", "tavg_c"] if c in df.columns]
    df = df[keep]
    meta = {
        "station": str(df["station"].dropna().iloc[0]) if "station" in df else None,
        "station_name": str(df["station_name"].dropna().iloc[0]) if "station_name" in df else None,
    }
    return df, units, meta


def _parse_generic_csv(path: Path) -> tuple[pd.DataFrame, dict[str, str], dict[str, Any]]:
    last_err: Exception | None = None
    for enc in ("utf-8-sig", "gbk", "latin-1"):
        try:
            df = pd.read_csv(path, encoding=enc)
            break
        except Exception as e:  # noqa: PERF203
            last_err = e
    else:
        raise ValueError(f"CSV 解析失败: {last_err}")
    units: dict[str, str] = {}
    new_cols = []
    for c in df.columns:
        u = _unit_from_col(c)
        nc = _clean_col(c)
        if u:
            units[nc] = u
        new_cols.append(nc)
    df.columns = new_cols
    for c in df.columns:
        if any(k in c for k in ("time", "date", "timestamp")):
            parsed = pd.to_datetime(df[c], errors="coerce")
            if parsed.notna().mean() > 0.8:
                df[c] = parsed
    return df, units, {}


def _parse_json(path: Path) -> tuple[pd.DataFrame, dict[str, str], dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    meta: dict[str, Any] = {}
    if isinstance(data, dict) and isinstance(data.get("hourly"), dict):
        hourly = data["hourly"]
        units = dict(data.get("hourly_units") or {})
        n = len(hourly.get("time", []))
        df = pd.DataFrame({k: (v if isinstance(v, list) and len(v) == n else [None] * n) for k, v in hourly.items()})
        df["time"] = pd.to_datetime(df["time"], errors="coerce")
        for c in df.columns:
            if c != "time":
                df[c] = pd.to_numeric(df[c], errors="coerce")
        meta = {k: data.get(k) for k in ("latitude", "longitude", "elevation", "timezone") if k in data}
        return df, {_clean_col(k): v for k, v in units.items()}, meta
    if isinstance(data, dict):
        for k in ("records", "data", "rows", "items", "results"):
            if isinstance(data.get(k), list):
                data = data[k]
                break
    if isinstance(data, list):
        df = pd.json_normalize(data)
        return df, {}, meta
    if isinstance(data, dict):
        df = pd.DataFrame([data])
        return df, {}, meta
    raise ValueError("不支持的 JSON 结构")


def _parse_tabular_file(path: Path) -> tuple[pd.DataFrame, dict[str, str], dict[str, Any], str]:
    suffix = path.suffix.lower()
    if suffix in (".csv", ".txt"):
        head = path.read_text(encoding="utf-8-sig", errors="replace")[:4000].upper()
        if '"STATION"' in head and '"DATE"' in head and ('"TMAX"' in head or '"PRCP"' in head):
            df, units, meta = _parse_ghcn(path)
            return df, units, meta, "ghcn_csv"
        if "TIME" in head and ("TEMPERATURE_2M" in head or "PRECIPITATION" in head) and "LATITUDE" in head:
            df, units, meta = _parse_open_meteo_csv(path)
            return df, units, meta, "open_meteo_csv"
        df, units, meta = _parse_generic_csv(path)
        return df, units, meta, "generic_csv"
    if suffix == ".json":
        df, units, meta = _parse_json(path)
        return df, units, meta, "open_meteo_json" if "hourly" in path.read_text(encoding="utf-8", errors="replace")[:2000].lower() else "generic_json"
    if suffix in (".xlsx", ".xls"):
        df = pd.read_excel(path)
        return df, {}, {}, "excel"
    if suffix == ".parquet":
        df = pd.read_parquet(path)
        return df, {}, {}, "parquet"
    raise ValueError(f"不支持的表格格式: {suffix}")


def _parse_grid(path: Path) -> dict[str, Any] | None:
    """用 xarray 读取 NetCDF/HDF5/GRIB 网格；失败返回 None。"""
    if path.suffix.lower() not in (".nc", ".nc4", ".cdf", ".h5", ".hdf5", ".grib", ".grib2", ".grb2"):
        return None
    try:
        from .grid_io import open_grid_dataset

        ds = open_grid_dataset(path, decode_times=True)
        data_vars = [str(v) for v in ds.data_vars]
        if not data_vars:
            ds.close()
            return None
        var = next((v for v in ("air", "t2m", "temperature", "tp", "precip") if v in data_vars), data_vars[0])
        da = ds[var]
        dims = [str(d) for d in da.dims]
        shape = [int(s) for s in da.shape]
        time_dim = next((d for d in dims if d.lower() in ("time", "valid_time", "t")), None)
        time_start = time_end = None
        if time_dim:
            try:
                tvals = pd.to_datetime(ds[time_dim].values)
                time_start, time_end = str(tvals.min())[:19], str(tvals.max())[:19]
            except Exception:
                pass
        lat_dim = next((d for d in dims if d.lower() in ("lat", "latitude", "y")), None)
        lon_dim = next((d for d in dims if d.lower() in ("lon", "longitude", "x")), None)
        coords: dict[str, Any] = {}
        for d, key in ((lat_dim, "lat"), (lon_dim, "lon")):
            if d and d in ds.coords:
                vals = np.asarray(ds[d].values, dtype=float)
                coords[key] = [float(np.nanmin(vals)), float(np.nanmax(vals)), int(vals.size)]
        try:
            sample = da
            if time_dim and int(da.sizes[time_dim]) > 365:
                sample = da.isel({time_dim: slice(int(da.sizes[time_dim]) - 10, None)})
            elif time_dim and int(da.sizes[time_dim]) > 31:
                sample = da.isel({time_dim: slice(max(0, int(da.sizes[time_dim]) - 31), None)})
            vals = np.asarray(sample.values, dtype=float)
            valid = vals[np.isfinite(vals)]
            stats = {
                "min": float(valid.min()) if valid.size else None,
                "max": float(valid.max()) if valid.size else None,
                "mean": float(valid.mean()) if valid.size else None,
            }
            missing_rate = float(1 - valid.size / vals.size) if vals.size else None
        except Exception:
            stats, missing_rate = {}, None
        unit = str(da.attrs.get("units", ""))
        info = {
            "adapter": "netcdf_grid",
            "format": path.suffix.lower().lstrip("."),
            "var": var,
            "vars": [
                {
                    "name": v,
                    "unit": str(ds[v].attrs.get("units", "")),
                    "description": str(ds[v].attrs.get("long_name", "")) or v,
                    "dtype": str(ds[v].dtype),
                    "dims": [str(d) for d in ds[v].dims],
                    "shape": [int(s) for s in ds[v].shape],
                }
                for v in data_vars
            ],
            "dims": dims,
            "shape": shape,
            "time_dim": time_dim,
            "lat_dim": lat_dim,
            "lon_dim": lon_dim,
            "time_start": time_start,
            "time_end": time_end,
            "coords": coords,
            "stats": stats,
            "missing_rate": missing_rate,
            "unit": unit,
            "rows": int(da.size),
            "meta": {
                "engine": str(getattr(ds, "encoding", {}).get("source", "")),
                "title": str(ds.attrs.get("title", "")),
                "source": str(ds.attrs.get("source", "")),
            },
        }
        ds.close()
        return info
    except Exception:
        return None


def _variable_dataframe_info(df: pd.DataFrame, units: dict[str, str]) -> tuple[list[dict[str, Any]], str | None, str | None, str | None]:
    vars_info: list[dict[str, Any]] = []
    time_col = next((c for c in df.columns if c in TIME_CANDIDATES), None)
    if time_col is None:
        for c in df.columns:
            if pd.api.types.is_datetime64_any_dtype(df[c]):
                time_col = c
                break
    lat_col = next((c for c in df.columns if c in LAT_CANDIDATES), None)
    lon_col = next((c for c in df.columns if c in LON_CANDIDATES), None)
    for c in df.columns:
        s = df[c]
        numeric = pd.api.types.is_numeric_dtype(s)
        is_time = c == time_col or pd.api.types.is_datetime64_any_dtype(s)
        if not numeric and not is_time:
            continue
        hint = VARIABLE_META.get(c, {})
        item: dict[str, Any] = {
            "name": c,
            "unit": units.get(c) or hint.get("unit", ""),
            "description": hint.get("description", ""),
            "kind": hint.get("kind", ""),
            "dtype": "datetime" if is_time else str(s.dtype),
            "missing_rate": float(s.isna().mean()) if len(s) else 0.0,
        }
        if numeric and not is_time:
            clean = s.replace([np.inf, -np.inf], np.nan).dropna()
            if len(clean):
                q = clean.quantile([0.01, 0.5, 0.99])
                item.update({
                    "min": float(clean.min()), "max": float(clean.max()),
                    "mean": float(clean.mean()), "std": float(clean.std()) if len(clean) > 1 else 0.0,
                    "p01": float(q.loc[0.01]), "p50": float(q.loc[0.5]), "p99": float(q.loc[0.99]),
                })
        vars_info.append(item)
    return vars_info, time_col, lat_col, lon_col


def _write_parquet(df: pd.DataFrame, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pandas(df, preserve_index=False)
    pq.write_table(table, out_path, compression="snappy")


def _register_dataset(
    *,
    ds_id: str,
    name: str,
    description: str,
    fmt: str,
    adapter: str,
    source: str,
    source_url: str,
    license_: str,
    sensitivity: str,
    url_visibility: str = "private",
    path: str,
    canonical_path: str | None,
    sha: str,
    size_bytes: int,
    rows: int | None,
    variables: list[dict[str, Any]],
    time_column: str | None,
    time_start: str | None,
    time_end: str | None,
    lat_column: str | None,
    lon_column: str | None,
    status: str,
    tags: list[str],
    meta: dict[str, Any],
) -> dict[str, Any]:
    now = utcnow()
    uv = "public" if str(url_visibility or "").lower() == "public" else "private"
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO datasets(id,name,description,domain,format,adapter,source,source_url,license,sensitivity,url_visibility,
               path,canonical_path,sha256,size_bytes,rows,variables_json,time_column,time_start,time_end,
               lat_column,lon_column,status,tags_json,meta_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name, description=excluded.description, domain=excluded.domain,
                 format=excluded.format, adapter=excluded.adapter, source=excluded.source,
                 source_url=excluded.source_url, license=excluded.license, sensitivity=excluded.sensitivity,
                 url_visibility=excluded.url_visibility,
                 path=excluded.path, canonical_path=excluded.canonical_path, sha256=excluded.sha256,
                 size_bytes=excluded.size_bytes, rows=excluded.rows, variables_json=excluded.variables_json,
                 time_column=excluded.time_column, time_start=excluded.time_start, time_end=excluded.time_end,
                 lat_column=excluded.lat_column, lon_column=excluded.lon_column, status=excluded.status,
                 tags_json=excluded.tags_json, meta_json=excluded.meta_json, updated_at=excluded.updated_at""",
            (ds_id, name, description, "气象", fmt, adapter, source, source_url, license_, sensitivity, uv,
             path, canonical_path, sha, size_bytes, rows, json.dumps(variables, ensure_ascii=False),
             time_column, time_start, time_end, lat_column, lon_column, status,
             json.dumps(tags, ensure_ascii=False), json.dumps(meta, ensure_ascii=False), now, now),
        )
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM datasets WHERE id=?", (ds_id,)).fetchone()
    return row_to_dict(row) or {}


def ingest_file(
    path: str | Path,
    *,
    name: str | None = None,
    description: str = "",
    source: str = "local",
    source_url: str = "",
    license_: str = "unknown",
    sensitivity: str = "public",
    url_visibility: str | None = None,
    tags: list[str] | None = None,
    force: bool = False,
    storage_mode: str = "relative",
) -> dict[str, Any]:
    """接入单个文件。相同 sha256 默认复用已有目录条目。

    所有上传内容都已复制到系统管理的目录，数据库只保存 @project/ 相对引用。
    兼容旧调用方的 storage_mode 参数，但它只能是 "relative"。
    """
    ensure_runtime_dirs()
    storage_mode = str(storage_mode or "relative").strip().lower()
    if storage_mode != "relative":
        raise ValueError("系统只允许相对路径引用，storage_mode 必须为 relative")
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    sha = sha256_file(path)
    size = path.stat().st_size
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM datasets WHERE sha256=? ORDER BY created_at LIMIT 1", (sha,)).fetchone()
    # 之前因缺少可选依赖或路径问题仅归档的网格文件，每次扫描时重试解析；
    # 成功则升级为可分析数据集，失败仍保持归档且不报错。
    archive_retry = bool(existing) and existing["status"] == "archived" and path.suffix.lower() in (
        ".nc", ".nc4", ".cdf", ".h5", ".hdf5", ".grib", ".grib2", ".grb2")
    if existing and not force and not archive_retry and Path(resolve_path_ref(existing["path"])).exists():
        out = row_to_dict(existing) or {}
        out["reused"] = True
        out["storage_mode"] = path_mode(existing["path"])
        return out

    # 不保留盘符回退：所有可登记文件都必须有系统内部的相对引用。
    stored_path = encode_path(path)

    suffix = path.suffix.lower()
    uv = url_visibility or ("public" if str(sensitivity).lower() == "public" else "private")
    # 先尝试表格；网格类归档
    if suffix in (".nc", ".nc4", ".cdf", ".h5", ".hdf5", ".grib", ".grib2", ".grb2"):
        grid = _parse_grid(path)
        if grid is not None:
            ds_id = _slug(name or path.stem) + "-" + sha[:6]
            ds = _register_dataset(
                ds_id=ds_id, name=name or path.name, description=description or str(grid.get("meta", {}).get("title", "")),
                fmt=grid["format"], adapter=grid["adapter"], source=source, source_url=source_url,
                license_=license_, sensitivity=sensitivity, path=stored_path, canonical_path=None, sha=sha,
                url_visibility=uv,
                size_bytes=size, rows=grid.get("rows"), variables=grid["vars"],
                time_column=grid.get("time_dim"), time_start=grid.get("time_start"), time_end=grid.get("time_end"),
                lat_column=grid.get("lat_dim"), lon_column=grid.get("lon_dim"), status="ready",
                tags=tags or ["网格"], meta=grid.get("meta", {}),
            )
            ds["reused"] = False
            return ds
        ds_id = _slug(name or path.stem) + "-" + sha[:6]
        ds = _register_dataset(
            ds_id=ds_id, name=name or path.name, description=description or "GRIB/二进制网格归档",
            fmt=suffix.lstrip("."), adapter="grid_archive", source=source, source_url=source_url,
            license_=license_, sensitivity=sensitivity, path=stored_path, canonical_path=None, sha=sha,
            url_visibility=uv,
            size_bytes=size, rows=None, variables=[], time_column=None, time_start=None, time_end=None,
            lat_column=None, lon_column=None, status="archived", tags=tags or ["网格", "待适配"],
            meta={"note": "当前未能解析该网格文件（格式不支持或缺少可选依赖 cfgrib/eccodes），仅归档登记；可安装依赖后重新扫描。"},
        )
        ds["reused"] = False
        return ds

    try:
        df, units, meta, adapter = _parse_tabular_file(path)
    except Exception as e:
        ds_id = _slug(name or path.stem) + "-" + sha[:6]
        ds = _register_dataset(
            ds_id=ds_id, name=name or path.name, description=description, fmt=suffix.lstrip("."), adapter="archive",
            source=source, source_url=source_url, license_=license_, sensitivity=sensitivity, path=stored_path,
            url_visibility=uv,
            canonical_path=None, sha=sha, size_bytes=size, rows=None, variables=[], time_column=None,
            time_start=None, time_end=None, lat_column=None, lon_column=None, status="archived",
            tags=tags or ["待适配"], meta={"error": str(e)},
        )
        ds["reused"] = False
        return ds

    vars_info, time_col, lat_col, lon_col = _variable_dataframe_info(df, units)
    time_start = time_end = None
    if time_col:
        tv = pd.to_datetime(df[time_col], errors="coerce")
        if tv.notna().any():
            time_start, time_end = str(tv.min())[:19], str(tv.max())[:19]
        df[time_col] = tv
    ds_id = _slug(name or path.stem) + "-" + sha[:6]
    if adapter == "ghcn_csv" and meta.get("station"):
        ds_id = "ghcn_" + str(meta["station"]).lower()[-5:] + "-" + sha[:6]
    canonical = WAREHOUSE_DIR / ds_id / "v1.parquet"
    _write_parquet(df, canonical)
    ds = _register_dataset(
        ds_id=ds_id, name=name or path.name, description=description, fmt=adapter.replace("_csv", "").replace("_json", ""),
        adapter=adapter, source=source, source_url=source_url, license_=license_, sensitivity=sensitivity,
        url_visibility=uv,
        path=stored_path, canonical_path=encode_path(canonical), sha=sha, size_bytes=size, rows=int(len(df)),
        variables=vars_info, time_column=time_col, time_start=time_start, time_end=time_end,
        lat_column=lat_col, lon_column=lon_col, status="ready",
        tags=tags or (["站点", "日尺度"] if adapter == "ghcn_csv" else ["再分析/预报导出"]),
        meta=meta,
    )
    ds["reused"] = False
    ds["storage_mode"] = path_mode(stored_path)
    return ds


_STATION_CITIES = {"57494": "武汉", "58362": "上海（宝山）", "58457": "杭州（萧山）"}

_SYNTHETIC_SAMPLES = {
    "chengdu_2024_hourly_weather.csv": (
        "合成样例 · 成都 2024 逐小时多要素气象",
        "本项目离线合成的 2024 全年逐小时气象序列（非真实观测），含气温、露点、湿度、气压、风速、风向、降水、云量与辐射 9 个数值特征；适合测试多特征趋势切换、日变化和跨年分析。",
        ["合成样例", "逐小时", "多特征"],
    ),
    "harbin_2023_daily_weather.csv": (
        "合成样例 · 哈尔滨 2023 逐日气象（含季节缺测）",
        "本项目离线合成的温带季风气候日序列（非真实观测）。积雪深度在暖季缺测以模拟季节性不观测，适合测试缺失率分级、物理一致性与趋势分析。",
        ["合成样例", "逐日", "缺失值测试"],
    ),
    "sanya_2023_2024_daily_airquality.csv": (
        "合成样例 · 三亚 2023–2024 每日空气质量与气象",
        "本项目离线合成的污染物、AQI 与气象要素日序列（非真实观测），包含一次颗粒物输送升高过程，适合测试统计分析、异常筛选与报告生成。",
        ["合成样例", "空气质量", "双年度"],
    ),
    "xian_2024_summer_hourly_heatwave.json": (
        "合成样例 · 西安 2024 夏季逐小时热浪过程（JSON）",
        "本项目按 Open-Meteo hourly 结构离线合成的夏季逐小时数据（非真实观测），7 月中旬设有持续高温过程，适合测试 JSON 接入、阈值诊断与高温过程识别。",
        ["合成样例", "JSON", "高温过程"],
    ),
    "qingdao_2023_2024_marine_daily.csv": (
        "合成样例 · 青岛近海 2023–2024 逐日海洋气象",
        "本项目离线合成的海表温度、气温、风速、浪高、周期、盐度、溶解氧与叶绿素日序列（非真实观测），含浪高增水事件，适合测试多变量趋势分析。",
        ["合成样例", "逐日", "海洋气象"],
    ),
    "synthetic_quality_lab_2025_daily.csv": (
        "合成样例 · 质量规则压力测试（故意含脏数据）",
        "仅用于测试质量巡检的故障演练数据，非真实观测：含高/中缺失、5 条超范围气温、3 条负降水、2 条 tmax<tmin、2 条重复记录和一处连续时间断档。",
        ["合成样例", "质量测试", "故意含脏数据"],
    ),
}


def _friendly_sample(p: Path) -> dict[str, Any] | None:
    """给内置公开样例补充易懂的名称、来源与许可说明（不影响通用导入逻辑）。"""
    low = p.name.lower()
    if low.startswith("chm") and len(low) >= 11 and low.endswith(".csv"):
        station = low[6:11]
        city = _STATION_CITIES.get(station)
        if city:
            return {
                "name": f"GHCN-D 日观测 · {city}站（{station}）",
                "description": f"NOAA GHCN-Daily 站点 {station}（{city}）2014–2024 年日尺度观测，含 TMAX/TMIN/PRCP 等，"
                               "用于演示站点观测数据的质量治理与趋势统计。",
                "source_url": "https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily",
                "license": "NOAA NCEI 公开数据（条款见来源页）",
                "tags": ["站点", "日尺度", "观测"],
            }
    if low.startswith("wuhan_2024-summer"):
        fmt = "JSON" if p.suffix.lower() == ".json" else "CSV"
        return {
            "name": f"武汉 2024 夏季逐小时气象（Open-Meteo·{fmt}）",
            "description": "Open-Meteo 历史天气 API 导出的武汉 2024-06-01 至 2024-08-31 逐小时气温、降水等，"
                           "用于演示多变量时序分析与强降水/高温过程识别。",
            "source_url": "https://open-meteo.com/",
            "license": "Open-Meteo 数据（CC BY 4.0；模型数据受各提供方条款约束）",
            "tags": ["逐小时", "多变量", "站点"],
        }
    if low == "air.sig995.2024.nc":
        return {
            "name": "NCEP/NCAR 再分析 2m 气温 2024（air.sig995）",
            "description": "NOAA PSL 提供的 NCEP/NCAR Reanalysis 1 日尺度 2m 气温网格（2024 年，144×73），"
                           "用于演示网格数据的统计与切片。",
            "source_url": "https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html",
            "license": "NOAA PSL 公开数据（引用要求见来源页）",
            "tags": ["再分析", "格点", "日尺度"],
        }
    if low.startswith("gfs_") and p.suffix.lower() in (".grib2", ".grib"):
        return {
            "name": "GFS 2m 气温子集（2026-12-14 00Z，+24h）",
            "description": "NOAA GFS 0.25° 预报场子集（GRIB2），用于演示多源异构数据接入与格点读取。",
            "source_url": "https://nomads.ncep.noaa.gov/",
            "license": "NOAA/NWS 公开数据",
            "tags": ["预报场", "格点", "GRIB2"],
        }
    if "synthetic-demo" in p.parts and low in _SYNTHETIC_SAMPLES:
        name, description, tags = _SYNTHETIC_SAMPLES[low]
        return {
            "name": name,
            "description": description,
            "source_url": "",
            "license": "本项目原创合成数据（CC0-1.0，仅供功能测试）",
            "tags": tags,
        }
    return None


def scan_data_dir(force: bool = False) -> list[dict[str, Any]]:
    """扫描 data/public 与 data/external 下的所有可接入文件。"""
    results: list[dict[str, Any]] = []
    roots = [DATA_DIR / "public"]
    if (DATA_DIR / "external").exists():
        roots.append(DATA_DIR / "external")
    for root in roots:
        if not root.exists():
            continue
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            if p.suffix.lower() not in (".csv", ".json", ".nc", ".nc4", ".xlsx", ".parquet", ".grib", ".grib2", ".h5", ".hdf5"):
                continue
            # readme / manifest.json / tags.json 是元数据与清单文件，不是数据集
            if (p.name.lower().startswith("readme") or p.name.lower() == "manifest.json"
                    or (p.parent == root and p.name.lower() == "tags.json")):
                continue
            source = "public-sample" if "public" in p.parts else "local-external"
            license_ = "public-sample" if root.name == "public" else "unknown"
            try:
                ds = ingest_file(p, source=source, source_url="", license_=license_, force=force)
                friendly = _friendly_sample(p) if root.name == "public" else None
                if friendly:
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE datasets SET name=?, description=?, source_url=?, license=?, tags_json=?, updated_at=? WHERE id=?",
                            (friendly["name"], friendly["description"], friendly["source_url"], friendly["license"],
                             json.dumps(friendly["tags"], ensure_ascii=False), utcnow(), ds.get("id")),
                        )
                        row = conn.execute("SELECT * FROM datasets WHERE id=?", (ds.get("id"),)).fetchone()
                    ds = row_to_dict(row) or ds
                results.append(ds)
            except Exception as e:
                results.append({"path": str(p), "error": str(e)})
    # 清理早期版本误登记的 manifest.json / tags.json 条目（它们是数据清单/标签目录，不是数据集）
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM datasets WHERE source='public-sample' AND (name='manifest.json' OR path LIKE '%manifest.json')"
        )
        conn.execute(
            "DELETE FROM datasets WHERE source='public-sample' AND (name='tags.json' OR path LIKE '%tags.json')"
        )
    _drop_removed_synthetic_samples()
    return results


def _drop_removed_synthetic_samples() -> None:
    """清理已从新版安装包移除的合成测试样例登记（旧版升级遗留）。

    新版安装包与自修复基线都不再分发合成样例；覆盖安装时安装程序会删除旧样例
    目录。这里把旧运行库中仍指向这些已不存在文件的目录登记清掉（标准件与当前
    索引一并清理，历史任务/报告/知识库保留），避免升级后目录里还留着测试样例。
    """
    from .deletion import DatasetInUse, DatasetNotFound, delete_dataset

    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, path FROM datasets WHERE source='public-sample'"
        ).fetchall()
    for row in rows:
        try:
            source = Path(resolve_path_ref(str(row["path"])))
        except (OSError, ValueError):
            continue
        if "synthetic-demo" not in source.parts or source.exists():
            continue
        try:
            delete_dataset(row["id"])
        except (DatasetInUse, DatasetNotFound, OSError):
            continue
