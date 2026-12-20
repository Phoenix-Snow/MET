"""构建离线安装载荷并整理发布目录。只写 发布/ 中间与产物，不改用户数据。"""
from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "发布"
FOLDER = RELEASE / "MET@Phoenix-Snow-安装与维护"
PAYLOAD = RELEASE / "payload.zip"
# backup/v3 是启动器与修复程序共用的离线修复基线，必须随安装包一起迁移。
INCLUDE_DIRS = ("backend", "scripts", "docs", "data", ".venv", "backup/v3")
INCLUDE_FILES = ("README.md", "气象数智协作系统.exe")
SKIP_PARTS = {"__pycache__", ".pytest_cache", "node_modules"}
# 合成测试样例只用于开发与回归测试，不随安装包分发。
PAYLOAD_EXCLUDED = ("data/public/synthetic-demo",)


def iter_payload_files():
    """Yield the managed, user-independent files of a portable installation."""
    for name in INCLUDE_FILES:
        src = ROOT / name
        if src.is_file():
            yield src, name
    for d in INCLUDE_DIRS:
        src_dir = ROOT / d
        if not src_dir.is_dir():
            continue
        for p in src_dir.rglob("*"):
            if not p.is_file() or any(part in SKIP_PARTS for part in p.parts):
                continue
            if p.suffix.lower() in {".pyc", ".pyo", ".log"}:
                continue
            rel = p.relative_to(ROOT).as_posix()
            if rel.startswith("runtime/") or rel.startswith("发布/"):
                continue
            if any(rel == x or rel.startswith(x + "/") for x in PAYLOAD_EXCLUDED):
                continue
            yield p, rel


def build_payload() -> int:
    RELEASE.mkdir(exist_ok=True)
    count = 0
    with zipfile.ZipFile(PAYLOAD, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for src, rel in iter_payload_files():
            zf.write(src, rel)
            count += 1
    return count


def stage_payload(stage: Path) -> int:
    """Materialize the same allow-listed tree for an installer compiler.

    Deliberately never copies runtime/, private uploads, databases, logs, or
    the release folder. The caller is responsible for cleaning its build dir.
    """
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    count = 0
    for src, rel in iter_payload_files():
        dst = stage / Path(rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        count += 1
    return count


def package() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PAYLOAD, FOLDER / "payload.zip")
    (FOLDER / "使用说明.txt").write_text(
        "气象数智协作系统 · 离线安装 / 卸载\n"
        "================================================\n"
        "请把本文件夹整体复制到 U 盘或其他电脑，保持安装程序、卸载程序与 payload.zip 同目录。\n"
        "两个 exe 由各自独立入口分别编译，职责在编译时固定，不依赖文件名识别。\n"
        "1. 安装：双击「气象数智协作系统安装程序.exe」。默认 C:\\Program Files\\MET@Phoenix-Snow，可改为其他盘。\n"
        "2. 卸载：双击安装目录里的「气象数智协作系统卸载程序.exe」。确认后先关闭正在运行的程序，再删除系统文件；"
        "用户数据（runtime，含上传的数据集、知识库等）与安装程序副本保留；卸载结束后卸载程序自身退出并删除。不写注册表。\n"
        "安装包含完整 Python 环境、公开实测数据和运行代码，不联网下载依赖或模型；合成测试样例不随安装包分发。\n"
        "程序运行时数据全部在安装目录的 runtime 下；完整迁移目录仍能继续使用。\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(f"payload files: {build_payload()}, zip MB: {PAYLOAD.stat().st_size / 1048576:.1f}")
    package()
