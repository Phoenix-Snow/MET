"""v1.0 系统文件自检：安装包清单、哈希校验、旁路隔离区与数据库隔离。"""
from __future__ import annotations

import json
import zipfile

from backend import integrity


def _installation(root):
    root.mkdir(parents=True)
    (root / "backend").mkdir()
    (root / "backend" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text("原始文档", encoding="utf-8")
    (root / "scripts").mkdir()
    (root / "scripts" / "start.ps1").write_text("Write-Host ok\n", encoding="utf-8")
    (root / "README.md").write_text("说明", encoding="utf-8")
    runtime = root / "runtime"
    runtime.mkdir()
    (runtime / "meta.sqlite").write_bytes(b"live-user-database")
    return runtime


def test_backup_contains_program_files_but_never_runtime_data(tmp_path):
    root = tmp_path / "met"
    runtime = _installation(root)
    (runtime / "uploads").mkdir()
    (runtime / "uploads" / "private.csv").write_text("secret", encoding="utf-8")
    manifest = integrity.build_backup(root, version="1.0.0", build_id="test")
    paths = {entry["path"] for entry in manifest["entries"]}
    assert {"backend/app.py", "docs/guide.md", "scripts/start.ps1", "README.md"} <= paths
    assert not any(path.startswith("runtime/") for path in paths)
    with zipfile.ZipFile(root / "backup" / "v3" / "payload.zip") as archive:
        assert not any("runtime/" in name or "meta.sqlite" in name for name in archive.namelist())
    on_disk = json.loads((root / "backup" / "v3" / "manifest.json").read_text(encoding="utf-8"))
    assert on_disk["payload_sha256"] == manifest["payload_sha256"]
    assert integrity.verify_installation(root)["ok"] is True


def test_repair_restores_missing_and_changed_files_without_touching_user_data(tmp_path):
    root = tmp_path / "met"
    runtime = _installation(root)
    integrity.build_backup(root, version="1.0.0", build_id="test")
    (root / "backend" / "app.py").write_text("tampered", encoding="utf-8")
    (root / "docs" / "guide.md").unlink()
    (root / "backend" / "user_plugin.py").write_text("keep me", encoding="utf-8")
    (runtime / "meta.sqlite").write_bytes(b"changed-by-user")
    result = integrity.repair_installation(root)
    assert result["ok"] is True
    assert (root / "backend" / "app.py").read_text(encoding="utf-8") == "print('ok')\n"
    assert (root / "docs" / "guide.md").read_text(encoding="utf-8") == "原始文档"
    # 不属于安装清单的新增文件和运行数据一律不删除、不回滚。
    assert (root / "backend" / "user_plugin.py").read_text(encoding="utf-8") == "keep me"
    assert (runtime / "meta.sqlite").read_bytes() == b"changed-by-user"
    kinds = {item["path"]: item["kind"] for item in result["restored"]}
    assert kinds == {"backend/app.py": "size_mismatch", "docs/guide.md": "missing"}
    # 被替换的异常文件放在受管隔离区，可追溯而不是直接删除。
    assert len(result["quarantined"]) == 1


def test_corrupt_or_missing_source_refuses_repair(tmp_path):
    root = tmp_path / "met"
    _installation(root)
    integrity.build_backup(root, version="1.0.0", build_id="test")
    payload = root / "backup" / "v3" / "payload.zip"
    payload.write_bytes(b"not a valid archive")
    result = integrity.repair_installation(root)
    assert result["ok"] is False
    assert result["source_error"]
    assert result["failed"] == []


def test_repair_skips_deep_check_when_requested(tmp_path):
    root = tmp_path / "met"
    _installation(root)
    integrity.build_backup(root, version="1.0.0", build_id="test")
    result = integrity.repair_installation(root, deep=False)
    assert result["ok"] is True
    assert result["restored"] == []
