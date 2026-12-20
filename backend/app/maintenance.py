"""Offline repair helper used by the installer's repair executable."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def _valid_db(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            con.close()
    except Exception:
        return False


def repair_private_data(create_before: bool = True) -> dict[str, Any]:
    from . import backup, config, assets

    report: dict[str, Any] = {"db_valid_before": _valid_db(Path(config.META_DB)), "db_restored": False,
                              "files_recovered": 0, "snapshot": None, "missing": []}
    if create_before and report["db_valid_before"]:
        try:
            report["snapshot"] = backup.create_snapshot("pre-repair")["id"]
        except Exception as exc:  # noqa: BLE001
            report["snapshot_error"] = str(exc)
    snapshots = backup.list_snapshots()
    snap_dir = backup.backup_root()
    # 1. Missing/corrupt metadata database: restore the latest integrity-verified copy.
    if not report["db_valid_before"]:
        for item in snapshots:
            candidate = snap_dir / item["id"] / "meta.sqlite"
            if _valid_db(candidate):
                live = Path(config.META_DB)
                live.parent.mkdir(parents=True, exist_ok=True)
                # A corrupt file cannot be opened as a SQLite backup destination.
                # Keep it beside the live DB for diagnosis, then atomically replace
                # it with the integrity-checked snapshot. Stale WAL/SHM sidecars
                # from the corrupt generation must not be replayed into the copy.
                stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                if live.exists():
                    shutil.copy2(live, live.with_name(f"meta.corrupt-{stamp}.sqlite"))
                for suffix in ("-wal", "-shm"):
                    sidecar = Path(str(live) + suffix)
                    sidecar.unlink(missing_ok=True)
                temp = live.with_name(".meta-restore.sqlite")
                shutil.copy2(candidate, temp)
                os.replace(temp, live)
                if not _valid_db(live):
                    raise RuntimeError("快照数据库替换后完整性检查失败")
                report["db_restored"] = item["id"]
                break
    # 2. Only fill user files that are actually absent.  A different hash can be a
    # legitimate user edit, so content differences alone must never overwrite live data.
    for item in reversed(snapshots):
        manifest = snap_dir / item["id"] / "manifest.json"
        folder = snap_dir / item["id"] / "files"
        try:
            entries = json.loads(manifest.read_text(encoding="utf-8")).get("files", [])
        except Exception:
            continue
        for e in entries:
            rel = e.get("path", "")
            if not rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
                continue
            saved = folder / rel
            live = Path(config.BASE_DIR).resolve() / rel
            try:
                if saved.is_file() and _sha256(saved) == e.get("sha256"):
                    if not live.exists():
                        live.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(saved, live)
                        report["files_recovered"] += 1
            except OSError:
                continue
    # 3. Register any still-missing assets in the bounded recovery queue.
    report["assets"] = assets.reconcile()
    report["missing"] = report["assets"].get("active", 0)
    return report


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-snapshot", action="store_true")
    args = parser.parse_args()
    try:
        result = repair_private_data(create_before=not args.no_snapshot)
        print(json.dumps(result, ensure_ascii=False))
        raise SystemExit(0 if not result["missing"] and (result["db_valid_before"] or result["db_restored"]) else 2)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
