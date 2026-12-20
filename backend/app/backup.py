"""Private-data safe snapshots and restore.

The SQLite snapshot is taken with SQLite's online backup API.  Private runtime
files are copied into the same timestamped snapshot directory; no absolute
paths are stored in the manifest.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config
from .paths import to_ref, resolve_path_ref

# Everything that can contain user/private content. Public sample source files
# under data/public are not duplicated here.
MANAGED_DIRS = (
    "runtime/uploads",
    "runtime/warehouse",
    "runtime/artifacts",
    "runtime/reports",
    "runtime/predictions",
    "data/private",
)
AUTO_KEEP = 12


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_root() -> Path:
    return Path(config.RUNTIME_DIR) / "backups"


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.exists() else 0


def list_snapshots() -> list[dict[str, Any]]:
    root = backup_root()
    if not root.exists():
        return []
    out = []
    for p in sorted(root.glob("snap-*"), reverse=True):
        meta_file = p / "manifest.json"
        if not p.is_dir() or not meta_file.exists():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append({
            "id": p.name, "created_at": meta.get("created_at", ""), "reason": meta.get("reason", ""),
            "files": len(meta.get("files", [])), "bytes": int(meta.get("bytes", 0)),
            "has_database": bool((p / "meta.sqlite").exists()),
        })
    return out


def create_snapshot(reason: str = "manual", keep: int = AUTO_KEEP) -> dict[str, Any]:
    """Create a complete consistent snapshot. Safe while the service is serving."""
    root = backup_root()
    root.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone()
    snap = root / f"snap-{now.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    snap.mkdir(parents=True)
    base = Path(config.BASE_DIR).resolve()
    files: list[dict[str, Any]] = []
    total = 0
    try:
        src = sqlite3.connect(str(config.META_DB))
        dst = sqlite3.connect(str(snap / "meta.sqlite"))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        for rel in MANAGED_DIRS:
            origin = base / rel
            if not origin.exists():
                continue
            for f in origin.rglob("*"):
                if not f.is_file():
                    continue
                inner = f.relative_to(base)
                target = snap / "files" / inner
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
                size = target.stat().st_size
                files.append({"path": inner.as_posix(), "sha256": _sha256(target), "bytes": size})
                total += size
        manifest = {
            "version": 1, "id": snap.name, "created_at": now.isoformat(timespec="seconds"),
            "reason": reason[:80], "database": "meta.sqlite", "files": files,
            "bytes": total, "db_bytes": (snap / "meta.sqlite").stat().st_size,
        }
        (snap / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        shutil.rmtree(snap, ignore_errors=True)
        raise
    for old in sorted(root.glob("snap-*"), reverse=True)[max(1, int(keep)):]:
        # Keep manual snapshots longer than automatic ones.
        try:
            meta = json.loads((old / "manifest.json").read_text(encoding="utf-8"))
            if meta.get("reason") == "manual":
                continue
        except Exception:
            pass
        shutil.rmtree(old, ignore_errors=True)
    return {"id": snap.name, "created_at": manifest["created_at"], "reason": reason,
            "files": len(files), "bytes": total, "db_bytes": manifest["db_bytes"]}


def _safe_inside(root: Path, value: str | Path) -> Path:
    root = root.resolve()
    target = Path(value).resolve()
    target.relative_to(root)
    return target


def restore_snapshot(snapshot_id: str) -> dict[str, Any]:
    """Restore database and managed private files. Creates a pre-restore snapshot."""
    root = backup_root().resolve()
    snap = _safe_inside(root, root / snapshot_id)
    if not snap.is_dir() or not (snap / "manifest.json").exists():
        raise FileNotFoundError("snapshot not found")
    meta = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
    for item in meta.get("files", []):
        rel = item["path"]
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise ValueError("invalid snapshot manifest")
        if _sha256(snap / "files" / rel) != item["sha256"]:
            raise ValueError(f"snapshot file checksum mismatch: {rel}")
    safety = create_snapshot("pre-restore")
    base = Path(config.BASE_DIR).resolve()
    # Restore the database atomically using SQLite's backup API.
    src = sqlite3.connect(str(snap / "meta.sqlite"))
    dst = sqlite3.connect(str(config.META_DB))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    restored = 0
    for rel in MANAGED_DIRS:
        origin = base / rel
        if origin.exists():
            shutil.rmtree(origin)
        saved = snap / "files" / rel
        if saved.exists():
            shutil.copytree(saved, origin)
        restored += 1
    return {"restored": snap.name, "files": len(meta.get("files", [])), "pre_restore": safety["id"]}
