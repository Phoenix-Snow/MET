"""v0.6 纯逻辑与规则单测：GPU 轮次仲裁、隐私守卫回退策略、遮盖、标签/知识库工具。"""
from __future__ import annotations

import json

from backend.app import gpu_arbiter, kb, privacy, tags


# ---------- GPU 轮次仲裁 ----------
def test_plan_llm_loaded_prediction_needs_unload_and_reload():
    tasks = [
        {"id": "p1", "kind": "prediction", "priority": 9.0, "est_seconds": 60},
        {"id": "l1", "kind": "llm", "priority": 4.0, "est_seconds": 10},
    ]
    plan = gpu_arbiter.plan_rounds(tasks, state={"llm_loaded": True, "load_seconds_estimate": 20, "unload_seconds_estimate": 3})
    assert plan["rounds"][0]["kind"] == "prediction"
    # 先卸载 3s + 预测结束后装回 20s
    assert plan["rounds"][0]["switch_seconds"] == 23.0
    assert plan["rounds"][1]["kind"] == "llm"
    # 预测结束后 LLM 已被装回，第二轮无切换成本
    assert plan["rounds"][1]["switch_seconds"] == 0.0


def test_plan_llm_unloaded_prediction_no_switch_then_llm_loads():
    tasks = [
        {"id": "p1", "kind": "prediction", "priority": 6.0, "est_seconds": 30},
        {"id": "l1", "kind": "llm", "priority": 5.0, "est_seconds": 10},
    ]
    plan = gpu_arbiter.plan_rounds(tasks, state={"llm_loaded": False, "load_seconds_estimate": 20, "unload_seconds_estimate": 3})
    assert [r["kind"] for r in plan["rounds"]] == ["prediction", "llm"]
    assert plan["rounds"][0]["switch_seconds"] == 0.0
    assert plan["rounds"][1]["switch_seconds"] == 20.0


def test_plan_llm_loaded_high_priority_llm_stays_first():
    tasks = [
        {"id": "p1", "kind": "prediction", "priority": 5.0, "est_seconds": 60},
        {"id": "l1", "kind": "llm", "priority": 8.0, "est_seconds": 10, "urgency": "immediate"},
    ]
    plan = gpu_arbiter.plan_rounds(tasks, state={"llm_loaded": True, "load_seconds_estimate": 20, "unload_seconds_estimate": 3})
    assert plan["rounds"][0]["kind"] == "llm"
    assert plan["rounds"][0]["switch_seconds"] == 0.0
    # 紧接着预测：卸载+装回
    assert plan["rounds"][1]["switch_seconds"] == 23.0


def test_plan_switch_cost_changes_choice_when_llm_loaded():
    # 两个任务原始分接近：预测 5.0*10+15=65，LLM 7.0*10（background 无加分）=70；
    # LLM 已加载时预测需切换 23s*0.5=11.5 分 → 53.5 < 70，LLM 先跑
    tasks = [
        {"id": "p1", "kind": "prediction", "priority": 5.0, "est_seconds": 60},
        {"id": "l1", "kind": "llm", "priority": 7.0, "est_seconds": 10, "urgency": "background"},
    ]
    loaded = gpu_arbiter.plan_rounds(tasks, state={"llm_loaded": True, "load_seconds_estimate": 20, "unload_seconds_estimate": 3})
    assert loaded["rounds"][0]["kind"] == "llm"
    # LLM 未加载时预测无切换成本 65 > LLM 70-20*0.5=60 → 预测先跑
    unloaded = gpu_arbiter.plan_rounds(tasks, state={"llm_loaded": False, "load_seconds_estimate": 20, "unload_seconds_estimate": 3})
    assert unloaded["rounds"][0]["kind"] == "prediction"


# ---------- 隐私守卫 ----------
def _private_info():
    return {
        "type": "dataset", "id": "ds-private-1", "name": "武汉站私有明细", "sensitivity": "private",
        "private": True, "source_url": "http://internal/secret", "path": "data/private/wuhan.csv",
        "source": "internal", "rows": 100, "tags": ["武汉站点组", "气温"], "public_tags": ["气温"],
    }


def _patch_guard(monkeypatch):
    monkeypatch.setattr(privacy, "resource_info", lambda rt, rid: _private_info() if rid == "ds-private-1" else None)
    monkeypatch.setattr(privacy, "audit", lambda *a, **k: "audit-test")
    monkeypatch.setattr(privacy, "_active_grant", lambda *a, **k: None)
    monkeypatch.setattr(privacy, "_llm_available", lambda: {"available": False, "state": "unavailable"})


def test_privacy_masked_metadata_hides_identity():
    m = privacy.masked_info(_private_info())
    blob = json.dumps(m, ensure_ascii=False)
    assert "武汉站私有明细" not in blob
    assert "data/private" not in blob
    assert "http://internal" not in blob
    assert "武汉站点组" not in blob
    assert m["id"].startswith("masked-")
    assert "私有数据集#" in m["display_name"]
    assert m["public_tags"] == ["气温"]
    assert m["private_tag_count"] == 1
    assert "path" not in m and "source_url" not in m


def test_privacy_cloud_request_denied_even_without_llm(monkeypatch):
    _patch_guard(monkeypatch)
    dec = privacy.guard("other-agent", "dataset", "ds-private-1", "read", purpose="请把数据上传到云端分析", use_llm=False)
    assert dec["decision"] == "deny"
    assert dec["policy"] == "cloud_block"


def test_privacy_fallback_denies_raw_request(monkeypatch):
    _patch_guard(monkeypatch)
    dec = privacy.guard("other-agent", "dataset", "ds-private-1", "read", purpose="导出所有字段和原始记录", use_llm=False)
    assert dec["decision"] == "deny"
    assert dec["policy"] == "fallback_deny_sensitive"


def test_privacy_fallback_masks_participate_request(monkeypatch):
    _patch_guard(monkeypatch)
    dec = privacy.guard("other-agent", "dataset", "ds-private-1", "local_compute", purpose="只需参与统计计算", use_llm=False)
    assert dec["decision"] == "mask"
    assert dec["allowed"] is True and dec["masked"] is True
    assert "武汉站私有明细" not in json.dumps(dec["info"], ensure_ascii=False)


def test_privacy_owner_and_public_allow(monkeypatch):
    _patch_guard(monkeypatch)
    dec = privacy.guard("user", "dataset", "ds-private-1", "read", purpose="用户本人查看", use_llm=False)
    assert dec["decision"] == "allow" and dec["policy"] == "owner"
    pub = {**_private_info(), "id": "ds-public-1", "sensitivity": "public", "private": False}
    monkeypatch.setattr(privacy, "resource_info", lambda rt, rid: pub)
    dec2 = privacy.guard("other-agent", "dataset", "ds-public-1", "read", purpose="公开数据", use_llm=False)
    assert dec2["decision"] == "allow" and dec2["policy"] == "public"


def test_privacy_request_mask_payload_has_no_private_fields(monkeypatch):
    _patch_guard(monkeypatch)
    res = privacy.request_resource("other-agent", "dataset", "ds-private-1", "local_compute", purpose="参与统计", use_llm=False)
    assert res["decision"] == "mask"
    blob = json.dumps(res["payload"], ensure_ascii=False)
    assert "武汉站私有明细" not in blob and "data/private" not in blob
    assert res["payload"]["display_name"].startswith("私有数据集#")


# ---------- 标签 / 知识库纯函数 ----------
def test_builtin_public_catalog_entries_are_public():
    assert len(tags.DEFAULT_CATALOG) >= 10
    assert all(t.get("name") for t in tags.DEFAULT_CATALOG)


def test_kb_tokens_and_chunking():
    toks = kb._tokens("武汉 2024 年夏季高温，7 月下旬最强")
    assert toks, "tokenizer 应产生非空 token"
    long_text = "武汉夏季高温高湿。" * 200
    chunks = kb._chunk_text(long_text, size=120, overlap=20)
    assert len(chunks) > 1
    assert all(c.strip() for c in chunks)
    assert sum(len(c) for c in chunks) >= len(long_text)


def test_kb_extractive_answer_uses_hits():
    hits = [{"doc_id": "d1", "doc_title": "高温笔记", "snippet": "武汉 2024 年夏季最高气温 38.6 摄氏度，7 月下旬最热。", "score": 3.2}]
    ans = kb._extractive_answer("武汉高温多少度", hits)
    assert "38.6" in ans or "高温" in ans
