"""v0.7 知识库独立页面：文档增删改/可见性/审计、报告归档可见性继承、公开/私有路由单测。"""
from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

from backend.app import api, db, kb, local_llm


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "META_DB", tmp_path / "meta.sqlite")
    db.init_db()


def _insert_dataset(monkeypatch, ds_id: str, sensitivity: str):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO datasets(id,name,description,domain,format,adapter,source,source_url,license,sensitivity,"
            "path,status,tags_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ds_id, "数据集 " + ds_id, "", "气象", "csv", "generic", "upload", "", "unknown", sensitivity,
             "data/test.csv", "ready", "[]", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"))


def test_doc_create_defaults_private_and_stats(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    d = kb.add_doc("高温笔记", "武汉 2024 年夏季高温笔记。")
    assert d["visibility"] == "private"
    st = kb.stats()
    assert st["total"] == 1 and st["private"] == 1 and st["public"] == 0
    assert st["chunks"] >= 1
    # 默认列表不含 content
    docs = kb.list_docs()
    assert docs and "content" not in docs[0]


def test_doc_visibility_change_writes_audit(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    d = kb.add_doc("规则文档", "内部规则正文，敏感内容。", tags=["内部"])
    out = kb.update_doc(d["id"], visibility="public")
    assert out["visibility"] == "public"
    assert out["tags"] == ["内部"]
    audits = kb.list_audit(limit=10)
    vis_events = [a for a in audits if a["action"] == "doc.visibility"]
    assert len(vis_events) == 1
    ev = vis_events[0]
    assert ev["doc_id"] == d["id"]
    assert ev["visibility_before"] == "private" and ev["visibility_after"] == "public"
    assert "敏感内容" not in json.dumps(ev, ensure_ascii=False)
    # 改回私有
    kb.update_doc(d["id"], visibility="private")
    assert kb.get_doc(d["id"])["visibility"] == "private"
    assert kb.stats()["public"] == 0 and kb.stats()["private"] == 1


def test_doc_content_update_rebuilds_chunks(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    d = kb.add_doc("短文档", "很短。")
    assert d["chunk_count"] == 1
    long_text = "\n\n".join(f"第 {i} 段：" + "武汉夏季高温高湿。" * 40 for i in range(5))
    out = kb.update_doc(d["id"], content=long_text, title="长文档")
    assert out["title"] == "长文档"
    assert out["chunk_count"] >= 3
    with db.get_conn() as conn:
        n = conn.execute("SELECT COUNT(*) AS n FROM kb_chunks WHERE doc_id=?", (d["id"],)).fetchone()["n"]
    assert n == out["chunk_count"]
    audits = [a for a in kb.list_audit(limit=20) if a["action"] == "doc.update"]
    assert any("content" in (a.get("detail") or {}).get("changed", []) for a in audits)
    with pytest.raises(ValueError):
        kb.update_doc(d["id"], content="   ")
    with pytest.raises(KeyError):
        kb.update_doc("missing", title="x")


def test_delete_doc_writes_audit(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    d = kb.add_doc("待删除", "正文内容。", visibility="public")
    assert kb.delete_doc(d["id"]) is True
    assert kb.get_doc(d["id"]) is None
    ev = [a for a in kb.list_audit() if a["action"] == "doc.delete"]
    assert len(ev) == 1 and ev[0]["visibility_before"] == "public"


def test_archive_report_inherits_dataset_visibility(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _insert_dataset(monkeypatch, "ds-pub", "public")
    _insert_dataset(monkeypatch, "ds-priv", "private")
    assert kb.visibility_for_dataset("ds-pub") == "public"
    assert kb.visibility_for_dataset("ds-priv") == "private"
    assert kb.visibility_for_dataset(None) == "private"
    a = kb.archive_report("公开报告", "报告正文 A。", dataset_id="ds-pub", tags=["气温"])
    b = kb.archive_report("私有报告", "报告正文 B。", dataset_id="ds-priv")
    assert a["visibility"] == "public"
    assert b["visibility"] == "private"
    assert a["owner"] == "system"


def test_retrieve_has_private_and_public(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    kb.add_doc("公开文档", "武汉 2024 夏季高温特征：最高气温 38.6 度，7 月下旬最热。", visibility="public")
    kb.add_doc("私有文档", "武汉站点私有明细：观测记录与站点坐标，仅本地可用。", visibility="private")
    r = kb.retrieve("武汉 夏季 高温 站点", top_k=5)
    assert r["has_private"] is True and r["has_public"] is True
    r2 = kb.retrieve("最高气温 38.6 特征", top_k=5)
    assert r2["has_public"] is True and r2["has_private"] is False


def test_ask_public_only_uses_cloud_first(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    kb.add_doc("公开文档", "武汉 2024 夏季高温特征：最高气温 38.6 度，7 月下旬最热。", visibility="public")
    seen = {}

    def fake_chat(task, messages, **kw):
        seen.update(kw)
        return {"text": "公开回答", "backend": "cloud", "model": "cloud-m"}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    res = kb.ask("夏季高温特征 最高气温", allow_llm=True)
    assert seen["sensitive"] is False and seen["allow_cloud"] is True
    assert res["route"] == "cloud_first" and res["sensitive"] is False
    assert res["backend"] == "cloud" and res["answer"] == "公开回答"
    # 带对话历史 → 只走本地
    res2 = kb.ask("夏季高温特征 最高气温", history=[{"role": "user", "content": "继续"}], allow_llm=True)
    assert res2["route"] == "local_only" and res2["sensitive"] is True
    assert seen["sensitive"] is True and seen["allow_cloud"] is False


def test_ask_private_hit_only_local_and_fallback(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    kb.add_doc("私有文档", "武汉站点私有明细：观测记录与站点坐标，仅本地可用。", visibility="private")
    kb.add_doc("公开文档", "武汉 2024 夏季高温特征：最高气温 38.6 度。", visibility="public")
    seen = {}

    def fake_chat(task, messages, **kw):
        seen.update(kw)
        return {"text": "本地回答", "backend": "local", "model": "spark"}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    res = kb.ask("站点私有明细 观测记录 坐标", allow_llm=True)
    assert seen["sensitive"] is True and seen["allow_cloud"] is False
    assert res["route"] == "local_only" and res["private_context"] is True
    assert res["backend"] == "local"

    def down(*a, **k):
        raise local_llm.LLMUnavailable("本地模型未加载", kind="not_loaded")

    monkeypatch.setattr(local_llm, "chat", down)
    res2 = kb.ask("站点私有明细 观测记录 坐标", allow_llm=True)
    assert res2["backend"] == "extractive"
    assert "回退抽取式" in res2["fallback"]
    # 未命中
    res3 = kb.ask("完全无关的占位问题 xyzzy", allow_llm=True)
    assert res3["hits"] == 0 and "未命中" in res3["fallback"]


def test_summarize_sensitive_flag_and_fallback(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    seen = {}

    def fake_chat(task, messages, **kw):
        seen.update(kw)
        return {"text": "摘要结果", "backend": "cloud", "model": "cloud-m"}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    out = kb.summarize_text("# 标题\n内容", allow_llm=True, sensitive=False)
    assert seen["sensitive"] is False and seen["allow_cloud"] is True
    assert out["backend"] == "cloud" and out["sensitive"] is False
    out2 = kb.summarize_text("# 标题\n内容", allow_llm=True, sensitive=True)
    assert seen["sensitive"] is True and seen["allow_cloud"] is False
    assert out2["sensitive"] is True


def test_similar_tasks_local_only(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO tasks(id,title,question,status,stage,result_json,created_at) VALUES(?,?,?,?,?,?,?)",
            ("t1", "武汉 2024 年夏季高温过程分析", "分析武汉 2024 夏季高温", "completed", "done",
             json.dumps({"summary": "武汉 2024 年高温过程持续多日"}), "2026-01-01T00:00:00+00:00"))
    seen = {}

    def fake_chat(task, messages, **kw):
        seen.update(kw)
        return {"text": "可复用高温分析流程", "backend": "local", "model": "spark"}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    res = kb.similar_tasks("武汉 2024 夏季高温分析", allow_llm=True)
    assert res["hits"] and res["hits"][0]["task_id"] == "t1"
    assert seen["sensitive"] is True and seen["allow_cloud"] is False
    assert res["backend"] == "local" and "高温分析" in res["summary"]


def test_api_kb_validation_and_summarize_sensitivity(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as ei:
        api.kb_doc_add({"title": "x", "content": "  "})
    assert ei.value.status_code == 400
    with pytest.raises(HTTPException) as ei:
        api.kb_doc_add({"title": "x", "content": "y", "visibility": "secret"})
    assert ei.value.status_code == 400
    with pytest.raises(HTTPException) as ei:
        api.kb_doc_update("nope", {"title": "x"})
    assert ei.value.status_code == 404
    with pytest.raises(HTTPException) as ei:
        api.kb_doc_update("nope", {"visibility": "weird"})
    assert ei.value.status_code == 400
    d = kb.add_doc("私有笔记", "私有内容", visibility="private")
    seen = {}

    def fake_chat(task, messages, **kw):
        seen.update(kw)
        return {"text": "ok", "backend": "local", "model": "m"}

    monkeypatch.setattr(local_llm, "chat", fake_chat)
    api.kb_summarize({"doc_id": d["id"]})
    assert seen["sensitive"] is True and seen["allow_cloud"] is False
    d2 = kb.add_doc("公开笔记", "公开内容", visibility="public")
    api.kb_summarize({"doc_id": d2["id"]})
    assert seen["sensitive"] is False and seen["allow_cloud"] is True
