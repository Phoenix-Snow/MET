"""独立修复程序：只补缺失资产和损坏元数据库，不覆盖用户后续修改。"""
from __future__ import annotations

import sqlite3

from backend.app import assets, backup, config, db, maintenance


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
    # 资产对账只处理项目自己的模型注册表，不访问真实项目运行目录。
    monkeypatch.setattr(assets.config, "BASE_DIR", root)
    monkeypatch.setattr(assets.config, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(assets.config, "META_DB", runtime / "meta.sqlite")
    monkeypatch.setattr(assets.config, "UPLOAD_DIR", runtime / "uploads")
    return root, runtime


def test_repair_restores_database_and_missing_file_without_overwriting_edits(tmp_path, monkeypatch):
    root, runtime = _project(tmp_path, monkeypatch)
    report = runtime / "reports" / "later-edited.md"
    upload = runtime / "uploads" / "lost.csv"
    report.write_text("v1", encoding="utf-8")
    upload.write_text("source", encoding="utf-8")
    made = backup.create_snapshot("manual")
    # 用户随后正常编辑报告、另外一份上传件则丢失，元数据库损坏。
    report.write_text("v2-user-edit", encoding="utf-8")
    upload.unlink()
    (runtime / "meta.sqlite").write_bytes(b"broken")
    result = maintenance.repair_private_data(create_before=False)
    assert result["db_valid_before"] is False
    assert result["db_restored"] == made["id"]
    with sqlite3.connect(runtime / "meta.sqlite") as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert upload.read_text(encoding="utf-8") == "source"
    assert report.read_text(encoding="utf-8") == "v2-user-edit"
    assert result["files_recovered"] == 1
