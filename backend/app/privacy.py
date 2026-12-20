"""v0.6 隐私守卫（权限）智能体。

职责：对其他智能体/请求方索取隐私资源（私有数据集、私有知识库、私有报告）的请求做裁决：
- allow：仅当资源公开，或请求方是数据所有者（user/owner）、隐私守卫自身，或用户显式授予了 full 权限；
- mask：无 full 授权时，把资源标识替换为统一编号/公开标签（不暴露名称、路径、来源、私有标签），数值/正文默认不下发；
- deny：声称要上云/外传、或本地大模型判定为越权/套取原始隐私数据时拒绝。

裁决优先用本地 LLM 分析请求意图（只把「已遮盖的元数据 + 请求说明」给本地模型，绝不外发）；
本地 LLM 不可用时按确定性策略回退（默认 mask；上云请求直接 deny）。所有裁决写入 privacy_audits。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from . import local_llm
from .db import get_conn, init_db, new_id, row_to_dict, utcnow

OWNERS = {"user", "owner", "privacy-guard", "local-user"}
CLOUD_HINTS = ("上传", "上云", "云端", "外发", "发送到", "发给外部", "cloud", "upload to", "export to", "third party", "第三方")
SENSITIVE_HINTS = ("原始数据", "raw data", "原始记录", "明细", "full data", "全部数据", "导出全部", "所有字段", "坐标", "站点名", "文件名", "路径", "全部内容", "原文")


def _dataset_private(ds: dict[str, Any]) -> bool:
    return str(ds.get("sensitivity") or "public").lower() != "public"


def resource_info(resource_type: str, resource_id: str) -> dict[str, Any] | None:
    """读取资源元信息（仅元数据，不含正文/原始数值）。"""
    init_db()
    rt = (resource_type or "dataset").lower()
    with get_conn() as conn:
        if rt == "dataset":
            row = conn.execute("SELECT * FROM datasets WHERE id=?", (resource_id,)).fetchone()
            if not row:
                return None
            ds = row_to_dict(row)
            tags = _public_tags(conn, resource_id)
            uv = "public" if str(ds.get("url_visibility") or "private").lower() == "public" else "private"
            return {
                "type": "dataset", "id": ds["id"], "name": ds.get("name") or "",
                "sensitivity": "private" if _dataset_private(ds) else "public",
                "private": _dataset_private(ds),
                "source_url": (ds.get("source_url") or "") if uv == "public" else "",
                "url_visibility": uv, "path": ds.get("path") or "",
                "source": ds.get("source") or "", "license": ds.get("license") or "",
                "rows": ds.get("rows") or 0, "domain": ds.get("domain") or "",
                "time_start": ds.get("time_start"), "time_end": ds.get("time_end"),
                "tags": tags, "public_tags": tags,
            }
        if rt in ("kb", "kb_doc", "knowledge"):
            row = conn.execute("SELECT * FROM kb_docs WHERE id=?", (resource_id,)).fetchone()
            if not row:
                return None
            d = row_to_dict(row)
            priv = str(d.get("visibility") or "private").lower() != "public"
            try:
                tags = [str(t) for t in json.loads(d.get("tags_json") or "[]")]
            except Exception:
                tags = []
            return {"type": "kb", "id": d["id"], "name": d.get("title") or "",
                    "sensitivity": "private" if priv else "public", "private": priv,
                    "owner": d.get("owner") or "user", "tags": tags,
                    "public_tags": [], "dataset_id": d.get("dataset_id")}
        if rt == "task":
            row = conn.execute("SELECT * FROM tasks WHERE id=?", (resource_id,)).fetchone()
            if not row:
                return None
            d = row_to_dict(row)
            return {"type": "task", "id": d["id"], "name": d.get("title") or "",
                    "sensitivity": "private", "private": True, "tags": [], "public_tags": []}
    return None


def _public_tags(conn, dataset_id: str) -> list[str]:
    try:
        rows = conn.execute(
            "SELECT DISTINCT t.name FROM dataset_tags dt JOIN tags t ON t.id=dt.tag_id "
            "WHERE dt.dataset_id=? AND dt.visibility='public' AND t.kind='public' ORDER BY t.name",
            (dataset_id,)).fetchall()
        return [r["name"] for r in rows]
    except Exception:
        return []


def _rid(resource_type: str, resource_id: str) -> str:
    return hashlib.sha1(f"{resource_type}:{resource_id}".encode("utf-8")).hexdigest()[:4].upper()


def anonymized_name(info: dict[str, Any]) -> str:
    """统一标识：私有数据集/文档替换为编号，附带公开标签作为标签标识。"""
    kind = {"dataset": "私有数据集", "kb": "私有知识文档", "task": "私有任务"}.get(info.get("type") or "dataset", "私有资源")
    label = f"{kind}#{_rid(info.get('type') or '', info.get('id') or '')}"
    tags = info.get("public_tags") or []
    if tags:
        label += "（公开标签：" + "、".join(tags[:6]) + "）"
    return label


def masked_info(info: dict[str, Any]) -> dict[str, Any]:
    """可下发给其他智能体的遮盖版元数据。"""
    return {
        "type": info.get("type"), "id": "masked-" + _rid(info.get("type") or "", info.get("id") or ""),
        "display_name": anonymized_name(info), "sensitivity": "private",
        "public_tags": list(info.get("public_tags") or []),
        "private_tag_count": max(0, len(info.get("tags") or []) - len(info.get("public_tags") or [])),
        "rows": info.get("rows") or 0,
        "note": "已做隐私遮盖：名称/路径/来源/私有标签已替换为统一标识；原始数据与正文未下发。",
    }


def mask_text(text: str, info: dict[str, Any]) -> str:
    """文本遮盖：把资源名/路径/来源 URL/来源替换为统一标识。"""
    if not text:
        return text
    label = anonymized_name(info)
    out = str(text)
    for val in (info.get("name"), info.get("path"), info.get("source_url")):
        if val and len(str(val)) >= 2:
            out = out.replace(str(val), label)
    return out


def _llm_available() -> dict[str, Any]:
    try:
        st = local_llm.local_status(timeout=1.5)
        return st if st.get("available") else {"available": False, "state": st.get("state") or "unavailable"}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "state": "error", "detail": f"{type(e).__name__}: {str(e)[:80]}"}


def _llm_analyze(requester: str, action: str, purpose: str, info: dict[str, Any], has_grant: str | None) -> dict[str, Any] | None:
    """用本地模型分析请求意图。只发送遮盖后的元数据与请求说明，敏感=True（绝不上云）。"""
    st = _llm_available()
    if not st.get("available"):
        return None
    safe_info = masked_info(info)
    prompt = (
        "你是本地隐私守卫。请求方不是数据所有者，且当前无 full 授权时，你只能给出 mask 或 deny，不能给出 allow。\n"
        "判断请求方是否在套取可识别隐私（站名/坐标/路径/原始明细/正文）或外传数据；若是，deny；"
        "若只是需要参与计算/统计，则 mask。\n"
        f"请求方: {requester}\n动作: {action}\n请求说明: {purpose[:600]}\n"
        f"资源(已遮盖): {json.dumps(safe_info, ensure_ascii=False)}\n"
        f"用户授权: {has_grant or '无'}\n"
        '只输出 JSON：{"decision":"mask"或"deny","reason":"一句话原因"}'
    )
    try:
        res = local_llm.chat("privacy.guard", [
            {"role": "system", "content": "只输出 JSON，不输出任何其他文字。禁止泄露或复述私有内容。"},
            {"role": "user", "content": prompt},
        ], sensitive=True, allow_cloud=False, max_tokens=200, timeout=25, temperature=0.0)
        text = str(res.get("text") or "")
        data = _extract_json(text) or {}
        dec = str(data.get("decision") or "").lower()
        if dec not in ("mask", "deny"):
            dec = "mask"
        return {"decision": dec, "reason": str(data.get("reason") or "本地模型判定")[:200],
                "model_used": f"local:{res.get('model') or ''}"}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {str(e)[:100]}"}


def _extract_json(text: str) -> dict[str, Any] | None:
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def audit(requester: str, action: str, resource_type: str, resource_id: str, decision: str,
          reason: str = "", policy: str = "", model_used: str = "", masked: bool = False,
          detail: dict[str, Any] | None = None) -> str:
    init_db()
    aid = new_id("priv")
    now = utcnow()
    try:
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO privacy_audits(id,ts,requester,action,resource_type,resource_id,decision,reason,policy,"
                "model_used,masked,detail_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, now, requester, action, resource_type, resource_id, decision, reason[:300], policy,
                 model_used, 1 if masked else 0, json.dumps(detail or {}, ensure_ascii=False)[:4000], now))
    except Exception:
        pass
    return aid


def _active_grant(agent: str, resource_type: str, resource_id: str) -> str | None:
    """返回有效授权模式（allow/full/mask）或 None。"""
    init_db()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT mode, expires_at FROM privacy_grants WHERE agent=? AND resource_type=? AND resource_id=?",
            (agent, resource_type, resource_id)).fetchone()
    if not row:
        return None
    exp = row["expires_at"]
    if exp and str(exp) < now:
        return None
    mode = str(row["mode"] or "mask").lower()
    return "full" if mode in ("full", "allow") else "mask"


def guard(requester: str, resource_type: str, resource_id: str, action: str = "read",
          purpose: str = "", *, use_llm: bool = True, allow_cloud: bool = False) -> dict[str, Any]:
    """隐私裁决主入口。返回 {decision, allowed, masked, reason, policy, model_used, audit_id, info}。"""
    rt = (resource_type or "dataset").lower()
    # 兼容 dataset 与 kb 资源
    info = resource_info(rt, resource_id)
    base = {"requester": requester, "resource_type": rt, "resource_id": resource_id, "action": action}
    if info is None:
        aid = audit(requester, action, rt, resource_id, "deny", "资源不存在", "unknown_resource")
        return {**base, "decision": "deny", "allowed": False, "masked": False,
                "reason": "资源不存在或不可识别", "policy": "unknown_resource", "model_used": "", "audit_id": aid, "info": None}
    if not info.get("private"):
        aid = audit(requester, action, rt, resource_id, "allow", "公开资源", "public")
        return {**base, "decision": "allow", "allowed": True, "masked": False,
                "reason": "公开资源，直接放行", "policy": "public", "model_used": "", "audit_id": aid, "info": info}
    # 所有者在自己的机器上读取
    if requester in OWNERS:
        aid = audit(requester, action, rt, resource_id, "allow", "数据所有者本人/隐私守卫请求", "owner")
        return {**base, "decision": "allow", "allowed": True, "masked": False,
                "reason": "数据所有者本人请求", "policy": "owner", "model_used": "", "audit_id": aid, "info": info}
    textual = f"{purpose} {action}".lower()
    wants_cloud = any(h.lower() in textual for h in CLOUD_HINTS) or bool(allow_cloud)
    if wants_cloud:
        aid = audit(requester, action, rt, resource_id, "deny", "请求涉及上云/外发私有数据", "cloud_block")
        return {**base, "decision": "deny", "allowed": False, "masked": False,
                "reason": "私有数据禁止上云/外发（无论是否授权，云端调用一律拒绝）", "policy": "cloud_block",
                "model_used": "", "audit_id": aid, "info": None}
    grant = _active_grant(requester, rt, resource_id)
    if grant == "full":
        aid = audit(requester, action, rt, resource_id, "allow", "用户已显式授予 full 权限", "user_grant_full")
        return {**base, "decision": "allow", "allowed": True, "masked": False,
                "reason": "用户已显式授予 full 权限", "policy": "user_grant_full", "model_used": "", "audit_id": aid, "info": info}
    # 无 full 授权：由本地模型分析意图（只给它遮盖后的元数据）
    llm_res: dict[str, Any] | None = None
    if use_llm:
        try:
            llm_res = _llm_analyze(requester, action, purpose, info, grant)
        except Exception as e:  # noqa: BLE001
            llm_res = {"error": f"{type(e).__name__}: {str(e)[:80]}"}
    model_used = str((llm_res or {}).get("model_used") or "")
    if llm_res and llm_res.get("decision") == "deny":
        aid = audit(requester, action, rt, resource_id, "deny", llm_res.get("reason") or "本地模型判定越权",
                    "local_llm_deny", model_used, detail={"intent": "deny", "purpose": purpose[:300]})
        return {**base, "decision": "deny", "allowed": False, "masked": False,
                "reason": llm_res.get("reason") or "本地模型判定该请求越权或试图获取可识别隐私",
                "policy": "local_llm_deny", "model_used": model_used, "audit_id": aid, "info": None}
    policy = "local_llm_mask" if llm_res and llm_res.get("decision") == "mask" else (
        "fallback_mask" if (not use_llm or not llm_res or llm_res.get("error")) else "default_mask")
    # 如果请求说明里明确索要原始/可识别明细，而本地模型不可用，则保守拒绝
    if (not llm_res or llm_res.get("error")) and any(h.lower() in textual for h in SENSITIVE_HINTS):
        aid = audit(requester, action, rt, resource_id, "deny", "本地模型不可用且请求索要原始可识别信息，保守拒绝",
                    "fallback_deny_sensitive", "", detail={"purpose": purpose[:300]})
        return {**base, "decision": "deny", "allowed": False, "masked": False,
                "reason": "本地模型不可用；请求涉及原始/可识别隐私信息，按保守策略拒绝",
                "policy": "fallback_deny_sensitive", "model_used": "", "audit_id": aid, "info": None}
    masked = masked_info(info)
    reason = (llm_res or {}).get("reason") or "无 full 授权，按策略遮盖后下发"
    aid = audit(requester, action, rt, resource_id, "mask", reason, policy, model_used, masked=True,
                detail={"purpose": purpose[:300], "grant": grant or "none"})
    return {**base, "decision": "mask", "allowed": True, "masked": True, "reason": reason,
            "policy": policy, "model_used": model_used, "audit_id": aid, "info": masked}


def request_resource(requester: str, resource_type: str, resource_id: str, action: str = "read",
                     purpose: str = "", *, use_llm: bool = True, allow_cloud: bool = False) -> dict[str, Any]:
    """供其他智能体/API 申请资源：返回裁决 + 允许时下发的载荷（mask 时只给遮盖版元数据）。"""
    dec = guard(requester, resource_type, resource_id, action, purpose, use_llm=use_llm, allow_cloud=allow_cloud)
    payload: Any = None
    if dec["decision"] == "allow":
        info = resource_info(resource_type, resource_id)
        if info and info.get("type") == "dataset":
            with get_conn() as conn:
                row = conn.execute("SELECT * FROM datasets WHERE id=?", (resource_id,)).fetchone()
            payload = row_to_dict(row) if row else None
            # URL 可见性为私有时，即使数据可读也不向非所有者下发来源 URL
            if payload and requester not in OWNERS and str(payload.get("url_visibility") or "private").lower() != "public":
                payload["source_url"] = ""
        elif info and info.get("type") == "kb":
            with get_conn() as conn:
                row = conn.execute("SELECT * FROM kb_docs WHERE id=?", (resource_id,)).fetchone()
            payload = row_to_dict(row) if row else None
        else:
            payload = info
    elif dec["decision"] == "mask":
        payload = dec.get("info")
    return {"decision": dec["decision"], "allowed": dec["allowed"], "masked": dec["masked"],
            "reason": dec["reason"], "policy": dec["policy"], "model_used": dec["model_used"],
            "audit_id": dec["audit_id"], "payload": payload}


def grant(agent: str, resource_type: str, resource_id: str, mode: str = "mask",
          expires_at: str | None = None) -> dict[str, Any]:
    init_db()
    agent = str(agent or "").strip()
    if not agent:
        raise ValueError("agent 不能为空")
    m = "full" if str(mode or "mask").lower() in ("full", "allow") else "mask"
    now = utcnow()
    gid = new_id("grant")
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO privacy_grants(id,agent,resource_type,resource_id,mode,expires_at,granted_by,created_at) "
            "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(agent,resource_type,resource_id) DO UPDATE SET "
            "mode=excluded.mode, expires_at=excluded.expires_at, granted_by=excluded.granted_by, created_at=excluded.created_at",
            (gid, agent, (resource_type or "dataset").lower(), resource_id, m, expires_at, "user", now))
        row = conn.execute("SELECT * FROM privacy_grants WHERE agent=? AND resource_type=? AND resource_id=?",
                           (agent, (resource_type or "dataset").lower(), resource_id)).fetchone()
    audit("user", "grant", (resource_type or "dataset").lower(), resource_id, "allow",
          f"用户授予 {agent} 权限模式 {m}", "user_grant", detail={"agent": agent, "mode": m, "expires_at": expires_at})
    return row_to_dict(row) if row else {"agent": agent, "resource_id": resource_id, "mode": m}


def revoke(agent: str, resource_type: str, resource_id: str) -> bool:
    init_db()
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM privacy_grants WHERE agent=? AND resource_type=? AND resource_id=?",
                           (agent, (resource_type or "dataset").lower(), resource_id))
        ok = cur.rowcount > 0
    if ok:
        audit("user", "revoke", (resource_type or "dataset").lower(), resource_id, "allow",
              f"用户撤销 {agent} 的授权", "user_revoke", detail={"agent": agent})
    return ok


def list_grants(agent: str | None = None) -> list[dict[str, Any]]:
    init_db()
    q = "SELECT * FROM privacy_grants"
    args: list[Any] = []
    if agent:
        q += " WHERE agent=?"
        args.append(agent)
    q += " ORDER BY created_at DESC"
    with get_conn() as conn:
        return [row_to_dict(r) for r in conn.execute(q, args).fetchall()]


def list_audits(limit: int = 100, requester: str | None = None, decision: str | None = None) -> list[dict[str, Any]]:
    init_db()
    q = "SELECT * FROM privacy_audits WHERE 1=1"
    args: list[Any] = []
    if requester:
        q += " AND requester=?"
        args.append(requester)
    if decision:
        q += " AND decision=?"
        args.append(decision)
    q += " ORDER BY ts DESC, id DESC LIMIT ?"
    args.append(max(1, min(int(limit or 100), 500)))
    with get_conn() as conn:
        rows = []
        for r in conn.execute(q, args).fetchall():
            d = row_to_dict(r)
            try:
                d["detail"] = json.loads(d.get("detail_json") or "{}")
            except Exception:
                d["detail"] = {}
            rows.append(d)
        return rows


def status() -> dict[str, Any]:
    init_db()
    st = _llm_available()
    with get_conn() as conn:
        counts = {r["decision"]: int(r["n"]) for r in conn.execute(
            "SELECT decision, COUNT(*) AS n FROM privacy_audits GROUP BY decision").fetchall()}
        private_ds = int(conn.execute("SELECT COUNT(*) AS n FROM datasets WHERE sensitivity IS NOT NULL AND lower(sensitivity)!='public'").fetchone()["n"])
        grants = int(conn.execute("SELECT COUNT(*) AS n FROM privacy_grants").fetchone()["n"])
    return {"agent": "privacy-guard", "local_llm_available": bool(st.get("available")),
            "local_llm_state": st.get("state"), "policy": "公开资源→放行；数据所有者→放行；云端外发→拒绝；已授予 full 权限→放行；其余由本地模型判定→遮盖/拒绝；模型不可用时回退规则：遮盖，或对原始隐私请求拒绝",
            "counts": counts, "private_datasets": private_ds, "active_grants": grants,
            "engine": "local_llm" if st.get("available") else "fallback_rules"}
