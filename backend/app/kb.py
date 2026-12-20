"""v0.7 知识库、报告摘要与历史任务相似检索。

- 知识文档带公开/私有标签（visibility='public' | 'private'），上传默认私有，创建后可在知识库页面修改并留审计。
- 路由：命中的文档全是公开文档（且无对话历史）→ 云端优先、本地兜底；命中任何私有文档或有历史 →
  只能走本地模型，本地不可用时回退抽取式；抽取式始终可用（无模型）。
- 检索：对中文按字符 bigram、对英文/数字按词切分，简单 TF 打分 + 标题/标签加权。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from typing import Any

from . import local_llm
from .db import get_conn, init_db, new_id, row_to_dict, utcnow

_WORD_RE = re.compile(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]")


def _tokens(text: str) -> list[str]:
    s = (text or "").lower()
    raw = _WORD_RE.findall(s)
    out: list[str] = []
    han: list[str] = []
    for t in raw:
        if "\u4e00" <= t <= "\u9fff":
            han.append(t)
        else:
            if han:
                out.extend(_han_tokens(han))
                han = []
            if len(t) >= 1:
                out.append(t)
    if han:
        out.extend(_han_tokens(han))
    return out


def _han_tokens(chars: list[str]) -> list[str]:
    if len(chars) == 1:
        return chars
    return ["".join(chars[i:i + 2]) for i in range(len(chars) - 1)]


def _chunk_text(text: str, size: int = 700, overlap: int = 80) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=#|\d+\.|[-*]\s)", text) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for p in paras:
        if len(cur) + len(p) + 1 <= size:
            cur = (cur + "\n" + p).strip()
        else:
            if cur:
                chunks.append(cur)
            while len(p) > size:
                chunks.append(p[:size])
                p = p[max(0, size - overlap):]
            cur = p
    if cur:
        chunks.append(cur)
    # 单段长文
    final: list[str] = []
    for c in chunks:
        if len(c) > size * 1.6:
            i = 0
            while i < len(c):
                final.append(c[i:i + size])
                i += size - overlap
        else:
            final.append(c)
    return final


def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _norm_vis(visibility: str | None) -> str:
    return "public" if str(visibility or "private").strip().lower() == "public" else "private"


def _audit(action: str, *, doc_id: str | None = None, actor: str = "user", visibility_before: str | None = None,
           visibility_after: str | None = None, detail: dict[str, Any] | None = None, conn: Any = None) -> None:
    """写知识库管理审计（不记录正文）。conn 传入时复用同一事务。"""
    now = utcnow()
    sql = ("INSERT INTO kb_audit(ts,actor,action,doc_id,visibility_before,visibility_after,detail_json,created_at) "
           "VALUES(?,?,?,?,?,?,?,?)")
    params = (now, actor or "user", action, doc_id, visibility_before, visibility_after,
              json.dumps(detail or {}, ensure_ascii=False), now)
    if conn is not None:
        conn.execute(sql, params)
        return
    init_db()
    with get_conn() as c:
        c.execute(sql, params)


def list_audit(limit: int = 50) -> list[dict[str, Any]]:
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM kb_audit ORDER BY id DESC LIMIT ?",
                            (max(1, min(int(limit or 50), 200)),)).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = row_to_dict(r)
        det = d.get("detail")
        if not isinstance(det, dict):
            try:
                det = json.loads(d.get("detail_json") or "{}")
            except Exception:
                det = {}
        d["detail"] = det
        d.pop("detail_json", None)
        out.append(d)
    return out


def stats() -> dict[str, Any]:
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT visibility, COUNT(*) AS n, COALESCE(SUM(chunk_count),0) AS chunks FROM kb_docs GROUP BY visibility"
        ).fetchall()
    total = public = private = chunks = 0
    for r in rows:
        n = int(r["n"] or 0)
        total += n
        if r["visibility"] == "public":
            public += n
        else:
            private += n
        chunks += int(r["chunks"] or 0)
    return {"total": total, "public": public, "private": private, "chunks": chunks}


def visibility_for_dataset(dataset_id: str | None) -> str:
    """报告/派生文档继承数据集分类：只有数据集显式 public 才 public，否则 private。"""
    if not dataset_id:
        return "private"
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT sensitivity FROM datasets WHERE id=?", (dataset_id,)).fetchone()
    return "public" if row and str(row["sensitivity"] or "") == "public" else "private"


def add_doc(title: str, content: str, *, dataset_id: str | None = None, visibility: str = "private",
            tags: list[str] | None = None, owner: str = "user", source: str = "manual") -> dict[str, Any]:
    init_db()
    title = (title or "").strip()[:200] or "未命名文档"
    content = content or ""
    if not content.strip():
        raise ValueError("知识库文档内容不能为空")
    sha = _sha(title + "\n" + content)
    vis = _norm_vis(visibility)
    tag_list = [str(t).strip() for t in (tags or []) if str(t).strip()]
    now = utcnow()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM kb_docs WHERE sha256=? AND title=?", (sha, title)).fetchone()
        if row:
            return {**row_to_dict(row), "reused": True, "source": source}
        did = new_id("kb")
        chunks = _chunk_text(content)
        conn.execute(
            "INSERT INTO kb_docs(id,title,content,dataset_id,visibility,tags_json,sha256,chunk_count,owner,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (did, title, content, dataset_id, vis, json.dumps(tag_list, ensure_ascii=False), sha, len(chunks), owner, now, now))
        for i, c in enumerate(chunks):
            conn.execute("INSERT INTO kb_chunks(doc_id,seq,text,created_at) VALUES(?,?,?,?)", (did, i, c, now))
        _audit("doc.create", doc_id=did, actor=owner, visibility_after=vis,
               detail={"source": source, "title": title, "dataset_id": dataset_id, "chunks": len(chunks)},
               conn=conn)
    return {"id": did, "title": title, "visibility": vis, "chunk_count": len(chunks), "tags": tag_list,
            "dataset_id": dataset_id, "owner": owner, "sha256": sha, "created_at": now, "reused": False}


def list_docs(limit: int = 100, include_content: bool = False, visibility: str | None = None) -> list[dict[str, Any]]:
    init_db()
    sql = "SELECT * FROM kb_docs"
    args: list[Any] = []
    if visibility in ("public", "private"):
        sql += " WHERE visibility=?"
        args.append(visibility)
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(max(1, min(limit, 500)))
    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        d = row_to_dict(r)
        if not include_content:
            d.pop("content", None)
        tags = d.get("tags")
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except Exception:
                tags = []
        if not isinstance(tags, list):
            tags = []
        d["tags"] = tags
        out.append(d)
    return out


def get_doc(doc_id: str) -> dict[str, Any] | None:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM kb_docs WHERE id=?", (doc_id,)).fetchone()
    if not row:
        return None
    d = row_to_dict(row)
    tags = d.get("tags")
    if isinstance(tags, str):
        try:
            tags = json.loads(tags)
        except Exception:
            tags = []
    if not isinstance(tags, list):
        tags = []
    d["tags"] = tags
    return d


def delete_doc(doc_id: str) -> bool:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT id, title, visibility FROM kb_docs WHERE id=?", (doc_id,)).fetchone()
        if not row:
            return False
        cur = conn.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
        conn.execute("DELETE FROM kb_chunks WHERE doc_id=?", (doc_id,))
        _audit("doc.delete", doc_id=doc_id, actor="user", visibility_before=row["visibility"],
               detail={"title": row["title"]}, conn=conn)
        return cur.rowcount > 0


def update_doc(doc_id: str, *, title: str | None = None, content: str | None = None,
               visibility: str | None = None, tags: list[str] | None = None,
               actor: str = "user") -> dict[str, Any]:
    """修改文档标题/正文/可见性/标签；内容变化时重新分块；写审计。文档不存在抛 KeyError。"""
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM kb_docs WHERE id=?", (doc_id,)).fetchone()
        if not row:
            raise KeyError(doc_id)
        cur = row_to_dict(row)
        new_title = cur["title"] if title is None else ((title or "").strip()[:200] or cur["title"])
        new_content = cur["content"] if content is None else (content or "")
        if not new_content.strip():
            raise ValueError("知识库文档内容不能为空")
        new_vis = cur["visibility"] if visibility is None else _norm_vis(visibility)
        prev_tags = cur.get("tags")
        if isinstance(prev_tags, str):
            try:
                prev_tags = json.loads(prev_tags)
            except Exception:
                prev_tags = []
        if not isinstance(prev_tags, list):
            prev_tags = []
        if tags is None:
            tag_list = prev_tags
        else:
            tag_list = [str(t).strip() for t in tags if str(t).strip()]
        text_changed = new_content != cur["content"] or new_title != cur["title"]
        sha = _sha(new_title + "\n" + new_content) if text_changed else cur["sha256"]
        chunks = _chunk_text(new_content) if text_changed else None
        now = utcnow()
        conn.execute(
            "UPDATE kb_docs SET title=?, content=?, visibility=?, tags_json=?, sha256=?, chunk_count=?, updated_at=? WHERE id=?",
            (new_title, new_content, new_vis, json.dumps(tag_list, ensure_ascii=False), sha,
             (len(chunks) if chunks is not None else cur["chunk_count"]), now, doc_id))
        if chunks is not None:
            conn.execute("DELETE FROM kb_chunks WHERE doc_id=?", (doc_id,))
            for i, c in enumerate(chunks):
                conn.execute("INSERT INTO kb_chunks(doc_id,seq,text,created_at) VALUES(?,?,?,?)", (doc_id, i, c, now))
        changed: list[str] = []
        if new_title != cur["title"]:
            changed.append("title")
        if new_content != cur["content"]:
            changed.append("content")
        if new_vis != cur["visibility"]:
            changed.append("visibility")
        if tag_list != prev_tags:
            changed.append("tags")
        action = "doc.visibility" if changed == ["visibility"] else "doc.update"
        _audit(action, doc_id=doc_id, actor=actor, visibility_before=cur["visibility"], visibility_after=new_vis,
               detail={"changed": changed, "title": new_title}, conn=conn)
    out = get_doc(doc_id) or {}
    out["updated"] = True
    return out


def archive_report(title: str, content: str, *, dataset_id: str | None = None, tags: list[str] | None = None,
                   source: str = "report", visibility: str | None = None) -> dict[str, Any]:
    """把完成的分析/预测报告确定性归档进知识库；可见性继承来源数据集（仅显式 public 才公开）。"""
    vis = visibility if visibility in ("public", "private") else visibility_for_dataset(dataset_id)
    return add_doc(title or "报告归档", content, dataset_id=dataset_id, visibility=vis, tags=tags,
                   owner="system", source=source)


def _search_chunks(query: str, top_k: int = 5, doc_ids: list[str] | None = None) -> list[dict[str, Any]]:
    init_db()
    q_tokens = Counter(_tokens(query))
    if not q_tokens:
        return []
    sql = ("SELECT c.id, c.doc_id, c.seq, c.text, d.title, d.visibility, d.tags_json, d.dataset_id "
           "FROM kb_chunks c JOIN kb_docs d ON d.id=c.doc_id")
    args: list[Any] = []
    if doc_ids:
        marks = ",".join("?" for _ in doc_ids)
        sql += f" WHERE c.doc_id IN ({marks})"
        args.extend(doc_ids)
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    if not rows:
        return []
    docs_tokens = [Counter(_tokens(r["text"])) for r in rows]
    n = len(rows)
    df: Counter = Counter()
    for dt in docs_tokens:
        for t in dt:
            df[t] += 1
    scored: list[tuple[float, dict[str, Any]]] = []
    for r, dt in zip(rows, docs_tokens):
        dl = sum(dt.values()) or 1
        score = 0.0
        for t, qn in q_tokens.items():
            tf = dt.get(t, 0)
            if not tf:
                continue
            idf = math.log(1.0 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += qn * (1.0 + math.log(tf)) * idf
        title_tokens = Counter(_tokens(r.get("title") or ""))
        score += 1.5 * sum(1 for t in q_tokens if t in title_tokens)
        try:
            tag_tokens = Counter(_tokens(" ".join(json.loads(r.get("tags_json") or "[]"))))
            score += 1.2 * sum(1 for t in q_tokens if t in tag_tokens)
        except Exception:
            pass
        if score > 0:
            scored.append((score / math.log(2 + dl / 200.0), r))
    scored.sort(key=lambda x: -x[0])
    out = []
    for sc, r in scored[:max(1, top_k)]:
        # 取命中词做轻量高亮片段
        snippet = r["text"]
        if len(snippet) > 500:
            snippet = snippet[:500] + "…"
        out.append({"chunk_id": r["id"], "doc_id": r["doc_id"], "doc_title": r["title"], "seq": r["seq"],
                    "snippet": snippet, "score": round(float(sc), 3), "visibility": r["visibility"]})
    return out


_EXTRACTIVE_STOP = set("的了是在和与及或对用户数据气象系统分析报告可以需要提供问题进行一个如下以及其这那中上下通过")


def _extractive_answer(question: str, hits: list[dict[str, Any]]) -> str:
    if not hits:
        return "未在知识库中检索到与问题相关的内容。"
    q_tokens = set(_tokens(question))
    best = hits[0]
    sents = [s.strip() for s in re.split(r"[。！？!?\n]+", best["snippet"]) if s.strip()]
    if not sents:
        sents = [best["snippet"]]
    ranked = sorted(sents, key=lambda s: -sum(1 for t in q_tokens if t in s.lower()))
    picked = "。".join(ranked[:2])[:300]
    src = "；".join(f"[{i + 1}] {h['doc_title']}（相关度 {h['score']}）" for i, h in enumerate(hits[:3]))
    return f"（模型不可用，采用抽取式回答）\n{picked}。\n\n参考来源：{src}"


def _llm_answer(question: str, hits: list[dict[str, Any]], history: list[dict[str, str]] | None = None,
                *, sensitive: bool = True) -> dict[str, Any]:
    ctx_parts = []
    for i, h in enumerate(hits[:6], 1):
        ctx_parts.append(f"[{i}] 文档《{h['doc_title']}》片段：\n{h['snippet']}")
    context = "\n\n".join(ctx_parts) or "（无检索结果）"
    messages = [
        {"role": "system", "content": "你是知识库问答助手。只能依据给定片段回答；片段不足时明确说「知识库中没有足够信息」。"
                                       "回答末尾列出引用的片段编号，如 [1][2]。不得编造，不得泄露与问题无关的内容。"},
        {"role": "user", "content": f"知识库片段：\n{context}\n\n问题：{question}"},
    ]
    if history:
        for m in history[-6:]:
            if m.get("role") in ("user", "assistant") and m.get("content"):
                messages.insert(-1, {"role": m["role"], "content": str(m["content"])[:1200]})
    return local_llm.chat("kb.qa", messages, sensitive=bool(sensitive), allow_cloud=not sensitive,
                          max_tokens=800, timeout=90, temperature=0.2)


def retrieve(question: str, *, top_k: int = 5, doc_ids: list[str] | None = None) -> dict[str, Any]:
    """检索知识库片段并判定是否含私有内容。"""
    question = (question or "").strip()
    hits = _search_chunks(question, top_k=top_k, doc_ids=doc_ids) if question else []
    has_private = any(str(h.get("visibility") or "private") != "public" for h in hits)
    has_public = any(str(h.get("visibility") or "private") == "public" for h in hits)
    return {"question": question, "hits": hits, "has_private": has_private, "has_public": has_public}


def ask(question: str, *, top_k: int = 5, doc_ids: list[str] | None = None,
        history: list[dict[str, str]] | None = None, allow_llm: bool = True) -> dict[str, Any]:
    """知识库问答：检索 + 模型生成；命中全公开且无历史的公开问题可云端优先，含私有内容只走本地/抽取式。"""
    question = (question or "").strip()
    if not question:
        raise ValueError("问题不能为空")
    hits = _search_chunks(question, top_k=top_k, doc_ids=doc_ids)
    private_context = any(str(h.get("visibility") or "private") != "public" for h in hits)
    sensitive = private_context or bool(history)
    route = "local_only" if sensitive else "cloud_first"
    backend = "extractive"
    model = ""
    fallback = ""
    answer = ""
    if allow_llm and hits:
        try:
            res = _llm_answer(question, hits, history, sensitive=sensitive)
            answer = str(res.get("text") or "").strip()
            backend = str(res.get("backend") or ("local" if sensitive else "cloud"))
            model = str(res.get("model") or "")
        except local_llm.LLMUnavailable as e:
            fallback = f"模型不可用（{e}），已回退抽取式"
            answer = _extractive_answer(question, hits)
        except Exception as e:  # noqa: BLE001
            fallback = f"{type(e).__name__}: {str(e)[:120]}，已回退抽取式"
            answer = _extractive_answer(question, hits)
    else:
        if not hits:
            fallback = "未命中知识库片段"
        elif not allow_llm:
            fallback = "未使用模型"
        answer = _extractive_answer(question, hits)
    return {"question": question, "answer": answer or "未检索到相关内容", "backend": backend, "model": model,
            "fallback": fallback, "sources": hits, "hits": len(hits), "local_only": sensitive,
            "sensitive": sensitive, "route": route, "private_context": private_context}


def summarize_text(text: str, *, kind: str = "report", max_tokens: int = 600, allow_llm: bool = True,
                   sensitive: bool = True) -> dict[str, Any]:
    """生成摘要：私有/未标注内容只走本地；公开内容云端优先、本地兜底；失败回退抽取式。"""
    text = (text or "").strip()
    if not text:
        return {"summary": "", "backend": "empty", "model": "", "fallback": "空内容"}
    fallback = ""
    if allow_llm:
        try:
            res = local_llm.chat(f"{kind}.summary", [
                {"role": "system", "content": "你是报告摘要助手。请用中文生成 150-300 字的要点式摘要（3-6 条），"
                                               "保留关键数值、结论与限制条件；只依据给定报告，不编造。只输出摘要正文。"},
                {"role": "user", "content": f"报告内容：\n{text[:12000]}"},
            ], sensitive=bool(sensitive), allow_cloud=not sensitive,
               max_tokens=max_tokens, timeout=90, temperature=0.2)
            summary = str(res.get("text") or "").strip()
            if summary:
                return {"summary": summary, "backend": res.get("backend") or ("local" if sensitive else "cloud"),
                        "model": res.get("model") or "", "fallback": "", "sensitive": bool(sensitive)}
            fallback = "模型返回空摘要，已回退抽取式"
        except local_llm.LLMUnavailable as e:
            fallback = f"模型不可用（{e}），已回退抽取式"
        except Exception as e:  # noqa: BLE001
            fallback = f"{type(e).__name__}: {str(e)[:120]}，已回退抽取式"
    else:
        fallback = "未使用模型，采用抽取式摘要"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    heads = [ln.lstrip("# ").strip() for ln in lines if ln.startswith("#")][:8]
    bullets = [ln for ln in lines if ln.startswith(("- ", "* "))][:6]
    if not bullets:
        sents = [s.strip() for s in re.split(r"[。！？\n]+", text) if len(s.strip()) >= 12]
        bullets = sents[:5]
    parts = []
    if heads:
        parts.append("**结构要点**：" + "；".join(heads[:5]))
    if bullets:
        parts.append("**关键内容**：\n" + "\n".join(f"- {b[:140]}" for b in bullets[:5]))
    return {"summary": "\n".join(parts) or text[:300], "backend": "extractive", "model": "", "fallback": fallback,
            "sensitive": bool(sensitive)}


def _task_text(row: dict[str, Any]) -> str:
    parts = [str(row.get("title") or ""), str(row.get("question") or "")]
    try:
        res = row.get("result")
        if not isinstance(res, dict):
            res = json.loads(row.get("result_json") or "{}")
        if isinstance(res, dict):
            parts.append(str(res.get("summary") or ""))
            parts.append(str(res.get("answer") or ""))
    except Exception:
        pass
    return " ".join(p for p in parts if p)


def similar_tasks(query: str, *, top_k: int = 5, exclude_id: str | None = None,
                  allow_llm: bool = True, history: list[dict[str, str]] | None = None,
                  mode: str = "auto") -> dict[str, Any]:
    """历史任务相似检索：本地检索 + 可选本地模型重排/复用建议。"""
    query = (query or "").strip()
    init_db()
    with get_conn() as conn:
        rows = [row_to_dict(r) for r in conn.execute(
            "SELECT id,title,question,status,stage,result_json,created_at FROM tasks ORDER BY created_at DESC LIMIT 300").fetchall()]
    q_tokens = Counter(_tokens(query))
    n = len(rows) or 1
    scored: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        if exclude_id and r["id"] == exclude_id:
            continue
        tt = Counter(_tokens(_task_text(r)))
        if not tt:
            continue
        score = 0.0
        for tok, qn in q_tokens.items():
            tf = tt.get(tok, 0)
            if tf:
                score += qn * (1.0 + math.log(tf))
        if score > 0:
            scored.append((score / math.sqrt(sum(tt.values()) + 1), r))
    scored.sort(key=lambda x: -x[0])
    hits = []
    for sc, r in scored[:max(1, top_k)]:
        hits.append({"task_id": r["id"], "title": r["title"], "question": r["question"], "status": r["status"],
                     "score": round(float(sc), 3), "created_at": r["created_at"], "snippet": _task_text(r)[:200]})
    backend = "token-overlap"
    model = ""
    fallback = ""
    summary = ""
    if allow_llm and hits and mode != "local":
        try:
            res = local_llm.chat("task.similar", [
                {"role": "system", "content": "你是历史任务相似检索助手。根据候选任务列表，给出哪些历史任务与当前问题最相似、"
                                               "可复用什么结论或做法。只依据候选，不编造；用 2-4 条要点回答。"},
                {"role": "user", "content": "当前问题：" + query + "\n候选任务：\n" + "\n".join(
                    f"[{i + 1}] {h['task_id']} | {h['title']} | {h['snippet']}" for i, h in enumerate(hits))},
            ], sensitive=True, allow_cloud=False, max_tokens=400, timeout=60, temperature=0.2)
            summary = str(res.get("text") or "").strip()
            backend = "local"
            model = str(res.get("model") or "")
        except Exception as e:  # noqa: BLE001
            fallback = f"{type(e).__name__}: {str(e)[:120]}；仅返回检索结果"
    return {"query": query, "hits": hits, "count": len(hits), "backend": backend, "model": model,
            "fallback": fallback, "summary": summary, "local_only": True}
