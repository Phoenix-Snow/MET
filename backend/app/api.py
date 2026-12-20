"""REST API：目录、质量治理、分析任务、报告、产物与运行环境。"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import APIRouter, BackgroundTasks, Body, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse

from . import assets, backup, config, gpu_arbiter, kb, local_llm, privacy, tags
from .analysis import pick_dataset
from .catalog import agents_roster, dataset_summary, list_datasets, overview, system_profile
from .db import get_conn, new_id, record_event, row_to_dict, update_task, utcnow
from .deletion import DatasetInUse, DatasetNotFound, delete_dataset
from .governance import get_dataset, list_issues, run_governance, update_issue
from .ingest import ingest_file, scan_data_dir
from .query import query_rows, timeseries
from .reports import render_markdown
from .workflow import run_task
from .prediction import catalog_store, remote as prediction_remote, service as prediction_service
from .paths import relative_posix, to_ref, to_storage_refs

router = APIRouter(prefix="/api")
_TASK_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="met-task")


def _ai_config() -> dict[str, Any]:
    return config.ai_settings()


# ---------------- 基础 / 系统 ----------------
@router.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "met-multiagent", "version": "0.8.1", "time": utcnow(),
            "ai": _ai_config(), "system": system_profile(),
            "local_llm": local_llm.cached_status()}


@router.get("/overview")
def get_overview() -> dict[str, Any]:
    ov = overview()
    ov["ai"] = _ai_config()
    ov["agents"] = agents_roster()
    return ov


@router.get("/agents")
def get_agents() -> dict[str, Any]:
    return {"items": agents_roster()}


@router.get("/system")
def get_system() -> dict[str, Any]:
    return {"system": system_profile(), "ai": _ai_config(), "data_dir": str(config.DATA_DIR),
            "runtime_dir": str(config.RUNTIME_DIR), "server_time": datetime.now().isoformat(timespec="seconds")}


def _launcher_url() -> str:
    """启动页与主服务共用同一端口，不再占用独立端口。"""
    host = config.HOST if config.HOST not in ("0.0.0.0", "::") else "127.0.0.1"
    return f"http://{host}:{config.PORT}/"


def _spawn_launcher_successor() -> None:
    """非启动器托管（如手动 uvicorn 启动）时，退出前拉起等待接管的启动器。

    由启动器 exe 托管时（MET_LAUNCHER_SUPERVISED=1），启动器进程在主服务退出后
    会自动重新接管同一端口，这里不需要再启动新的启动器。
    """
    if os.environ.get("MET_LAUNCHER_SUPERVISED") == "1":
        return
    if _window_close_requested():
        # 用户直接关闭窗口：主服务与启动器都应退出，不再拉起新的启动器驻留后台。
        return
    try:
        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        log = open(config.RUNTIME_DIR / "launcher.log", "a", encoding="utf-8")
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            subprocess.Popen(
                [sys.executable, "-X", "utf8", "-m", "backend.launcher", "--wait-port", "--no-browser", "--no-dialog"],
                cwd=str(config.BASE_DIR),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=flags,
                close_fds=True,
            )
        finally:
            log.close()
    except Exception:  # noqa: BLE001
        # 启动器拉起失败不应阻止本机服务退出
        pass


def _window_close_requested(max_age: float = 15.0) -> bool:
    """窗口宿主关闭窗口时写入的新鲜时间戳标记（由启动器负责消费清理）。"""
    flag = config.RUNTIME_DIR / "window_close.flag"
    try:
        if not flag.is_file():
            return False
        try:
            stamp = float(flag.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            stamp = flag.stat().st_mtime
    except OSError:
        return False
    return abs(time.time() - stamp) <= max_age


def _shutdown_soon() -> None:
    """给响应留出发送时间后停止本机服务（由「退出系统」显式确认触发）。"""
    time.sleep(0.6)
    _spawn_launcher_successor()
    os._exit(0)


@router.post("/system/shutdown")
def system_shutdown(background_tasks: BackgroundTasks,
                    x_exit_confirm: str | None = Header(default=None)) -> dict[str, Any]:
    if (x_exit_confirm or "").strip() != "1":
        raise HTTPException(status_code=403, detail="缺少退出确认")
    background_tasks.add_task(_shutdown_soon)
    return {"ok": True, "message": "本机服务即将退出", "launcher_url": _launcher_url()}


# ---------------- 数据集 ----------------
@router.get("/datasets")
def datasets(q: str | None = None, status: str | None = None) -> dict[str, Any]:
    return {"items": list_datasets(q=q, status=status)}


@router.post("/datasets/scan")
def datasets_scan() -> dict[str, Any]:
    results = scan_data_dir()
    ok = [r for r in results if not r.get("error")]
    bad = [r for r in results if r.get("error")]
    return {"total": len(results), "ingested": len(ok), "failed": len(bad), "results": results}


@router.post("/datasets/upload")
async def dataset_upload(
    file: UploadFile = File(...),
    name: str | None = Form(None),
    description: str = Form(""),
    source_url: str = Form(""),
    license_: str = Form("unknown", alias="license"),
    sensitivity: str = Form("private"),
    url_visibility: str = Form("private"),
    storage_mode: str = Form("relative"),
) -> dict[str, Any]:
    storage_mode = str(storage_mode or "relative").strip().lower()
    if storage_mode != "relative":
        raise HTTPException(status_code=400, detail="系统已取消绝对路径保存，storage_mode 只能是 relative")
    filename = Path(file.filename or "upload.bin").name
    suffix = Path(filename).suffix.lower()
    if suffix not in (".csv", ".json", ".nc", ".nc4", ".xlsx", ".parquet", ".grib", ".grib2", ".h5", ".hdf5"):
        raise HTTPException(status_code=400, detail="不支持的文件类型；支持 CSV/JSON/XLSX/Parquet/NetCDF/GRIB/HDF5")
    safe_stem = "".join(c if c.isalnum() or c in "-_." else "_" for c in Path(filename).stem)[:60] or "upload"
    dest = config.UPLOAD_DIR / f"{datetime.now().strftime('%Y%m%d%H%M%S')}-{safe_stem}{suffix}"
    max_bytes = 500 * 1024 * 1024
    size = 0
    try:
        with dest.open("wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(status_code=413, detail="文件超过 500MB 上限")
                f.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    try:
        sens = "public" if str(sensitivity or "").strip().lower() == "public" else "private"
        uv = "public" if str(url_visibility or "").strip().lower() == "public" else "private"
        ds = ingest_file(dest, name=name or filename, description=description, source="upload",
                         source_url=source_url.strip(), license_=license_ or "unknown",
                         sensitivity=sens, url_visibility=uv, storage_mode=storage_mode)
    except Exception as e:  # noqa: BLE001
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"接入失败：{type(e).__name__}: {e}") from e
    try:
        tags.sync_dataset_visibility_tag(ds["id"], sens)
    except Exception:  # noqa: BLE001
        pass
    fresh = get_dataset(ds["id"]) or ds
    return {"dataset": fresh, "reused": bool(ds.get("reused")), "storage_mode": ds.get("storage_mode", storage_mode)}


UPLOAD_SUFFIXES = (".csv", ".json", ".xlsx", ".parquet", ".nc", ".nc4", ".grib", ".grib2", ".h5", ".hdf5")


@router.post("/datasets/upload-batch")
async def dataset_upload_batch(
    files: list[UploadFile] = File(...),
    relative_paths: list[str] = Form(default=[]),
    description: str = Form(""),
    source_url: str = Form(""),
    license_: str = Form("unknown", alias="license"),
    sensitivity: str = Form("private"),
    url_visibility: str = Form("private"),
) -> dict[str, Any]:
    """一次接收多个文件（可带来自目录拖拽的相对路径），逐文件入库并汇报结果。

    原件全部复制进 runtime/uploads；失败文件不会留下索引。目录中的非数据文件跳过。
    只有用户确认提交后才会调用本接口，服务端不会凭客户端路径读取目录。
    """
    if len(files) > 300:
        raise HTTPException(status_code=413, detail="单次最多上传 300 个文件")
    batch = datetime.now().strftime("%Y%m%d%H%M%S") + f"-{new_id('up')[-6:]}"
    root = config.UPLOAD_DIR / batch
    root.mkdir(parents=True, exist_ok=True)
    sens = "public" if str(sensitivity or "").strip().lower() == "public" else "private"
    uv = "public" if str(url_visibility or "").strip().lower() == "public" else "private"
    items: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for index, file in enumerate(files):
        filename = Path(file.filename or "upload.bin").name
        try:
            rel = relative_posix(relative_paths[index]) if index < len(relative_paths) and relative_paths[index] else filename
        except ValueError as e:
            errors.append({"name": filename, "error": str(e)})
            await file.close()
            continue
        suffix = Path(rel).suffix.lower()
        if suffix not in UPLOAD_SUFFIXES:
            errors.append({"name": rel, "error": "不是支持的数据文件格式，已跳过"})
            await file.close()
            continue
        dest = (root / rel).resolve()
        try:
            dest.relative_to(root.resolve())
        except ValueError:
            errors.append({"name": rel, "error": "相对路径越界"})
            await file.close()
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        try:
            with dest.open("wb") as f:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > 500 * 1024 * 1024:
                        raise ValueError("文件超过 500MB 上限")
                    f.write(chunk)
            ds = ingest_file(dest, name=Path(rel).stem if len(files) > 1 else Path(filename).stem,
                             description=description, source="upload", source_url=source_url.strip(),
                             license_=license_ or "unknown", sensitivity=sens, url_visibility=uv)
            try:
                tags.sync_dataset_visibility_tag(ds["id"], sens)
            except Exception:
                pass
            items.append({"name": rel, "dataset": get_dataset(ds["id"]) or ds, "reused": bool(ds.get("reused"))})
        except Exception as e:  # noqa: BLE001
            dest.unlink(missing_ok=True)
            errors.append({"name": rel, "error": f"{type(e).__name__}: {e}"})
        finally:
            await file.close()
    if root.exists() and not any(root.rglob("*")):
        root.rmdir()
    return {"items": items, "errors": errors, "total": len(files), "imported": len(items),
            "storage_mode": "relative", "batch_id": batch}


@router.get("/assets/status")
def assets_status() -> dict[str, Any]:
    return assets.status()


@router.post("/assets/reconcile")
def assets_reconcile() -> dict[str, Any]:
    return assets.reconcile()


@router.get("/assets/models")
def assets_models() -> dict[str, Any]:
    return {"items": list(assets.model_registry().values())}


@router.get("/backups")
def backups_list() -> dict[str, Any]:
    items = backup.list_snapshots()
    return {"items": items, "count": len(items), "auto_keep": backup.AUTO_KEEP,
            "scope": ["SQLite 元数据库", "上传与规范化数据", "报告", "预测与模型", "私有知识库元数据"]}


@router.post("/backups")
def backups_create() -> dict[str, Any]:
    try:
        return backup.create_snapshot(reason="manual")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"备份失败: {exc}") from exc


@router.get("/datasets/{dataset_id}")
def dataset_detail(dataset_id: str) -> dict[str, Any]:
    ds = get_dataset(dataset_id)
    if not ds:
        raise HTTPException(status_code=404, detail="数据集不存在")
    return {"dataset": ds}


@router.delete("/datasets/{dataset_id}")
def dataset_delete(dataset_id: str) -> dict[str, Any]:
    """删除目录条目；只清当前索引与受管副本，历史报告和审计继续保留。"""
    try:
        return delete_dataset(dataset_id)
    except DatasetNotFound as exc:
        raise HTTPException(status_code=404, detail="数据集不存在") from exc
    except DatasetInUse as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=409, detail=f"删除未完成，文件可能正被其他程序占用：{exc}") from exc


@router.get("/datasets/{dataset_id}/issues")
def dataset_issues(dataset_id: str) -> dict[str, Any]:
    if not get_dataset(dataset_id):
        raise HTTPException(status_code=404, detail="数据集不存在")
    return {"items": list_issues(dataset_id=dataset_id, status="all")}


@router.get("/datasets/{dataset_id}/preview")
def dataset_preview(dataset_id: str, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    if not get_dataset(dataset_id):
        raise HTTPException(status_code=404, detail="数据集不存在")
    try:
        return query_rows(dataset_id, limit=limit, offset=offset)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/datasets/{dataset_id}/series")
def dataset_series(
    dataset_id: str,
    variable: str | None = None,
    start: str | None = None,
    end: str | None = None,
    freq: str = "auto",
    agg: str = "mean",
    limit: int = Query(2000, ge=1, le=5000),
) -> dict[str, Any]:
    ds = get_dataset(dataset_id)
    if not ds:
        raise HTTPException(status_code=404, detail="数据集不存在")
    vars_ = ds.get("variables") or []
    if not variable:
        def _rank(v: dict) -> int:
            name = str(v.get("name") or "")
            low = name.lower()
            if name in (ds.get("time_column"), ds.get("lat_column"), ds.get("lon_column")) or (
                    v.get("kind") or "") in ("datetime", "date", "time", "string"):
                return 99
            if any(k in low for k in ("latitude", "longitude", "elevation", "station", "postal", "lat", "lon")):
                return 5
            kind = (v.get("kind") or "").lower()
            if any(k in kind for k in ("temperature", "precipitation", "humidity", "pressure", "wind", "radiation")):
                return 0
            return 2 if kind else 1
        numeric = sorted(vars_, key=_rank)
        variable = (numeric or vars_ or [{}])[0].get("name")
    if not variable:
        raise HTTPException(status_code=400, detail="该数据集没有可绘制的数值变量")
    try:
        return timeseries(dataset_id, variable, start=start, end=end, freq=freq, agg=agg, limit=limit)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(e)) from e


# ---------------- 质量治理 ----------------
@router.get("/issues")
def issues(severity: str | None = None, status: str = "open", dataset_id: str | None = None) -> dict[str, Any]:
    return {"items": list_issues(dataset_id=dataset_id, severity=severity, status=status)}


@router.post("/issues/{issue_id}/status")
def issue_status(issue_id: int, payload: dict = Body(...)) -> dict[str, Any]:
    status = str(payload.get("status") or "").strip()
    if status not in ("open", "resolved", "ignored", "acknowledged"):
        raise HTTPException(status_code=400, detail="status 必须是 open/resolved/ignored/acknowledged")
    item = update_issue(issue_id, status)
    if not item:
        raise HTTPException(status_code=404, detail="问题单不存在")
    return {"issue": item}


@router.post("/governance/run")
def governance_run(payload: dict | None = Body(None)) -> dict[str, Any]:
    dataset_id = (payload or {}).get("dataset_id")
    try:
        return run_governance(dataset_id)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/governance/runs")
def governance_runs(limit: int = Query(10, ge=1, le=100)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM governance_runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    return {"items": [row_to_dict(r) for r in rows]}


# ---------------- 分析任务 ----------------
def _extract_params(payload: dict[str, Any]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for k in ("dataset_id", "variable", "start", "end", "mode"):
        if payload.get(k):
            params[k] = payload[k]
    extra = payload.get("params")
    if isinstance(extra, dict):
        for k in ("dataset_id", "variable", "start", "end", "mode"):
            if extra.get(k):
                params[k] = extra[k]
    return params


@router.post("/analysis/run")
def analysis_run(payload: dict = Body(...)) -> dict[str, Any]:
    question = str(payload.get("question") or "").strip()
    params = _extract_params(payload)
    if not question:
        # 默认问题：从当前最佳数据集生成
        datasets = list_datasets()
        if not datasets:
            raise HTTPException(status_code=400, detail="数据目录为空：请先在「数据目录」页扫描或上传数据。")
        try:
            r = pick_dataset("", params)
            ds = get_dataset(r["dataset"]["id"]) or r["dataset"]
            start = r.get("start") or ds.get("time_start") or ""
            end = r.get("end") or ds.get("time_end") or ""
            q_kind = "高温" if r.get("variable") == "temperature_2m" or "temp" in str(r.get("variable")) else "强降水"
            question = f"分析 {str(start)[:10]} 至 {str(end)[:10]} {ds.get('name')} 的{q_kind}过程"
            params.setdefault("dataset_id", ds["id"])
            params.setdefault("variable", r["variable"])
            params.setdefault("start", r.get("start"))
            params.setdefault("end", r.get("end"))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=f"无法自动选择数据：{e}") from e
    if not list_datasets():
        raise HTTPException(status_code=400, detail="数据目录为空：请先在「数据目录」页扫描或上传数据。")
    task_id = new_id("task")
    title = question if len(question) <= 60 else question[:57] + "…"
    now = utcnow()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO tasks(id,title,question,status,stage,progress,request_json,result_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (task_id, title, question, "queued", "queued", 0, json.dumps(params, ensure_ascii=False), "{}", now),
        )
    record_event(task_id, "task_queued", "任务已入队，等待调度", {"question": question, "params": params})
    _TASK_EXECUTOR.submit(run_task, task_id)
    return {"task_id": task_id, "status": "queued", "title": title, "request": params}


@router.post("/analysis/plan")
def analysis_plan(payload: dict = Body(...)) -> dict[str, Any]:
    """只做规划、不执行：返回智能助手当前会选择的数据、字段与时段，供用户确认。"""
    question = str(payload.get("question") or "").strip()
    params = _extract_params(payload)
    forecast_words = ("预测", "预报", "明天", "未来一周", "未来7天", "未来 7 天", "下周", "未来天气")
    forecast_requested = any(w in question for w in forecast_words)
    if not question:
        raise HTTPException(status_code=400, detail="请输入分析问题")
    try:
        r = pick_dataset(question, params)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"无法规划：{e}") from e
    ds = get_dataset(r["dataset"]["id"]) or r["dataset"]
    ds_summary = {k: ds.get(k) for k in ("id", "name", "description", "format", "adapter", "time_start", "time_end",
                                          "rows", "quality_score", "license", "source_url", "tags")}
    var_meta = next((v for v in (ds.get("variables") or []) if v.get("name") == r.get("variable")), {})
    open_issues = len([i for i in (ds.get("issues") or []) if i.get("status") == "open"])
    reasons = [
        f"关键词识别：问题涉及「{r.get('kind') or '通用数值'}」变量，优先匹配目录中同类型字段。",
        f"数据选择：{ds.get('name')}（{ds.get('format')}，{ds.get('rows')} 行）在字段覆盖、时段与质量评分上综合最优。",
        f"字段选择：{r.get('variable')}（{var_meta.get('unit') or '无单位'}，缺测率 {var_meta.get('missing_rate')}）。",
        f"时段：{r.get('start') or ds.get('time_start')} ~ {r.get('end') or ds.get('time_end')}（优先使用问题中的日期，否则用字段默认时段）。",
        f"质量：质量分 {ds.get('quality_score') if ds.get('quality_score') is not None else '未巡检'}，开放问题 {open_issues} 条。",
        "方法：描述统计 + 阈值诊断 + 过程识别 + 图表 + 报告 + 独立审校（分析工作台只做历史诊断）。",
    ]
    warnings: list[str] = []
    if forecast_requested:
        warnings.append("检测到未来预报类诉求：分析工作台只执行历史诊断；请到「未来预测」页面提交，或在智能助手里直接询问预测，系统会生成预测方案。")
    if open_issues:
        warnings.append(f"所选数据集仍有 {open_issues} 条开放质量问题，分析报告会列出这些问题，请谨慎解读。")
    if ds.get("quality_score") is None:
        warnings.append("所选数据集尚未完成质量巡检，任务执行时会先自动巡检一次。")
    alternatives = [
        {"id": d.get("id"), "name": d.get("name"), "format": d.get("format"), "time_start": d.get("time_start"),
         "time_end": d.get("time_end"), "quality_score": d.get("quality_score")}
        for d in list_datasets() if d.get("id") != ds.get("id") and d.get("status") == "ready"
    ][:4]
    return {
        "question": question, "forecast_requested": forecast_requested,
        "supported": not forecast_requested,
        "dataset_id": ds.get("id"), "variable": r.get("variable"), "kind": r.get("kind"),
        "start": r.get("start") or ds.get("time_start"), "end": r.get("end") or ds.get("time_end"),
        "dataset": ds_summary, "variable_meta": var_meta, "quality_score": ds.get("quality_score"),
        "open_issues": open_issues, "reasons": reasons, "warnings": warnings, "alternatives": alternatives,
    }


@router.get("/tasks")
def tasks(limit: int = Query(50, ge=1, le=200), status: str | None = None) -> dict[str, Any]:
    sql = "SELECT * FROM tasks WHERE 1=1"
    args: list[Any] = []
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(limit)
    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()
    return {"items": [row_to_dict(r) for r in rows]}


@router.get("/tasks/{task_id}")
def task_detail(task_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        t = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if t is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        agents = conn.execute("SELECT * FROM agents WHERE task_id=? ORDER BY started_at, id", (task_id,)).fetchall()
        steps = conn.execute("SELECT * FROM steps WHERE task_id=? ORDER BY seq, id", (task_id,)).fetchall()
        artifacts = conn.execute("SELECT * FROM artifacts WHERE task_id=? ORDER BY created_at, id", (task_id,)).fetchall()
        events = conn.execute("SELECT * FROM events WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
        reports = conn.execute("SELECT * FROM reports WHERE task_id=? ORDER BY created_at", (task_id,)).fetchall()
    return {
        "task": row_to_dict(t),
        "agents": [row_to_dict(r) for r in agents],
        "steps": [row_to_dict(r) for r in steps],
        "artifacts": [row_to_dict(r) for r in artifacts],
        "events": [row_to_dict(r) for r in events],
        "reports": [row_to_dict(r) for r in reports],
    }


@router.get("/tasks/{task_id}/events")
def task_events(task_id: str, after: int = Query(0, ge=0)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM events WHERE task_id=? AND id>? ORDER BY id", (task_id, after)).fetchall()
    return {"items": [row_to_dict(r) for r in rows]}


@router.get("/tasks/{task_id}/stream")
async def task_stream(task_id: str) -> StreamingResponse:
    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="任务不存在")

    async def gen() -> AsyncIterator[str]:
        last_sig = None
        ticks = 0
        for _ in range(300):  # 最长约 10 分钟
            with get_conn() as conn:
                t = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
                if t is None:
                    yield "event: error\ndata: {\"detail\":\"任务不存在\"}\n\n"
                    return
                agents = conn.execute("SELECT role,status,summary,started_at,finished_at FROM agents WHERE task_id=? ORDER BY started_at, id", (task_id,)).fetchall()
                steps = conn.execute("SELECT COUNT(*) AS n FROM steps WHERE task_id=?", (task_id,)).fetchone()["n"]
                events = conn.execute("SELECT COUNT(*) AS n FROM events WHERE task_id=?", (task_id,)).fetchone()["n"]
                artifacts = conn.execute("SELECT COUNT(*) AS n FROM artifacts WHERE task_id=?", (task_id,)).fetchone()["n"]
            td = row_to_dict(t) or {}
            data = {"task": td, "agents": [dict(a) for a in agents], "counts": {"steps": steps, "events": events, "artifacts": artifacts}}
            sig = (td.get("status"), td.get("stage"), td.get("progress"), steps, events, artifacts, tuple((a["role"], a["status"]) for a in agents))
            if sig != last_sig:
                last_sig = sig
                yield f"event: update\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            if td.get("status") in ("completed", "failed", "cancelled"):
                yield f"event: end\ndata: {json.dumps({'status': td.get('status'), 'task_id': task_id}, ensure_ascii=False)}\n\n"
                return
            ticks += 1
            if ticks % 15 == 0:
                yield ": keepalive\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------- 报告 / 产物 ----------------
@router.get("/reports")
def reports(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM reports ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return {"items": [row_to_dict(r) for r in rows]}


def _report_row(report_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return row_to_dict(row) or {}


@router.get("/reports/{report_id}")
def report_detail(report_id: str) -> dict[str, Any]:
    r = _report_row(report_id)
    path = Path(r.get("path") or "")
    if not path.exists():
        raise HTTPException(status_code=404, detail="报告文件不存在")
    md = path.read_text(encoding="utf-8")
    return {"report": r, "markdown": md, "html": render_markdown(md)}


@router.get("/reports/{report_id}/download")
def report_download(report_id: str) -> PlainTextResponse:
    r = _report_row(report_id)
    path = Path(r.get("path") or "")
    if not path.exists():
        raise HTTPException(status_code=404, detail="报告文件不存在")
    return PlainTextResponse(path.read_text(encoding="utf-8"), media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{report_id}.md"'})


@router.get("/artifacts/{artifact_id}/file")
def artifact_file(artifact_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="产物不存在")
    art = row_to_dict(row) or {}
    path = Path(art.get("path") or "")
    if not path.exists():
        raise HTTPException(status_code=404, detail="产物文件不存在")
    suffix = path.suffix.lower()
    media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".json": "application/json",
             ".md": "text/markdown; charset=utf-8", ".html": "text/html; charset=utf-8", ".csv": "text/csv"}.get(suffix, "application/octet-stream")
    return FileResponse(path, media_type=media, filename=path.name if art.get("type") != "image" else None)


# ---------------- AI 助手（可选，兼容 OpenAI 协议） ----------------
@router.get("/ai/config")
def ai_config_get() -> dict[str, Any]:
    return {"ai": _ai_config()}


@router.post("/ai/config")
def ai_config_set(payload: dict = Body(...)) -> dict[str, Any]:
    """保存模型来源与连接配置。

    mode=local/none 只需保存模式，不要求填写 URL / 模型 / Key；
    mode=api 才校验云端连接信息（api_key 留空时保留已保存的 Key，只写不读回）。
    """
    explicit_mode = str(payload.get("mode") or "").strip().lower()
    base_url = str(payload.get("base_url") or "").strip().rstrip("/")
    model = str(payload.get("model") or "").strip()
    given_key = str(payload.get("api_key") or "").strip()
    strategy = str(payload.get("local_strategy") or "").strip().lower()
    if strategy and strategy not in {s["id"] for s in config.LOCAL_STRATEGIES}:
        raise HTTPException(status_code=400,
                            detail="local_strategy 必须是 fixed_spark_1_7b / hardware_adaptive")
    # 兼容旧客户端：未传 mode 但带了云端字段时按 API 处理
    if not explicit_mode and (base_url or model or given_key):
        explicit_mode = "api"
    mode = explicit_mode or config.assistant_mode()
    if mode not in config.ASSISTANT_MODES:
        raise HTTPException(status_code=400, detail="mode 必须是 local / api / none")
    if mode != "api":
        if strategy:
            config.save_local_strategy(strategy)
        config.save_assistant_mode(mode)
        return {"ok": True, "ai": _ai_config()}
    current = config.ai_values()
    key = given_key or current["api_key"]
    if not base_url or not model:
        raise HTTPException(status_code=400, detail="请填写 Base URL 和模型名称")
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise HTTPException(status_code=400, detail="Base URL 需以 http:// 或 https:// 开头")
    if not key:
        raise HTTPException(status_code=400, detail="请填写 API Key")
    if strategy:
        config.save_local_strategy(strategy)
    config.save_ai_config(base_url, key, model)
    config.save_assistant_mode("api")
    return {"ok": True, "ai": _ai_config()}


@router.delete("/ai/config")
def ai_config_clear() -> dict[str, Any]:
    config.clear_ai_config()
    config.clear_assistant_mode()
    return {"ok": True, "ai": _ai_config()}


@router.post("/ai/local/apply")
def ai_local_apply(payload: dict = Body(default={})) -> dict[str, Any]:
    """按本地基座策略请本机 LLM 插件加载对应模型（用户显式点击才调用）。"""
    strategy = str(payload.get("local_strategy")
                   or config.assistant_settings().get("local_strategy") or "").strip().lower()
    if strategy not in {s["id"] for s in config.LOCAL_STRATEGIES}:
        raise HTTPException(status_code=400,
                            detail="local_strategy 必须是 fixed_spark_1_7b / hardware_adaptive")
    if config.assistant_mode() != "local":
        raise HTTPException(status_code=400, detail="请先把助手模型来源切换为本地 LLM")
    config.save_local_strategy(strategy)
    try:
        applied = local_llm.apply_local_strategy(strategy)
    except local_llm.LLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"ok": True, "applied": applied, "ai": _ai_config()}


def _ai_protocol(base_url: str) -> str:
    """按 Base URL 自动识别协议：Anthropic Messages 或 OpenAI Chat Completions。"""
    low = (base_url or "").strip().lower().rstrip("/")
    if "anthropic" in low or low.endswith("/v1/messages"):
        return "anthropic"
    return "openai"


def _ai_error_text(e: Exception) -> str:
    """提取可读错误信息，同时避免把本机密钥带进错误文本。"""
    if isinstance(e, urllib.error.HTTPError):
        try:
            raw = e.read().decode("utf-8", "replace")
            try:
                data = json.loads(raw)
                msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else data.get("detail") or data.get("message")
                if msg:
                    return f"HTTP {e.code}: {str(msg)[:300]}"
            except Exception:
                pass
            return f"HTTP {e.code}: {raw[:300]}"
        except Exception:
            return f"HTTP {e.code}"
    return f"{type(e).__name__}: {str(e)[:300]}"


def _ai_call(values: dict[str, str], messages: list[dict[str, str]], *, max_tokens: int = 2048,
             timeout: int = 90, retry_empty: bool = True) -> tuple[str, str]:
    """调用模型并返回 (回复文本, 协议)。同时兼容 OpenAI 与 Anthropic Messages 协议。"""
    base = values["base_url"].strip().rstrip("/")
    key = values["api_key"]
    model = values["model"]
    protocol = _ai_protocol(base)
    if protocol == "anthropic":
        url = base
        if not url.endswith("/v1/messages"):
            url = (url[:-3] + "/messages") if url.endswith("/v1") else url + "/v1/messages"
        system_parts = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
        conv = [{"role": m["role"], "content": m["content"]} for m in messages if m.get("role") in ("user", "assistant")]
        limits = [max_tokens] + ([max(max_tokens, 4096)] if retry_empty else [])
        last_raw: dict[str, Any] = {}
        for limit in limits:
            payload: dict[str, Any] = {"model": model, "max_tokens": limit, "messages": conv, "stream": False}
            if system_parts:
                payload["system"] = "\n\n".join(system_parts)
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                         headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                                  "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                raw = json.loads(resp.read().decode("utf-8"))
            last_raw = raw
            blocks = raw.get("content") if isinstance(raw.get("content"), list) else []
            text = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text").strip()
            if text:
                return text, protocol
            if raw.get("stop_reason") != "max_tokens":
                break
        think = "".join(str(b.get("thinking") or "") for b in (last_raw.get("content") or []) if isinstance(b, dict) and b.get("type") == "thinking").strip()
        if think:
            return ("（模型只返回了思考过程，未返回正式回答）", protocol)
        return ("（模型未返回内容）", protocol)
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    body = json.dumps({"model": model, "messages": messages, "temperature": 0.2,
                       "max_tokens": max_tokens, "stream": False}).encode("utf-8")
    req = urllib.request.Request(url, data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        raw = json.loads(resp.read().decode("utf-8"))
    reply = (((raw.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    return (reply or "（模型未返回内容）"), protocol


@router.post("/ai/test")
def ai_test() -> dict[str, Any]:
    """按当前模型来源（本地 LLM / API LLM）发一个最小请求验证连通性。"""
    mode = config.assistant_mode()
    if mode == "none":
        raise HTTPException(status_code=400, detail="当前设置为不调用 LLM；请先切换为本地 LLM 或 API LLM")
    if mode == "local":
        started = time.perf_counter()
        try:
            res = local_llm.chat("assistant.test", [{"role": "user", "content": "请只回复 OK"}],
                                 sensitive=True, allow_cloud=False, max_tokens=64, timeout=30)
        except local_llm.LLMUnavailable as e:
            raise HTTPException(status_code=503, detail=f"本地模型不可用：{e}") from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"本地模型连接测试失败：{e}") from e
        return {"ok": True, "backend": "local", "mode": "local", "model": res.get("model") or "",
                "protocol": "openai-local", "reply": res.get("text") or "",
                "latency_ms": int((time.perf_counter() - started) * 1000)}
    cfg = config.ai_values()
    if not (cfg["base_url"] and cfg["api_key"] and cfg["model"]):
        raise HTTPException(status_code=400, detail="模型尚未配置完整")
    started = time.perf_counter()
    try:
        reply, protocol = _ai_call(cfg, [{"role": "user", "content": "请只回复 OK"}],
                                   max_tokens=128, timeout=30, retry_empty=False)
        return {"ok": True, "backend": "cloud", "mode": "api", "model": cfg["model"],
                "protocol": protocol, "reply": reply,
                "latency_ms": int((time.perf_counter() - started) * 1000)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"连接测试失败：{_ai_error_text(e)}") from e


_AI_SYSTEM = """你是「气象数智协作系统」的智能助手。系统当前具备：数据目录检索、公开/私有标签体系、质量治理、可复现的天气过程描述性分析（降水阈值/事件、气温统计、图表、报告、自动审校）、未来预测（模型训练与大模型预测两种方式，输出完整历史+预测序列、预测报告与审校）、本地 LLM 私有能力（私有数据预测权重、私有数据问答、私有报告摘要、历史任务相似检索、无云端/无网络时继续工作）、知识库（公开/私有知识文档，支持上传、编辑、删除与可见性管理）、隐私守卫智能体（对其他智能体索取隐私数据的请求进行拒绝或遮盖后下发），以及预测模型与本地 LLM 共享 GPU 时的调度仲裁。
规则：
1) 你只能基于用户数据与系统上下文回答，不要编造数据；涉及数值时说明来自哪个数据集/日期范围。
2) 系统支持未来预测；用户问未来天气时，不要编造预测数值，应说明需要先确认预测方案，并建议在智能助手里提交预测问题或到「未来预测」页面生成方案、运行后再解读结果。
3) 不执行任何命令；如需分析，建议用户到「分析」页提交问题，或明确给出可在该页填写的问题/参数。
4) 内容路由：公开内容可先用云端模型、不可用时本地兜底；含私有内容只能用本地模型，不得建议把私有数据上传云端；模型都不可用时说明可改用抽取式/确定性回退。
5) 知识库：公开文档可进入云端上下文，私有文档只在本地模型/抽取式检索中使用；引用知识库时标注文档标题与可见性。
6) 回答简洁中文，先结论后依据，最多 6 条。"""
_AI_SYSTEM_CTX = """以下为系统当前只读上下文（JSON）："""


def _ai_context(include_private: bool = False) -> str:
    try:
        ov = overview()
        all_ds = list_datasets()
        ds_list = all_ds
        if not include_private:
            ds_list = [d for d in ds_list if str(d.get("sensitivity") or "public").lower() == "public"]
        try:
            docs = kb.list_docs(limit=100)
            kb_stats = kb.stats()
        except Exception:  # noqa: BLE001
            docs, kb_stats = [], {"total": 0, "public": 0, "private": 0, "chunks": 0}
        if not include_private:
            docs = [d for d in docs if str(d.get("visibility") or "private") == "public"]
        ctx = {"overview": {k: ov.get(k) for k in ("datasets", "rows", "size_bytes", "avg_quality", "issue_counts", "task_counts")},
               "datasets": [{k: d.get(k) for k in ("id", "name", "format", "time_start", "time_end", "quality_score", "rows", "sensitivity")} for d in ds_list[:20]],
               "private_datasets_count": sum(1 for d in all_ds if str(d.get("sensitivity") or "public").lower() != "public"),
               "kb": kb_stats,
               "kb_docs": [{k: d.get(k) for k in ("title", "visibility", "tags", "updated_at")} for d in docs[:20]],
               "agents": agents_roster()}
    except Exception:
        ctx = {}
    return json.dumps(ctx, ensure_ascii=False)[:6000]


def _kb_hit_context(hits: list[dict[str, Any]], limit: int = 5) -> str:
    parts = []
    for i, h in enumerate(hits[:limit], 1):
        parts.append(f"[{i}] 《{h.get('doc_title')}》（{h.get('visibility')}）：{str(h.get('snippet') or '')[:700]}")
    return "\n".join(parts)


@router.post("/ai/chat")
def ai_chat(payload: dict = Body(...)) -> dict[str, Any]:
    message = str(payload.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="message 不能为空")
    history = payload.get("history") if isinstance(payload.get("history"), list) else []
    assistant_mode = config.assistant_mode()
    if assistant_mode == "none":
        raise HTTPException(status_code=400,
                            detail="当前设置为不调用 LLM；数据查询、分析规划与预测等基础功能仍可用。")
    raw_mode = str(payload.get("mode") or "").strip().lower()
    if not raw_mode:
        raw_mode = {"local": "local", "api": "auto", "none": "none"}.get(assistant_mode, "auto")
    if raw_mode == "api":
        raw_mode = "auto"
    if raw_mode not in ("auto", "local", "cloud", "none"):
        raw_mode = "auto"
    if raw_mode == "none":
        raise HTTPException(status_code=400,
                            detail="当前设置为不调用 LLM；数据查询、分析规划与预测等基础功能仍可用。")
    mode = raw_mode
    cfg = _ai_config()
    local_st = local_llm.cached_status()
    local_available = bool(local_st.get("available"))
    try:
        kb_ret = kb.retrieve(message, top_k=4)
        hits = list(kb_ret.get("hits") or [])
    except Exception:  # noqa: BLE001
        hits = []
    pub_hits = [h for h in hits if str(h.get("visibility") or "private") == "public"]
    priv_hits = [h for h in hits if str(h.get("visibility") or "private") != "public"]
    has_history = any(isinstance(h, dict) and h.get("role") in ("user", "assistant")
                      and str(h.get("content") or "").strip() for h in history)
    # 私有片段，或带着含先前上下文的对话历史，都视为私有内容：不进入云端
    private_needed = bool(priv_hits) or has_history
    kb_sources = [{"doc_id": h.get("doc_id"), "title": h.get("doc_title"), "visibility": h.get("visibility")}
                  for h in hits]

    def build_msgs(include_private: bool, kb_hits: list[dict[str, Any]]) -> list[dict[str, str]]:
        msgs: list[dict[str, str]] = [{"role": "system", "content": _AI_SYSTEM + _AI_SYSTEM_CTX + _ai_context(include_private=include_private)}]
        if kb_hits:
            msgs[0]["content"] += "\n知识库检索片段（回答时标注来源标题与可见性）：\n" + _kb_hit_context(kb_hits)
        try:
            sim = kb.similar_tasks(message, top_k=3, allow_llm=False)
            if sim.get("hits"):
                msgs[0]["content"] += "\n历史相似任务（检索）：" + json.dumps(sim["hits"], ensure_ascii=False)[:1200]
        except Exception:  # noqa: BLE001
            pass
        for h in history[-8:]:
            if isinstance(h, dict) and h.get("role") in ("user", "assistant"):
                msgs.append({"role": h["role"], "content": str(h.get("content") or "")[:4000]})
        msgs.append({"role": "user", "content": message[:4000]})
        return msgs

    def call_local() -> dict[str, Any]:
        msgs = build_msgs(True, hits)
        try:
            res = local_llm.chat("assistant.chat", msgs, sensitive=True, allow_cloud=False,
                                 max_tokens=2048, timeout=120, task="assistant.chat")
        except local_llm.LLMUnavailable as e:
            hint = ("本地模型不可用：%s。请在「本地与隐私」查看本机 LLM 状态，"
                    "或在智能助手设置中切换 API LLM / 不调用 LLM。" % e)
            raise HTTPException(status_code=503, detail=hint) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"本地模型调用失败：{e}") from e
        return {"reply": res.get("text") or "（本地模型未返回内容）", "model": res.get("model") or "",
                "backend": "local", "protocol": res.get("protocol") or "openai", "mode": "local",
                "sensitive": True, "kb_sources": kb_sources, "offline": not local_llm.network_available()}

    def call_cloud() -> dict[str, Any]:
        values = config.ai_values()
        if not (cfg.get("configured") and values.get("base_url") and values.get("api_key") and values.get("model")):
            raise HTTPException(status_code=503, detail=str(cfg.get("hint") or "云端模型尚未配置"))
        msgs = build_msgs(False, pub_hits)
        try:
            reply, protocol = _ai_call(values, msgs, max_tokens=2048, timeout=90)
        except Exception as e:  # noqa: BLE001
            raise local_llm.LLMUnavailable(f"云端模型调用失败：{_ai_error_text(e)}", kind="unreachable") from e
        return {"reply": reply or "（模型未返回内容）", "model": values["model"], "protocol": protocol,
                "backend": "cloud", "mode": "cloud", "sensitive": False, "kb_sources": kb_sources,
                "offline": False}

    if mode == "local":
        return call_local()
    if mode == "cloud":
        try:
            return call_cloud()
        except local_llm.LLMUnavailable as e:
            raise HTTPException(status_code=502, detail=f"AI 接口调用失败：{e}") from e

    # auto：私有内容仅本地；公开内容云端优先、本地兜底；本地不可用时公开内容才允许走云端
    if private_needed:
        if local_available:
            return call_local()
        raise HTTPException(status_code=503,
                            detail="当前问题涉及私有知识库或对话历史，只能由本地模型处理；本地模型未加载且不会自动启动。请先在本机加载模型，或移除私有内容后使用公开模式。")
    if cfg.get("configured"):
        # 断网/云端不可达时快速回退本地，不必等云端请求超时
        cloud_online = False
        try:
            parsed = urllib.parse.urlparse(str(cfg.get("base_url") or ""))
            host = parsed.hostname
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if host:
                cloud_online = local_llm.network_available(host, port, timeout=1.0)
        except Exception:  # noqa: BLE001
            cloud_online = False
        if not cloud_online and local_available:
            out = call_local()
            out["fallback"] = "local_offline"
            out["cloud_error"] = "云端网络不可达"
            return out
        if not cloud_online:
            raise HTTPException(status_code=503,
                                detail="网络不可用，且本地模型未加载；请恢复网络或启动本机本地模型。")
        try:
            return call_cloud()
        except local_llm.LLMUnavailable as e:
            if local_available:
                out = call_local()
                out["fallback"] = "local_fallback"
                out["cloud_error"] = str(e)[:300]
                return out
            raise HTTPException(status_code=502, detail=f"云端模型调用失败且本地模型不可用：{e}") from e
    if local_available:
        out = call_local()
        out["fallback"] = "local"
        return out
    raise HTTPException(status_code=503, detail="本地模型未加载且未配置云端模型；请启动本地模型或配置云端模型。")


# ---------------- v0.5 预测规划 / 本地训练 / 推理 ----------------
@router.post("/predictions/plan")
def prediction_plan(payload: dict = Body(...)) -> dict[str, Any]:
    question = str(payload.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question 不能为空")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    try:
        return prediction_service.plan_prediction(question, params)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"预测规划失败：{e}") from e


@router.post("/predictions/run", status_code=202)
def prediction_run(payload: dict = Body(...)):
    question = str(payload.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question 不能为空")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    try:
        queued = prediction_service.enqueue_prediction(question, params)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"预测任务提交失败：{e}") from e
    return JSONResponse(status_code=202, content={**queued, "status": "queued"})


@router.get("/predictions")
def predictions_list(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    return {"items": prediction_service.list_predictions(limit)}


@router.get("/predictions/models")
def prediction_models(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    return {"items": prediction_service.list_models(limit)}


@router.get("/predictions/catalog")
def prediction_catalog() -> dict[str, Any]:
    return {"items": catalog_store.list_entries()}


@router.get("/predictions/cloud")
def prediction_cloud() -> dict[str, Any]:
    """云端训练/推理预留接口描述：v0.5 只返回能力声明，不执行云端任务。"""
    return prediction_remote.cloud_interface()


@router.get("/predictions/{pred_id}")
def prediction_detail(pred_id: str) -> dict[str, Any]:
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    result = row.get("result") or {}
    has_report = bool(row.get("report_path"))
    has_chart = prediction_service.prediction_chart_path(pred_id).exists()
    has_csv = prediction_service.prediction_csv_path(pred_id).exists()
    row["report_url"] = result.get("report_url") if has_report else None
    row["chart_url"] = result.get("chart_url") if has_chart else None
    row["csv_url"] = result.get("csv_url") if has_csv else None
    return row


@router.get("/predictions/{pred_id}/steps")
def prediction_steps(pred_id: str) -> dict[str, Any]:
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    return {"id": pred_id, "status": row["status"], "stage": row.get("stage"),
            "progress": row.get("progress"), "steps": row.get("steps") or [],
            "error": row.get("error"), "created_at": row.get("created_at"),
            "finished_at": row.get("finished_at")}


@router.get("/predictions/{pred_id}/report")
def prediction_report(pred_id: str) -> dict[str, Any]:
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    path = Path(str(row.get("report_path") or ""))
    body = path.read_text(encoding="utf-8", errors="replace") if row.get("report_path") and path.exists() else ""
    return {"id": pred_id, "title": row.get("title"), "report_body": body, "report_url": f"/api/predictions/{pred_id}/report/download"}


@router.get("/predictions/{pred_id}/report/download")
def prediction_report_download(pred_id: str):
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    path = Path(str(row.get("report_path") or ""))
    if not row.get("report_path") or not path.exists():
        raise HTTPException(status_code=404, detail="预测报告尚未生成")
    return PlainTextResponse(path.read_text(encoding="utf-8", errors="replace"),
                             media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{pred_id}-forecast.md"'})


@router.get("/predictions/{pred_id}/chart")
def prediction_chart(pred_id: str):
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    path = prediction_service.prediction_chart_path(pred_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail="预测图表尚未生成")
    return FileResponse(str(path), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/predictions/{pred_id}/chart-data")
def prediction_chart_data(pred_id: str) -> dict[str, Any]:
    """动态交互折线图数据：真实历史观测点 + 预测序列 + 目标/单位信息。

    旧预测没有随结果保存历史点时，由服务按原始问题回读本地数据补齐；
    报告 Markdown 仍然使用静态图片，不受此接口影响。
    """
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    result = row.get("result") or {}
    full = result.get("forecast_full") or result.get("forecast") or {}
    chart_data = prediction_service.prediction_chart_data(row)
    return {
        "id": pred_id,
        "chart_data": chart_data,
        "target": result.get("target") or {},
        "columns": full.get("columns") or [],
        "window": result.get("window") or {},
        "headline": result.get("headline") or "",
    }


@router.get("/predictions/{pred_id}/csv")
def prediction_csv(pred_id: str):
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    path = prediction_service.prediction_csv_path(pred_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail="预测结果尚未生成")
    return PlainTextResponse(path.read_text(encoding="utf-8"),
                             media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{pred_id}-forecast.csv"'})


@router.get("/predictions/{pred_id}/json")
def prediction_json(pred_id: str):
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    path = prediction_service.prediction_json_path(pred_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail="预测结果尚未生成")
    return FileResponse(str(path), media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{pred_id}-forecast.json"'})


# ---------------- v0.6 标签 ----------------
@router.get("/tags")
def tags_list(kind: str | None = None, q: str | None = None) -> dict[str, Any]:
    return {"items": tags.list_tags(kind=kind, q=q), "catalog": tags.catalog_tags()}


@router.get("/tags/catalog")
def tags_catalog() -> dict[str, Any]:
    return {"items": tags.catalog_tags()}


@router.post("/tags")
def tags_create(payload: dict = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name 不能为空")
    desc = str(payload.get("description") or "")
    vis = str(payload.get("visibility") or "private").strip().lower()
    try:
        if vis == "public":
            out = tags.create_public_custom_tag(name, description=desc, group=str(payload.get("group") or "用户公开"))
        else:
            tid = tags.get_or_create_tag(name, "private", source="user", owner="user", description=desc)
            out = {"id": tid, "name": name, "kind": "private", "visibility": "private", "source": "user",
                   "description": desc}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"tag": out}


@router.post("/tags/sync")
def tags_sync() -> dict[str, Any]:
    return {"added": tags.sync_public_tags_to_db(), "items": tags.catalog_tags()}


@router.post("/tags/download")
def tags_download(payload: dict | None = Body(None)) -> dict[str, Any]:
    url = str((payload or {}).get("url") or "").strip() or None
    return tags.download_public_tags(url)


@router.get("/datasets/{dataset_id}/tags")
def dataset_tags_list(dataset_id: str) -> dict[str, Any]:
    return {"dataset_id": dataset_id, "items": tags.dataset_tags(dataset_id)}


@router.post("/datasets/{dataset_id}/tags")
def dataset_tags_attach(dataset_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    raw = payload.get("tags") if payload.get("tags") is not None else payload.get("tag")
    if isinstance(raw, str):
        raw_tags = [t.strip() for t in raw.replace("，", ",").split(",") if t.strip()]
    elif isinstance(raw, list):
        raw_tags = [str(t) for t in raw]
    else:
        raw_tags = []
    if not raw_tags:
        raise HTTPException(status_code=400, detail="请提供 tags（标签名列表或逗号分隔字符串）")
    vis = str(payload.get("visibility") or "").strip().lower() or None
    if vis not in (None, "public", "private"):
        vis = None
    try:
        links = tags.attach_tags(dataset_id, raw_tags, visibility=vis, created_by="user")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"dataset_id": dataset_id, "added": links, "items": tags.dataset_tags(dataset_id)}


@router.patch("/datasets/{dataset_id}/tags/{tag_id}")
def dataset_tag_visibility(dataset_id: str, tag_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    vis = str(payload.get("visibility") or "").strip().lower()
    if vis not in ("public", "private"):
        raise HTTPException(status_code=400, detail="visibility 需为 public 或 private")
    out = tags.set_link_visibility(dataset_id, tag_id, vis)
    if not out:
        raise HTTPException(status_code=404, detail="数据集与标签的关联不存在")
    return {"link": out}


@router.delete("/datasets/{dataset_id}/tags/{tag_id}")
def dataset_tag_remove(dataset_id: str, tag_id: str) -> dict[str, Any]:
    if not tags.remove_tag_link(dataset_id, tag_id):
        raise HTTPException(status_code=404, detail="数据集与标签的关联不存在")
    return {"ok": True, "dataset_id": dataset_id, "tag_id": tag_id}


@router.post("/datasets/{dataset_id}/sensitivity")
def dataset_sensitivity_set(dataset_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    sens = str(payload.get("sensitivity") or "").strip().lower()
    if sens not in ("public", "private", "internal", "confidential", "sensitive"):
        raise HTTPException(status_code=400, detail="sensitivity 需为 public/private（或 internal/confidential/sensitive）")
    with get_conn() as conn:
        cur = conn.execute("UPDATE datasets SET sensitivity=?, updated_at=? WHERE id=?",
                           (sens, utcnow(), dataset_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="数据集不存在")
    try:
        tags.sync_dataset_visibility_tag(dataset_id, sens)
    except Exception:  # noqa: BLE001
        pass
    privacy.audit("user", "sensitivity", "dataset", dataset_id, "allow", f"用户将数据集标签设为 {sens}", "user_setting")
    return {"dataset_id": dataset_id, "sensitivity": sens}


@router.patch("/datasets/{dataset_id}/meta")
def dataset_meta_update(dataset_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    """数据集信息编辑：标签（公开/私有）、备注、URL、URL可见性。"""
    if not get_dataset(dataset_id):
        raise HTTPException(status_code=404, detail="数据集不存在")
    sets: list[str] = []
    args: list[Any] = []
    changed: dict[str, Any] = {}
    if "tag" in payload or "sensitivity" in payload:
        raw = payload.get("tag") if "tag" in payload else payload.get("sensitivity")
        vis = str(raw or "").strip().lower()
        if vis not in ("public", "private"):
            raise HTTPException(status_code=400, detail="标签需为 public（公开）或 private（私有）")
        sets.append("sensitivity=?")
        args.append(vis)
        changed["tag"] = vis
    if "note" in payload or "description" in payload:
        raw = payload.get("note") if "note" in payload else payload.get("description")
        note = str(raw or "").strip()
        if len(note) > 2000:
            raise HTTPException(status_code=400, detail="备注不能超过 2000 个字符")
        sets.append("description=?")
        args.append(note)
        changed["note"] = note
    if "url" in payload or "source_url" in payload:
        raw = payload.get("url") if "url" in payload else payload.get("source_url")
        url = str(raw or "").strip()
        if url and not (url.startswith("http://") or url.startswith("https://")):
            raise HTTPException(status_code=400, detail="URL 需以 http:// 或 https:// 开头，留空表示不填写")
        if len(url) > 1000:
            raise HTTPException(status_code=400, detail="URL 不能超过 1000 个字符")
        sets.append("source_url=?")
        args.append(url)
        changed["url"] = url
    if "url_visibility" in payload:
        uv = str(payload.get("url_visibility") or "").strip().lower()
        if uv not in ("public", "private"):
            raise HTTPException(status_code=400, detail="URL可见性需为 public 或 private")
        sets.append("url_visibility=?")
        args.append(uv)
        changed["url_visibility"] = uv
    if not sets:
        raise HTTPException(status_code=400, detail="没有可更新的字段")
    sets.append("updated_at=?")
    args.append(utcnow())
    args.append(dataset_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE datasets SET {', '.join(sets)} WHERE id=?", args)
    if "tag" in changed:
        try:
            tags.sync_dataset_visibility_tag(dataset_id, changed["tag"])
        except Exception:  # noqa: BLE001
            pass
    privacy.audit("user", "dataset_meta", "dataset", dataset_id, "allow",
                  "用户更新数据集信息：" + "、".join(str(k) for k in changed.keys()), "user_setting")
    return {"dataset": get_dataset(dataset_id)}


# ---------------- v0.6 隐私守卫 ----------------
@router.get("/privacy/status")
def privacy_status() -> dict[str, Any]:
    return {"privacy": privacy.status(), "local_llm": local_llm.cached_status()}


@router.get("/privacy/audits")
def privacy_audits(limit: int = Query(100, ge=1, le=500), requester: str | None = None,
                   decision: str | None = None) -> dict[str, Any]:
    return {"items": privacy.list_audits(limit=limit, requester=requester, decision=decision)}


@router.get("/privacy/grants")
def privacy_grants(agent: str | None = None) -> dict[str, Any]:
    return {"items": privacy.list_grants(agent=agent)}


@router.post("/privacy/grants")
def privacy_grant_create(payload: dict = Body(...)) -> dict[str, Any]:
    agent = str(payload.get("agent") or "").strip()
    rtype = str(payload.get("resource_type") or "dataset").strip().lower()
    rid = str(payload.get("resource_id") or "").strip()
    if not agent or not rid:
        raise HTTPException(status_code=400, detail="agent 与 resource_id 不能为空")
    mode = str(payload.get("mode") or "mask").strip().lower()
    expires = payload.get("expires_at")
    try:
        g = privacy.grant(agent, rtype, rid, mode=mode, expires_at=str(expires) if expires else None)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"grant": g}


@router.post("/privacy/revoke")
def privacy_revoke(payload: dict = Body(...)) -> dict[str, Any]:
    agent = str(payload.get("agent") or "").strip()
    rtype = str(payload.get("resource_type") or "dataset").strip().lower()
    rid = str(payload.get("resource_id") or "").strip()
    if not agent or not rid:
        raise HTTPException(status_code=400, detail="agent 与 resource_id 不能为空")
    return {"revoked": privacy.revoke(agent, rtype, rid)}


# ---------------- v0.7 知识库（公开/私有知识文档） / 报告摘要 / 相似任务 ----------------
_KB_TEXT_EXTS = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".log",
                 ".yaml", ".yml", ".xml", ".html", ".htm"}
_KB_HTML_EXTS = {".html", ".htm"}
_KB_UPLOAD_MAX = 8 * 1024 * 1024


def _report_source_dataset_id(row: dict[str, Any]) -> str | None:
    meta: dict[str, Any] = {}
    try:
        if isinstance(row.get("meta"), dict):
            meta = row["meta"]
        elif row.get("meta_json"):
            meta = json.loads(row["meta_json"]) or {}
    except Exception:  # noqa: BLE001
        meta = {}
    ds = meta.get("dataset_id")
    if not ds and isinstance(meta.get("dataset"), dict):
        ds = meta["dataset"].get("id")
    if not ds:
        res = row.get("result") if isinstance(row.get("result"), dict) else {}
        if isinstance(res.get("dataset"), dict):
            ds = res["dataset"].get("id")
    return str(ds) if ds else None


@router.get("/kb/stats")
def kb_stats() -> dict[str, Any]:
    return kb.stats()


@router.get("/kb/audit")
def kb_audit(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    return {"items": kb.list_audit(limit=limit)}


@router.get("/kb/docs")
def kb_docs(limit: int = Query(100, ge=1, le=500), visibility: str | None = Query(None)) -> dict[str, Any]:
    vis = visibility if visibility in ("public", "private") else None
    return {"items": kb.list_docs(limit=limit, visibility=vis)}


@router.post("/kb/docs")
def kb_doc_add(payload: dict = Body(...)) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    content = str(payload.get("content") or "")
    if not content.strip():
        raise HTTPException(status_code=400, detail="content 不能为空")
    vis = str(payload.get("visibility") or "private").strip().lower()
    if vis not in ("public", "private"):
        raise HTTPException(status_code=400, detail="visibility 需为 public 或 private")
    try:
        doc = kb.add_doc(title or "未命名文档", content, dataset_id=(payload.get("dataset_id") or None),
                         visibility=vis, tags=payload.get("tags") if isinstance(payload.get("tags"), list) else [],
                         owner="user", source=str(payload.get("source") or "manual"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"doc": doc}


@router.post("/kb/docs/upload")
async def kb_doc_upload(file: UploadFile = File(...), title: str = Form(""), visibility: str = Form("private"),
                        tags: str = Form("")) -> dict[str, Any]:
    """上传文本类文件入库；默认私有，公开需显式选择；支持 UTF-8 / GB18030。"""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(raw) > _KB_UPLOAD_MAX:
        raise HTTPException(status_code=413, detail="文件超过 8MB 上限；请拆分或直接粘贴正文")
    fname = file.filename or "document.txt"
    ext = Path(fname).suffix.lower()
    if ext and ext not in _KB_TEXT_EXTS:
        raise HTTPException(status_code=400,
                            detail="仅支持文本类文件（" + " / ".join(sorted(_KB_TEXT_EXTS)) + "）")
    text = ""
    for enc in ("utf-8-sig", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except Exception:  # noqa: BLE001
            continue
    else:
        text = raw.decode("utf-8", errors="replace")
    if ext in _KB_HTML_EXTS:
        text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = text.replace("\x00", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="文件内容为空或无法读取为文本")
    vis = (visibility or "private").strip().lower()
    if vis not in ("public", "private"):
        raise HTTPException(status_code=400, detail="visibility 需为 public 或 private")
    doc_title = (title or "").strip() or Path(fname).stem or "未命名文档"
    tag_list = [t.strip() for t in str(tags or "").replace("，", ",").split(",") if t.strip()]
    try:
        doc = kb.add_doc(doc_title[:200], text, visibility=vis, tags=tag_list, owner="user", source="upload")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"doc": doc}


@router.post("/kb/docs/from-report")
def kb_doc_from_report(payload: dict = Body(...)) -> dict[str, Any]:
    report_id = str(payload.get("report_id") or "").strip()
    if report_id:
        r = _report_row(report_id)
        path = Path(r.get("path") or "")
        if not path.exists():
            raise HTTPException(status_code=404, detail="报告文件不存在")
        md = path.read_text(encoding="utf-8")
        title = r.get("title") or f"报告 {report_id}"
        src_ds = _report_source_dataset_id(r)
    else:
        pred_id = str(payload.get("prediction_id") or "").strip()
        if not pred_id:
            raise HTTPException(status_code=400, detail="需要 report_id 或 prediction_id")
        row = prediction_service.get_prediction(pred_id)
        if not row:
            raise HTTPException(status_code=404, detail="预测任务不存在")
        path = Path(str(row.get("report_path") or ""))
        if not row.get("report_path") or not path.exists():
            raise HTTPException(status_code=404, detail="预测报告尚未生成")
        md = path.read_text(encoding="utf-8", errors="replace")
        title = row.get("title") or f"预测报告 {pred_id}"
        src_ds = _report_source_dataset_id(row)
    vis = payload.get("visibility")
    if vis not in ("public", "private"):
        vis = kb.visibility_for_dataset(src_ds)
    doc = kb.add_doc(str(payload.get("title") or title), md, dataset_id=src_ds, visibility=vis,
                     tags=payload.get("tags") if isinstance(payload.get("tags"), list) else [],
                     owner="user", source="report")
    return {"doc": doc}


@router.get("/kb/docs/{doc_id}")
def kb_doc_detail(doc_id: str) -> dict[str, Any]:
    d = kb.get_doc(doc_id)
    if not d:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"doc": d}


@router.delete("/kb/docs/{doc_id}")
def kb_doc_delete(doc_id: str) -> dict[str, Any]:
    if not kb.delete_doc(doc_id):
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"ok": True, "id": doc_id}


@router.patch("/kb/docs/{doc_id}")
def kb_doc_update(doc_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    if "visibility" in payload:
        v = str(payload.get("visibility") or "").strip().lower()
        if v not in ("public", "private"):
            raise HTTPException(status_code=400, detail="visibility 需为 public 或 private")
    body: dict[str, Any] = {}
    for k in ("title", "content", "visibility", "tags"):
        if k in payload and payload.get(k) is not None:
            body[k] = payload[k]
    if "tags" in body and not isinstance(body["tags"], list):
        raise HTTPException(status_code=400, detail="tags 需为字符串数组")
    if not body:
        raise HTTPException(status_code=400, detail="没有可更新的字段")
    try:
        doc = kb.update_doc(doc_id, **body)
    except KeyError as e:
        raise HTTPException(status_code=404, detail="文档不存在") from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"doc": doc}


@router.post("/kb/ask")
def kb_ask(payload: dict = Body(...)) -> dict[str, Any]:
    q = str(payload.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="question 不能为空")
    history = payload.get("history") if isinstance(payload.get("history"), list) else None
    doc_ids = payload.get("doc_ids") if isinstance(payload.get("doc_ids"), list) else None
    try:
        out = kb.ask(q, top_k=int(payload.get("top_k") or 5), doc_ids=doc_ids, history=history,
                     allow_llm=bool(payload.get("use_llm", True)))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"知识库问答失败：{e}") from e
    return out


@router.post("/kb/summarize")
def kb_summarize(payload: dict = Body(...)) -> dict[str, Any]:
    text = str(payload.get("text") or "")
    doc_id = str(payload.get("doc_id") or "").strip()
    sensitive = payload.get("sensitive") if isinstance(payload.get("sensitive"), bool) else True
    if not text and doc_id:
        d = kb.get_doc(doc_id)
        if not d:
            raise HTTPException(status_code=404, detail="文档不存在")
        text = d.get("content") or ""
        sensitive = str(d.get("visibility") or "private") != "public"
    if not text.strip():
        raise HTTPException(status_code=400, detail="需要 text 或 doc_id")
    return kb.summarize_text(text, kind=str(payload.get("kind") or "report"),
                             allow_llm=bool(payload.get("use_llm", True)), sensitive=bool(sensitive))


@router.post("/tasks/similar")
def tasks_similar(payload: dict = Body(...)) -> dict[str, Any]:
    q = str(payload.get("query") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="query 不能为空")
    return kb.similar_tasks(q, top_k=int(payload.get("top_k") or 5),
                            allow_llm=bool(payload.get("use_llm", True)),
                            exclude_id=(payload.get("exclude_id") or None))


def _summarize_report_row(row: dict[str, Any], *, use_llm: bool = True, kind: str = "report",
                         sensitive: bool | None = None) -> dict[str, Any]:
    path = Path(str(row.get("path") or row.get("report_path") or ""))
    if not path.exists():
        raise HTTPException(status_code=404, detail="报告文件不存在")
    md = path.read_text(encoding="utf-8", errors="replace")
    if sensitive is None:
        sensitive = kb.visibility_for_dataset(_report_source_dataset_id(row)) != "public"
    out = kb.summarize_text(md, kind=kind, allow_llm=use_llm, sensitive=bool(sensitive))
    return out


@router.post("/reports/{report_id}/summarize")
def report_summarize(report_id: str, payload: dict | None = Body(None)) -> dict[str, Any]:
    r = _report_row(report_id)
    use_llm = bool((payload or {}).get("use_llm", True))
    out = _summarize_report_row(r, use_llm=use_llm, kind="analysis_report")
    with get_conn() as conn:
        row = conn.execute("SELECT meta_json FROM reports WHERE id=?", (report_id,)).fetchone()
        meta = json.loads(row["meta_json"]) if row and row["meta_json"] else {}
        meta.update({"summary": out["summary"], "summary_backend": out["backend"], "summary_model": out.get("model") or "",
                     "summary_fallback": out.get("fallback") or "", "summary_at": utcnow()})
        conn.execute("UPDATE reports SET meta_json=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), report_id))
    return {"report_id": report_id, **out}


@router.post("/predictions/{pred_id}/summarize")
def prediction_summarize(pred_id: str, payload: dict | None = Body(None)) -> dict[str, Any]:
    row = prediction_service.get_prediction(pred_id)
    if not row:
        raise HTTPException(status_code=404, detail="预测任务不存在")
    use_llm = bool((payload or {}).get("use_llm", True))
    out = _summarize_report_row(row, use_llm=use_llm, kind="prediction_report")
    result = row.get("result") or {}
    if isinstance(result, dict):
        result["report_summary"] = out["summary"]
        result["report_summary_backend"] = out["backend"]
        try:
            with get_conn() as conn:
                conn.execute("UPDATE predictions SET result_json=? WHERE id=?",
                             (json.dumps(to_storage_refs(result), ensure_ascii=False), pred_id))
        except Exception:  # noqa: BLE001
            pass
    return {"prediction_id": pred_id, **out}


# ---------------- v0.6 本地 LLM / GPU 仲裁 ----------------
@router.get("/local-llm/status")
def local_llm_status() -> dict[str, Any]:
    return {"local_llm": local_llm.status_summary(), "gpu": gpu_arbiter.ARBITER.snapshot(),
            "scheduler": gpu_arbiter.scheduler_status()}


@router.post("/local-llm/load")
def local_llm_load(payload: dict | None = Body(None)) -> dict[str, Any]:
    raise HTTPException(
        status_code=403,
        detail="本系统不主动启动/加载本机 LLM 插件（避免与预测模型抢 GPU）；请在本地 LLM 插件中自行加载，"
               "本系统会自动只读探测并在模型可用时使用。")


@router.post("/local-llm/unload")
def local_llm_unload() -> dict[str, Any]:
    raise HTTPException(
        status_code=403,
        detail="本系统不主动卸载/启停本机 LLM 插件；如需释放显存请在本地 LLM 插件中操作。")


@router.get("/local-llm/calls")
def local_llm_calls(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = [row_to_dict(r) for r in conn.execute(
            "SELECT * FROM llm_calls ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
    return {"items": rows}


@router.get("/gpu/status")
def gpu_status() -> dict[str, Any]:
    return gpu_arbiter.ARBITER.snapshot()


@router.post("/gpu/plan")
def gpu_plan(payload: dict = Body(...)) -> dict[str, Any]:
    tasks = payload.get("tasks") if isinstance(payload.get("tasks"), list) else []
    if not tasks:
        raise HTTPException(status_code=400, detail="tasks 不能为空")
    state = payload.get("state") if isinstance(payload.get("state"), dict) else None
    return gpu_arbiter.plan(tasks, state=state)


@router.get("/gpu/events")
def gpu_events(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    return {"items": gpu_arbiter.ARBITER.events(limit)}
