"""v0.6 数据集信息编辑（标签 / 备注 / URL / URL可见性）单测。"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from backend.app import api, db, tags


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "META_DB", tmp_path / "meta.sqlite")
    db.init_db()
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO datasets(id,name,description,domain,format,adapter,source,source_url,license,sensitivity,"
            "path,status,tags_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("ds-test", "测试数据集", "旧备注", "气象", "csv", "generic", "upload", "https://old.example/x",
             "unknown", "private", "data/test.csv", "ready", "[]",
             "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"))


def test_dataset_meta_update_changes_all_fields(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    out = api.dataset_meta_update("ds-test", {
        "tag": "public", "note": "新备注", "url": "https://example.com/data", "url_visibility": "public"})
    ds = out["dataset"]
    assert ds["sensitivity"] == "public"
    assert ds["description"] == "新备注"
    assert ds["source_url"] == "https://example.com/data"
    assert ds["url_visibility"] == "public"
    links = tags.dataset_tags("ds-test")
    assert any(x["name"] == "公开" and x["visibility"] == "public" for x in links)
    assert all(x["name"] != "私有" for x in links)


def test_dataset_meta_update_rejects_bad_url(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as ei:
        api.dataset_meta_update("ds-test", {"url": "javascript:alert(1)"})
    assert ei.value.status_code == 400


def test_dataset_meta_update_toggles_tag_back_to_private(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    api.dataset_meta_update("ds-test", {"tag": "public"})
    api.dataset_meta_update("ds-test", {"tag": "private"})
    ds = api.dataset_meta_update("ds-test", {"note": "再次更新"})["dataset"]
    assert ds["sensitivity"] == "private"
    assert ds["description"] == "再次更新"
    links = tags.dataset_tags("ds-test")
    assert {x["name"] for x in links} == {"私有"}


def test_dataset_meta_update_missing_dataset_404(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as ei:
        api.dataset_meta_update("nope", {"tag": "public"})
    assert ei.value.status_code == 404


def test_url_visibility_hides_source_url_from_other_agents(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    from backend.app import privacy
    api.dataset_meta_update("ds-test", {"url": "https://example.com/secret", "url_visibility": "private"})
    assert privacy.resource_info("dataset", "ds-test")["source_url"] == ""
    api.dataset_meta_update("ds-test", {"url_visibility": "public"})
    assert privacy.resource_info("dataset", "ds-test")["source_url"] == "https://example.com/secret"
    api.dataset_meta_update("ds-test", {"tag": "public", "url_visibility": "private"})
    out = privacy.request_resource("analyst-other", "dataset", "ds-test")
    assert out["decision"] == "allow"
    assert out["payload"]["source_url"] == ""
