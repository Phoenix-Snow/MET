"""数据目录与总体概览。"""
from __future__ import annotations

import json
from typing import Any

from .db import get_conn, row_to_dict


def list_datasets(q: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM datasets WHERE 1=1"
    args: list[Any] = []
    if q:
        sql += " AND (name LIKE ? OR description LIKE ? OR id LIKE ? OR tags_json LIKE ?)"
        like = f"%{q}%"
        args += [like, like, like, like]
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY created_at DESC"
    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()
        out = []
        for r in rows:
            d = row_to_dict(r) or {}
            # 列表视图不携带大段字段统计，仅给变量名
            d["variables"] = [
                {"name": v.get("name"), "unit": v.get("unit"), "description": v.get("description"),
                 "kind": v.get("kind"), "missing_rate": v.get("missing_rate")}
                for v in (d.pop("variables", None) or [])
            ]
            out.append(d)
    return out


def dataset_summary(dataset_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if row is None:
            return None
        d = row_to_dict(row) or {}
        issues = conn.execute(
            "SELECT severity, COUNT(*) AS n FROM quality_issues WHERE dataset_id=? AND status='open' GROUP BY severity",
            (dataset_id,),
        ).fetchall()
        d["issue_counts"] = {r["severity"]: r["n"] for r in issues}
        return d


def overview() -> dict[str, Any]:
    with get_conn() as conn:
        ds = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(rows),0) AS rows, COALESCE(SUM(size_bytes),0) AS bytes, ROUND(AVG(quality_score),1) AS score FROM datasets").fetchone()
        issue_rows = conn.execute("SELECT severity, COUNT(*) AS n FROM quality_issues WHERE status='open' GROUP BY severity").fetchall()
        tasks = conn.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status").fetchall()
        recent_issues = conn.execute(
            "SELECT q.*, d.name AS dataset_name FROM quality_issues q LEFT JOIN datasets d ON d.id=q.dataset_id WHERE q.status='open' ORDER BY CASE q.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, q.id DESC LIMIT 8"
        ).fetchall()
        recent_tasks = conn.execute("SELECT * FROM tasks ORDER BY created_at DESC LIMIT 5").fetchall()
        last_gov = conn.execute("SELECT * FROM governance_runs ORDER BY started_at DESC LIMIT 1").fetchone()
    issue_counts = {r["severity"]: r["n"] for r in issue_rows}
    task_counts = {r["status"]: r["n"] for r in tasks}
    return {
        "datasets": ds["n"],
        "rows": int(ds["rows"] or 0),
        "size_bytes": int(ds["bytes"] or 0),
        "avg_quality": ds["score"],
        "issue_counts": issue_counts,
        "open_issues": sum(issue_counts.values()),
        "task_counts": task_counts,
        "recent_issues": [dict(r) for r in recent_issues],
        "recent_tasks": [row_to_dict(r) for r in recent_tasks],
        "last_governance": row_to_dict(last_gov) if last_gov else None,
        "agents": agents_roster(),
        "system": system_profile(),
    }


AGENT_ROSTER = [
    {"role": "orchestrator", "name": "指挥调度智能体", "duty": "拆解任务、生成计划、分派角色、跟踪任务板并汇总裁决", "status": "online"},
    {"role": "data-steward", "name": "数据管家智能体", "duty": "数据接入、目录检索、公开/私有标签维护、质量巡检与问题单", "status": "online"},
    {"role": "met-analyst", "name": "气象分析智能体", "duty": "描述统计、阈值诊断、天气过程识别与证据整理", "status": "online"},
    {"role": "chart-artist", "name": "图表智能体", "duty": "根据分析结论生成逐日过程图与月尺度图", "status": "online"},
    {"role": "report-writer", "name": "报告智能体", "duty": "整合数据质量、统计结论与图表，生成结论报告", "status": "online"},
    {"role": "reviewer", "name": "审校智能体", "duty": "从黑板读取产物，独立复算关键统计量并审校完整性", "status": "online"},
    {"role": "forecast-planner", "name": "预测规划智能体", "duty": "识别预测范围、对齐同源最新观测，支持模型训练与大模型预测并输出预测报告", "status": "online"},
    {"role": "local-llm", "name": "本地模型智能体", "duty": "私有数据预测权重、私有数据问答、报告摘要、私有知识库、历史任务相似检索、离线继续工作", "status": "online"},
    {"role": "privacy-guard", "name": "隐私守卫智能体", "duty": "用本地模型分析其他智能体的数据请求：拒绝隐私请求，或遮盖为统一标识/公开标签后下发；所有裁决留痕", "status": "online"},
    {"role": "gpu-scheduler", "name": "硬件仲裁调度器", "duty": "评估预测模型与本地 LLM 的显存/加载时间与任务紧急度，决定每轮先跑哪个模型，避免抢 GPU", "status": "online"},
]


def agents_roster() -> list[dict[str, Any]]:
    return AGENT_ROSTER


def system_profile() -> dict[str, Any]:
    import platform
    import shutil

    info = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": None,
        "memory_gb": None,
        "gpu": False,
        "gpu_name": None,
        "tools": {},
    }
    try:
        import os

        info["cpu_count"] = os.cpu_count()
    except Exception:
        pass
    try:
        import psutil  # type: ignore

        info["memory_gb"] = round(psutil.virtual_memory().total / (1024 ** 3), 1)
    except Exception:
        pass
    try:
        out = shutil.which("nvidia-smi")
        if out:
            import subprocess

            res = subprocess.run([out, "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True, timeout=3)
            if res.returncode == 0 and res.stdout.strip():
                info["gpu"] = True
                info["gpu_name"] = res.stdout.strip().splitlines()[0]
    except Exception:
        pass
    for mod, key in [("duckdb", "duckdb"), ("xarray", "xarray"), ("matplotlib", "matplotlib"), ("pandas", "pandas")]:
        try:
            __import__(mod)
            info["tools"][key] = True
        except Exception:
            info["tools"][key] = False
    return info
