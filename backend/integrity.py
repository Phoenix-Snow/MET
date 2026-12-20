"""MET system integrity and self-repair core (standard library only).

The same module is used by the frozen launcher (layer 1) and by the standalone
maintenance CLI (layer 2). User data and runtime state are deliberately never
part of the system backup.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

SCHEMA_VERSION = 3
BACKUP_REL = Path("backup") / "v3"
MANIFEST_NAME = "manifest.json"
PAYLOAD_NAME = "payload.zip"
INTEGRITY_REL = Path("runtime") / "integrity"
VERIFY_CACHE_NAME = "verify_cache.json"
VERIFY_CACHE_SCHEMA = 1
CACHEABLE_PREFIXES = (".venv/",)

# Only code, documentation and bundled runtime belong to the repairable system.
# Live databases, uploads, predictions, knowledge and logs stay out of backups.
SYSTEM_ROOTS = ("backend", "scripts", "docs", ".venv", "python", "data/public")
SYSTEM_FILES = ("README.md", "气象数智协作系统.exe")
# 启动页在展示前必须通过的快速完整性自检。只覆盖启动页本身和桌面窗口宿主；
# 主程序、数据、模型与依赖环境的完整校验在启动页显示后由后台线程继续完成。
BOOTSTRAP_FILES = (
    "backend/frontend/launcher.html",
    "backend/frontend/titlebar.css",
    "backend/frontend/titlebar.js",
    "backend/frontend/logo.ico",
    "backend/desktop.py",
)
EXCLUDED_PARTS = frozenset({".pytest_cache", ".mypy_cache", "__pycache__"})
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}
# data/public/synthetic-demo 是开发与回归测试用的合成样例，不随安装包分发，
# 也不纳入自检/修复，避免修复流程把测试样例写回安装目录。
EXCLUDED_RELATIVE = frozenset({
    "backend/.env",
    "backend/launcher_build",
    "backend/frontend/.vite",
    "data/public/synthetic-demo",
})


def sha256_file(path: Path, chunk: int = 1048576) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _norm_rel(value: str) -> str:
    rel = PurePosixPath(value.replace("\\", "/")).as_posix()
    if not rel or rel.startswith("/") or rel == ".." or rel.startswith("../") or ":" in rel:
        raise ValueError(f"unsafe manifest path: {value!r}")
    if any(part in ("", ".", "..") for part in rel.split("/")):
        raise ValueError(f"unsafe manifest path: {value!r}")
    return rel


def _inside(root: Path, rel: str) -> Path:
    rel = _norm_rel(rel)
    base = root.resolve()
    dest = (base / Path(*rel.split("/"))).resolve()
    try:
        dest.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"path escapes installation root: {rel}") from exc
    return dest


def _load_verify_cache(root: Path) -> dict[str, dict[str, Any]]:
    path = root / INTEGRITY_REL / VERIFY_CACHE_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict) or data.get("schema_version") != VERIFY_CACHE_SCHEMA:
        return {}
    entries = data.get("entries")
    return entries if isinstance(entries, dict) else {}


def _save_verify_cache(root: Path, entries: dict[str, dict[str, Any]]) -> None:
    path = root / INTEGRITY_REL / VERIFY_CACHE_NAME
    tmp = path.with_name(f".{VERIFY_CACHE_NAME}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(
            json.dumps({"schema_version": VERIFY_CACHE_SCHEMA, "entries": entries}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _invalidate_verify_cache(root: Path, rels: list[str]) -> None:
    entries = _load_verify_cache(root)
    if not entries:
        return
    changed = False
    for rel in rels:
        if entries.pop(rel.replace("\\", "/"), None) is not None:
            changed = True
    if changed:
        _save_verify_cache(root, entries)


def is_system_path(rel: str) -> bool:
    rel = rel.replace("\\", "/")
    if any(rel == x or rel.startswith(x + "/") for x in EXCLUDED_RELATIVE):
        return False
    if any(part in EXCLUDED_PARTS for part in rel.split("/")):
        return False
    if Path(rel).suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    return any(rel == x or rel.startswith(x + "/") for x in SYSTEM_ROOTS) or rel in SYSTEM_FILES


def collect_system_files(root: Path) -> list[str]:
    root = root.resolve()
    found: set[str] = set()
    for rel in SYSTEM_FILES:
        p = root / rel
        if p.is_file() and is_system_path(rel):
            found.add(rel)
    for top in SYSTEM_ROOTS:
        base = root / top
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.is_symlink():
                continue
            rel = p.relative_to(root).as_posix()
            if not is_system_path(rel):
                continue
            found.add(rel)
    return sorted(found)


def build_backup(root: Path, *, version: str = "1.0.0", build_id: str | None = None) -> dict[str, Any]:
    """Create backup/v3/{manifest.json,payload.zip} atomically.

    Only managed application files are included. Live databases and private
    assets are intentionally excluded.
    """
    root = root.resolve()
    backup_dir = root / BACKUP_REL
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = build_id or time.strftime("%Y%m%d-%H%M%S")
    entries: list[dict[str, Any]] = []
    payload_tmp = backup_dir / f".payload.{os.getpid()}.tmp"
    manifest_tmp = backup_dir / f".manifest.{os.getpid()}.tmp"
    try:
        with zipfile.ZipFile(payload_tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for rel in collect_system_files(root):
                src = _inside(root, rel)
                zf.write(src, rel)
                entries.append(
                    {
                        "path": rel,
                        "size": src.stat().st_size,
                        "sha256": sha256_file(src),
                        "critical": rel in SYSTEM_FILES or rel.startswith(("backend/", "scripts/")),
                        "role": _role(rel),
                    }
                )
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "product": "气象数智协作系统",
            "version": version,
            "build_id": stamp,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "payload": PAYLOAD_NAME,
            "payload_sha256": sha256_file(payload_tmp),
            "count": len(entries),
            "entries": entries,
        }
        manifest_tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(payload_tmp, backup_dir / PAYLOAD_NAME)
        os.replace(manifest_tmp, backup_dir / MANIFEST_NAME)
        (backup_dir / "current.json").write_text(
            json.dumps(
                {"version": version, "build_id": stamp, "manifest": MANIFEST_NAME},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return manifest
    finally:
        for p in (payload_tmp, manifest_tmp):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def _role(rel: str) -> str:
    if rel in SYSTEM_FILES:
        return "launcher" if rel.endswith(".exe") else "documentation"
    if rel.startswith(".venv/"):
        return "environment"
    if rel.startswith("backend/frontend/"):
        return "frontend"
    if rel.startswith("backend/"):
        return "backend"
    if rel.startswith("scripts/"):
        return "scripts"
    if rel.startswith("docs/"):
        return "documentation"
    if rel.startswith("data/public/"):
        return "seed-data"
    return "runtime"


def load_manifest(root: Path) -> dict[str, Any]:
    path = root / BACKUP_REL / MANIFEST_NAME
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported manifest schema: {data.get('schema_version')}")
    if not isinstance(data.get("entries"), list):
        raise ValueError("manifest entries missing")
    return data


def verify_installation(
    root: Path,
    *,
    deep: bool = True,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check every managed file. Missing and size/hash mismatches are repairable."""
    root = root.resolve()
    manifest = manifest or load_manifest(root)
    backup_dir = root / BACKUP_REL
    payload = backup_dir / str(manifest.get("payload") or PAYLOAD_NAME)
    problems: list[dict[str, Any]] = []
    source_error: str | None = None
    if not payload.is_file():
        source_error = "backup payload missing"
    elif manifest.get("payload_sha256") and sha256_file(payload) != manifest["payload_sha256"]:
        source_error = "backup payload hash mismatch"
    cache_entries = _load_verify_cache(root) if deep else {}
    cache_dirty = False
    checked = 0
    for entry in manifest["entries"]:
        rel = _norm_rel(str(entry.get("path", "")))
        dest = _inside(root, rel)
        checked += 1
        if not dest.is_file():
            problems.append({"path": rel, "kind": "missing", "critical": bool(entry.get("critical", True))})
            continue
        try:
            st = dest.stat()
            if int(entry.get("size", -1)) >= 0 and st.st_size != int(entry["size"]):
                problems.append({"path": rel, "kind": "size_mismatch", "critical": bool(entry.get("critical", True))})
                continue
            expected = entry.get("sha256")
            if deep and expected:
                cacheable = rel.startswith(CACHEABLE_PREFIXES)
                cached = cache_entries.get(rel) if cacheable else None
                if not (
                    isinstance(cached, dict)
                    and cached.get("size") == st.st_size
                    and cached.get("mtime_ns") == st.st_mtime_ns
                    and cached.get("sha256") == expected
                ):
                    actual = sha256_file(dest)
                    if actual != expected:
                        problems.append(
                            {
                                "path": rel,
                                "kind": "hash_mismatch",
                                "critical": bool(entry.get("critical", True)),
                            }
                        )
                        continue
                    if cacheable:
                        new_entry = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": actual}
                        if cache_entries.get(rel) != new_entry:
                            cache_entries[rel] = new_entry
                            cache_dirty = True
        except OSError as exc:
            problems.append(
                {
                    "path": rel,
                    "kind": "io_unavailable",
                    "detail": str(exc),
                    "critical": bool(entry.get("critical", True)),
                }
            )
    if deep and cache_dirty:
        _save_verify_cache(root, cache_entries)
    return {
        "ok": not problems and source_error is None,
        "root": str(root),
        "version": manifest.get("version"),
        "build_id": manifest.get("build_id"),
        "checked": checked,
        "problems": problems,
        "source_error": source_error,
    }


def verify_boot_files(root: Path) -> dict[str, Any]:
    """只校验启动页必需文件，避免在窗口出现前扫描整个安装。

    该函数不读取/校验整个 payload.zip；只有发现启动页文件缺失或损坏时，
    调用方才会执行完整的 repair_installation() 从基线恢复。
    """
    root = root.resolve()
    try:
        manifest = load_manifest(root)
    except Exception as exc:
        return {
            "ok": False,
            "root": str(root),
            "checked": 0,
            "problems": [],
            "source_error": str(exc),
        }
    by_path = {
        str(entry.get("path", "")).replace("\\", "/"): entry
        for entry in manifest["entries"]
    }
    problems: list[dict[str, Any]] = []
    checked = 0
    for rel in BOOTSTRAP_FILES:
        entry = by_path.get(rel)
        if entry is None:
            problems.append({"path": rel, "kind": "not_managed", "critical": True})
            continue
        dest = _inside(root, rel)
        checked += 1
        try:
            if not dest.is_file():
                problems.append({"path": rel, "kind": "missing", "critical": True})
                continue
            if int(entry.get("size", -1)) >= 0 and dest.stat().st_size != int(entry["size"]):
                problems.append({"path": rel, "kind": "size_mismatch", "critical": True})
                continue
            if entry.get("sha256") and sha256_file(dest) != entry["sha256"]:
                problems.append({"path": rel, "kind": "hash_mismatch", "critical": True})
        except OSError as exc:
            problems.append(
                {"path": rel, "kind": "io_unavailable", "detail": str(exc), "critical": True}
            )
    return {
        "ok": not problems,
        "root": str(root),
        "checked": checked,
        "problems": problems,
        "source_error": None,
    }


def _safe_extract_member(zf: zipfile.ZipFile, rel: str, dest: Path) -> None:
    info = zf.getinfo(rel)
    mode = (info.external_attr >> 16) & 0xF000
    if mode and not stat.S_ISREG(mode):
        raise ValueError(f"non-regular backup member: {rel}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".met-restore-", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "wb") as out:
            with zf.open(info, "r") as src:
                shutil.copyfileobj(src, out, 1048576)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp_name, dest)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def repair_installation(
    root: Path,
    *,
    dry_run: bool = False,
    deep: bool = True,
    protected_pids: set[int] | None = None,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Restore only missing/corrupt managed files, never user data or live databases."""
    root = root.resolve()
    backup_dir = root / BACKUP_REL
    report = verify_installation(root, deep=deep, manifest=manifest)
    result: dict[str, Any] = {
        "ok": False,
        "root": str(root),
        "checked": report["checked"],
        "restored": [],
        "quarantined": [],
        "pending": [],
        "failed": [],
        "source_error": report["source_error"],
        "dry_run": dry_run,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    if report["source_error"]:
        return result
    if not report["problems"]:
        result["ok"] = True
        return result
    try:
        manifest = manifest or load_manifest(root)
        by_path = {str(e["path"]).replace("\\", "/"): e for e in manifest["entries"]}
        payload = backup_dir / str(manifest.get("payload") or PAYLOAD_NAME)
        quarantine_root = root / INTEGRITY_REL / "quarantine" / time.strftime("%Y%m%d-%H%M%S") / str(os.getpid())
        with zipfile.ZipFile(payload, "r") as zf:
            bad = set(zf.namelist())
            for problem in report["problems"]:
                rel = problem["path"]
                expected = by_path.get(rel)
                dest = _inside(root, rel)
                if not expected or rel not in bad:
                    result["failed"].append({"path": rel, "error": "manifest/payload entry missing"})
                    continue
                if problem["kind"] == "io_unavailable":
                    result["pending"].append({"path": rel, "reason": problem.get("detail", "unavailable")})
                    continue
                if dry_run:
                    result["restored"].append({"path": rel, "action": "would_restore", "kind": problem["kind"]})
                    continue
                if dest.exists():
                    q = quarantine_root / Path(*rel.split("/"))
                    try:
                        q.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(dest, q)
                        result["quarantined"].append(str(q))
                    except OSError as exc:
                        result["failed"].append({"path": rel, "error": f"quarantine failed: {exc}"})
                        continue
                try:
                    _safe_extract_member(zf, rel, dest)
                    if expected.get("sha256") and sha256_file(dest) != expected["sha256"]:
                        raise ValueError("hash mismatch after restore")
                    result["restored"].append({"path": rel, "kind": problem["kind"]})
                except OSError as exc:
                    winerror = getattr(exc, "winerror", None)
                    if winerror in (5, 32, 33) or isinstance(exc, PermissionError):
                        staged = root / INTEGRITY_REL / "pending" / Path(*rel.split("/"))
                        try:
                            _safe_extract_member(zf, rel, staged)
                            result["pending"].append(
                                {
                                    "path": rel,
                                    "staged": str(staged),
                                    "reason": "file in use; replacement deferred",
                                }
                            )
                        except Exception as inner:
                            result["failed"].append({"path": rel, "error": str(inner)})
                    else:
                        result["failed"].append({"path": rel, "error": str(exc)})
                except Exception as exc:
                    result["failed"].append({"path": rel, "error": str(exc)})
    except Exception as exc:
        result["source_error"] = str(exc)
    result["ok"] = not result["failed"] and not result["pending"] and result["source_error"] is None
    touched = [str(item.get("path", "")) for item in result["restored"] + result["pending"]]
    if touched:
        _invalidate_verify_cache(root, [p for p in touched if p])
    try:
        log_dir = root / INTEGRITY_REL
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "last_repair.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass
    return result


def schedule_self_replacement(pending_exe: Path, running_exe: Path, *, wait_timeout: int = 120) -> bool:
    """Best-effort Windows delayed replace for a running launcher executable."""
    if os.name != "nt" or not pending_exe.is_file():
        return False
    quote = chr(39)
    ps = (
        "$ErrorActionPreference='SilentlyContinue';$p=Get-Process -Id "
        f"{os.getpid()}"
        ";if($p){$p.WaitForExit("
        f"{wait_timeout * 1000}"
        ")};$src='"
        f"{str(pending_exe).replace(quote, quote * 2)}"
        "';$dst='"
        f"{str(running_exe).replace(quote, quote * 2)}"
        "';if(Test-Path -LiteralPath $src){Move-Item -LiteralPath $src -Destination $dst -Force};"
        "if(Test-Path -LiteralPath $dst){Start-Process -FilePath $dst}"
    )
    try:
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=(
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            ),
            close_fds=True,
        )
        return True
    except OSError:
        return False


def run_environment_probe(root: Path) -> dict[str, Any]:
    """Actually import critical modules using the bundled interpreter."""
    root = root.resolve()
    candidates = [root / "python" / "python.exe", root / ".venv" / "Scripts" / "python.exe"]
    code = "import fastapi, uvicorn, duckdb, pyarrow, pandas, numpy, matplotlib; print('OK')"
    for py in candidates:
        if not py.is_file():
            continue
        try:
            cp = subprocess.run(
                [str(py), "-c", code],
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=40,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if cp.returncode == 0 and b"OK" in cp.stdout:
                return {"ok": True, "python": str(py)}
        except Exception:
            continue
    return {"ok": False, "error": "no bundled interpreter can import critical dependencies"}
