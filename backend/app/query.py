"""数据查询与统计：基于 DuckDB 的标准化表格查询，xarray 网格统计。"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from .db import get_conn, row_to_dict

AGG_FUNCS = {"mean": "AVG", "max": "MAX", "min": "MIN", "sum": "SUM"}
FREQS = {"hour": "hour", "day": "day", "week": "week", "month": "month", "year": "year"}


def _get_ds(dataset_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
    if row is None:
        raise KeyError(f"数据集不存在: {dataset_id}")
    return row_to_dict(row) or {}


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _var(ds: dict[str, Any], variable: str) -> dict[str, Any]:
    for v in ds.get("variables") or []:
        if v.get("name") == variable:
            return v
    raise KeyError(f"字段不存在: {variable}")


def _duck(ds: dict[str, Any]):
    import duckdb

    path = ds.get("canonical_path")
    if not path or not Path(path).exists():
        raise FileNotFoundError("标准化文件不存在")
    con = duckdb.connect()
    p = str(path).replace("\\", "/").replace("'", "''")
    con.execute(f"CREATE VIEW data AS SELECT * FROM read_parquet('{p}')")
    return con


def _jsonable(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    try:
        import datetime as dt

        import numpy as np

        if isinstance(v, np.datetime64):
            return str(np.datetime_as_string(v, unit="s"))
        if isinstance(v, np.generic):
            v = v.item()
        if isinstance(v, (dt.datetime, dt.date)):
            return v.isoformat()
    except Exception:
        pass
    return v


def dataset_stats(dataset_id: str, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    ds = _get_ds(dataset_id)
    if ds.get("adapter") == "netcdf_grid":
        return grid_stats(dataset_id, None, start, end)
    if ds.get("status") == "archived":
        return {"dataset_id": dataset_id, "mode": "archived", "message": "该数据仅归档登记，暂不支持数值统计。", "variables": []}
    con = _duck(ds)
    tcol = ds.get("time_column")
    where, args = "", []
    if tcol:
        if start:
            where += f' AND {_quote_ident(tcol)} >= CAST(? AS TIMESTAMP)'
            args.append(start)
        if end:
            where += f' AND {_quote_ident(tcol)} <= CAST(? AS TIMESTAMP)'
            args.append(end)
    condition = (" WHERE 1=1" + where) if where else ""
    rows = con.execute(f"SELECT COUNT(*) FROM data{condition}", args).fetchone()
    total = int(rows[0]) if rows else 0
    out_vars: list[dict[str, Any]] = []
    for v in ds.get("variables") or []:
        name = v.get("name")
        if v.get("dtype") == "datetime" or not name:
            continue
        col = _quote_ident(name)
        try:
            rec = con.execute(
                f"""SELECT COUNT({col}) AS valid, AVG({col}) AS mean, MIN({col}) AS min, MAX({col}) AS max,
                           STDDEV_SAMP({col}) AS std, SUM({col}) AS sum,
                           quantile_cont({col}, 0.5) AS p50, quantile_cont({col}, 0.9) AS p90,
                           quantile_cont({col}, 0.95) AS p95, quantile_cont({col}, 0.99) AS p99
                    FROM data{condition}""",
                args,
            ).fetchone()
            valid = int(rec[0] or 0)
            item = {
                "name": name, "unit": v.get("unit", ""), "description": v.get("description", ""),
                "kind": v.get("kind", ""), "count": total, "valid": valid,
                "missing": total - valid, "missing_rate": (total - valid) / total if total else 0.0,
                "mean": _jsonable(rec[1]), "min": _jsonable(rec[2]), "max": _jsonable(rec[3]),
                "std": _jsonable(rec[4]), "sum": _jsonable(rec[5]), "p50": _jsonable(rec[6]),
                "p90": _jsonable(rec[7]), "p95": _jsonable(rec[8]), "p99": _jsonable(rec[9]),
            }
            out_vars.append(item)
        except Exception as e:
            out_vars.append({"name": name, "error": str(e)})
    con.close()
    time_info = {}
    if tcol:
        con = _duck(ds)
        try:
            r = con.execute(f"SELECT MIN({_quote_ident(tcol)}), MAX({_quote_ident(tcol)}) FROM data" + (condition if where else "")).fetchone()
            time_info = {"min": _jsonable(r[0]), "max": _jsonable(r[1])}
        except Exception:
            pass
        con.close()
    return {
        "dataset_id": dataset_id, "mode": "tabular", "rows": total,
        "time_column": tcol, "time_coverage": time_info, "variables": out_vars,
        "filter": {"start": start, "end": end},
    }


def timeseries(
    dataset_id: str, variable: str, start: str | None = None, end: str | None = None,
    freq: str = "auto", agg: str = "mean", limit: int = 1000,
) -> dict[str, Any]:
    ds = _get_ds(dataset_id)
    if ds.get("adapter") == "netcdf_grid":
        return grid_timeseries(dataset_id, variable, start, end, freq, agg)
    if ds.get("status") == "archived":
        raise ValueError("该数据仅归档登记，暂不支持时序查询。")
    _var(ds, variable)
    tcol = ds.get("time_column")
    if not tcol:
        raise ValueError("该数据集没有时间字段，无法绘制时序。")
    con = _duck(ds)
    lo, hi = con.execute(f"SELECT MIN({_quote_ident(tcol)}), MAX({_quote_ident(tcol)}) FROM data").fetchone()
    if lo is None:
        con.close()
        return {"dataset_id": dataset_id, "variable": variable, "points": [], "freq": freq, "agg": agg}
    span_days = max(0.0, (hi - lo).total_seconds() / 86400.0) if hasattr(hi, "total_seconds") or hasattr(lo, "__sub__") else 0.0
    if start and end:
        try:
            import pandas as pd

            span_days = (pd.Timestamp(end) - pd.Timestamp(start)).total_seconds() / 86400.0
        except Exception:
            pass
    if freq == "auto":
        if span_days <= 14:
            freq_use = "hour"
        elif span_days <= 450:
            freq_use = "day"
        elif span_days <= 365 * 30:
            freq_use = "month"
        else:
            freq_use = "year"
    else:
        freq_use = freq
    if freq_use not in FREQS:
        raise ValueError(f"不支持的聚合频率: {freq_use}")
    if agg not in AGG_FUNCS:
        raise ValueError(f"不支持的聚合方式: {agg}")
    where, args = "", []
    if start:
        where += f' AND {_quote_ident(tcol)} >= CAST(? AS TIMESTAMP)'
        args.append(start)
    if end:
        where += f' AND {_quote_ident(tcol)} <= CAST(? AS TIMESTAMP)'
        args.append(end)
    bucket = f"date_trunc('{FREQS[freq_use]}', {_quote_ident(tcol)})"
    col = _quote_ident(variable)
    sql = f"""SELECT {bucket} AS t, {AGG_FUNCS[agg]}({col}) AS v
              FROM data WHERE {col} IS NOT NULL{where}
              GROUP BY 1 ORDER BY 1 LIMIT {int(max(1, min(limit, 5000)))}"""
    rows = con.execute(sql, args).fetchall()
    con.close()
    points = [{"t": _jsonable(r[0]), "v": (float(r[1]) if r[1] is not None else None)} for r in rows]
    meta = _var(ds, variable)
    return {"dataset_id": dataset_id, "variable": variable, "unit": meta.get("unit", ""), "description": meta.get("description", ""),
            "freq": freq_use, "agg": agg, "points": points, "count": len(points)}


def aggregate_stats(dataset_id: str, variable: str, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    ds = _get_ds(dataset_id)
    if ds.get("adapter") == "netcdf_grid":
        return grid_stats(dataset_id, variable, start, end)
    _var(ds, variable)
    tcol = ds.get("time_column")
    con = _duck(ds)
    where, args = "", []
    if tcol:
        if start:
            where += f' AND {_quote_ident(tcol)} >= CAST(? AS TIMESTAMP)'
            args.append(start)
        if end:
            where += f' AND {_quote_ident(tcol)} <= CAST(? AS TIMESTAMP)'
            args.append(end)
    col = _quote_ident(variable)
    rec = con.execute(
        f"""SELECT COUNT(*) AS n, COUNT({col}) AS valid, AVG({col}) AS mean, MIN({col}) AS min, MAX({col}) AS max,
                   SUM({col}) AS sum, STDDEV_SAMP({col}) AS std,
                   quantile_cont({col}, 0.5) AS p50, quantile_cont({col}, 0.9) AS p90, quantile_cont({col}, 0.95) AS p95
            FROM data WHERE 1=1{where}""",
        args,
    ).fetchone()
    con.close()
    keys = ["n", "valid", "mean", "min", "max", "sum", "std", "p50", "p90", "p95"]
    res = {k: _jsonable(v) for k, v in zip(keys, rec)}
    meta = _var(ds, variable)
    return {"dataset_id": dataset_id, "variable": variable, "unit": meta.get("unit", ""),
            "description": meta.get("description", ""), "start": start, "end": end, **res}


def query_rows(dataset_id: str, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    ds = _get_ds(dataset_id)
    if ds.get("adapter") == "netcdf_grid":
        return grid_preview(dataset_id)
    if ds.get("status") == "archived":
        return {"dataset_id": dataset_id, "mode": "archived", "columns": [], "rows": [], "total": 0}
    con = _duck(ds)
    total = int(con.execute("SELECT COUNT(*) FROM data").fetchone()[0])
    cur = con.execute(f"SELECT * FROM data LIMIT {int(max(1, min(limit, 500)))} OFFSET {int(max(0, offset))}")
    cols = [d[0] for d in cur.description]
    rows = [[_jsonable(x) for x in r] for r in cur.fetchall()]
    con.close()
    return {"dataset_id": dataset_id, "mode": "tabular", "columns": cols, "rows": rows, "total": total,
            "limit": limit, "offset": offset}


# ---------- 网格数据，xarray 读取 ----------

def _open_grid(ds: dict[str, Any] | None = None, dataset_id: str | None = None):
    from .grid_io import open_grid_dataset

    if ds is None:
        ds = _get_ds(dataset_id or "")
    return open_grid_dataset(ds["path"])


def _pick_grid_var(dsx, variable: str | None) -> str:
    if variable:
        if variable in dsx.data_vars:
            return variable
        raise KeyError(f"网格变量不存在: {variable}")
    return str(next(iter(dsx.data_vars)))


def grid_stats(dataset_id: str, variable: str | None, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    ds = _get_ds(dataset_id)
    with _open_grid(ds) as dsx:
        var = _pick_grid_var(dsx, variable)
        da = dsx[var]
        time_dim = next((d for d in da.dims if str(d).lower() in ("time", "valid_time", "t")), None)
        if time_dim and (start or end):
            try:
                da = da.sel({time_dim: slice(start, end)})
            except Exception:
                pass
        vals = da.values.astype(float)
        import numpy as np

        total = int(vals.size)
        valid = vals[np.isfinite(vals)]
        n = int(valid.size)
        stats = {
            "dataset_id": dataset_id, "mode": "grid", "variable": var,
            "unit": str(da.attrs.get("units", "")), "description": str(da.attrs.get("long_name", var)),
            "n": total, "valid": n, "missing": total - n,
            "missing_rate": (total - n) / total if total else 0.0,
            "mean": float(np.nanmean(valid)) if n else None,
            "min": float(np.nanmin(valid)) if n else None,
            "max": float(np.nanmax(valid)) if n else None,
            "std": float(np.nanstd(valid)) if n else None,
            "p50": float(np.nanpercentile(valid, 50)) if n else None,
            "p90": float(np.nanpercentile(valid, 90)) if n else None,
            "p95": float(np.nanpercentile(valid, 95)) if n else None,
            "sum": float(np.nansum(valid)) if n else None,
            "dims": [str(d) for d in da.dims], "shape": [int(s) for s in da.shape],
        }
        return stats


def grid_timeseries(dataset_id: str, variable: str | None, start: str | None, end: str | None,
                    freq: str, agg: str) -> dict[str, Any]:
    ds = _get_ds(dataset_id)
    import numpy as np

    with _open_grid(ds) as dsx:
        var = _pick_grid_var(dsx, variable)
        da = dsx[var]
        time_dim = next((d for d in da.dims if str(d).lower() in ("time", "valid_time", "t")), None)
        if not time_dim:
            raise ValueError("网格变量没有时间维")
        spatial_dims = [d for d in da.dims if d != time_dim]
        series = da.mean(dim=spatial_dims) if spatial_dims else da
        if start or end:
            try:
                series = series.sel({time_dim: slice(start, end)})
            except Exception:
                pass
        tvals = series[time_dim].values
        vals = series.values.astype(float)
        # 用 pandas 聚合，落盘规模很小
        import pandas as pd

        df = pd.DataFrame({"t": pd.to_datetime(tvals), "v": vals}).dropna()
        if df.empty:
            return {"dataset_id": dataset_id, "variable": var, "points": [], "freq": freq, "agg": agg}
        freq_use = freq
        if freq == "auto":
            span = (df["t"].max() - df["t"].min()).days
            freq_use = "hour" if span <= 14 else ("day" if span <= 450 else "month")
        rule = {"hour": "h", "day": "D", "week": "W", "month": "ME", "year": "YE"}.get(freq_use, "D")
        agg_use = agg if agg in AGG_FUNCS else "mean"
        g = df.set_index("t").resample(rule).agg(agg_use).dropna().reset_index()
        points = [{"t": _jsonable(r.t), "v": float(r.v)} for r in g.itertuples()]
        return {"dataset_id": dataset_id, "variable": var, "unit": str(da.attrs.get("units", "")),
                "freq": freq_use, "agg": agg_use, "points": points, "count": len(points)}


def grid_preview(dataset_id: str) -> dict[str, Any]:
    ds = _get_ds(dataset_id)
    import numpy as np

    with _open_grid(ds) as dsx:
        var = _pick_grid_var(dsx, None)
        da = dsx[var]
        time_dim = next((d for d in da.dims if str(d).lower() in ("time", "valid_time", "t")), None)
        if time_dim:
            da = da.isel({time_dim: -1})
        lat_dim = next((d for d in da.dims if str(d).lower() in ("lat", "latitude", "y")), None)
        lon_dim = next((d for d in da.dims if str(d).lower() in ("lon", "longitude", "x")), None)
        if lat_dim and lon_dim:
            la = da[lat_dim].values
            lo = da[lon_dim].values
            # 抽样到最多 30x60
            li = np.linspace(0, len(la) - 1, min(30, len(la))).astype(int)
            lj = np.linspace(0, len(lo) - 1, min(60, len(lo))).astype(int)
            sub = da.isel({lat_dim: li, lon_dim: lj})
            arr = sub.transpose(lat_dim, lon_dim).values.astype(float)
            return {
                "dataset_id": dataset_id, "mode": "grid", "variable": var, "unit": str(da.attrs.get("units", "")),
                "lat": [float(x) for x in sub[lat_dim].values], "lon": [float(x) for x in sub[lon_dim].values],
                "values": [[None if not np.isfinite(x) else float(x) for x in row] for row in arr],
                "time": _jsonable(da[time_dim].values) if time_dim else None,
            }
        return {"dataset_id": dataset_id, "mode": "grid", "columns": [], "rows": [], "total": 0,
                "message": "该网格维度不受预览支持", "dims": [str(d) for d in da.dims]}
