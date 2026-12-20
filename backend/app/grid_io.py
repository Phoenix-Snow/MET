"""网格文件读取的跨平台兼容层。

Windows 下部分 C 库（HDF5/netCDF4、eccodes）无法打开含中文的路径：
当路径含非 ASCII 字符时先复制到系统临时目录（ASCII 路径）读取，读入内存后
删除临时文件。这样项目可以放在任意中文目录，且切换电脑无需改代码。

GRIB2 文件常包含多个“超立方体”（不同 stepType / 高度层），cfgrib 默认只接受
单一超立方体。这里在直接打开失败时回退到 cfgrib.open_datasets 并按气象要素
优先级挑选其中一个子集（优先 2m 气温 / 降水），保证 GRIB 样例可读。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any


def _is_grib(suffix: str) -> bool:
    return suffix in (".grib", ".grib2", ".grb2")


def _open_xarray(read_path: Path, suffix: str, **kwargs: Any):
    import xarray as xr

    if _is_grib(suffix):
        kwargs.setdefault("engine", "cfgrib")
        bk = dict(kwargs.get("backend_kwargs") or {})
        bk.setdefault("indexpath", "")
        kwargs["backend_kwargs"] = bk
    return xr.open_dataset(read_path, **kwargs)


def _open_grib_fallback(read_path: Path):
    """按 cfgrib 的超立方体逐个打开，优先返回含 2m 气温/降水的子集。"""
    import cfgrib
    import logging

    # cfgrib 在拆分多超立方体时会按 ERROR 级别打印每个被跳过变量的堆栈，
    # 虽然读取可恢复，但会污染服务端日志；这里临时静默该 logger。
    log = logging.getLogger("cfgrib")
    prev_level = log.level
    log.setLevel(logging.CRITICAL)
    try:
        datasets = cfgrib.open_datasets(str(read_path), backend_kwargs={"indexpath": ""})
    finally:
        log.setLevel(prev_level)
    if not datasets:
        raise ValueError("GRIB 文件中未找到可读取的变量")
    preferred_names = ("t2m", "2t", "air", "temperature", "tp", "prate", "precip")
    chosen = next(
        (d for d in datasets if any(v in d.data_vars for v in preferred_names)),
        datasets[0],
    )
    # 关闭其他子集，避免占用文件句柄
    for d in datasets:
        if d is not chosen:
            try:
                d.close()
            except Exception:
                pass
    return chosen


def open_grid_dataset(path: str | Path, **kwargs: Any):
    """打开 NetCDF/HDF5/GRIB 网格，兼容中文路径与多超立方体 GRIB。

    返回的数据集已 load 到内存，调用方可以安全关闭；临时文件随后删除。
    """
    # 必须解析为绝对路径：相对路径本身不含中文（如 data/public/...），
    # 但底层 C 库会按当前工作目录展开成含中文的绝对路径而失败。
    p = Path(path).resolve()
    suffix = p.suffix.lower()
    ascii_path = str(p).isascii()
    need_copy = os.name == "nt" and not ascii_path

    tmp_dir: Path | None = None
    read_path = p
    if need_copy:
        tmp_dir = Path(tempfile.gettempdir()) / f"metgrid_{uuid.uuid4().hex[:10]}"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        read_path = tmp_dir / f"grid{suffix}"
        shutil.copyfile(p, read_path)

    try:
        try:
            ds = _open_xarray(read_path, suffix, **kwargs)
        except Exception:
            if not _is_grib(suffix):
                raise
            ds = _open_grib_fallback(read_path)
        loaded = ds.load()
        try:
            ds.close()
        except Exception:
            pass
        return loaded
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
