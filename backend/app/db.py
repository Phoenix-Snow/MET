"""SQLite 元数据库：数据目录、质量问题、任务板、智能体、产物、报告、事件。"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import BASE_DIR, META_DB
from .paths import resolve_refs

_LOCK = threading.RLock()
# 每个数据库文件在进程内只建表、探测列和执行一次历史路径迁移。
# 以前每次读接口都会调用 init_db()，导致一个简单列表要重复扫描全部表约 0.8 秒。
_READY_DATABASES: set[str] = set()

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    domain TEXT DEFAULT '气象',
    format TEXT NOT NULL,
    adapter TEXT NOT NULL,
    source TEXT DEFAULT '',
    source_url TEXT DEFAULT '',
    license TEXT DEFAULT 'unknown',
    sensitivity TEXT DEFAULT 'public',
    url_visibility TEXT DEFAULT 'private',
    version INTEGER DEFAULT 1,
    path TEXT NOT NULL,
    canonical_path TEXT,
    sha256 TEXT,
    size_bytes INTEGER DEFAULT 0,
    rows INTEGER,
    variables_json TEXT DEFAULT '[]',
    time_column TEXT,
    time_start TEXT,
    time_end TEXT,
    lat_column TEXT,
    lon_column TEXT,
    status TEXT DEFAULT 'ready',
    quality_score REAL,
    tags_json TEXT DEFAULT '[]',
    meta_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_datasets_created ON datasets(created_at);

CREATE TABLE IF NOT EXISTS quality_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id TEXT NOT NULL,
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    details_json TEXT DEFAULT '{}',
    status TEXT DEFAULT 'open',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_issues_dataset ON quality_issues(dataset_id);

CREATE TABLE IF NOT EXISTS governance_runs (
    id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    score REAL,
    summary_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    question TEXT DEFAULT '',
    status TEXT DEFAULT 'queued',
    stage TEXT DEFAULT 'queued',
    progress REAL DEFAULT 0,
    request_json TEXT DEFAULT '{}',
    result_json TEXT DEFAULT '{}',
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    role TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    summary TEXT DEFAULT '',
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    agent_id TEXT,
    seq INTEGER,
    name TEXT NOT NULL,
    status TEXT DEFAULT 'done',
    input_json TEXT DEFAULT '{}',
    output_json TEXT DEFAULT '{}',
    evidence_json TEXT DEFAULT '[]',
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_steps_task ON steps(task_id);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    agent_id TEXT,
    type TEXT NOT NULL,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT,
    meta_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_artifacts_task ON artifacts(task_id);

CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    title TEXT NOT NULL,
    path TEXT NOT NULL,
    meta_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    message TEXT NOT NULL,
    data_json TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id TEXT,
    issue_id INTEGER,
    title TEXT NOT NULL,
    status TEXT DEFAULT 'open',
    assignee TEXT DEFAULT 'data-steward',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS predictions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    question TEXT DEFAULT '',
    params_json TEXT DEFAULT '{}',
    status TEXT DEFAULT 'queued',
    stage TEXT DEFAULT 'queued',
    progress REAL DEFAULT 0,
    steps_json TEXT DEFAULT '[]',
    result_json TEXT DEFAULT '{}',
    error TEXT,
    model_key TEXT,
    report_path TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_predictions_created ON predictions(created_at);

-- v0.6 标签体系：公开/私有标签分离，数据集与标签多对多
CREATE TABLE IF NOT EXISTS tags (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT DEFAULT 'public',
    source TEXT DEFAULT 'builtin',
    description TEXT DEFAULT '',
    owner TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(name, kind)
);
CREATE TABLE IF NOT EXISTS dataset_tags (
    dataset_id TEXT NOT NULL,
    tag_id TEXT NOT NULL,
    visibility TEXT DEFAULT 'private',
    source TEXT DEFAULT 'upload',
    created_by TEXT DEFAULT 'user',
    created_at TEXT NOT NULL,
    PRIMARY KEY(dataset_id, tag_id)
);
CREATE INDEX IF NOT EXISTS idx_dataset_tags_dataset ON dataset_tags(dataset_id);

-- v0.6 私有知识库
CREATE TABLE IF NOT EXISTS kb_docs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    dataset_id TEXT,
    visibility TEXT DEFAULT 'private',
    tags_json TEXT DEFAULT '[]',
    sha256 TEXT,
    chunk_count INTEGER DEFAULT 0,
    owner TEXT DEFAULT 'user',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kb_chunks_doc ON kb_chunks(doc_id);

-- v0.7 知识库管理审计（上传/编辑/可见性变更/删除；不记录正文）
CREATE TABLE IF NOT EXISTS kb_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT DEFAULT 'user',
    action TEXT NOT NULL,
    doc_id TEXT,
    visibility_before TEXT,
    visibility_after TEXT,
    detail_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kb_audit_ts ON kb_audit(ts);

-- v0.6 隐私权限审查审计
CREATE TABLE IF NOT EXISTS privacy_audits (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    requester TEXT NOT NULL,
    action TEXT NOT NULL,
    resource_type TEXT DEFAULT 'dataset',
    resource_id TEXT,
    decision TEXT NOT NULL,
    reason TEXT DEFAULT '',
    policy TEXT DEFAULT '',
    model_used TEXT DEFAULT '',
    masked INTEGER DEFAULT 0,
    detail_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_privacy_audits_ts ON privacy_audits(ts);

-- v0.6 GPU/显存仲裁与调度审计
CREATE TABLE IF NOT EXISTS gpu_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    task_id TEXT,
    action TEXT NOT NULL,
    detail_json TEXT DEFAULT '{}'
);

-- v0.6 本地 LLM 调用审计（只记录元数据，不记录私有正文）
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    task TEXT NOT NULL,
    backend TEXT NOT NULL,
    model TEXT DEFAULT '',
    sensitive INTEGER DEFAULT 0,
    ok INTEGER DEFAULT 1,
    fallback TEXT DEFAULT '',
    latency_ms INTEGER DEFAULT 0,
    error TEXT DEFAULT ''
);

-- v0.6 隐私授权（由用户显式授予某个智能体读取私有资源的权限；默认无授权）
CREATE TABLE IF NOT EXISTS privacy_grants (
    id TEXT PRIMARY KEY,
    agent TEXT NOT NULL,
    resource_type TEXT DEFAULT 'dataset',
    resource_id TEXT NOT NULL,
    mode TEXT DEFAULT 'mask',
    expires_at TEXT,
    granted_by TEXT DEFAULT 'user',
    created_at TEXT NOT NULL,
    UNIQUE(agent, resource_type, resource_id)
);

-- 资产自愈：缺失记录是有上限的循环队列；不删除原始业务记录。
CREATE TABLE IF NOT EXISTS missing_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_type TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    item_ref TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    expected_sha256 TEXT DEFAULT '',
    source_kind TEXT DEFAULT '',
    status TEXT DEFAULT 'missing',
    attempts INTEGER DEFAULT 0,
    last_error TEXT DEFAULT '',
    detail_json TEXT DEFAULT '{}',
    first_missing_at TEXT NOT NULL,
    last_checked_at TEXT NOT NULL,
    recovered_at TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(asset_type, asset_id, item_ref)
);
CREATE INDEX IF NOT EXISTS idx_missing_assets_status ON missing_assets(status);

-- 模型注册表：模型文件可以缺失，但曾经登记过的模型不会从列表中悄然消失。
CREATE TABLE IF NOT EXISTS model_registry (
    model_key TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    meta_json TEXT DEFAULT '{}',
    meta_sha256 TEXT DEFAULT '',
    weights_sha256 TEXT DEFAULT '',
    weights_bytes INTEGER DEFAULT 0,
    status TEXT DEFAULT 'present',
    last_error TEXT DEFAULT '',
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(META_DB, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    key = str(Path(META_DB).resolve())
    if key in _READY_DATABASES:
        return
    with _LOCK:
        # 同一进程的并发请求只允许一个执行初始化，其余直接复用结果。
        if key in _READY_DATABASES:
            return
        with get_conn() as conn:
            conn.executescript(SCHEMA)
            # v0.6 轻量迁移：为已有库补 datasets.url_visibility（URL 可见性）
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(datasets)").fetchall()}
            if "url_visibility" not in cols:
                conn.execute("ALTER TABLE datasets ADD COLUMN url_visibility TEXT DEFAULT 'private'")
                conn.execute(
                    "UPDATE datasets SET url_visibility = "
                    "CASE WHEN lower(COALESCE(sensitivity,'public'))='public' THEN 'public' ELSE 'private' END"
                )
            _migrate_absolute_refs(conn)
        _READY_DATABASES.add(key)


def _migrate_absolute_refs(conn: sqlite3.Connection) -> None:
    """一次性把历史库内指向安装目录的绝对路径原地改写为 @project/ 引用。

    只转换系统目录内的路径；来源 URL、普通文本与项目外路径不会被猜测或篡改。
    已迁移的库再次执行不会产生变化，可安全地在每次启动时调用。
    """
    from .paths import is_absolute_path, to_ref

    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()]
    for table in tables:
        if table in {"missing_assets", "model_registry", "schema_migrations"}:
            continue
        columns = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()]
        rows = conn.execute(f'SELECT rowid AS _rid, * FROM "{table}"').fetchall()
        for row in rows:
            for col in columns:
                val = row[col]
                if not isinstance(val, str):
                    continue
                new = val
                root_text = str(Path(BASE_DIR).resolve())
                if col.endswith("_json") and val and val[0] in "[{\"":
                    try:
                        obj = to_storage_refs(json.loads(val))
                        # 临时解析引擎路径不属于可迁移资产，去掉失效的临时目录记录。
                        if isinstance(obj, dict) and isinstance(obj.get("engine"), str) and is_absolute_path(obj["engine"]):
                            obj.pop("engine", None)
                        new = json.dumps(obj, ensure_ascii=False).replace(root_text.replace("\\", "\\\\"), "@project")
                    except Exception:
                        new = val
                elif is_absolute_path(val):
                    try:
                        new = to_ref(val)
                    except Exception:
                        new = val
                new = new.replace(root_text, "@project") if isinstance(new, str) else new
                if new != val:
                    conn.execute(f'UPDATE "{table}" SET "{col}"=? WHERE rowid=?', (new, row["_rid"]))


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for key in list(d.keys()):
        if key.endswith("_json"):
            raw = d[key]
            try:
                d[key[:-5]] = json.loads(raw) if raw else None
            except Exception:
                d[key[:-5]] = raw
            del d[key]
    # 数据库只保存 @project/ 引用，只在进程内解析；进程外不写出安装路径。
    return resolve_refs(d)


def record_event(task_id: str | None, etype: str, message: str, data: dict | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO events(task_id, ts, type, message, data_json) VALUES(?,?,?,?,?)",
            (task_id, utcnow(), etype, message, json.dumps(data or {}, ensure_ascii=False)),
        )


def update_task(task_id: str, **fields: Any) -> None:
    if not fields:
        return
    allowed = {"status", "stage", "progress", "result_json", "error", "finished_at", "title", "question", "request_json"}
    parts, vals = [], []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k.endswith("_json") and not isinstance(v, str):
            v = json.dumps(v, ensure_ascii=False)
        parts.append(f"{k}=?")
        vals.append(v)
    if not parts:
        return
    vals.append(task_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE tasks SET {', '.join(parts)} WHERE id=?", vals)
