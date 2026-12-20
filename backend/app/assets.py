"""资产台账与惰性对账。

物理文件是内容的权威来源，SQLite / model_registry 保存“曾经拥有什么”的索引。
对账只检查与修复被访问到的台账，不自动扫描整个磁盘；缺失记录进入定长循环队列。
任何自动恢复都必须字节哈希匹配，绝不使用同名文件冒充原件，也绝不自动回滚数据库。
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from . import config
from .db import get_conn, init_db, utcnow
from .paths import is_relative_ref, resolve_path_ref, to_ref

MAX_QUEUE = 200


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolved(value: str | None) -> Path | None:
    if not value:
        return None
    try:
        return Path(resolve_path_ref(value))
    except Exception:
        return None


def _exists(value: str | None) -> bool:
    p = _resolved(value)
    return bool(p and p.is_file())


def _enqueue(conn, *, asset_type: str, asset_id: str, item_ref: str, label: str, path: str,
             sha: str = "", source_kind: str = "", status: str = "missing",
             error: str = "", detail: dict | None = None, recovered: bool = False) -> None:
    now = utcnow()
    row = conn.execute(
        "SELECT id,status FROM missing_assets WHERE asset_type=? AND asset_id=? AND item_ref=?",
        (asset_type, asset_id, item_ref),
    ).fetchone()
    recover_time = now if recovered else None
    if row:
        conn.execute(
            "UPDATE missing_assets SET label=?,path=?,expected_sha256=?,source_kind=?,status=?,"
            "attempts=attempts+1,last_error=?,detail_json=?,last_checked_at=?,recovered_at=?,updated_at=? WHERE id=?",
            (label, path, sha, source_kind, "recovered" if recovered else status, error,
             json.dumps(detail or {}, ensure_ascii=False), now, recover_time, now, row["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO missing_assets(asset_type,asset_id,item_ref,label,path,expected_sha256,source_kind,"
            "status,attempts,last_error,detail_json,first_missing_at,last_checked_at,recovered_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (asset_type, asset_id, item_ref, label, path, sha, source_kind,
             "recovered" if recovered else status, 1, error, json.dumps(detail or {}, ensure_ascii=False),
             now, now, recover_time, now),
        )
    # 条数上限的循环队列：超过上限淘汰最旧记录，不删除任何数据集或报告。
    count = conn.execute("SELECT COUNT(*) FROM missing_assets").fetchone()[0]
    if count > MAX_QUEUE:
        conn.execute(
            "DELETE FROM missing_assets WHERE id IN (SELECT id FROM missing_assets ORDER BY id ASC LIMIT ?)",
            (count - MAX_QUEUE,),
        )


def _search_by_hash(ref: str | None, expected: str, roots: list[Path]) -> Path | None:
    """只在明确的受管根内按内容哈希找原件，绝不凭同名恢复。"""
    if not expected:
        return None
    old = _resolved(ref)
    suffix = old.suffix.lower() if old else ""
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            try:
                if not p.is_file() or (suffix and p.suffix.lower() != suffix):
                    continue
                if p.stat().st_size == 0:
                    continue
                if _sha256(p) == expected:
                    return p.resolve()
            except OSError:
                continue
    return None


def _sync_model_registry(conn) -> dict[str, Any]:
    """把模型目录持续登记到注册表；物理目录丢失时保留元数据并标记状态。"""
    models_dir = config.RUNTIME_DIR / "predictions" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    now = utcnow()
    found: set[str] = set()
    for d in models_dir.iterdir() if models_dir.exists() else []:
        meta_file = d / "meta.json"
        if not d.is_dir() or not meta_file.is_file():
            continue
        key = d.name
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            key = str(meta.get("model_key") or key)
            rel = to_ref(d)
            meta_text = json.dumps(meta, ensure_ascii=False)
            meta_sha = _sha256(meta_file)
            weights = d / "weights.npz"
            # 预测/快速模式可能只有元数据；权重缺失在 list_models 中按模型类型处理。
            found.add(key)
            prev = conn.execute("SELECT status FROM model_registry WHERE model_key=?", (key,)).fetchone()
            conn.execute(
                "INSERT INTO model_registry(model_key,rel_path,meta_json,meta_sha256,weights_sha256,weights_bytes,"
                "status,last_error,first_seen_at,last_seen_at,updated_at) VALUES(?,?,?,?,?,?,'present','',?,?,?) "
                "ON CONFLICT(model_key) DO UPDATE SET rel_path=excluded.rel_path,meta_json=excluded.meta_json,"
                "meta_sha256=excluded.meta_sha256,weights_sha256=excluded.weights_sha256,weights_bytes=excluded.weights_bytes,"
                "status='present',last_error='',last_seen_at=excluded.last_seen_at,updated_at=excluded.updated_at",
                (key, rel, meta_text, meta_sha, _sha256(weights) if weights.is_file() else "",
                 weights.stat().st_size if weights.is_file() else 0, now, now, now),
            )
            if prev and prev["status"] != "present":
                _enqueue(conn, asset_type="model", asset_id=key, item_ref="model",
                         label=str(meta.get("architecture") or key), path=rel,
                         sha=_sha256(weights) if weights.is_file() else "", source_kind="local-trained",
                         recovered=True)
        except Exception as e:  # 元数据损坏：保留状态，交由对账队列展示
            _enqueue(conn, asset_type="model", asset_id=key, item_ref="model", label=key,
                     path=f"@project/runtime/predictions/models/{key}", source_kind="local-trained",
                     status="corrupt", error=f"模型元数据损坏：{e}")
    missing_keys: list[str] = []
    for reg in conn.execute("SELECT * FROM model_registry WHERE status='present'").fetchall():
        if reg["model_key"] not in found:
            conn.execute(
                "UPDATE model_registry SET status='missing',updated_at=?,last_error=? WHERE model_key=?",
                (now, "模型文件缺失；本地私有模型不会联网下载替代品，可使用原数据重新训练。", reg["model_key"]),
            )
            meta = {}
            try:
                meta = json.loads(reg["meta_json"] or "{}")
            except Exception:
                pass
            _enqueue(conn, asset_type="model", asset_id=reg["model_key"], item_ref="model",
                     label=str(meta.get("architecture") or reg["model_key"]), path=reg["rel_path"],
                     sha=reg["weights_sha256"] or "", source_kind="local-trained", status="missing",
                     error="模型文件缺失；不会联网下载同名模型，私有模型可用原数据本地重训。")
            missing_keys.append(reg["model_key"])
    return {"found": len(found), "missing": missing_keys}


def reconcile() -> dict[str, Any]:
    """惰性对账：检查登记的数据集原件/标准件、报告、预测报告、产物和模型。"""
    init_db()
    checked = 0
    missing: list[dict[str, str]] = []
    recovered: list[dict[str, str]] = []
    with get_conn() as conn:
        model_result = _sync_model_registry(conn)

        def check(asset_type: str, asset_id: str, item: str, label: str, ref: str | None,
                  sha: str = "", source: str = "", recover_roots: list[Path] | None = None,
                  status: str = "missing") -> None:
            nonlocal checked
            checked += 1
            if not ref:
                return
            if _exists(ref):
                return
            found = _search_by_hash(ref, sha, recover_roots) if recover_roots and sha else None
            if found:
                try:
                    new_ref = to_ref(found)
                except Exception:
                    new_ref = ref
                else:
                    if asset_type == "dataset":
                        conn.execute("UPDATE datasets SET path=?,updated_at=? WHERE id=?", (new_ref, utcnow(), asset_id))
                    _enqueue(conn, asset_type=asset_type, asset_id=asset_id, item_ref=item, label=label,
                             path=new_ref, sha=sha, source_kind=source, recovered=True)
                    recovered.append({"asset_type": asset_type, "asset_id": asset_id, "path": new_ref})
                    return
            _enqueue(conn, asset_type=asset_type, asset_id=asset_id, item_ref=item, label=label,
                     path=ref, sha=sha, source_kind=source, status=status,
                     error="文件缺失，等待恢复" if status == "missing" else "文件缺失或校验失败")
            missing.append({"asset_type": asset_type, "asset_id": asset_id, "item": item, "path": ref, "status": status})

        for row in conn.execute("SELECT * FROM datasets").fetchall():
            src = row["source"] or ""
            roots = [config.UPLOAD_DIR] if src == "upload" else (
                [config.DATA_DIR / "public"] if src == "public-sample" else [config.DATA_DIR / "external"]
            )
            # 上传数据只在受管上传区恢复；私有数据绝不从公开区或网络找替代。
            check("dataset", row["id"], "source", row["name"], row["path"],
                  row["sha256"] or "", src, roots if src in {"upload", "public-sample", "local-external"} else None)
            if row["canonical_path"]:
                check("dataset_canonical", row["id"], "canonical", row["name"] + " · 标准分析件",
                      row["canonical_path"], "", "derived")
        for row in conn.execute("SELECT id,title,path FROM reports").fetchall():
            check("report", row["id"], "report", row["title"], row["path"])
        for row in conn.execute("SELECT id,title,report_path FROM predictions").fetchall():
            check("prediction_report", row["id"], "report", row["title"], row["report_path"])
        for row in conn.execute("SELECT id,name,path,sha256 FROM artifacts").fetchall():
            check("artifact", row["id"], "file", row["name"], row["path"], row["sha256"] or "")
    rows = list_missing(include_recovered=True, limit=MAX_QUEUE)
    counts: dict[str, int] = {}
    for r in rows:
        if r["status"] != "recovered":
            counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"checked": checked, "missing": missing, "recovered": recovered,
            "model_registry": model_result, "active": sum(counts.values()),
            "by_status": counts, "queue_limit": MAX_QUEUE}


def sync_models() -> None:
    """仅刷新模型注册表，供模型列表/训练完成后调用，不触发全量资产扫描。"""
    init_db()
    with get_conn() as conn:
        _sync_model_registry(conn)


def list_missing(include_recovered: bool = False, limit: int = 100) -> list[dict[str, Any]]:
    init_db()
    sql = "SELECT * FROM missing_assets"
    args: list[Any] = []
    if not include_recovered:
        sql += " WHERE status!='recovered'"
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(200, int(limit))))
    out = []
    with get_conn() as conn:
        for row in conn.execute(sql, args).fetchall():
            d = dict(row)
            try:
                d["detail"] = json.loads(d.pop("detail_json") or "{}")
            except Exception:
                d["detail"] = {}
            out.append(d)
    return out


def status() -> dict[str, Any]:
    init_db()
    with get_conn() as conn:
        reg = conn.execute("SELECT COUNT(*) total, SUM(status='present') present, SUM(status='missing') missing FROM model_registry").fetchone()
    items = list_missing(False, 100)
    return {"active": len(items), "items": items, "queue_limit": MAX_QUEUE,
            "models": {"total": reg["total"] or 0, "present": reg["present"] or 0, "missing": reg["missing"] or 0},
            "policy": "惰性对账；只按内容哈希本地恢复；缺失不删记录；数据库不自动回滚。"}


def model_registry() -> dict[str, dict[str, Any]]:
    init_db()
    out: dict[str, dict[str, Any]] = {}
    with get_conn() as conn:
        for r in conn.execute("SELECT * FROM model_registry").fetchall():
            try:
                meta = json.loads(r["meta_json"] or "{}")
            except Exception:
                meta = {}
            meta["registry_status"] = r["status"]
            meta["registry_error"] = r["last_error"]
            meta["dir"] = r["rel_path"]
            out[r["model_key"]] = meta
    return out
