"""数据目录 / 本地与隐私 共用数据集删除功能的回归测试。"""
from __future__ import annotations

import os

import pytest
from fastapi import HTTPException

from backend.app import api, config, db
from backend.app.deletion import DatasetInUse, DatasetNotFound, delete_dataset


NOW = "2026-01-01T00:00:00+00:00"


@pytest.fixture
def env(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    uploads = runtime / "uploads"
    warehouse = runtime / "warehouse"
    uploads.mkdir(parents=True)
    warehouse.mkdir(parents=True)
    monkeypatch.setattr(config, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(config, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(config, "WAREHOUSE_DIR", warehouse)
    monkeypatch.setattr(db, "META_DB", runtime / "meta.sqlite")
    db.init_db()
    return {"runtime": runtime, "uploads": uploads, "warehouse": warehouse}


def _dataset(conn, ds_id, *, source="upload", path, canonical=None, name="验收临时集"):
    conn.execute(
        "INSERT INTO datasets(id,name,format,adapter,source,path,canonical_path,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (ds_id, name, "csv", "generic_csv", source, str(path), str(canonical) if canonical else None, "ready", NOW, NOW),
    )


def _upload_fixture(env):
    upload = env["uploads"] / "sample.csv"
    upload.write_text("time,temp\n2024-01-01,10\n", encoding="utf-8")
    wh = env["warehouse"] / "ds-upload"
    wh.mkdir()
    canonical = wh / "v1.parquet"
    canonical.write_bytes(b"parquet")
    (wh / "extra.bin").write_bytes(b"derived")
    orphan = env["uploads"] / "unrelated-old-upload.csv"
    orphan.write_text("keep me", encoding="utf-8")
    with db.get_conn() as conn:
        _dataset(conn, "ds-upload", path=upload, canonical=canonical)
        conn.execute("INSERT INTO quality_issues(dataset_id,code,severity,message,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                     ("ds-upload", "MISSING", "high", "问题", NOW, NOW))
        conn.execute("INSERT INTO tickets(dataset_id,title,created_at,updated_at) VALUES(?,?,?,?)", ("ds-upload", "工单", NOW, NOW))
        conn.execute("INSERT INTO tags(id,name,created_at) VALUES('t1','私有',?)", (NOW,))
        conn.execute("INSERT INTO dataset_tags(dataset_id,tag_id,created_at) VALUES(?,?,?)", ("ds-upload", "t1", NOW))
        conn.execute("INSERT INTO privacy_grants(id,agent,resource_type,resource_id,created_at) VALUES('g1','analyst','dataset','ds-upload',?)", (NOW,))
        conn.execute("INSERT INTO missing_assets(asset_type,asset_id,item_ref,path,first_missing_at,last_checked_at,updated_at) VALUES('dataset','ds-upload','source','x',?,?,?)", (NOW, NOW, NOW))
        conn.execute("INSERT INTO tasks(id,title,status,request_json,created_at) VALUES('task-old','历史分析','completed',?,?)", ('{"dataset_id":"ds-upload"}', NOW))
        conn.execute("INSERT INTO reports(id,task_id,title,path,meta_json,created_at) VALUES('report-old','task-old','历史报告','reports/r1.md',?,?)", ('{"dataset_id":"ds-upload"}', NOW))
        conn.execute("INSERT INTO predictions(id,title,status,result_json,created_at) VALUES('pred-old','历史预测','completed',?,?)", ('{"dataset":{"id":"ds-upload"}}', NOW))
        conn.execute("INSERT INTO kb_docs(id,title,content,dataset_id,created_at,updated_at) VALUES('kb-old','归档','正文','ds-upload',?,?)", (NOW, NOW))
        conn.execute("INSERT INTO privacy_audits(id,ts,requester,action,resource_type,resource_id,decision,created_at) VALUES('a1',?,'analyst','read','dataset','ds-upload','deny',?)", (NOW, NOW))
    return upload, wh, orphan


def _counts():
    with db.get_conn() as conn:
        return {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("datasets", "quality_issues", "tickets", "dataset_tags", "privacy_grants", "missing_assets",
                      "tasks", "reports", "predictions", "kb_docs", "privacy_audits")
        }


def test_delete_upload_removes_owned_files_and_current_index_only(env):
    upload, wh, orphan = _upload_fixture(env)
    result = delete_dataset("ds-upload")
    assert result["ok"] is True
    assert result["source_retained"] is False
    assert result["history_retained"] is True
    assert result["cleanup_ok"] is True
    assert not upload.exists() and orphan.exists()
    assert not wh.exists()  # 整个专属目录连同附加派生文件一起移除
    assert not (env["runtime"] / ".delete-trash").exists()
    counts = _counts()
    for table in ("datasets", "quality_issues", "tickets", "dataset_tags", "privacy_grants", "missing_assets"):
        assert counts[table] == 0, table
    # 历史产物不是目录索引的一部分，必须保留。
    for table in ("tasks", "reports", "predictions", "kb_docs", "privacy_audits"):
        assert counts[table] == 1, table
    with pytest.raises(DatasetNotFound):
        delete_dataset("ds-upload")
    assert (env["uploads"] / "unrelated-old-upload.csv").exists()


def test_delete_public_sample_keeps_bundled_source_but_removes_derived_files(env):
    public = env["runtime"] / "public_demo" / "sample.csv"
    public.parent.mkdir()
    public.write_text("time,temp\n", encoding="utf-8")
    wh = env["warehouse"] / "ds-public"
    wh.mkdir()
    canonical = wh / "v1.parquet"
    canonical.write_bytes(b"derived")
    with db.get_conn() as conn:
        _dataset(conn, "ds-public", source="public-sample", path=public, canonical=canonical, name="公开样例")
    result = delete_dataset("ds-public")
    assert result["source_retained"] is True
    assert public.exists()
    assert not wh.exists()
    assert result["removed_files"] == ["ds-public"]  # 仅移除了 warehouse 下的派生目录
    assert _counts()["datasets"] == 0


def test_delete_keeps_upload_used_by_another_catalog_row(env):
    shared = env["uploads"] / "shared.csv"
    shared.write_text("x\n1\n", encoding="utf-8")
    with db.get_conn() as conn:
        _dataset(conn, "ds-a", path=shared)
        _dataset(conn, "ds-b", path=shared, name="另一个引用")
    result = delete_dataset("ds-a")
    assert shared.exists()
    assert result["source_retained"] is True
    assert any("仍被其他数据集引用" in w for w in result["warnings"])
    assert _counts()["datasets"] == 1


def test_delete_never_removes_upload_path_outside_managed_upload_root(env, tmp_path):
    external = tmp_path / "outside.csv"
    external.write_text("do not delete", encoding="utf-8")
    with db.get_conn() as conn:
        _dataset(conn, "ds-extsrc", path=external)
    result = delete_dataset("ds-extsrc")
    assert external.exists()
    assert result["source_retained"] is True
    assert any("不在受管上传目录" in w for w in result["warnings"])
    assert _counts()["datasets"] == 0


@pytest.mark.parametrize("table,status", [("tasks", "running"), ("tasks", "queued"), ("predictions", "running")])
def test_delete_refused_while_workflow_active(env, table, status):
    upload, wh, _ = _upload_fixture(env)
    with db.get_conn() as conn:
        if table == "tasks":
            conn.execute("INSERT INTO tasks(id,title,status,created_at) VALUES('t-active','运行中',?,?)", (status, NOW))
        else:
            conn.execute("INSERT INTO predictions(id,title,status,created_at) VALUES('p-active','训练中',?,?)", (status, NOW))
    before = _counts()
    with pytest.raises(DatasetInUse):
        delete_dataset("ds-upload")
    assert upload.exists() and wh.exists()
    assert _counts() == before


def test_delete_api_maps_404_and_409(env):
    _upload_fixture(env)
    with pytest.raises(HTTPException) as missing:
        api.dataset_delete("not-exist")
    assert missing.value.status_code == 404
    with db.get_conn() as conn:
        conn.execute("INSERT INTO predictions(id,title,status,created_at) VALUES('p-active','训练中','running',?)", (NOW,))
    with pytest.raises(HTTPException) as busy:
        api.dataset_delete("ds-upload")
    assert busy.value.status_code == 409
    assert _counts()["datasets"] == 1


def test_file_move_failure_rolls_back_files_and_database(env, monkeypatch):
    upload, wh, _ = _upload_fixture(env)
    before = _counts()
    original_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise PermissionError("simulated file lock")
        return original_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)
    with pytest.raises(PermissionError):
        delete_dataset("ds-upload")
    assert calls["n"] >= 3  # 第二次移动失败，回滚第一次移动
    assert upload.exists() and wh.exists() and (wh / "v1.parquet").exists()
    assert _counts() == before
    assert not (env["runtime"] / ".delete-trash").exists()
