"""一次性迁移：把 SQLite 元数据中旧的项目内绝对路径改为 @project/ 引用。

用法（先停服务，脚本会自动做 SQLite 一致性备份）：
    .venv\\Scripts\\python.exe scripts\\migrate_path_refs.py --apply
只预览：
    .venv\\Scripts\\python.exe scripts\\migrate_path_refs.py
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app import config  # noqa: E402
from backend.app.paths import is_relative_ref, to_ref, to_storage_refs  # noqa: E402


def _migrate_text(value: str, is_json: bool) -> tuple[str, bool]:
    if is_relative_ref(value):
        return value, False
    if is_json:
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            return value, False
        converted = to_storage_refs(parsed)
        if converted != parsed:
            return json.dumps(converted, ensure_ascii=False, separators=(",", ":")), True
        return value, False
    try:
        converted = to_storage_refs(value)
    except (ValueError, OSError):
        return value, False
    return converted, converted != value


def migrate_database(apply: bool = False) -> list[tuple[str, str, str, Any, Any]]:
    db_path = Path(config.META_DB)
    if not db_path.exists():
        raise FileNotFoundError(db_path)
    if apply:
        backup_dir = ROOT / "backup"
        backup_dir.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = backup_dir / f"meta-before-path-refs-{stamp}.sqlite"
        with sqlite3.connect(db_path) as src, sqlite3.connect(backup) as dst:
            src.backup(dst)
        print(f"backup: {backup}")

    conn = sqlite3.connect(db_path)
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
        changes: list[tuple[str, str, str, Any, Any]] = []
        for table in tables:
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()]
            for col in cols:
                is_json = col.endswith("_json")
                rows = conn.execute(f'SELECT rowid, "{col}" FROM "{table}" WHERE typeof("{col}")=\'text\'').fetchall()
                for rowid, old in rows:
                    new, changed = _migrate_text(old, is_json)
                    if changed:
                        changes.append((table, col, rowid, old, new))
                        if apply:
                            conn.execute(f'UPDATE "{table}" SET "{col}"=? WHERE rowid=?', (new, rowid))
        if apply:
            conn.commit()
        return changes
    finally:
        conn.close()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="写入迁移结果（默认只预览）")
    args = parser.parse_args()
    changes = migrate_database(apply=args.apply)
    for table, col, rowid, old, new in changes:
        print(f"{table}.{col} rowid={rowid}: {str(old)[:100]} -> {str(new)[:140]}")
    print(f"{'migrated' if args.apply else 'would migrate'}: {len(changes)} field(s)")


if __name__ == "__main__":
    main()
