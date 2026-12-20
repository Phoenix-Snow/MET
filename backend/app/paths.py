"""Persistent path references.

Only ``@project/...`` references may be written to disk.  They are resolved
against the *current* installation root inside the process when a file is
actually opened.  Absolute paths are never persisted: uploaded content always
has an internal managed copy, so moving the whole installation keeps every
reference valid.
"""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import Any

from . import config

RELATIVE_PREFIX = "@project/"
PATH_MODES = ("relative",)


def project_root() -> Path:
    return Path(config.BASE_DIR).resolve()


def is_relative_ref(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(RELATIVE_PREFIX)


def is_absolute_path(value: Any) -> bool:
    if not isinstance(value, str) or not value or is_relative_ref(value):
        return False
    return Path(value).is_absolute() or bool(os.path.splitdrive(value)[0])


def resolve_path_ref(value: Any) -> Any:
    """Resolve a managed reference in memory.  Plain non-path values pass through."""
    if not is_relative_ref(value):
        return value
    rel = value[len(RELATIVE_PREFIX):].replace("\\", "/")
    if not rel or rel.startswith("/") or "\x00" in rel:
        raise ValueError(f"非法项目相对路径: {value}")
    parts = PurePosixPath(rel).parts
    if any(part in ("..", "") for part in parts):
        raise ValueError(f"项目相对路径越界: {value}")
    root = project_root()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"项目相对路径越界: {value}") from exc
    return str(target)


def resolve_path(value: Any) -> Path:
    return Path(resolve_path_ref(str(value or "")))


def to_ref(value: str | Path) -> str:
    """Turn a path inside the installation into its only persisted form."""
    root = project_root()
    path = Path(value).resolve()
    try:
        rel = path.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"不允许引用安装目录之外的文件: {value}") from exc
    return RELATIVE_PREFIX + rel.as_posix()


def encode_path(value: str | Path, mode: str = "relative") -> str:
    """Encode a managed path for persistence.  Absolute mode is not supported."""
    if mode != "relative":
        raise ValueError("system references only support relative mode")
    return to_ref(value)


def path_mode(value: Any) -> str:
    if value is None or value == "":
        return "relative"
    if not is_relative_ref(value):
        raise ValueError(f"检测到非相对路径引用: {value}")
    return "relative"


def resolve_refs(value: Any) -> Any:
    """Resolve project references in a JSON-like value for API output/runtime."""
    if isinstance(value, str):
        return resolve_path_ref(value) if is_relative_ref(value) else value
    if isinstance(value, list):
        return [resolve_refs(v) for v in value]
    if isinstance(value, dict):
        return {k: resolve_refs(v) for k, v in value.items()}
    return value


def to_storage_refs(value: Any) -> Any:
    """Convert paths inside the installation to relative references before writing."""
    if isinstance(value, str):
        if is_relative_ref(value) or "\n" in value or "\r" in value:
            return value
        if not is_absolute_path(value):
            return value
        try:
            return to_ref(value)
        except (ValueError, OSError):
            # Do not turn arbitrary prose or external URLs into paths.  Internal
            # file writers must use encode_path(), which rejects outside paths.
            return value
    if isinstance(value, list):
        return [to_storage_refs(v) for v in value]
    if isinstance(value, dict):
        return {k: to_storage_refs(v) for k, v in value.items()}
    return value


def relative_posix(value: str | Path) -> str:
    """Normalize a user-supplied archive/member relative path without loading it."""
    raw = str(value).replace("\\", "/")
    if not raw or raw.startswith("/") or "\x00" in raw or os.path.splitdrive(raw)[0]:
        raise ValueError(f"非法相对路径: {value}")
    parts = PurePosixPath(raw).parts
    if any(part in ("..", "") for part in parts):
        raise ValueError(f"非法相对路径: {value}")
    return PurePosixPath(*parts).as_posix()
