"""v0.9 数据韧性：缺失登记、同哈希找回、队列上限、私有快照与恢复。"""
from __future__ import annotations

import hashlib
import shutil
import sqlite3

from backend.app import assets, backup, config, db


def _project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    runtime = root / "runtime"
    for relative in ("uploads", "warehouse", "artifacts", "reports", "predictions/models"):
        (runtime / relative).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config, "BASE_DIR", root)
    monkeypatch.setattr(config, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(config, "META_DB", runtime / "meta.sqlite")
    monkeypatch.setattr(config, "UPLOAD_DIR", runtime / "uploads")
    monkeypatch.setattr(db, "META_DB", runtime / "meta.sqlite")
    db.init_db()
    return root, runtime


def test_missing_upload_recovers_only_by_content_hash(tmp_path, monkeypatch):
    root, runtime = _project(tmp_path, monkeypatch)
    original = runtime / "uploads" / "private.csv"
    content = b"time,temperature_2m\n2024-01-01,10\n"
    original.write_bytes(content)
    sha = hashlib.sha256(content).hexdigest()
    with db.get_conn() as conn:
        conn.execute("INSERT INTO datasets(id,name,format,adapter,path,sha256,source,sensitivity,created_at,updated_at) "
                     "VALUES('d1','私有上传','csv','tabular','@project/runtime/uploads/private.csv',?,'upload','private','now','now')", (sha,))
    original.unlink()
    report = assets.reconcile()
    assert report["active"] == 1 and report["by_status"].get("missing") == 1
    # 同名但内容不同的文件不得冒充私有原件。
    wrong = runtime / "uploads" / "other" / "private.csv"
    wrong.parent.mkdir(parents=True)
    wrong.write_bytes(b"not the same bytes")
    assert assets.reconcile()["active"] == 1
    # 内容相同才恢复，并更新为受管区里的新相对引用。
    right = runtime / "uploads" / "recovered" / "renamed.csv"
    right.parent.mkdir(parents=True)
    _ = shutil.copy2(wrong, right)
    right.write_bytes(content)
    report = assets.reconcile()
    assert report["active"] == 0 and len(report["recovered"]) == 1
    with db.get_conn() as conn:
        assert conn.execute("SELECT path FROM datasets WHERE id='d1'").fetchone()[0] == "@project/runtime/uploads/recovered/renamed.csv"
        assert conn.execute("SELECT status FROM missing_assets WHERE asset_id='d1'").fetchone()[0] == "recovered"


def test_missing_queue_is_bounded_without_deleting_business_records(tmp_path, monkeypatch):
    _, _ = _project(tmp_path, monkeypatch)
    with db.get_conn() as conn:
        for i in range(assets.MAX_QUEUE + 7):
            assets._enqueue(conn, asset_type="artifact", asset_id=f"a{i}", item_ref="file",
                            label="x", path=f"@project/runtime/artifacts/{i}.txt", status="missing")
        count = conn.execute("SELECT COUNT(*) FROM missing_assets").fetchone()[0]
        first = conn.execute("SELECT asset_id FROM missing_assets ORDER BY id LIMIT 1").fetchone()[0]
    assert count == assets.MAX_QUEUE == 200
    assert first == "a7"


def test_private_snapshot_restores_db_and_files(tmp_path, monkeypatch):
    root, runtime = _project(tmp_path, monkeypatch)
    with sqlite3.connect(runtime / "meta.sqlite") as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS sample_data(id TEXT, value TEXT)")
        conn.execute("INSERT INTO sample_data VALUES('kept','原始内容')")
    report = runtime / "reports" / "private.md"
    upload = runtime / "uploads" / "secret.csv"
    report.write_text("# 私密报告", encoding="utf-8")
    upload.write_text("secret", encoding="utf-8")
    made = backup.create_snapshot("test")
    assert made["files"] >= 2 and made["id"].startswith("snap-")
    report.unlink()
    upload.unlink()
    with sqlite3.connect(runtime / "meta.sqlite") as conn:
        conn.execute("DELETE FROM sample_data")
    restored = backup.restore_snapshot(made["id"])
    assert restored["pre_restore"] != made["id"]
    assert report.read_text(encoding="utf-8") == "# 私密报告"
    assert upload.read_text(encoding="utf-8") == "secret"
    with sqlite3.connect(runtime / "meta.sqlite") as conn:
        assert conn.execute("SELECT value FROM sample_data WHERE id='kept'").fetchone()[0] == "原始内容"
    assert len(backup.list_snapshots()) >= 2


def test_application_factory_imports_and_reports_current_version():
    from backend.app import main

    app = main.create_app()
    assert app.title == "气象数智协作系统"
    assert app.version == "0.8.1"
