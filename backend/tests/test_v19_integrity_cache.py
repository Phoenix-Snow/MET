"""自检提速：.venv 未变化文件按 (size, mtime_ns, sha256) 指纹缓存跳过重算。"""
from __future__ import annotations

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
    venv = root / ".venv" / "Lib" / "site-packages"
    venv.mkdir(parents=True)
    (venv / "demo.py").write_text("VALUE = 1\n", encoding="utf-8")
    return root


def test_second_verify_skips_unchanged_venv_file_hash(tmp_path, monkeypatch):
    root = _installation(tmp_path / "met")
    integrity.build_backup(root, version="1.0.0", build_id="test")

    calls = []

    def counting_sha256(path, *args, **kwargs):
        calls.append(str(path))
        return original_sha256(path, *args, **kwargs)

    original_sha256 = integrity.sha256_file
    monkeypatch.setattr(integrity, "sha256_file", counting_sha256)

    first = integrity.verify_installation(root)
    assert first["ok"] is True
    assert any(".venv" in c for c in calls)
    cache = root / "runtime" / "integrity" / "verify_cache.json"
    assert cache.is_file()

    calls.clear()
    second = integrity.verify_installation(root)
    assert second["ok"] is True
    assert not any(".venv" in c for c in calls)


def test_changed_venv_file_is_rehashed_and_repaired(tmp_path):
    root = _installation(tmp_path / "met")
    integrity.build_backup(root, version="1.0.0", build_id="test")
    venv_file = root / ".venv" / "Lib" / "site-packages" / "demo.py"
    integrity.verify_installation(root)

    venv_file.write_text("VALUE = 2\n", encoding="utf-8")
    result = integrity.verify_installation(root)
    assert result["ok"] is False
    kinds = {item["path"]: item["kind"] for item in result["problems"]}
    assert kinds == {".venv/Lib/site-packages/demo.py": "hash_mismatch"}

    repaired = integrity.repair_installation(root)
    assert repaired["ok"] is True
    assert venv_file.read_text(encoding="utf-8") == "VALUE = 1\n"
    final = integrity.verify_installation(root)
    assert final["ok"] is True


def test_non_venv_same_size_change_is_still_detected(tmp_path):
    root = _installation(tmp_path / "met")
    integrity.build_backup(root, version="1.0.0", build_id="test")
    integrity.verify_installation(root)

    app = root / "backend" / "app.py"
    app.write_text("print('no')\n", encoding="utf-8")
    result = integrity.verify_installation(root)
    assert result["ok"] is False
    kinds = {item["path"]: item["kind"] for item in result["problems"]}
    assert kinds == {"backend/app.py": "hash_mismatch"}
