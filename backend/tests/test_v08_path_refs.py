"""路径引用：所有系统与上传资产只持久化 @project/ 相对引用。"""
from __future__ import annotations

import json
import sqlite3

import pytest

from backend.app import config, db, ingest, paths
from scripts import migrate_path_refs


def test_relative_ref_resolves_and_drive_path_stays_absolute(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    ref = "@project/runtime/uploads/demo.csv"
    assert paths.resolve_path_ref(ref) == str((tmp_path / "runtime/uploads/demo.csv").resolve())
    drive = "Z:\\external\\fixed.csv"
    assert paths.resolve_path_ref(drive) == drive
    with pytest.raises(ValueError):
        paths.resolve_path_ref("@project/../outside.csv")


def test_encode_path_only_supports_relative(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    target = tmp_path / "runtime/uploads/a.csv"
    assert paths.encode_path(target, "relative") == "@project/runtime/uploads/a.csv"
    with pytest.raises(ValueError):
        paths.encode_path(target, "absolute")
    with pytest.raises(ValueError):
        paths.encode_path(target, "other")
    assert paths.path_mode("@project/a") == "relative"
    with pytest.raises(ValueError):
        paths.path_mode(str(target))
    with pytest.raises(ValueError):
        paths.encode_path(tmp_path.parent / "outside.csv")


def test_nested_storage_refs_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    inside = str((tmp_path / "runtime/reports/a.md").resolve())
    outside = "Z:\\other\\b.csv"
    data = {"report_path": inside, "source": outside, "steps": [{"artifact": inside}],
            "url": "https://example.com/x", "note": "two\nlines"}
    stored = paths.to_storage_refs(data)
    assert stored["report_path"] == "@project/runtime/reports/a.md"
    assert stored["steps"][0]["artifact"] == "@project/runtime/reports/a.md"
    assert stored["source"] == outside
    assert stored["url"] == data["url"] and stored["note"] == data["note"]
    assert paths.resolve_refs(stored) == data


def test_upload_only_uses_relative_and_rejects_absolute(tmp_path, monkeypatch):
    root = tmp_path / "project"
    runtime = root / "runtime"
    for d in ("uploads", "warehouse", "artifacts", "reports"):
        (runtime / d).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config, "BASE_DIR", root)
    monkeypatch.setattr(config, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(config, "WAREHOUSE_DIR", runtime / "warehouse")
    monkeypatch.setattr(config, "ARTIFACT_DIR", runtime / "artifacts")
    monkeypatch.setattr(config, "REPORT_DIR", runtime / "reports")
    monkeypatch.setattr(config, "UPLOAD_DIR", runtime / "uploads")
    monkeypatch.setattr(db, "META_DB", runtime / "meta.sqlite")
    monkeypatch.setattr(ingest, "DATA_DIR", root / "data")
    monkeypatch.setattr(ingest, "WAREHOUSE_DIR", runtime / "warehouse")
    db.init_db()

    f1 = runtime / "uploads" / "relative.csv"
    f1.write_text("time,temperature_2m\n2024-01-01,10\n2024-01-02,11\n2024-01-03,12\n", encoding="utf-8")
    ds1 = ingest.ingest_file(f1, name="相对上传", source="upload", storage_mode="relative")
    f2 = runtime / "uploads" / "absolute.csv"
    f2.write_text("time,temperature_2m\n2024-01-01,20\n2024-01-02,21\n2024-01-03,22\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ingest.ingest_file(f2, name="绝对上传", source="upload", storage_mode="absolute")
    ds2 = ingest.ingest_file(f2, name="兼容旧调用", source="upload")

    # 写库为可迁移引用；返回值给当前调用方的是可用绝对路径。
    assert ds1["storage_mode"] == "relative" and ds1["path"] == str(f1.resolve())
    assert ds2["storage_mode"] == "relative" and ds2["path"] == str(f2.resolve())
    with sqlite3.connect(runtime / "meta.sqlite") as conn:
        raw1 = conn.execute("SELECT path, canonical_path FROM datasets WHERE id=?", (ds1["id"],)).fetchone()
        raw2 = conn.execute("SELECT path, canonical_path FROM datasets WHERE id=?", (ds2["id"],)).fetchone()
    assert raw1[0] == "@project/runtime/uploads/relative.csv"
    assert raw1[1].startswith("@project/runtime/warehouse/")
    assert raw2[0] == "@project/runtime/uploads/absolute.csv"
    assert raw2[1].startswith("@project/runtime/warehouse/")

    # 迁移项目根目录后：上传文件、元数据及规范化数据都随相对引用定位。
    moved = tmp_path / "moved_project"
    monkeypatch.setattr(config, "BASE_DIR", moved)
    assert paths.resolve_path_ref("@project/runtime/uploads/relative.csv") == str(
        moved / "runtime/uploads/relative.csv")
    assert paths.resolve_path_ref(raw2[0]) == str(moved / "runtime/uploads/absolute.csv")

    # 非上传的内部文件始终使用相对引用。
    monkeypatch.setattr(config, "BASE_DIR", root)
    out = root / "runtime" / "reports" / "sample.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("# ok", encoding="utf-8")
    assert paths.encode_path(out) == "@project/runtime/reports/sample.md"


def test_migrate_sqlite_only_rewrites_project_absolute_paths(tmp_path, monkeypatch):
    root = tmp_path / "project"
    db_path = root / "runtime" / "meta.sqlite"
    db_path.parent.mkdir(parents=True)
    inside = str((root / "runtime/reports/r.md").resolve())
    outside = "Z:\\external\\data.csv"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE reports(id TEXT, path TEXT)")
        conn.execute("CREATE TABLE tasks(id TEXT, result_json TEXT)")
        conn.execute("INSERT INTO reports VALUES('r1', ?)", (inside,))
        conn.execute("INSERT INTO reports VALUES('r2', ?)", (outside,))
        conn.execute("INSERT INTO tasks VALUES('t1', ?)", (json.dumps({"report_path": inside, "source": outside}),))
    monkeypatch.setattr(config, "BASE_DIR", root)
    monkeypatch.setattr(config, "META_DB", db_path)
    monkeypatch.setattr(migrate_path_refs, "ROOT", root)

    changes = migrate_path_refs.migrate_database(apply=False)
    assert len(changes) == 2
    assert migrate_path_refs.migrate_database(apply=True)
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT path FROM reports WHERE id='r1'").fetchone()[0] == "@project/runtime/reports/r.md"
        assert conn.execute("SELECT path FROM reports WHERE id='r2'").fetchone()[0] == outside
        result_raw = conn.execute("SELECT result_json FROM tasks WHERE id='t1'").fetchone()[0]
    result = json.loads(result_raw)
    assert result == {"report_path": "@project/runtime/reports/r.md", "source": outside}
    assert migrate_path_refs.migrate_database(apply=False) == []
    assert list((root / "backup").glob("meta-before-path-refs-*.sqlite"))
