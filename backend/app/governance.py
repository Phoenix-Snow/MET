"""数据治理：质量检查、评分、问题单管理。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import WAREHOUSE_DIR
from .db import get_conn, new_id, row_to_dict, utcnow

RANGES: dict[str, tuple[float, float]] = {
    "temperature": (-80.0, 65.0),
    "precipitation": (0.0, 2000.0),
    "humidity": (0.0, 100.0),
    "pressure": (500.0, 1100.0),
}
SEVERITY_PENALTY = {"high": 15.0, "medium": 8.0, "low": 3.0, "info": 0.0}


def _issue(dataset_id: str, code: str, severity: str, message: str, details: dict | None = None) -> dict[str, Any]:
    return {"dataset_id": dataset_id, "code": code, "severity": severity, "message": message,
            "details": details or {}}


def _check_tabular(ds: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    path = ds.get("canonical_path")
    if not path or not Path(path).exists():
        return [_issue(ds["id"], "CANONICAL_MISSING", "high", "标准化 Parquet 文件不存在，需重新接入。")]
    df = pd.read_parquet(path)
    variables = ds.get("variables") or []
    # 1) 缺失
    for v in variables:
        if v.get("dtype") == "datetime":
            continue
        miss = float(df[v["name"]].isna().mean()) if v["name"] in df else 1.0
        if miss > 0.2:
            issues.append(_issue(ds["id"], "MISSING_VALUES", "high", f"字段 {v['name']} 缺失率 {miss:.1%}，超过 20%。",
                                 {"variable": v["name"], "missing_rate": miss}))
        elif miss > 0.05:
            issues.append(_issue(ds["id"], "MISSING_VALUES", "medium", f"字段 {v['name']} 缺失率 {miss:.1%}，超过 5%。",
                                 {"variable": v["name"], "missing_rate": miss}))
    # 2) 范围与物理一致性
    for v in variables:
        name, kind = v.get("name"), v.get("kind")
        if name not in df.columns:
            continue
        s = pd.to_numeric(df[name], errors="coerce")
        if kind == "temperature" and name == "air":
            lo, hi = 150.0, 350.0
        else:
            lo, hi = RANGES.get(kind or "", (None, None))  # type: ignore[arg-type]
        if lo is not None and hi is not None:
            bad = int(((s < lo) | (s > hi)).sum())
            if bad:
                sample = s[(s < lo) | (s > hi)].head(5).tolist()
                issues.append(_issue(ds["id"], "OUT_OF_RANGE", "high" if bad > max(3, len(s) * 0.001) else "medium",
                                     f"字段 {name} 有 {bad} 条超出物理范围 [{lo}, {hi}]。",
                                     {"variable": name, "count": bad, "sample": sample}))
        if kind == "precipitation":
            neg = int((s < 0).sum())
            if neg:
                issues.append(_issue(ds["id"], "NEGATIVE_PRECIP", "high", f"字段 {name} 有 {neg} 条负降水。",
                                     {"variable": name, "count": neg}))
    if {"tmax_c", "tmin_c"}.issubset(df.columns):
        bad = int((df["tmax_c"] < df["tmin_c"]).sum())
        if bad:
            issues.append(_issue(ds["id"], "PHYSICAL_INCONSISTENCY", "high",
                                 f"存在 {bad} 条 tmax < tmin 的物理矛盾记录。", {"count": bad}))
    # 3) 重复记录
    key_cols = [c for c in (ds.get("time_column"), "station") if c and c in df.columns]
    if key_cols:
        dup = int(df.duplicated(subset=key_cols, keep=False).sum())
    else:
        dup = int(df.duplicated().sum())
    if dup:
        issues.append(_issue(ds["id"], "DUPLICATE_ROWS", "medium", f"发现 {dup} 条重复记录（按 {'+'.join(key_cols) or '整行'}）。",
                             {"count": dup, "keys": key_cols}))
    # 4) 时间断档
    tcol = ds.get("time_column")
    if tcol and tcol in df.columns:
        t = pd.to_datetime(df[tcol], errors="coerce").dropna().drop_duplicates().sort_values()
        if len(t) > 2:
            diffs = t.diff().dropna()
            med = diffs.median()
            if med > pd.Timedelta(0):
                gaps = diffs[diffs > med * 1.5]
                if len(gaps):
                    total_missing = int((gaps / med).round().sub(1).clip(lower=0).sum())
                    sev = "medium" if total_missing > max(7, len(t) * 0.1) else "low"
                    issues.append(_issue(ds["id"], "TIME_GAPS", sev,
                                         f"时间序列存在 {len(gaps)} 处断档，估算缺失 {total_missing} 个观测间隔。",
                                         {"gaps": len(gaps), "estimated_missing": total_missing,
                                          "median_interval_seconds": float(med.total_seconds())}))
    # 5) 元数据完整性
    miss_meta = []
    if not ds.get("source") or ds.get("source") == "unknown":
        miss_meta.append("source")
    if not ds.get("license") or ds.get("license") == "unknown":
        miss_meta.append("license")
    if not ds.get("time_start") or not ds.get("time_end"):
        miss_meta.append("time_coverage")
    if miss_meta:
        issues.append(_issue(ds["id"], "METADATA_INCOMPLETE", "low", f"目录元数据缺项：{', '.join(miss_meta)}。",
                             {"missing": miss_meta}))
    return issues


def _check_grid(ds: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if ds.get("status") == "archived":
        issues.append(_issue(ds["id"], "UNSUPPORTED_ARCHIVE", "medium",
                             "该网格文件当前未能被解析（缺少读取依赖或格式不受支持），仅归档登记。", {"adapter": ds.get("adapter")}))
        return issues
    try:
        from .grid_io import open_grid_dataset

        path = ds.get("path")
        if not path or not Path(path).exists():
            return [_issue(ds["id"], "SOURCE_MISSING", "high", "网格源文件不存在。")]
        with open_grid_dataset(path) as dsx:
            var = next(iter(dsx.data_vars), None)
            if var is None:
                return issues
            da = dsx[var]
            vals = np.asarray(da.values, dtype=float)
            miss = float(np.mean(~np.isfinite(vals))) if vals.size else 0.0
            if miss > 0.2:
                issues.append(_issue(ds["id"], "MISSING_VALUES", "high", f"网格变量 {var} 缺测率 {miss:.1%}。", {"missing_rate": miss}))
            elif miss > 0.05:
                issues.append(_issue(ds["id"], "MISSING_VALUES", "medium", f"网格变量 {var} 缺测率 {miss:.1%}。", {"missing_rate": miss}))
            valid = vals[np.isfinite(vals)]
            if valid.size:
                unit = str(da.attrs.get("units", "")).lower()
                # CF 常见写法包括 K / degK / degrees_K；这些都不是摄氏度。
                is_kelvin = unit in ("k", "kelvin", "degk", "degreek", "degrees_k") or (unit.startswith("deg") and "k" in unit)
                lo, hi = (150.0, 350.0) if is_kelvin else (-100.0, 100.0)
                bad = int(((valid < lo) | (valid > hi)).sum()) if "air" in str(var).lower() or "temp" in str(var).lower() else 0
                if bad:
                    issues.append(_issue(ds["id"], "OUT_OF_RANGE", "medium", f"网格变量 {var} 有 {bad} 个格点值超出物理范围。",
                                         {"variable": str(var), "count": bad, "range": [lo, hi]}))
    except Exception as e:
        issues.append(_issue(ds["id"], "GRID_READ_ERROR", "medium", f"网格读取检查失败：{e}", {}))
    if not ds.get("license") or ds.get("license") == "unknown":
        issues.append(_issue(ds["id"], "METADATA_INCOMPLETE", "low", "目录元数据缺少许可证信息。", {"missing": ["license"]}))
    return issues


def run_governance(dataset_id: str | None = None) -> dict[str, Any]:
    run_id = new_id("gov")
    started = utcnow()
    with get_conn() as conn:
        if dataset_id:
            rows = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM datasets ORDER BY created_at").fetchall()
    datasets = [row_to_dict(r) for r in rows if r]
    n_issues = n_high = 0
    scores: list[float] = []
    per_ds: list[dict[str, Any]] = []
    for ds in datasets:
        assert ds
        if ds.get("adapter") == "netcdf_grid" or ds.get("status") == "archived":
            issues = _check_grid(ds)
        else:
            issues = _check_tabular(ds)
        penalty = sum(SEVERITY_PENALTY.get(i["severity"], 0.0) for i in issues)
        score = max(0.0, round(100.0 - penalty, 1))
        now = utcnow()
        with get_conn() as conn:
            conn.execute("DELETE FROM quality_issues WHERE dataset_id=? AND status='open'", (ds["id"],))
            for it in issues:
                conn.execute(
                    "INSERT INTO quality_issues(dataset_id,code,severity,message,details_json,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                    (ds["id"], it["code"], it["severity"], it["message"], json.dumps(it["details"], ensure_ascii=False), "open", now, now),
                )
                if it["severity"] in ("high", "medium"):
                    exists = conn.execute("SELECT id FROM tickets WHERE dataset_id=? AND title=? AND status='open'",
                                          (ds["id"], it["message"])).fetchone()
                    if not exists:
                        conn.execute("INSERT INTO tickets(dataset_id,title,status,created_at,updated_at) VALUES(?,?,?,?,?)",
                                     (ds["id"], it["message"], "open", now, now))
            conn.execute("UPDATE datasets SET quality_score=?, updated_at=? WHERE id=?", (score, now, ds["id"]))
        n_issues += len(issues)
        n_high += sum(1 for i in issues if i["severity"] == "high")
        scores.append(score)
        per_ds.append({"dataset_id": ds["id"], "name": ds["name"], "score": score, "issues": len(issues),
                       "high": sum(1 for i in issues if i["severity"] == "high")})
    finished = utcnow()
    summary = {
        "datasets": len(datasets),
        "issues": n_issues,
        "high": n_high,
        "avg_score": round(float(np.mean(scores)), 1) if scores else None,
        "per_dataset": per_ds,
    }
    with get_conn() as conn:
        conn.execute("INSERT INTO governance_runs(id,started_at,finished_at,score,summary_json) VALUES(?,?,?,?,?)",
                     (run_id, started, finished, summary["avg_score"], json.dumps(summary, ensure_ascii=False)))
    return {"run_id": run_id, "started_at": started, "finished_at": finished, **summary}


def list_issues(dataset_id: str | None = None, severity: str | None = None, status: str = "open") -> list[dict[str, Any]]:
    sql = "SELECT * FROM quality_issues WHERE 1=1"
    args: list[Any] = []
    if dataset_id:
        sql += " AND dataset_id=?"
        args.append(dataset_id)
    if severity:
        sql += " AND severity=?"
        args.append(severity)
    if status and status != "all":
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, id DESC"
    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [row_to_dict(r) or {} for r in rows]


def update_issue(issue_id: int, status: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        conn.execute("UPDATE quality_issues SET status=?, updated_at=? WHERE id=?", (status, utcnow(), issue_id))
        row = conn.execute("SELECT * FROM quality_issues WHERE id=?", (issue_id,)).fetchone()
    return row_to_dict(row)


def get_dataset(dataset_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if row is None:
            return None
        ds = row_to_dict(row) or {}
        issue_rows = conn.execute("SELECT * FROM quality_issues WHERE dataset_id=? ORDER BY id DESC", (dataset_id,)).fetchall()
    ds["issues"] = [row_to_dict(r) for r in issue_rows]
    return ds
