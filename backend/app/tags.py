"""v0.6 标签系统。

- 公开标签：内置领域词表 + 可联网下载（公开目录 URL，写入 data/public/tags.json）；kind='public'。
- 用户上传/自定义标签：默认私有（kind='private'），也可显式声明为公开（kind/public + visibility='public'）。
- 数据集与标签多对多（dataset_tags），带可见性（public/private），默认用户上传为 private。
- 数据集 datasets.tags_json 同步保存标签名集合，兼容既有检索。
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from typing import Any

from . import config
from .db import get_conn, init_db, new_id, utcnow

DEFAULT_CATALOG: list[dict[str, str]] = [
    # 变量
    {"name": "气温", "group": "变量", "description": "温度类观测/预报变量"},
    {"name": "降水", "group": "变量", "description": "降水量/降水强度"},
    {"name": "风速", "group": "变量", "description": "风速/风向"},
    {"name": "湿度", "group": "变量", "description": "相对湿度/绝对湿度"},
    {"name": "气压", "group": "变量", "description": "海平面气压/本站气压"},
    {"name": "云量", "group": "变量", "description": "云覆盖量"},
    {"name": "能见度", "group": "变量", "description": "水平能见度"},
    {"name": "辐射", "group": "变量", "description": "太阳/长波辐射"},
    # 时间频率
    {"name": "逐小时", "group": "时间频率", "description": "小时尺度数据"},
    {"name": "日尺度", "group": "时间频率", "description": "逐日数据"},
    {"name": "月尺度", "group": "时间频率", "description": "逐月数据"},
    # 来源
    {"name": "站点", "group": "来源", "description": "地面气象站观测"},
    {"name": "再分析", "group": "来源", "description": "再分析资料"},
    {"name": "格点", "group": "来源", "description": "网格化数据"},
    {"name": "观测", "group": "来源", "description": "实测观测数据"},
    {"name": "预报场", "group": "来源", "description": "数值模式预报输出"},
    {"name": "用户上传", "group": "来源", "description": "用户上传的数据集"},
    # 质量
    {"name": "完整", "group": "质量", "description": "缺失值较少"},
    {"name": "缺失", "group": "质量", "description": "存在缺失值"},
    {"name": "异常", "group": "质量", "description": "存在异常值"},
    # 场景
    {"name": "预测", "group": "场景", "description": "用于时间序列预测任务"},
    {"name": "分析", "group": "场景", "description": "用于统计分析任务"},
    {"name": "报告", "group": "场景", "description": "用于报告生成"},
    {"name": "知识库", "group": "场景", "description": "用于知识库检索问答"},
]


def _catalog_urls() -> list[str]:
    raw = os.environ.get("MET_TAGS_CATALOG_URL", "").strip()
    return [u.strip() for u in raw.split(",") if u.strip()] if raw else []


def _public_catalog_path():
    return config.TAGS_CATALOG_FILE


def ensure_public_catalog(force: bool = False) -> list[dict[str, Any]]:
    """确保本地公开标签目录文件存在（内置词表），返回目录条目。"""
    path = _public_catalog_path()
    if force or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "source": "builtin",
            "visibility": "public",
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "tags": [{**t, "visibility": "public", "source": "builtin"} for t in DEFAULT_CATALOG],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    tags = data.get("tags") if isinstance(data, dict) else None
    if not isinstance(tags, list) or not tags:
        return [{**t, "visibility": "public", "source": "builtin"} for t in DEFAULT_CATALOG]
    out: list[dict[str, Any]] = []
    for t in tags:
        if not isinstance(t, dict) or not t.get("name"):
            continue
        out.append({
            "name": str(t.get("name.html") or t.get("name")),
            "group": str(t.get("group") or "未分组"),
            "description": str(t.get("description") or ""),
            "source": str(t.get("source") or "builtin"),
            "visibility": "public",
        })
    return out


def sync_public_tags_to_db() -> int:
    """把公开目录条目写入 tags 表（kind='public'）。返回新增数量。"""
    init_db()
    entries = ensure_public_catalog()
    now = utcnow()
    added = 0
    with get_conn() as conn:
        for e in entries:
            row = conn.execute("SELECT id FROM tags WHERE name=? AND kind='public'", (e["name"],)).fetchone()
            if row:
                conn.execute("UPDATE tags SET description=?, source=? WHERE id=?",
                             (e.get("description") or "", e.get("source") or "builtin", row["id"]))
                continue
            conn.execute("INSERT INTO tags(id,name,kind,source,description,owner,created_at) VALUES(?,?,?,?,?,?,?)",
                         (new_id("tag"), e["name"], "public", e.get("source") or "builtin",
                          e.get("description") or "", "", now))
            added += 1
    return added


def download_public_tags(url: str | None = None, timeout: float = 15.0) -> dict[str, Any]:
    """从公开 URL 下载标签目录（联网），校验后写入 data/public/tags.json 并同步到 tags 表。

    URL 优先取参数，其次环境变量 MET_TAGS_CATALOG_URL（逗号分隔多个，依次尝试）。
    失败时保留/回退到内置公开标签，不抛异常。
    """
    urls = [url] if url else _catalog_urls()
    if not urls:
        ensure_public_catalog()
        added = sync_public_tags_to_db()
        return {"ok": False, "source": "builtin", "added": added, "total": len(ensure_public_catalog()),
                "error": "未配置公开标签目录 URL（MET_TAGS_CATALOG_URL）；已使用内置公开标签"}
    last_err = ""
    fetched: list[dict[str, Any]] | None = None
    used_url = ""
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={"Accept": "application/json", "User-Agent": "met-fusion/0.6"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                raw = resp.read(2_000_000).decode("utf-8", "replace")
            data = json.loads(raw)
            tags = data.get("tags") if isinstance(data, dict) else data
            if not isinstance(tags, list):
                raise ValueError("返回内容不是标签数组")
            clean: list[dict[str, Any]] = []
            seen: set[str] = set()
            for t in tags:
                if isinstance(t, str):
                    name = t.strip()
                    t = {"name": name}
                if not isinstance(t, dict):
                    continue
                name = str(t.get("name") or t.get("label") or "").strip()
                if not name or name in seen or len(name) > 60:
                    continue
                seen.add(name)
                clean.append({"name": name, "group": str(t.get("group") or t.get("category") or "下载")[:30],
                              "description": str(t.get("description") or "")[:200],
                              "source": "download", "visibility": "public"})
            if not clean:
                raise ValueError("没有有效标签")
            fetched = clean
            used_url = u
            break
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {str(e)[:160]}"
    if fetched is None:
        added = sync_public_tags_to_db()
        return {"ok": False, "source": "builtin", "added": added, "total": len(ensure_public_catalog()),
                "url": urls, "error": last_err or "下载失败"}
    path = _public_catalog_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "source": "download", "visibility": "public", "url": used_url,
               "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "tags": fetched}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    added = sync_public_tags_to_db()
    return {"ok": True, "source": "download", "added": added, "total": len(fetched), "url": used_url}


def _catalog_map() -> dict[str, dict[str, Any]]:
    return {e["name"]: e for e in ensure_public_catalog()}


def get_or_create_tag(name: str, kind: str = "private", source: str = "upload", owner: str = "",
                      description: str = "") -> str:
    """按 (name, kind) 查找或创建标签，返回 tag id。kind: public/private。"""
    name = str(name or "").strip()
    if not name:
        raise ValueError("标签名不能为空")
    if len(name) > 60:
        raise ValueError("标签名不能超过 60 个字符")
    kind = "public" if str(kind).lower() == "public" else "private"
    now = utcnow()
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM tags WHERE name=? AND kind=?", (name, kind)).fetchone()
        if row:
            return str(row["id"])
        tid = new_id("tag")
        conn.execute("INSERT INTO tags(id,name,kind,source,description,owner,created_at) VALUES(?,?,?,?,?,?,?)",
                     (tid, name, kind, source, description[:200], owner, now))
        return tid


def ensure_tag_id_by_id(tag_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM tags WHERE id=?", (tag_id,)).fetchone()
        return dict(row) if row else None


def resolve_tag_for_attach(name: str, visibility: str | None = None) -> tuple[str, str, str]:
    """为「给数据集打标签」解析 (tag_id, tag_kind, link_visibility)。

    规则：
    - 未指定 visibility：标签名若在公开目录/公开标签中存在 → 公开标签；否则创建私有标签（用户上传默认私有）。
    - 指定 'public'：使用/创建公开标签，链接可见性 public。
    - 指定 'private'：优先使用/创建私有标签（同名公开标签不受影响），链接可见性 private。
    """
    name = str(name or "").strip()
    if not name:
        raise ValueError("标签名不能为空")
    cat = _catalog_map()
    if visibility is None:
        vis = "public" if (name in cat or _tag_exists(name, "public")) else "private"
    else:
        vis = "public" if str(visibility).lower() == "public" else "private"
    kind = vis
    if vis == "public":
        source = "download" if (cat.get(name, {}).get("source") == "download") else "user"
        desc = str(cat.get(name, {}).get("description") or "")
        tid = get_or_create_tag(name, "public", source=source, owner="public", description=desc)
    else:
        tid = get_or_create_tag(name, "private", source="upload", owner="user")
    return tid, kind, vis


def _tag_exists(name: str, kind: str) -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM tags WHERE name=? AND kind=?", (name, kind)).fetchone() is not None


def attach_tags(dataset_id: str, tags: list[str] | None, *, visibility: str | None = None,
                created_by: str = "user") -> list[dict[str, Any]]:
    """给数据集打标签。visibility 为 None 时按标签规则自动判定（用户新标签默认 private）。"""
    if not tags:
        return []
    init_db()
    names = []
    for raw in tags:
        for n in str(raw or "").replace("，", ",").replace(";", ",").split(","):
            n = n.strip()
            if n and n not in names:
                names.append(n)
    now = utcnow()
    links: list[dict[str, Any]] = []
    with get_conn() as conn:
        existing_names = set()
        row = conn.execute("SELECT tags_json FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if row and row["tags_json"]:
            try:
                existing_names = {str(x) for x in json.loads(row["tags_json"] or "[]")}
            except Exception:
                existing_names = set()
    for name in names:
        tid, kind, vis = resolve_tag_for_attach(name, visibility)
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO dataset_tags(dataset_id,tag_id,visibility,source,created_by,created_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(dataset_id,tag_id) DO UPDATE SET visibility=excluded.visibility, source=excluded.source",
                (dataset_id, tid, vis, "upload" if vis == "private" else "public", created_by, now))
        existing_names.add(name)
        links.append({"tag_id": tid, "name": name, "kind": kind, "visibility": vis})
    with get_conn() as conn:
        conn.execute("UPDATE datasets SET tags_json=?, updated_at=? WHERE id=?",
                     (json.dumps(sorted(existing_names), ensure_ascii=False), now, dataset_id))
    return links


def dataset_tags(dataset_id: str) -> list[dict[str, Any]]:
    try:
        init_db()
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT t.id AS tag_id, t.name, t.kind, t.description, t.source AS tag_source, "
                "dt.visibility, dt.source, dt.created_by, dt.created_at "
                "FROM dataset_tags dt JOIN tags t ON t.id=dt.tag_id WHERE dt.dataset_id=? ORDER BY t.name",
                (dataset_id,)).fetchall()
            return [dict(r) for r in rows]
    except Exception:
        return []


def list_tags(kind: str | None = None, q: str | None = None) -> list[dict[str, Any]]:
    """列出标签：公开目录 + 数据库标签，含使用次数。"""
    init_db()
    sync_public_tags_to_db()
    sync_all_visibility_tags()
    sql = ("SELECT t.id, t.name, t.kind, t.source, t.description, t.owner, t.created_at, "
           "(SELECT COUNT(*) FROM dataset_tags dt WHERE dt.tag_id=t.id) AS dataset_count, "
           "(SELECT COUNT(*) FROM dataset_tags dt WHERE dt.tag_id=t.id AND dt.visibility='private') AS private_link_count "
           "FROM tags t WHERE 1=1")
    args: list[Any] = []
    if kind in ("public", "private"):
        sql += " AND t.kind=?"
        args.append(kind)
    if q:
        sql += " AND (t.name LIKE ? OR t.description LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    sql += " ORDER BY CASE t.kind WHEN 'public' THEN 0 ELSE 1 END, t.name"
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append({
            "id": r["id"], "name": r["name"], "kind": r["kind"], "visibility": r["kind"],
            "source": r["source"], "description": r["description"], "owner": r["owner"],
            "dataset_count": int(r["dataset_count"] or 0),
            "private_link_count": int(r["private_link_count"] or 0),
            "created_at": r["created_at"],
        })
    return out


def _visibility_tag_id(conn, vis: str) -> str:
    """获取/创建系统标签「公开」「私有」（公开/私有即数据集标签）。"""
    name = "公开" if vis == "public" else "私有"
    kind = "public" if vis == "public" else "private"
    row = conn.execute("SELECT id FROM tags WHERE name=? AND kind=?", (name, kind)).fetchone()
    if row:
        return str(row["id"])
    tid = new_id("tag")
    conn.execute(
        "INSERT INTO tags(id,name,kind,source,description,owner,created_at) VALUES(?,?,?,?,?,?,?)",
        (tid, name, kind, "system", "数据集标签：" + name, "system", utcnow()))
    return tid


def sync_dataset_visibility_tag(dataset_id: str, visibility: str | None = None) -> str:
    """把数据集的公开/私有标签（sensitivity）同步为系统标签「公开」/「私有」的关联。"""
    vis = "public" if str(visibility or "").lower() == "public" else "private"
    init_db()
    now = utcnow()
    with get_conn() as conn:
        ds = conn.execute("SELECT id, tags_json FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if not ds:
            return vis
        keep_id = _visibility_tag_id(conn, vis)
        other_rows = conn.execute(
            "SELECT id FROM tags WHERE source='system' AND ((name='公开' AND kind='public') OR (name='私有' AND kind='private'))"
        ).fetchall()
        for r in other_rows:
            if r["id"] != keep_id:
                conn.execute("DELETE FROM dataset_tags WHERE dataset_id=? AND tag_id=?", (dataset_id, r["id"]))
        conn.execute(
            "INSERT INTO dataset_tags(dataset_id,tag_id,visibility,source,created_by,created_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(dataset_id,tag_id) DO UPDATE SET visibility=excluded.visibility, source=excluded.source",
            (dataset_id, keep_id, vis, "system", "system", now))
        try:
            old_names = {str(x) for x in json.loads(ds["tags_json"] or "[]")}
        except Exception:
            old_names = set()
        names = set(old_names)
        names.discard("公开")
        names.discard("私有")
        names.add("公开" if vis == "public" else "私有")
        if names != old_names:
            conn.execute("UPDATE datasets SET tags_json=? WHERE id=?",
                         (json.dumps(sorted(names), ensure_ascii=False), dataset_id))
    return vis


def sync_all_visibility_tags() -> None:
    """为所有数据集补齐 公开/私有 标签关联（幂等，轻量）。"""
    try:
        init_db()
        with get_conn() as conn:
            rows = conn.execute("SELECT id, sensitivity FROM datasets").fetchall()
        for r in rows:
            sync_dataset_visibility_tag(r["id"], r["sensitivity"] or "public")
    except Exception:
        pass


def catalog_tags() -> list[dict[str, Any]]:
    return ensure_public_catalog()


def set_link_visibility(dataset_id: str, tag_id: str, visibility: str) -> dict[str, Any] | None:
    vis = "public" if str(visibility).lower() == "public" else "private"
    with get_conn() as conn:
        row = conn.execute("SELECT dt.*, t.name FROM dataset_tags dt JOIN tags t ON t.id=dt.tag_id "
                           "WHERE dt.dataset_id=? AND dt.tag_id=?", (dataset_id, tag_id)).fetchone()
        if not row:
            return None
        conn.execute("UPDATE dataset_tags SET visibility=? WHERE dataset_id=? AND tag_id=?",
                     (vis, dataset_id, tag_id))
        return {"dataset_id": dataset_id, "tag_id": tag_id, "name": row["name"], "visibility": vis}


def remove_tag_link(dataset_id: str, tag_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT t.name FROM dataset_tags dt JOIN tags t ON t.id=dt.tag_id "
                           "WHERE dt.dataset_id=? AND dt.tag_id=?", (dataset_id, tag_id)).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM dataset_tags WHERE dataset_id=? AND tag_id=?", (dataset_id, tag_id))
        left = [r["name"] for r in conn.execute(
            "SELECT DISTINCT t.name FROM dataset_tags dt JOIN tags t ON t.id=dt.tag_id WHERE dt.dataset_id=?",
            (dataset_id,)).fetchall()]
        conn.execute("UPDATE datasets SET tags_json=?, updated_at=? WHERE id=?",
                     (json.dumps(sorted(left), ensure_ascii=False), utcnow(), dataset_id))
        return True


def create_public_custom_tag(name: str, description: str = "", group: str = "用户公开") -> dict[str, Any]:
    """用户自定义公开标签（写入本地公开目录文件 + tags 表）。"""
    name = str(name or "").strip()
    if not name:
        raise ValueError("标签名不能为空")
    path = _public_catalog_path()
    ensure_public_catalog()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {"version": 1, "source": "builtin", "visibility": "public", "tags": []}
    tags = data.get("tags") if isinstance(data.get("tags"), list) else []
    if not any(isinstance(t, dict) and t.get("name") == name for t in tags):
        tags.append({"name": name, "group": group, "description": description[:200],
                     "source": "user", "visibility": "public"})
    data["tags"] = tags
    data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tid = get_or_create_tag(name, "public", source="user", owner="user", description=description)
    return {"id": tid, "name": name, "kind": "public", "visibility": "public", "source": "user",
            "description": description}
