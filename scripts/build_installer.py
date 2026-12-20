"""Compile the offline Windows installer and its standalone uninstaller with Inno Setup 7.

The main installer keeps the standard install wizard and deploys a separate
uninstaller program (气象数智协作系统卸载程序.exe) and a final cleaner
(气象数智协作系统清理程序.exe) to the install directory.
Staging and compiler output live outside the project so the release EXE keeps
normal integrity when moved back in.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from build_release import ROOT, stage_payload

APP_VERSION = "0.8.1"
APP_NAME = "气象数智协作系统"
INSTALLER_NAME = f"{APP_NAME}安装程序.exe"
UNINSTALLER_NAME = f"{APP_NAME}卸载程序.exe"
CLEANER_NAME = f"{APP_NAME}清理程序.exe"
RELEASE_DIR = ROOT / "发布" / "安装程序"
TARGET = RELEASE_DIR / INSTALLER_NAME
UNINSTALLER_TARGET = RELEASE_DIR / UNINSTALLER_NAME
CLEANER_TARGET = RELEASE_DIR / CLEANER_NAME
ISS = ROOT / "installer" / "met_installer.iss"
UNINSTALLER_ISS = ROOT / "installer" / "met_uninstaller.iss"
CLEANER_ISS = ROOT / "installer" / "met_cleaner.iss"


def find_iscc() -> Path:
    candidates = []
    if os.environ.get("INNO_SETUP_ISCC"):
        candidates.append(Path(os.environ["INNO_SETUP_ISCC"]))
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            candidates.append(Path(base) / "Programs" / "Inno Setup 7" / "ISCC.exe")
            candidates.append(Path(base) / "Inno Setup 7" / "ISCC.exe")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("未找到 Inno Setup 7 的 ISCC.exe；请先安装 Inno Setup 7 或设置 INNO_SETUP_ISCC。")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _compile(iscc: Path, iss: Path, out: Path, extra: list[str], label: str) -> None:
    cmd = [
        str(iscc),
        f"/DSourceRoot={ROOT}",
        f"/DAppVersion={APP_VERSION}",
        f"/O{out}",
        *extra,
        str(iss),
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        raise RuntimeError(f"{label}编译失败（退出码 {proc.returncode}）")


def build_uninstaller(iscc: Path) -> Path:
    out = ROOT.parent / ".met_inno_uninstaller_out"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    _compile(iscc, UNINSTALLER_ISS, out, [], "卸载向导")
    built = out / UNINSTALLER_NAME
    if not built.is_file():
        raise RuntimeError(f"编译器未生成预期文件：{built}")
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    if UNINSTALLER_TARGET.exists():
        UNINSTALLER_TARGET.unlink()  # fails clearly if the published uninstaller is open
    shutil.move(str(built), str(UNINSTALLER_TARGET))
    shutil.rmtree(out, ignore_errors=True)
    print(f"uninstaller: {UNINSTALLER_TARGET}", flush=True)
    return UNINSTALLER_TARGET


def build_cleaner(iscc: Path) -> Path:
    out = ROOT.parent / ".met_inno_cleaner_out"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    _compile(iscc, CLEANER_ISS, out, [], "清理程序")
    built = out / CLEANER_NAME
    if not built.is_file():
        raise RuntimeError(f"编译器未生成预期文件：{built}")
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    if CLEANER_TARGET.exists():
        CLEANER_TARGET.unlink()  # fails clearly if the published cleaner is open
    shutil.move(str(built), str(CLEANER_TARGET))
    shutil.rmtree(out, ignore_errors=True)
    print(f"cleaner: {CLEANER_TARGET}", flush=True)
    return CLEANER_TARGET


def build(cleanup: bool = True) -> Path:
    iscc = find_iscc()
    uninstaller = build_uninstaller(iscc)
    cleaner = build_cleaner(iscc)
    # Stage outside the project: do not inherit a Low integrity label and never
    # let staging recursion pull in old release outputs or private runtime data.
    stage = ROOT.parent / ".met_inno_payload"
    out = ROOT.parent / ".met_inno_out"
    for folder in (stage, out):
        if folder.exists():
            shutil.rmtree(folder)
    out.mkdir(parents=True)
    started = dt.datetime.now().astimezone()
    count = stage_payload(stage)
    print(f"staged managed files: {count}", flush=True)
    _compile(iscc, ISS, out, [f"/DStageDir={stage}", f"/DUninstallerExe={uninstaller}", f"/DCleanerExe={cleaner}"], "安装程序")
    built = out / INSTALLER_NAME
    if not built.is_file():
        raise RuntimeError(f"编译器未生成预期文件：{built}")
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    if TARGET.exists():
        TARGET.unlink()  # fails clearly if the published installer is open; never kill a user's process
    shutil.move(str(built), str(TARGET))
    meta = {
        "product": APP_NAME,
        "version": APP_VERSION,
        "engine": "Inno Setup 7",
        "compiler": str(iscc),
        "managed_files": count,
        "installer": TARGET.name,
        "bytes": TARGET.stat().st_size,
        "sha256": sha256(TARGET),
        "uninstaller": UNINSTALLER_TARGET.name,
        "uninstaller_bytes": UNINSTALLER_TARGET.stat().st_size,
        "uninstaller_sha256": sha256(UNINSTALLER_TARGET),
        "cleaner": CLEANER_TARGET.name,
        "cleaner_bytes": CLEANER_TARGET.stat().st_size,
        "cleaner_sha256": sha256(CLEANER_TARGET),
        "built_at": started.isoformat(timespec="seconds"),
    }
    (RELEASE_DIR / "安装包信息.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"installer: {TARGET}\nbytes: {meta['bytes']}\nsha256: {meta['sha256']}")
    if cleanup:
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(out, ignore_errors=True)
    return TARGET


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-work", action="store_true", help="保留项目外的暂存与编译器输出用于排障")
    args = parser.parse_args()
    try:
        build(cleanup=not args.keep_work)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
